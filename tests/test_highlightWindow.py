# SPDX-License-Identifier: GPL-2.0-or-later
"""Behavior tests for the highlight overlay window mapping and margin clipping."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class FakeRect:
	def __init__(self, left, top, right, bottom):
		if left > right or top > bottom:
			raise ValueError("invalid rect")
		self.left = left
		self.top = top
		self.right = right
		self.bottom = bottom

	@property
	def width(self):
		return self.right - self.left

	@property
	def height(self):
		return self.bottom - self.top

	def intersection(self, other):
		left = max(self.left, other.left)
		top = max(self.top, other.top)
		right = min(self.right, other.right)
		bottom = min(self.bottom, other.bottom)
		if left > right or top > bottom:
			return FakeRect(0, 0, 0, 0)
		return FakeRect(left, top, right, bottom)

	def toLogical(self, hwnd):
		return self

	def toClient(self, hwnd):
		return self

	def expandOrShrink(self, margin):
		return FakeRect(self.left - margin, self.top - margin, self.right + margin, self.bottom + margin)

	def toLTWH(self):
		return self.left, self.top, self.width, self.height


class _Ctx:
	def __init__(self, value=None):
		self.value = value

	def __enter__(self):
		return self.value

	def __exit__(self, *args):
		return False


class _Pen(_Ctx):
	def __init__(self, color, width, dash):
		super().__init__(None)
		self.color = color
		self.width = width
		self.dash = dash

	def __enter__(self):
		return self


def _load_window_module():
	stub_names = (
		"addonHandler",
		"winGDI",
		"winUser",
		"locationHelper",
		"logHandler",
		"windowUtils",
	)
	saved = {name: sys.modules.get(name) for name in stub_names}

	winGDI = types.ModuleType("winGDI")
	winGDI.DashStyleSolid = 0
	winGDI.DashStyleDash = 1
	winGDI.DashStyleDot = 2
	winGDI.DashStyleDashDot = 3
	winGDI.DashStyleDashDotDot = 4
	winGDI.drawCalls = []
	winGDI.GDIPlusGraphicsContext = lambda hdc: _Ctx("graphics")
	winGDI.GDIPlusPen = _Pen
	winGDI.gdiPlusDrawRectangle = (
		lambda graphics, pen, left, top, width, height: winGDI.drawCalls.append(
			(left, top, width, height, pen.color, pen.width),
		)
	)

	winUser = types.ModuleType("winUser")
	winUser.WS_POPUP = 1
	winUser.WS_DISABLED = 2
	winUser.WS_EX_TOPMOST = 4
	winUser.WS_EX_LAYERED = 8
	winUser.WS_EX_NOACTIVATE = 16
	winUser.WS_EX_TRANSPARENT = 32
	winUser.WS_EX_TOOLWINDOW = 64
	winUser.WM_PAINT = 15
	winUser.WM_DESTROY = 2
	winUser.WM_DISPLAYCHANGE = 0x007E
	winUser.HWND_TOPMOST = -1
	winUser.SWP_NOACTIVATE = 0x10
	winUser.SWP_NOMOVE = 0x2
	winUser.SWP_NOSIZE = 0x1
	winUser.SW_SHOWNA = 8
	winUser.SW_HIDE = 0
	winUser.LWA_COLORKEY = 1
	winUser.paint = lambda hwnd: _Ctx("hdc")
	winUser.SetLayeredWindowAttributes = lambda *args: 1

	locationHelper = types.ModuleType("locationHelper")
	locationHelper.RectLTRB = FakeRect

	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		error=lambda *a, **k: None,
	)

	windowUtils = types.ModuleType("windowUtils")

	class CustomWindow:
		def __init__(self, *args, **kwargs):
			self.handle = 123

		def windowProc(self, hwnd, msg, wParam, lParam):
			return None

	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	sys.modules["addonHandler"] = addonHandler
	windowUtils.CustomWindow = CustomWindow

	sys.modules["winGDI"] = winGDI
	sys.modules["winUser"] = winUser
	sys.modules["locationHelper"] = locationHelper
	sys.modules["logHandler"] = logHandler
	sys.modules["windowUtils"] = windowUtils

	pkg = types.ModuleType("vt_hw_pkg")
	pkg.__path__ = []
	compat = types.ModuleType("vt_hw_pkg.nvdaCompat")
	compat.gdipClear = lambda *args: None
	compat.gdipSetSmoothingModeNone = lambda *args: None
	compat.winGDI = winGDI
	compat.winUser = winUser
	compat.CustomWindow = CustomWindow
	sys.modules["vt_hw_pkg"] = pkg
	sys.modules["vt_hw_pkg.nvdaCompat"] = compat
	pkg.nvdaCompat = compat

	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_hw_pkg.highlightWindow",
			ROOT / "addon/globalPlugins/nvdaVisualTools/highlightWindow.py",
		)
		module = importlib.util.module_from_spec(spec)
		sys.modules[spec.name] = module
		spec.loader.exec_module(module)
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		sys.modules.pop("vt_hw_pkg.highlightWindow", None)
		sys.modules.pop("vt_hw_pkg.nvdaCompat", None)
		sys.modules.pop("vt_hw_pkg", None)
	return module, winGDI, winUser


module, winGDIStub, winUserStub = _load_window_module()
_STYLE = SimpleNamespace(margin=5, width=3, style="solid", color="#123456")


def _window(bounds=FakeRect(0, 0, 1000, 1000)):
	window = object.__new__(module.HighlightWindow)
	window.handle = 456
	window._items = []
	window._bounds = bounds
	window._keyWarned = False
	window._dpiScale = lambda: 1.0
	return window


class VirtualRect(FakeRect):
	"""Rect in screen coordinates that maps to client coordinates relative to a window origin."""

	def __init__(self, left, top, right, bottom, originX=0, originY=0):
		super().__init__(left, top, right, bottom)
		self._originX = originX
		self._originY = originY

	def intersection(self, other):
		left = max(self.left, other.left)
		top = max(self.top, other.top)
		right = min(self.right, other.right)
		bottom = min(self.bottom, other.bottom)
		if left > right or top > bottom:
			return FakeRect(0, 0, 0, 0)
		return VirtualRect(left, top, right, bottom, self._originX, self._originY)

	def toClient(self, hwnd):
		return FakeRect(
			self.left - self._originX,
			self.top - self._originY,
			self.right - self._originX,
			self.bottom - self._originY,
		)


class FakeUser32:
	def __init__(self, metrics, visible=False):
		self.metrics = metrics
		self.visible = visible
		self.showCalls = []
		self.setWindowPosCalls = []
		self.invalidateCalls = []

	def GetSystemMetrics(self, index):
		return self.metrics.get(index, 0)

	def IsWindowVisible(self, hwnd):
		return self.visible

	def ShowWindow(self, hwnd, cmd):
		self.showCalls.append(cmd)
		if cmd == winUserStub.SW_SHOWNA:
			self.visible = True
		elif cmd == winUserStub.SW_HIDE:
			self.visible = False
		return True

	def SetWindowPos(self, hwnd, insertAfter, x, y, width, height, flags):
		self.setWindowPosCalls.append((hwnd, insertAfter, x, y, width, height, flags))
		return True

	def InvalidateRect(self, hwnd, rect, erase):
		self.invalidateCalls.append((hwnd, rect, erase))
		return True


DUAL_LEFT_METRICS = {76: -1920, 77: 0, 78: 3840, 79: 1080}
SINGLE_METRICS = {76: 0, 77: 0, 78: 1920, 79: 1080}


def _relocate(window, user32):
	fakeCtypes = SimpleNamespace(windll=SimpleNamespace(user32=user32))
	with mock.patch.object(module, "ctypes", fakeCtypes):
		window._updateLocation()


class MapRectTests(unittest.TestCase):
	def test_maps_and_expands_by_margin(self):
		window = _window()
		mapped = window._mapRect(FakeRect(100, 100, 200, 200), _STYLE, 1.0)
		self.assertEqual(mapped[:5], (95, 95, 110, 110, 3))
		self.assertEqual(mapped[5], module.DASH_STYLES["solid"])

	def test_empty_screen_intersection_returns_none(self):
		window = _window()
		self.assertIsNone(window._mapRect(FakeRect(2000, 2000, 2100, 2100), _STYLE, 1.0))

	def test_margin_is_clipped_to_viewport_bounds(self):
		window = _window()
		# Visible rect touches the viewport clip at (98, 98); the 5 px margin must not draw
		# above/left of the clip.
		mapped = window._mapRect(
			FakeRect(100, 100, 200, 200),
			_STYLE,
			1.0,
			FakeRect(98, 98, 1000, 1000),
		)
		self.assertEqual(mapped[:4], (98, 98, 107, 107))

	def test_fully_clipped_rect_returns_none(self):
		window = _window()
		mapped = window._mapRect(
			FakeRect(10, 10, 20, 20),
			_STYLE,
			1.0,
			FakeRect(500, 500, 600, 600),
		)
		self.assertIsNone(mapped)

	def test_dpi_scale_applies_to_margin_and_pen(self):
		window = _window()
		mapped = window._mapRect(FakeRect(100, 100, 200, 200), _STYLE, 2.0)
		self.assertEqual(mapped[:5], (90, 90, 120, 120, 6))

	def test_paint_accepts_clipped_and_legacy_items(self):
		window = _window()
		winGDIStub.drawCalls.clear()
		window._items = [
			(FakeRect(100, 100, 200, 200), _STYLE, FakeRect(98, 98, 1000, 1000)),
			(FakeRect(10, 10, 20, 20), _STYLE),
		]
		window._paint()
		self.assertEqual(len(winGDIStub.drawCalls), 2)
		self.assertEqual(winGDIStub.drawCalls[0][:4], (98, 98, 107, 107))
		self.assertEqual(winGDIStub.drawCalls[1][:4], (5, 5, 20, 20))


class VirtualScreenTests(unittest.TestCase):
	def test_negative_origin_virtual_screen_sets_window_bounds(self):
		window = _window(bounds=None)
		user32 = FakeUser32(DUAL_LEFT_METRICS)
		_relocate(window, user32)
		self.assertEqual(
			(window._bounds.left, window._bounds.top, window._bounds.right, window._bounds.bottom),
			(-1920, 0, 1920, 1079),
		)
		self.assertEqual(user32.showCalls, [winUserStub.SW_HIDE])
		self.assertEqual(
			user32.setWindowPosCalls,
			[(456, winUserStub.HWND_TOPMOST, -1920, 0, 3840, 1079, winUserStub.SWP_NOACTIVATE)],
		)
		self.assertEqual(len(user32.invalidateCalls), 1)

	def test_visible_window_restores_visibility_after_relocation(self):
		window = _window(bounds=None)
		user32 = FakeUser32(DUAL_LEFT_METRICS, visible=True)
		_relocate(window, user32)
		self.assertEqual(user32.showCalls, [winUserStub.SW_HIDE, winUserStub.SW_SHOWNA])
		self.assertTrue(user32.visible)

	def test_zero_virtual_screen_keeps_previous_bounds(self):
		window = _window(bounds=FakeRect(0, 0, 1000, 1000))
		user32 = FakeUser32({76: 0, 77: 0, 78: 0, 79: 0})
		_relocate(window, user32)
		self.assertEqual(
			(window._bounds.left, window._bounds.top, window._bounds.right, window._bounds.bottom),
			(0, 0, 1000, 1000),
		)
		self.assertEqual(user32.setWindowPosCalls, [])

	def test_secondary_monitor_rect_maps_relative_to_virtual_screen_origin(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		rect = VirtualRect(-1500, 100, -1200, 300, originX=-1920)
		mapped = window._mapRect(rect, _STYLE, 1.0)
		self.assertEqual(mapped[:5], (415, 95, 310, 210, 3))

	def test_primary_monitor_rect_maps_after_negative_origin_secondary(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		rect = VirtualRect(100, 100, 200, 200, originX=-1920)
		mapped = window._mapRect(rect, _STYLE, 1.0)
		self.assertEqual(mapped[:5], (2015, 95, 110, 110, 3))

	def test_rect_straddling_virtual_origin_is_preserved(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		rect = VirtualRect(-100, 100, 300, 200, originX=-1920)
		mapped = window._mapRect(rect, _STYLE, 1.0)
		self.assertIsNotNone(mapped)
		self.assertEqual(mapped[:5], (1815, 95, 410, 110, 3))

	def test_secondary_monitor_clip_is_applied_in_negative_coordinates(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		rect = VirtualRect(-1500, 100, -1200, 300, originX=-1920)
		clip = VirtualRect(-1480, 120, -1180, 280, originX=-1920)
		mapped = window._mapRect(rect, _STYLE, 1.0, clip)
		self.assertEqual(mapped[:5], (440, 120, 285, 160, 3))

	def test_rect_completely_outside_negative_virtual_screen_is_dropped(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		rect = VirtualRect(-3000, 100, -2500, 200, originX=-1920)
		self.assertIsNone(window._mapRect(rect, _STYLE, 1.0))

	def test_display_removal_drops_secondary_monitor_rects(self):
		window = _window(bounds=None)
		dual = FakeUser32(DUAL_LEFT_METRICS)
		_relocate(window, dual)
		rect = VirtualRect(-1500, 100, -1200, 300, originX=-1920)
		self.assertIsNotNone(window._mapRect(rect, _STYLE, 1.0))
		single = FakeUser32(SINGLE_METRICS)
		_relocate(window, single)
		self.assertEqual(
			(window._bounds.left, window._bounds.top, window._bounds.right, window._bounds.bottom),
			(0, 0, 1920, 1079),
		)
		self.assertIsNone(window._mapRect(rect, _STYLE, 1.0))
		primary = VirtualRect(100, 100, 200, 200, originX=0)
		self.assertEqual(window._mapRect(primary, _STYLE, 1.0)[:5], (95, 95, 110, 110, 3))

	def test_object_touching_virtual_screen_edge_is_still_drawn(self):
		window = _window(bounds=FakeRect(-1920, 0, 1920, 1079))
		# The object touches the top edge of the virtual screen; the expanded margin may extend
		# past the screen edge and is clipped by the window surface during painting.
		rect = VirtualRect(-1500, 0, -1200, 100, originX=-1920)
		mapped = window._mapRect(rect, _STYLE, 1.0)
		self.assertEqual(mapped[:5], (415, -5, 310, 110, 3))


class ColorTests(unittest.TestCase):
	def test_color_parsing_and_transparency_key_nudge(self):
		window = _window()
		self.assertEqual(window._colorArgb("#123456"), 0xFF123456)
		self.assertEqual(window._colorArgb("not-a-color"), 0xFF000000)
		nudged = window._colorArgb("#FF00FF")
		self.assertEqual(nudged, 0xFFFF00FE)
		self.assertNotEqual(nudged & 0xFFFFFF, 0xFF00FF)
		self.assertTrue(window._keyWarned)


class WindowProcTests(unittest.TestCase):
	def test_paint_keeps_window_topmost(self):
		window = _window()
		calls = []
		window._paint = lambda: calls.append("paint")
		window.ensureTopmost = lambda: calls.append("topmost")
		window.windowProc(456, winUserStub.WM_PAINT, 0, 0)
		self.assertEqual(calls, ["paint", "topmost"])

	def test_display_change_relocates_window(self):
		window = _window()
		calls = []
		window._updateLocation = lambda: calls.append("locate")
		window.windowProc(456, winUserStub.WM_DISPLAYCHANGE, 0, 0)
		self.assertEqual(calls, ["locate"])


if __name__ == "__main__":
	unittest.main()
