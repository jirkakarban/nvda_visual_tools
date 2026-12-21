# SPDX-License-Identifier: GPL-2.0-or-later
"""Click-through layered outline window for Read from Here (A)."""

import ctypes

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
