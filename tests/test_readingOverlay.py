# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for the Read from Here click-through overlay window (M7-T5)."""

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


def _loadModule():
	stubNames = (
		"addonHandler",
		"winGDI",
		"winUser",
		"locationHelper",
		"logHandler",
		"vt_ro_pkg",
		"vt_ro_pkg.reading",
	)
	saved = {name: sys.modules.get(name) for name in stubNames}
	winGDI = types.ModuleType("winGDI")
	winGDI.DashStyleSolid = 0
	winGDI.DashStyleDash = 1
	winGDI.drawCalls = []
	winGDI.clears = []
	winGDI.GDIPlusGraphicsContext = lambda hdc: _Ctx("graphics")
	winGDI.GDIPlusPen = _Pen
	winGDI.gdiPlusDrawRectangle = (
		lambda graphics, pen, left, top, width, height: winGDI.drawCalls.append(
			(left, top, width, height, pen.color, pen.width),
		)
	)
	winUser = types.ModuleType("winUser")
	for name, value in {
		"WS_POPUP": 1,
		"WS_DISABLED": 2,
		"WS_EX_TOPMOST": 4,
		"WS_EX_LAYERED": 8,
		"WS_EX_NOACTIVATE": 16,
		"WS_EX_TRANSPARENT": 32,
		"WS_EX_TOOLWINDOW": 64,
		"WM_PAINT": 15,
		"WM_DISPLAYCHANGE": 0x7E,
		"HWND_TOPMOST": -1,
		"SWP_NOACTIVATE": 0x10,
		"SWP_NOMOVE": 0x2,
		"SWP_NOSIZE": 0x1,
		"SW_SHOWNA": 8,
		"SW_HIDE": 0,
		"LWA_COLORKEY": 1,
	}.items():
		setattr(winUser, name, value)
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
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None

	class CustomWindow:
		def __init__(self, *args, **kwargs):
			self.handle = 123

		def windowProc(self, hwnd, msg, wParam, lParam):
			return None

	pkg = types.ModuleType("vt_ro_pkg")
	pkg.__path__ = []
	compat = types.ModuleType("vt_ro_pkg.nvdaCompat")
	compat.winGDI = winGDI
	compat.winUser = winUser
	compat.CustomWindow = CustomWindow
	compat.gdipClear = lambda graphics, color: winGDI.clears.append((graphics, color))
	compat.gdipSetSmoothingModeNone = lambda graphics: None
	renderService = types.ModuleType("vt_ro_pkg.renderService")
	renderService.ensureGdiPlusForPaint = lambda: True
	reading = types.ModuleType("vt_ro_pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	modules = {
		"addonHandler": addonHandler,
		"winGDI": winGDI,
		"winUser": winUser,
		"locationHelper": locationHelper,
		"logHandler": logHandler,
		"vt_ro_pkg": pkg,
		"vt_ro_pkg.nvdaCompat": compat,
		"vt_ro_pkg.renderService": renderService,
		"vt_ro_pkg.reading": reading,
	}
	sys.modules.update(modules)
	pkg.nvdaCompat = compat
	pkg.renderService = renderService
	pkg.reading = reading
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		modelSpec = importlib.util.spec_from_file_location(
			"vt_ro_pkg.reading.model",
			ROOT / "addon/globalPlugins/nvdaVisualTools/reading/model.py",
		)
		model = importlib.util.module_from_spec(modelSpec)
		sys.modules[modelSpec.name] = model
		reading.model = model
		modelSpec.loader.exec_module(model)
		overlaySpec = importlib.util.spec_from_file_location(
			"vt_ro_pkg.reading.readingOverlay",
			ROOT / "addon/globalPlugins/nvdaVisualTools/reading/readingOverlay.py",
		)
		overlay = importlib.util.module_from_spec(overlaySpec)
		sys.modules[overlaySpec.name] = overlay
		reading.readingOverlay = overlay
		overlaySpec.loader.exec_module(overlay)
		return overlay, model, winGDI, winUser
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, old in saved.items():
			if name.startswith("vt_ro_pkg"):
				continue
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old


overlayModule, modelModule, winGDIStub, winUserStub = _loadModule()


class FakeUser32:
	def __init__(self):
		self.windowPosCalls = []

	def SetWindowPos(self, *args):
		self.windowPosCalls.append(args)
		return 1

	def GetSystemMetrics(self, index):
		return {76: 0, 77: 0, 78: 1920, 79: 1080}.get(index, 0)

	def GetDpiForWindow(self, hwnd):
		return 96


def _window(bounds=FakeRect(0, 0, 1000, 1000)):
	window = object.__new__(overlayModule.ReadingOverlayWindow)
	window.handle = 456
	window._snapshot = None
	window._bounds = bounds
	window._dpiScale = lambda: 1.0
	return window


class ReadingOverlayTests(unittest.TestCase):
	def test_color_parsing_and_transparency_key_nudge(self):
		window = _window()
		self.assertEqual(window._colorArgb("#123456"), 0xFF123456)
		self.assertEqual(window._colorArgb("bad"), 0xFFFFFF00)
		nudged = window._colorArgb("#FF00FF")
		self.assertNotEqual(nudged & 0xFFFFFF, 0xFF00FF)

	def test_rect_mapping_clips_bounds_and_applies_margin(self):
		window = _window(FakeRect(0, 0, 1000, 1000))
		self.assertEqual(
			window._mapRect(modelModule.ReadingRect(100, 100, 50, 20), 2),
			(98, 98, 54, 24),
		)
		self.assertEqual(
			window._mapRect(modelModule.ReadingRect(-10, 10, 30, 20), 0),
			(0, 10, 20, 20),
		)
		self.assertIsNone(window._mapRect(modelModule.ReadingRect(2000, 0, 20, 20), 0))

	def test_paint_clears_with_color_key_and_draws_outline(self):
		window = _window(FakeRect(0, 0, 1000, 1000))
		window._snapshot = modelModule.ReadingSnapshot(
			sequence=1,
			rects=(modelModule.ReadingRect(100, 100, 50, 20),),
			color="#123456",
			width=3,
			style="solid",
			margin=2,
		)
		winGDIStub.drawCalls.clear()
		winGDIStub.clears.clear()
		window._paint()
		self.assertEqual(
			winGDIStub.clears,
			[("graphics", overlayModule.COLOR_KEY_ARGB)],
		)
		self.assertEqual(
			winGDIStub.drawCalls,
			[(98, 98, 54, 24, 0xFF123456, 3)],
		)

	def test_window_proc_paint_keeps_topmost_and_display_change_relocates(self):
		import ctypes

		window = _window()
		calls = []
		window._paint = lambda: calls.append("paint")
		window.ensureTopmost = lambda: calls.append("topmost")
		window._updateLocation = lambda: calls.append("locate")
		window.windowProc(456, winUserStub.WM_PAINT, 0, 0)
		self.assertEqual(calls, ["paint", "topmost"])
		window.windowProc(456, winUserStub.WM_DISPLAYCHANGE, 0, 0)
		self.assertEqual(calls, ["paint", "topmost", "locate"])


if __name__ == "__main__":
	unittest.main()
