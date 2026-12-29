# SPDX-License-Identifier: GPL-2.0-or-later
"""Click-through layered window that draws per-object outlines (DESIGN.md 6.5, 17.3)."""

import ctypes

import addonHandler

addonHandler.initTranslation()

from locationHelper import RectLTRB  # noqa: E402
from logHandler import log  # noqa: E402

from . import nvdaCompat  # noqa: E402

winGDI = nvdaCompat.winGDI
winUser = nvdaCompat.winUser
_CustomWindow = nvdaCompat.CustomWindow

COLOR_KEY_RGB = 0x00FF00FF  # magenta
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
WM_DESTROY = 0x0002
WM_DISPLAYCHANGE = 0x007E


class _UnavailableWindow:
	pass


class HighlightWindow(_CustomWindow if _CustomWindow is not None else _UnavailableWindow):
	className = "NVDAVisualToolsHighlightWindow"
	windowName = _("Visual Tools Highlight")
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
			raise RuntimeError("Visual Tools highlight window dependencies are unavailable")
		super().__init__(
			windowName=self.windowName,
			windowStyle=self.windowStyle,
			extendedWindowStyle=self.extendedWindowStyle,
		)
		self._items = []
		self._bounds = None
		self._keyWarned = False
		if not winUser.SetLayeredWindowAttributes(
			self.handle,
			COLOR_KEY_RGB,
			0,
			winUser.LWA_COLORKEY,
		):
			# Without the color key the overlay could become an opaque full-screen window.
			raise RuntimeError("Visual Tools highlight window could not become transparent")
		self._updateLocation()
		# Start hidden: the provider shows the overlay only after verifying that neither
		# Screen Curtain nor the secure desktop is active.
		log.debug("Visual Tools: highlight overlay window handle=%s", self.handle)

	def show(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_SHOWNA", 8))
		except Exception:
			log.debugWarning("Visual Tools: could not show highlight overlay", exc_info=True)

	def ensureTopmost(self):
		try:
			if not ctypes.windll.user32.SetWindowPos(
				self.handle,
				_wu("HWND_TOPMOST", -1),
				0,
				0,
				0,
				0,
				_wu("SWP_NOACTIVATE", 0x10) | _wu("SWP_NOMOVE", 0x2) | _wu("SWP_NOSIZE", 0x1),
			):
				log.debugWarning("Visual Tools: ensureTopmost failed")
		except Exception:
			log.debugWarning("Visual Tools: ensureTopmost failed", exc_info=True)

	def hide(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, _wu("SW_HIDE", 0))
		except Exception:
			log.debugWarning("Visual Tools: could not hide highlight overlay", exc_info=True)

	def _updateLocation(self):
		user32 = ctypes.windll.user32
		left = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
		top = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
		width = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
		height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
		if width <= 0 or height <= 0:
			return
		height = max(1, height - 1)  # Preserve desktop shortcut hotkeys.
		wasVisible = bool(user32.IsWindowVisible(self.handle))
		user32.ShowWindow(self.handle, _wu("SW_HIDE", 0))
		if not user32.SetWindowPos(
			self.handle,
			_wu("HWND_TOPMOST", -1),
			left,
			top,
			width,
			height,
			_wu("SWP_NOACTIVATE", 0x10),
		):
			log.debugWarning("Visual Tools: could not position the highlight window")
		self._bounds = RectLTRB(left, top, left + width, top + height)
		if wasVisible:
			user32.ShowWindow(self.handle, _wu("SW_SHOWNA", 8))
		user32.InvalidateRect(self.handle, None, True)

	def update(self, items):
		"""Replace the outline list and request an asynchronous repaint.

		Called through the render lease queue, which executes on the render service thread
		while NVDA's main thread only submits immutable snapshots. The item-list assignment
		is atomic under the GIL. RedrawWindow is intentionally called without RDW_UPDATENOW
		so it only invalidates the window and returns immediately; the render thread
		repaints when it processes WM_PAINT, avoiding any cross-thread wait.
		"""
		self._items = list(items)
		try:
			if not ctypes.windll.user32.RedrawWindow(
				self.handle,
				None,
				None,
				RDW_INVALIDATE | RDW_ERASE,
			):
				log.debugWarning("Visual Tools: overlay redraw request failed")
		except Exception:
			log.debugWarning("Visual Tools: overlay redraw request failed", exc_info=True)

	def _validateUpdateRegion(self):
		"""Validate the update region when painting cannot run.

		Every early failure in _paint happens before BeginPaint, so without an explicit
		ValidateRect the update region stays invalid and Windows would deliver WM_PAINT in a
		tight loop (one pegged core and log spam) for as long as the window is visible.
		"""
		try:
			ctypes.windll.user32.ValidateRect(self.handle, None)
		except Exception:
			log.debugWarning(
				"Visual Tools: could not validate the highlight window update region",
				exc_info=True,
			)

	def clear(self):
		self.update([])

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
			rgb = 0x000000
		if rgb == COLOR_KEY_RGB:
			if not self._keyWarned:
				self._keyWarned = True
				log.debugWarning("Visual Tools: outline color equals the transparency key; nudging it")
			rgb ^= 1  # Nudge one bit so the outline remains visible.
		return 0xFF000000 | rgb

	def _paint(self):
		if winUser is None or winGDI is None:
			self._validateUpdateRegion()
			return
		try:
			from .renderService import ensureGdiPlusForPaint

			if not ensureGdiPlusForPaint():
				self._validateUpdateRegion()
				return
		except ImportError:
			ensureAvailable = getattr(nvdaCompat, "gdiPlusAvailable", None)
			tokenActive = getattr(nvdaCompat, "gdiPlusTokenActive", None)
			initialize = getattr(nvdaCompat, "gdiPlusInitialize", None)
			if callable(ensureAvailable) and callable(tokenActive) and callable(initialize):
				try:
					if not ensureAvailable():
						self._validateUpdateRegion()
						return
					if not tokenActive():
						initialize()
				except Exception:
					log.debugWarning("Visual Tools: highlight paint failed", exc_info=True)
					self._validateUpdateRegion()
					return
		except Exception:
			log.debugWarning("Visual Tools: highlight paint failed", exc_info=True)
			self._validateUpdateRegion()
			return
		try:
			with winUser.paint(self.handle) as hdc:
				with winGDI.GDIPlusGraphicsContext(hdc) as graphics:
					nvdaCompat.gdipClear(graphics, COLOR_KEY_ARGB)
					nvdaCompat.gdipSetSmoothingModeNone(graphics)
					scale = self._dpiScale()
					for item in list(self._items):
						if len(item) == 3:
							rect, style, clip = item
						else:
							rect, style = item
							clip = None
						drawn = self._mapRect(rect, style, scale, clip)
						if drawn is None:
							continue
						left, top, width, height, penWidth, dash = drawn
						with winGDI.GDIPlusPen(self._colorArgb(style.color), penWidth, dash) as pen:
							winGDI.gdiPlusDrawRectangle(graphics, pen, left, top, width, height)
		except Exception:
			log.debugWarning("Visual Tools: highlight paint failed", exc_info=True)

	def _mapRect(self, rect, style, scale, clip=None):
		try:
			if self._bounds is not None:
				rect = rect.intersection(self._bounds)
				if rect.left >= rect.right or rect.top >= rect.bottom:
					return None
			rect = rect.toLogical(self.handle).toClient(self.handle)
			margin = int(round(style.margin * scale))
			rect = rect.expandOrShrink(margin)
			if clip is not None:
				# Clip after applying the margin so a partially scrolled-out object cannot draw
				# its padding or pen outside the visible viewport.
				mappedClip = clip.toLogical(self.handle).toClient(self.handle)
				rect = rect.intersection(mappedClip)
				if rect.left >= rect.right or rect.top >= rect.bottom:
					return None
			left, top, width, height = rect.toLTWH()
			penWidth = max(1, int(round(style.width * scale)))
			return (
				left,
				top,
				width,
				height,
				penWidth,
				DASH_STYLES.get(style.style, _gdi("DashStyleSolid", 0)),
			)
		except Exception:
			return None

	def windowProc(self, hwnd, msg, wParam, lParam):
		if msg == WM_PAINT:
			self._paint()
			# Re-assert topmost after each paint. Another window can take the top z-order while the
			# content moves, which would hide a freshly drawn outline (NVDA's highlighter does this too).
			self.ensureTopmost()
		elif msg == WM_DISPLAYCHANGE:
			self._updateLocation()
