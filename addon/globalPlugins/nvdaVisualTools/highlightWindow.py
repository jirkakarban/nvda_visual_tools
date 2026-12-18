"""Click-through layered window that draws per-object outlines (DESIGN.md 6.5, 17.3)."""

import ctypes

import winGDI
import winUser
from locationHelper import RectLTRB
from logHandler import log
from windowUtils import CustomWindow

from . import nvdaCompat

COLOR_KEY_RGB = 0x00FF00FF  # magenta
COLOR_KEY_ARGB = 0xFFFF00FF
DASH_STYLES = {
	"solid": winGDI.DashStyleSolid,
	"dash": winGDI.DashStyleDash,
	"dot": winGDI.DashStyleDot,
	"dash-dot": winGDI.DashStyleDashDot,
	"dash-dot-dot": winGDI.DashStyleDashDotDot,
}


RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_UPDATENOW = 0x0100


class HighlightWindow(CustomWindow):
	className = "NVDAVisualToolsHighlightWindow"
	windowName = "Visual Tools Highlight"
	windowStyle = winUser.WS_POPUP | winUser.WS_DISABLED
	extendedWindowStyle = (
		winUser.WS_EX_TOPMOST
		| winUser.WS_EX_LAYERED
		| winUser.WS_EX_NOACTIVATE
		| winUser.WS_EX_TRANSPARENT
		| winUser.WS_EX_TOOLWINDOW
	)

	def __init__(self):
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
		self.show()
		log.debug("Visual Tools: highlight overlay window handle=%s", self.handle)

	def show(self):
		ctypes.windll.user32.ShowWindow(self.handle, winUser.SW_SHOWNA)

	def ensureTopmost(self):
		try:
			if not ctypes.windll.user32.SetWindowPos(
				self.handle,
				winUser.HWND_TOPMOST,
				0,
				0,
				0,
				0,
				winUser.SWP_NOACTIVATE | winUser.SWP_NOMOVE | winUser.SWP_NOSIZE,
			):
				log.debugWarning("Visual Tools: ensureTopmost failed")
		except Exception:
			log.debugWarning("Visual Tools: ensureTopmost failed", exc_info=True)

	def hide(self):
		try:
			ctypes.windll.user32.ShowWindow(self.handle, winUser.SW_HIDE)
		except Exception:
			pass

	def _updateLocation(self):
		user32 = ctypes.windll.user32
		left = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
		top = user32.GetSystemMetrics(77)  # SM_YVIRTUALSCREEN
		width = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
		height = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
		if width <= 0 or height <= 0:
			return
		height = max(1, height - 1)  # Preserve desktop shortcut hotkeys.
		user32.ShowWindow(self.handle, winUser.SW_HIDE)
		if not user32.SetWindowPos(
			self.handle,
			winUser.HWND_TOPMOST,
			left,
			top,
			width,
			height,
			winUser.SWP_NOACTIVATE,
		):
			log.debugWarning("Visual Tools: could not position the highlight window")
		self._bounds = RectLTRB(left, top, left + width, top + height)
		user32.ShowWindow(self.handle, winUser.SW_SHOWNA)
		user32.InvalidateRect(self.handle, None, True)

	def update(self, items):
		"""Replace the outline list and repaint.

		Called on NVDA's main thread while the overlay window lives on the highlighter thread.
		The item-list assignment is atomic under the GIL. RedrawWindow with RDW_UPDATENOW
		synchronously asks the window thread to repaint, so the call waits for its message loop
		to process WM_PAINT; the window thread does no blocking work besides GDI+ painting, which
		keeps this bounded in practice.
		"""
		self._items = list(items)
		try:
			# RDW_UPDATENOW repaints synchronously; a deferred WM_PAINT can leave the layered surface
			# stale while another window covers it, so the outline would not move until something
			# else forces a redraw.
			if not ctypes.windll.user32.RedrawWindow(
				self.handle,
				None,
				None,
				RDW_INVALIDATE | RDW_ERASE | RDW_UPDATENOW,
			):
				log.debugWarning("Visual Tools: overlay redraw failed")
		except Exception:
			log.debugWarning("Visual Tools: overlay redraw failed", exc_info=True)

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
			return left, top, width, height, penWidth, DASH_STYLES.get(style.style, winGDI.DashStyleSolid)
		except Exception:
			return None

	def windowProc(self, hwnd, msg, wParam, lParam):
		if msg == winUser.WM_PAINT:
			self._paint()
			# Re-assert topmost after each paint. Another window can take the top z-order while the
			# content moves, which would hide a freshly drawn outline (NVDA's highlighter does this too).
			self.ensureTopmost()
		elif msg == winUser.WM_DESTROY:
			ctypes.windll.user32.PostQuitMessage(0)
		elif msg == winUser.WM_DISPLAYCHANGE:
			self._updateLocation()
