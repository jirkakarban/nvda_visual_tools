# SPDX-License-Identifier: GPL-2.0-or-later
"""Click-through layered outline window for Read from Here (A)."""

from collections import OrderedDict
import ctypes
from ctypes import wintypes

import addonHandler

addonHandler.initTranslation()

from locationHelper import RectLTRB  # noqa: E402
from logHandler import log  # noqa: E402

from .. import nvdaCompat  # noqa: E402

winGDI = nvdaCompat.winGDI
winUser = nvdaCompat.winUser
_CustomWindow = nvdaCompat.CustomWindow

COLOR_KEY_RGB = 0x00FF00FF
COLOR_KEY_ARGB = 0xFFFF00FF


def _wu(name, default):
	return getattr(winUser, name, default) if winUser is not None else default


def _gdi(name, default):
	return getattr(winGDI, name, default) if winGDI is not None else default


DASH_STYLES = {
	"solid": _gdi("DashStyleSolid", 0),
	"dash": _gdi("DashStyleDash", 1),
	"dot": _gdi("DashStyleDot", 2),
	"dash-dot": _gdi("DashStyleDashDot", 3),
	"dash-dot-dot": _gdi("DashStyleDashDotDot", 4),
}

RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
WM_PAINT = 0x000F
WM_DISPLAYCHANGE = 0x007E


class _UnavailableWindow:
	pass


class ReadingOverlayWindow(_CustomWindow if _CustomWindow is not None else _UnavailableWindow):
	className = "NVDAVisualToolsReadingOverlay"
	windowName = _("Visual Tools Reading Highlight")
	windowStyle = _wu("WS_POPUP", 0x80000000) | _wu("WS_DISABLED", 0x08000000)
	extendedWindowStyle = (
		_wu("WS_EX_TOPMOST", 0x00000008)
		| _wu("WS_EX_LAYERED", 0x00080000)
		| _wu("WS_EX_NOACTIVATE", 0x08000000)
		| _wu("WS_EX_TRANSPARENT", 0x00000020)
		| _wu("WS_EX_TOOLWINDOW", 0x00000080)
	)

	def __init__(self):
		if _CustomWindow is None or winUser is None or winGDI is None:
			raise RuntimeError("Visual Tools reading overlay dependencies are unavailable")
		super().__init__(
			windowName=self.windowName,
			windowStyle=self.windowStyle,
			extendedWindowStyle=self.extendedWindowStyle,
		)
		self._snapshot = None
		self._bounds = None
		if not winUser.SetLayeredWindowAttributes(
			self.handle,
			COLOR_KEY_RGB,
			0,
			_wu("LWA_COLORKEY", 1),
		):
			raise RuntimeError("Visual Tools reading overlay could not become transparent")
		self._updateLocation()

	def show(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_SHOWNA", 8))
		except Exception:
			log.debugWarning("Visual Tools: could not show reading overlay", exc_info=True)

	def hide(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_HIDE", 0))
		except Exception:
			log.debugWarning("Visual Tools: could not hide reading overlay", exc_info=True)

	def ensureTopmost(self):
		try:
			ctypes.windll.user32.SetWindowPos(
				self.handle,
				_wu("HWND_TOPMOST", -1),
				0,
				0,
				0,
				0,
				_wu("SWP_NOACTIVATE", 0x10) | _wu("SWP_NOMOVE", 0x2) | _wu("SWP_NOSIZE", 0x1),
			)
		except Exception:
			log.debugWarning("Visual Tools: reading overlay topmost failed", exc_info=True)

	def _updateLocation(self):
		user32 = ctypes.windll.user32
		left = user32.GetSystemMetrics(76)
		top = user32.GetSystemMetrics(77)
		width = user32.GetSystemMetrics(78)
		height = user32.GetSystemMetrics(79)
		if width <= 0 or height <= 0:
			return
		height = max(1, height - 1)
		wasVisible = bool(user32.IsWindowVisible(self.handle))
		user32.ShowWindow(self.handle, _wu("SW_HIDE", 0))
		user32.SetWindowPos(
			self.handle,
			_wu("HWND_TOPMOST", -1),
			left,
			top,
			width,
			height,
			_wu("SWP_NOACTIVATE", 0x10),
		)
		self._bounds = RectLTRB(left, top, left + width, top + height)
		if wasVisible:
			user32.ShowWindow(self.handle, _wu("SW_SHOWNA", 8))
		user32.InvalidateRect(self.handle, None, True)

	def update(self, snapshot):
		self._snapshot = snapshot
		try:
			ctypes.windll.user32.RedrawWindow(
				self.handle,
				None,
				None,
				RDW_INVALIDATE | RDW_ERASE,
			)
		except Exception:
			log.debugWarning("Visual Tools: reading overlay redraw failed", exc_info=True)

	def _dpiScale(self):
		try:
			dpi = int(ctypes.windll.user32.GetDpiForWindow(self.handle))
		except Exception:
			dpi = 0
		return (dpi / 96.0) if dpi > 0 else 1.0

	def _colorArgb(self, color):
		try:
			if not isinstance(color, str) or len(color) != 7 or not color.startswith("#"):
				raise ValueError("invalid color")
			rgb = int(color[1:], 16) & 0xFFFFFF
		except Exception:
			rgb = 0xFFFF00
		if rgb == COLOR_KEY_RGB:
			rgb ^= 1
		return 0xFF000000 | rgb

	def _paint(self):
		if winUser is None or winGDI is None or self._snapshot is None:
			return
		try:
			from ..renderService import ensureGdiPlusForPaint

			if not ensureGdiPlusForPaint():
				return
		except Exception:
			return
		try:
			with winUser.paint(self.handle) as hdc:
				with winGDI.GDIPlusGraphicsContext(hdc) as graphics:
					nvdaCompat.gdipClear(graphics, COLOR_KEY_ARGB)
					nvdaCompat.gdipSetSmoothingModeNone(graphics)
					scale = self._dpiScale()
					snapshot = self._snapshot
					penWidth = max(1, int(round(snapshot.width * scale)))
					dash = DASH_STYLES.get(snapshot.style, _gdi("DashStyleSolid", 0))
					margin = max(0, int(round(snapshot.margin * scale)))
					with winGDI.GDIPlusPen(self._colorArgb(snapshot.color), penWidth, dash) as pen:
						for rect in snapshot.rects:
							mapped = self._mapRect(rect, margin)
							if mapped is None:
								continue
							left, top, width, height = mapped
							winGDI.gdiPlusDrawRectangle(graphics, pen, left, top, width, height)
		except Exception:
			log.debugWarning("Visual Tools: reading overlay paint failed", exc_info=True)

	def _mapRect(self, rect, margin):
		try:
			if self._bounds is not None:
				left = max(rect.left, self._bounds.left)
				top = max(rect.top, self._bounds.top)
				right = min(rect.right, self._bounds.right)
				bottom = min(rect.bottom, self._bounds.bottom)
				if left >= right or top >= bottom:
					return None
				rect = RectLTRB(left, top, right, bottom)
			rect = RectLTRB(rect.left, rect.top, rect.right, rect.bottom)
			rect = rect.toLogical(self.handle).toClient(self.handle)
			rect = rect.expandOrShrink(margin)
			if rect.left >= rect.right or rect.top >= rect.bottom:
				return None
			return rect.toLTWH()
		except Exception:
			return None

	def windowProc(self, hwnd, msg, wParam, lParam):
		if msg == WM_PAINT:
			self._paint()
			self.ensureTopmost()
		elif msg == WM_DISPLAYCHANGE:
			self._updateLocation()


WM_ERASEBKGND = 0x0014
WM_DPICHANGED = 0x02E0
LWA_ALPHA = 2
TICKER_CACHE_LIMIT = 4096


def _parseRgb(color):
	if not isinstance(color, str) or len(color) != 7 or not color.startswith("#"):
		raise ValueError("invalid color")
	try:
		value = int(color[1:], 16)
	except Exception:
		raise ValueError("invalid color")
	if not (0 <= value <= 0xFFFFFF):
		raise ValueError("invalid color")
	return value


class TickerTextRenderer:
	"""Render-thread native GDI word measurement and text drawing with a bounded cache."""

	def __init__(self):
		self._gdi32 = None
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache = OrderedDict()
		self._spaceWidth = 0
		self._fontHeight = 0
		self._measureCalls = 0
		self._drawCalls = 0

	@property
	def fontKey(self):
		return self._fontKey

	@property
	def widthCacheSize(self):
		return len(self._widthCache)

	@property
	def measureCalls(self):
		return self._measureCalls

	@property
	def drawCalls(self):
		return self._drawCalls

	def _load(self):
		if self._gdi32 is not None:
			return self._gdi32
		gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
		gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
		gdi32.CreateCompatibleDC.restype = wintypes.HDC
		gdi32.CreateFontW.argtypes = [
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.LPCWSTR,
		]
		gdi32.CreateFontW.restype = wintypes.HFONT
		gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
		gdi32.SelectObject.restype = wintypes.HGDIOBJ
		gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
		gdi32.DeleteObject.restype = wintypes.BOOL
		gdi32.DeleteDC.argtypes = [wintypes.HDC]
		gdi32.DeleteDC.restype = wintypes.BOOL
		gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
		gdi32.SetBkMode.restype = ctypes.c_int
		gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
		gdi32.SetTextColor.restype = wintypes.COLORREF
		gdi32.GetTextExtentPoint32W.argtypes = [
			wintypes.HDC,
			wintypes.LPCWSTR,
			ctypes.c_int,
			ctypes.POINTER(wintypes.SIZE),
		]
		gdi32.GetTextExtentPoint32W.restype = wintypes.BOOL
		gdi32.TextOutW.argtypes = [
			wintypes.HDC,
			ctypes.c_int,
			ctypes.c_int,
			wintypes.LPCWSTR,
			ctypes.c_int,
		]
		gdi32.TextOutW.restype = wintypes.BOOL
		self._gdi32 = gdi32
		return gdi32

	def _ensureDc(self):
		gdi32 = self._load()
		if self._hDc:
			return True
		self._hDc = gdi32.CreateCompatibleDC(None)
		return bool(self._hDc)

	def setFont(self, fontFamily, fontSizePt, dpi):
		key = (str(fontFamily), int(fontSizePt), int(dpi))
		if key == self._fontKey and self._hFont:
			return True
		if not self._ensureDc():
			return False
		gdi32 = self._gdi32
		height = -max(1, int(round(float(fontSizePt) * float(dpi) / 72.0)))
		hFont = gdi32.CreateFontW(
			height,
			0,
			0,
			0,
			400,
			0,
			0,
			0,
			1,
			0,
			0,
			5,
			0,
			str(fontFamily),
		)
		if not hFont:
			return False
		oldFont = gdi32.SelectObject(self._hDc, hFont)
		if oldFont == 0 or oldFont == -1:
			gdi32.DeleteObject(hFont)
			return False
		if self._hFont:
			gdi32.DeleteObject(self._hFont)
		self._hFont = hFont
		self._fontKey = key
		self._widthCache.clear()
		space = self._measureUncached(" ")
		if space is None:
			return False
		spaceWidth, textHeight = space
		if textHeight <= 0:
			return False
		self._spaceWidth = max(0, int(spaceWidth))
		self._fontHeight = int(textHeight)
		return True

	def invalidateFont(self):
		if self._fontKey is None and self._hFont is None and self._hDc is None:
			return
		gdi32 = self._gdi32
		if gdi32 is not None:
			if self._hDc:
				try:
					gdi32.DeleteDC(self._hDc)
				except Exception:
					pass
			if self._hFont:
				try:
					gdi32.DeleteObject(self._hFont)
				except Exception:
					pass
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache.clear()
		self._spaceWidth = 0
		self._fontHeight = 0

	def _utf16Length(self, text):
		try:
			return len(text.encode("utf-16-le")) // 2
		except Exception:
			return None

	def _measureUncached(self, text):
		gdi32 = self._gdi32
		if gdi32 is None or not self._hDc or not self._hFont:
			return None
		length = self._utf16Length(text)
		if length is None:
			return None
		size = wintypes.SIZE()
		try:
			if not gdi32.GetTextExtentPoint32W(self._hDc, text, length, ctypes.byref(size)):
				return None
		except Exception:
			return None
		width = int(size.cx)
		height = int(size.cy)
		if width < 0 or height < 0:
			return None
		return width, height

	def measure(self, text, *, cache=True):
		if not isinstance(text, str) or not text:
			return None
		if self._gdi32 is None or not self._hDc or not self._hFont:
			return None
		if cache and text in self._widthCache:
			value = self._widthCache.pop(text)
			self._widthCache[text] = value
			return value
		self._measureCalls += 1
		value = self._measureUncached(text)
		if value is None:
			return None
		if cache:
			self._widthCache[text] = value
			while len(self._widthCache) > TICKER_CACHE_LIMIT:
				self._widthCache.popitem(last=False)
		return value

	@property
	def spaceWidth(self):
		return self._spaceWidth

	@property
	def fontHeight(self):
		return self._fontHeight

	def drawRun(self, hdc, items, y, colorRef):
		gdi32 = self._gdi32
		if gdi32 is None or not self._hFont or not self._hDc:
			return False
		oldFont = gdi32.SelectObject(hdc, self._hFont)
		if oldFont == 0 or oldFont == -1:
			return False
		ok = True
		try:
			gdi32.SetBkMode(hdc, 1)
			gdi32.SetTextColor(hdc, colorRef)
			for text, x in items:
				length = self._utf16Length(text)
				if length is None:
					ok = False
					break
				self._drawCalls += 1
				if not gdi32.TextOutW(hdc, int(round(x)), int(y), text, length):
					ok = False
					break
		finally:
			try:
				gdi32.SelectObject(hdc, oldFont)
			except Exception:
				pass
		return ok

	def close(self):
		self.invalidateFont()
		self._widthCache.clear()


class TickerWindow(_CustomWindow if _CustomWindow is not None else _UnavailableWindow):
	"""Opaque single-line click-through Ticker strip owned by the render thread (C)."""

	className = "NVDAVisualToolsTicker"
	windowName = _("Visual Tools Ticker")
	windowStyle = _wu("WS_POPUP", 0x80000000) | _wu("WS_DISABLED", 0x08000000)
	extendedWindowStyle = (
		_wu("WS_EX_TOPMOST", 0x00000008)
		| _wu("WS_EX_LAYERED", 0x00080000)
		| _wu("WS_EX_NOACTIVATE", 0x08000000)
		| _wu("WS_EX_TRANSPARENT", 0x00000020)
		| _wu("WS_EX_TOOLWINDOW", 0x00000080)
	)

	def __init__(self):
		if _CustomWindow is None or winUser is None or winGDI is None:
			raise RuntimeError("Visual Tools ticker dependencies are unavailable")
		super().__init__(
			windowName=self.windowName,
			windowStyle=self.windowStyle,
			extendedWindowStyle=self.extendedWindowStyle,
		)
		self._snapshot = None
		self._layout = None
		self._bounds = None
		self._measureError = None
		self._renderer = self._newTextRenderer()
		self._service = None
		self._lease = None
		self._dpiOverride = None
		if not ctypes.windll.user32.SetLayeredWindowAttributes(
			self.handle,
			0,
			255,
			LWA_ALPHA,
		):
			raise RuntimeError("Visual Tools ticker window could not become layered")

	def _newTextRenderer(self):
		return TickerTextRenderer()

	def setService(self, service, lease=None):
		self._service = service
		self._lease = lease

	def show(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_SHOWNA", 8))
		except Exception:
			log.debugWarning("Visual Tools: could not show ticker", exc_info=True)

	def hide(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_HIDE", 0))
		except Exception:
			log.debugWarning("Visual Tools: could not hide ticker", exc_info=True)

	def ensureTopmost(self):
		try:
			ctypes.windll.user32.SetWindowPos(
				self.handle,
				_wu("HWND_TOPMOST", -1),
				0,
				0,
				0,
				0,
				_wu("SWP_NOACTIVATE", 0x10) | _wu("SWP_NOMOVE", 0x2) | _wu("SWP_NOSIZE", 0x1),
			)
		except Exception:
			log.debugWarning("Visual Tools: ticker topmost failed", exc_info=True)

	def _updateLocation(self, bounds):
		left, top, width, height = (int(value) for value in bounds)
		if width <= 0 or height <= 0:
			raise ValueError("invalid ticker bounds")
		user32 = ctypes.windll.user32
		user32.SetWindowPos(
			self.handle,
			_wu("HWND_TOPMOST", -1),
			left,
			top,
			width,
			height,
			_wu("SWP_NOACTIVATE", 0x10),
		)
		self._bounds = (left, top, width, height)

	def _dpi(self):
		if self._dpiOverride:
			return int(self._dpiOverride)
		try:
			dpi = int(ctypes.windll.user32.GetDpiForWindow(self.handle))
		except Exception:
			dpi = 0
		return dpi if dpi > 0 else 96

	def _invalidateMetrics(self):
		try:
			self._renderer.invalidateFont()
		except Exception:
			pass
		self._layout = None
		self._measureError = None

	def _colors(self, foreground, background):
		fgRgb = _parseRgb(foreground)
		bgRgb = _parseRgb(background)
		fgArgb = 0xFF000000 | fgRgb
		bgArgb = 0xFF000000 | bgRgb
		red = (fgRgb >> 16) & 0xFF
		green = (fgRgb >> 8) & 0xFF
		blue = fgRgb & 0xFF
		fgRef = red | (green << 8) | (blue << 16)
		return fgArgb, bgArgb, fgRef

	def _layoutFor(self, snapshot):
		left, top, width, height = (int(value) for value in snapshot.bounds)
		if width <= 0 or height <= 0:
			raise ValueError("invalid ticker bounds")
		words = tuple(snapshot.words)
		if not words or not all(isinstance(word, str) and word for word in words):
			raise ValueError("invalid ticker words")
		fgArgb, bgArgb, fgRef = self._colors(snapshot.foregroundColor, snapshot.backgroundColor)
		dpi = self._dpi()
		if not self._renderer.setFont(snapshot.fontFamily, snapshot.fontSizePt, dpi):
			raise RuntimeError("ticker_font_unavailable")
		space = self._renderer.measure(" ")
		if space is None:
			raise RuntimeError("ticker_measure_failed")
		spaceWidth = max(0, int(space[0]))
		textHeight = int(space[1])
		if textHeight <= 0:
			padHeight = max(1, int(round(float(snapshot.fontSizePt) * dpi / 72.0)))
			textHeight = padHeight
		if spaceWidth <= 0:
			spaceWidth = max(1, textHeight // 4)
		first = self._renderer.measure(words[0])
		if first is None or int(first[0]) <= 0:
			raise RuntimeError("ticker_measure_failed")
		currentWidth = int(first[0])
		if int(first[1]) > 0:
			textHeight = int(first[1])
		padding = max(0, int(snapshot.padding))
		margin = max(8, min(64, height // 4))
		rightLimit = padding + width + margin
		unit = currentWidth + spaceWidth
		x = float(padding) - float(snapshot.progress) * float(unit)
		items = []
		for index, word in enumerate(words):
			if index == 0:
				wordWidth = currentWidth
			else:
				if x >= rightLimit:
					break
				measured = self._renderer.measure(word)
				if measured is None:
					raise RuntimeError("ticker_measure_failed")
				wordWidth = int(measured[0])
				if wordWidth < 0:
					raise RuntimeError("ticker_measure_failed")
			if index > 0 or x < rightLimit:
				items.append((word, x))
			x += float(wordWidth + spaceWidth)
			if x >= rightLimit:
				break
		textY = max(0, (height - textHeight) // 2)
		self._layout = {
			"sequence": snapshot.sequence,
			"bounds": (left, top, width, height),
			"fontKey": getattr(self._renderer, "fontKey", None),
			"dpi": dpi,
			"items": tuple(items),
			"textY": textY,
			"foregroundArgb": fgArgb,
			"backgroundArgb": bgArgb,
			"foregroundRef": fgRef,
		}
		return self._layout

	def update(self, snapshot):
		if snapshot is None:
			return False
		bounds = tuple(int(value) for value in snapshot.bounds)
		if len(bounds) != 4 or bounds[2] <= 0 or bounds[3] <= 0:
			raise ValueError("invalid ticker bounds")
		self._snapshot = snapshot
		self._updateLocation(bounds)
		try:
			self._layoutFor(snapshot)
			self._measureError = None
		except Exception as error:
			self._layout = None
			self._measureError = type(error).__name__
			raise
		try:
			ctypes.windll.user32.RedrawWindow(
				self.handle,
				None,
				None,
				RDW_INVALIDATE | RDW_ERASE,
			)
		except Exception:
			log.debugWarning("Visual Tools: ticker redraw failed", exc_info=True)
		return True

	def _paint(self):
		if winUser is None or winGDI is None or self._snapshot is None:
			return
		try:
			from ..renderService import ensureGdiPlusForPaint

			if not ensureGdiPlusForPaint():
				return
		except Exception:
			return
		try:
			snapshot = self._snapshot
			layout = self._layout
			if (
				layout is None
				or layout.get("sequence") != snapshot.sequence
				or layout.get("fontKey") != getattr(self._renderer, "fontKey", None)
			):
				layout = self._layoutFor(snapshot)
			with winUser.paint(self.handle) as hdc:
				with winGDI.GDIPlusGraphicsContext(hdc) as graphics:
					nvdaCompat.gdipClear(graphics, layout["backgroundArgb"])
				if layout["items"]:
					self._renderer.drawRun(
						hdc,
						layout["items"],
						layout["textY"],
						layout["foregroundRef"],
					)
		except Exception:
			self._measureError = "paint_failed"
			log.debugWarning("Visual Tools: ticker paint failed", exc_info=True)

	def _notifyDpiChanged(self):
		service = self._service
		lease = self._lease
		if service is None:
			return
		notify = getattr(service, "_notifyWindowDpiChanged", None)
		if callable(notify):
			try:
				notify(lease)
			except Exception:
				pass

	def windowProc(self, hwnd, msg, wParam, lParam):
		if msg == WM_PAINT:
			self._paint()
			self.ensureTopmost()
			return 0
		if msg == WM_ERASEBKGND:
			return 1
		if msg == WM_DISPLAYCHANGE:
			self._dpiOverride = None
			self._invalidateMetrics()
			try:
				ctypes.windll.user32.InvalidateRect(self.handle, None, True)
			except Exception:
				pass
			return 0
		if msg == WM_DPICHANGED:
			newDpi = int((int(wParam) >> 16) & 0xFFFF)
			if newDpi > 0:
				self._dpiOverride = newDpi
			self._invalidateMetrics()
			try:
				ctypes.windll.user32.InvalidateRect(self.handle, None, True)
			except Exception:
				pass
			self._notifyDpiChanged()
			return 0
		return None

	def destroy(self):
		try:
			if getattr(self, "_renderer", None) is not None:
				self._renderer.close()
		except Exception:
			pass
		self._renderer = None
		self._snapshot = None
		self._layout = None
		if getattr(self, "handle", None):
			try:
				super().destroy()
			except Exception:
				pass
