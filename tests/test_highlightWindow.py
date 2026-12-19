"""Behavior tests for the highlight overlay window mapping and margin clipping."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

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
