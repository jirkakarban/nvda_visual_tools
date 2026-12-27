# SPDX-License-Identifier: GPL-2.0-or-later
"""Ticker native window tests: bounded layout, measurement cache, paint, DPI/font invalidation."""

import builtins
import ctypes
from ctypes import wintypes
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


class _Ctx:
	def __init__(self, value=None):
		self.value = value

	def __enter__(self):
		return self.value

	def __exit__(self, *args):
		return False


def _loadModule():
	stubNames = (
		"addonHandler",
		"winGDI",
		"winUser",
		"locationHelper",
		"logHandler",
		"vt_tw_pkg",
		"vt_tw_pkg.reading",
	)
	saved = {name: sys.modules.get(name) for name in stubNames}
	winGDI = types.ModuleType("winGDI")
	winGDI.DashStyleSolid = 0
	winGDI.GDIPlusGraphicsContext = lambda hdc: _Ctx("graphics")
	winGDI.clears = []
	winGDI.GDIPlusPen = lambda color, width, dash: _Ctx()
	winGDI.gdiPlusDrawRectangle = lambda *args: None
	winUser = types.ModuleType("winUser")
	for name, value in {
		"WS_POPUP": 0x80000000,
		"WS_DISABLED": 0x08000000,
		"WS_EX_TOPMOST": 0x8,
		"WS_EX_LAYERED": 0x80000,
		"WS_EX_NOACTIVATE": 0x08000000,
		"WS_EX_TRANSPARENT": 0x20,
		"WS_EX_TOOLWINDOW": 0x80,
		"WM_PAINT": 15,
		"WM_DISPLAYCHANGE": 0x7E,
		"HWND_TOPMOST": -1,
		"SWP_NOACTIVATE": 0x10,
		"SWP_NOMOVE": 0x2,
		"SWP_NOSIZE": 0x1,
		"SW_SHOWNA": 8,
		"SW_HIDE": 0,
	}.items():
		setattr(winUser, name, value)
	winUser.paint = lambda hwnd: _Ctx("hdc")
	winUser.SetLayeredWindowAttributes = lambda *args: 1
	locationHelper = types.ModuleType("locationHelper")
	locationHelper.RectLTRB = SimpleNamespace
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

	pkg = types.ModuleType("vt_tw_pkg")
	pkg.__path__ = []
	compat = types.ModuleType("vt_tw_pkg.nvdaCompat")
	compat.winGDI = winGDI
	compat.winUser = winUser
	compat.CustomWindow = CustomWindow
	compat.gdipClear = lambda graphics, color: winGDI.clears.append((graphics, color))
	compat.gdipSetSmoothingModeNone = lambda graphics: None
	renderService = types.ModuleType("vt_tw_pkg.renderService")
	renderService.ensureGdiPlusForPaint = lambda: True
	reading = types.ModuleType("vt_tw_pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	modules = {
		"addonHandler": addonHandler,
		"winGDI": winGDI,
		"winUser": winUser,
		"locationHelper": locationHelper,
		"logHandler": logHandler,
		"vt_tw_pkg": pkg,
		"vt_tw_pkg.nvdaCompat": compat,
		"vt_tw_pkg.renderService": renderService,
		"vt_tw_pkg.reading": reading,
	}
	sys.modules.update(modules)
	pkg.nvdaCompat = compat
	pkg.renderService = renderService
	pkg.reading = reading
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		for name in ("model", "readingOverlay"):
			spec = importlib.util.spec_from_file_location(
				f"vt_tw_pkg.reading.{name}",
				ROOT / f"addon/globalPlugins/nvdaVisualTools/reading/{name}.py",
			)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			setattr(reading, name, module)
			spec.loader.exec_module(module)
		return reading.model, reading.readingOverlay, winGDI, winUser
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, old in saved.items():
			if name.startswith("vt_tw_pkg"):
				continue
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old


modelModule, overlayModule, winGDIStub, winUserStub = _loadModule()


class FakeUser32:
	def __init__(self):
		self.windowPos = []
		self.invalidated = []

	def SetWindowPos(self, *args):
		self.windowPos.append(args)
		return 1

	def RedrawWindow(self, *args):
		return 1

	def InvalidateRect(self, *args):
		self.invalidated.append(args)
		return 1

	def GetDpiForWindow(self, hwnd):
		return 144


class FakeCtypes:
	def __init__(self, user32):
		self.windll = SimpleNamespace(user32=user32)


class FakeRenderer:
	def __init__(self, widths=None):
		self.widths = widths or {}
		self.fontKey = None
		self.measured = []
		self.drawn = []
		self.invalidations = 0
		self.closed = False
		self.failFont = False
		self.failMeasure = False

	def setFont(self, family, pt, dpi):
		if self.failFont:
			return False
		self.fontKey = (family, pt, dpi)
		return True

	def measure(self, text):
		self.measured.append(text)
		if self.failMeasure:
			return None
		if text == " ":
			return (self.widths.get(" ", 10), 20)
		width = self.widths.get(text, max(20, len(text) * 12))
		return (width, 24)

	def drawRun(self, hdc, items, y, colorRef):
		self.drawn.append((hdc, tuple(items), y, colorRef))
		return True

	def invalidateFont(self):
		self.invalidations += 1
		self.fontKey = None

	def close(self):
		self.closed = True


def _window(renderer=None, dpi=96):
	window = object.__new__(overlayModule.TickerWindow)
	window.handle = 456
	window._snapshot = None
	window._layout = None
	window._bounds = None
	window._measureError = None
	window._renderer = renderer or FakeRenderer()
	window._service = None
	window._lease = None
	window._dpiOverride = dpi
	return window


def _snapshot(words=("Hello", "world", "again"), progress=0.0, bounds=(0, 0, 500, 80), **kwargs):
	defaults = dict(
		sequence=1,
		bounds=bounds,
		words=tuple(words),
		progress=progress,
		fontFamily="Segoe UI",
		fontSizePt=36,
		foregroundColor="#FFFFFF",
		backgroundColor="#000000",
		padding=16,
	)
	defaults.update(kwargs)
	return modelModule.TickerSnapshot(**defaults)


class TickerWindowLayoutTests(unittest.TestCase):
	def setUp(self):
		self.user32 = FakeUser32()
		self.oldCtypes = overlayModule.ctypes
		overlayModule.ctypes = FakeCtypes(self.user32)
		winGDIStub.clears.clear()

	def tearDown(self):
		overlayModule.ctypes = self.oldCtypes

	def test_layout_measures_only_visible_run_and_caches_word_widths(self):
		renderer = FakeRenderer({" ": 10, "Hello": 50, "world": 50, "again": 50})
		window = _window(renderer, dpi=96)
		manyWords = tuple("word%d" % index for index in range(200))
		layout = window._layoutFor(_snapshot(words=manyWords))
		# 16 + 500 + margin stops after the first handful of words, never all 200.
		self.assertLess(len(renderer.measured), 20)
		self.assertGreaterEqual(len(layout["items"]), 1)
		self.assertEqual(layout["items"][0][0], "word0")
		self.assertEqual(layout["items"][0][1], 16.0)
		self.assertEqual(layout["items"][1][1], 16.0 + 60 + 10)

	def test_progress_interpolates_across_measured_word_width_and_space(self):
		renderer = FakeRenderer({" ": 10, "Hello": 100, "world": 50})
		window = _window(renderer)
		layout = window._layoutFor(_snapshot(progress=0.25))
		self.assertEqual(layout["items"][0][1], 16.0 - 0.25 * 110.0)
		self.assertEqual(layout["items"][1][1], 16.0 - 0.25 * 110.0 + 110.0)

	def test_long_word_is_clipped_not_scaled_and_lookahead_stops(self):
		renderer = FakeRenderer({" ": 10, "Superlongword": 2000, "next": 40})
		window = _window(renderer)
		layout = window._layoutFor(_snapshot(bounds=(0, 0, 300, 80), words=("Superlongword", "next")))
		self.assertEqual([item[0] for item in layout["items"]], ["Superlongword"])
		self.assertEqual(renderer.measured.count("next"), 0)

	def test_invalid_words_and_colors_fail_closed(self):
		window = _window()
		with self.assertRaises(ValueError):
			window._layoutFor(_snapshot(words=()))
		with self.assertRaises(ValueError):
			window._layoutFor(_snapshot(words=("",)))
		with self.assertRaises(ValueError):
			window._layoutFor(_snapshot(foregroundColor="bad"))
		renderer = FakeRenderer()
		renderer.failMeasure = True
		window = _window(renderer)
		with self.assertRaises(RuntimeError):
			window._layoutFor(_snapshot())

	def test_paint_clears_background_and_draws_computed_text_positions(self):
		renderer = FakeRenderer({" ": 10, "Hello": 50, "world": 50})
		renderer.fontKey = ("Segoe UI", 36, 96)
		window = _window(renderer, dpi=96)
		snapshot = _snapshot(foregroundColor="#112233", backgroundColor="#445566")
		layout = window._layoutFor(snapshot)
		layout["fontKey"] = renderer.fontKey
		window._snapshot = snapshot
		window._paint()
		self.assertEqual(winGDIStub.clears, [("graphics", 0xFF445566)])
		self.assertEqual(len(renderer.drawn), 1)
		hdc, items, y, colorRef = renderer.drawn[0]
		self.assertEqual(hdc, "hdc")
		self.assertEqual(items[0][0], "Hello")
		self.assertEqual(y, (80 - 24) // 2)
		# COLORREF is 0x00BBGGRR: #112233 -> 0x332211.
		self.assertEqual(colorRef, 0x332211)

	def test_fullscreen_bounds_fill_monitor_background_and_center_text_line(self):
		renderer = FakeRenderer({" ": 10, "Hello": 50, "world": 50})
		window = _window(renderer, dpi=96)
		snapshot = _snapshot(
			bounds=(-1920, 0, 1920, 1080),
			foregroundColor="#FFFFFF",
			backgroundColor="#003366",
		)
		layout = window._layoutFor(snapshot)
		self.assertEqual(layout["bounds"], (-1920, 0, 1920, 1080))
		# FakeRenderer reports a 24 px glyph height; the line is vertically centered on screen.
		self.assertEqual(layout["textY"], (1080 - 24) // 2)
		layout["fontKey"] = getattr(renderer, "fontKey", None)
		window._snapshot = snapshot
		window._paint()
		self.assertEqual(winGDIStub.clears, [("graphics", 0xFF003366)])
		hdc, items, y, colorRef = renderer.drawn[0]
		self.assertEqual(hdc, "hdc")
		self.assertEqual(items[0][0], "Hello")
		self.assertEqual(y, (1080 - 24) // 2)
		self.assertEqual(colorRef, 0xFFFFFF)

	def test_update_moves_opaque_click_through_strip_and_rejects_bad_bounds(self):
		renderer = FakeRenderer()
		window = _window(renderer)
		snapshot = _snapshot(bounds=(-100, 20, 400, 70))
		self.assertTrue(window.update(snapshot))
		self.assertEqual(window._bounds, (-100, 20, 400, 70))
		self.assertIn((-1, -100, 20, 400, 70), [call[1:6] for call in self.user32.windowPos])
		with self.assertRaises(ValueError):
			window.update(_snapshot(bounds=(0, 0, 0, 50)))
		style = overlayModule.TickerWindow.extendedWindowStyle
		self.assertTrue(style & winUserStub.WS_EX_NOACTIVATE)
		self.assertTrue(style & winUserStub.WS_EX_TRANSPARENT)
		self.assertTrue(style & winUserStub.WS_EX_TOOLWINDOW)
		self.assertTrue(overlayModule.TickerWindow.windowStyle & winUserStub.WS_DISABLED)

	def test_display_and_dpi_change_invalidate_metrics_and_notify_service(self):
		renderer = FakeRenderer()
		window = _window(renderer, dpi=144)
		window.update(_snapshot())
		self.assertEqual(renderer.fontKey, ("Segoe UI", 36, 144))
		notifications = []
		window._service = SimpleNamespace(_notifyWindowDpiChanged=notifications.append)
		window._lease = "lease"
		window.windowProc(456, overlayModule.WM_DPICHANGED, 192 << 16 | 192, 0)
		self.assertEqual(window._dpiOverride, 192)
		self.assertEqual(renderer.invalidations, 1)
		self.assertIsNone(window._layout)
		self.assertEqual(notifications, ["lease"])
		window.windowProc(456, overlayModule.WM_DISPLAYCHANGE, 0, 0)
		self.assertIsNone(window._dpiOverride)
		self.assertEqual(renderer.invalidations, 2)


class FakeGdi32:
	CreateCompatibleDC = staticmethod(lambda hdc: 11)
	CreateFontW = staticmethod(lambda *args: 22)
	DeleteObject = staticmethod(lambda obj: (setattr_classes.append(obj) or 1))
	DeleteDC = staticmethod(lambda dc: (setattr_classes.append(dc) or 1))
	SelectObject = staticmethod(lambda hdc, obj: 1)

	def __init__(self):
		self.measureCalls = 0
		self.textOut = []

	def GetTextExtentPoint32W(self, hdc, text, length, ptr):
		self.measureCalls += 1
		size = wintypes.SIZE(max(1, length * 10), 20)
		ctypes.memmove(ptr, ctypes.byref(size), ctypes.sizeof(size))
		return 1

	def SetBkMode(self, hdc, mode):
		return 1

	def SetTextColor(self, hdc, color):
		return color

	def TextOutW(self, hdc, x, y, text, length):
		self.textOut.append((x, y, text))
		return 1


setattr_classes = []


class TickerTextRendererTests(unittest.TestCase):
	def test_real_renderer_word_width_cache_and_font_change_invalidation(self):
		renderer = overlayModule.TickerTextRenderer()
		gdi = FakeGdi32()
		renderer._gdi32 = gdi
		renderer._hDc = 11
		renderer._gdi32.CreateFontW = lambda *args: 22
		renderer._gdi32.SelectObject = lambda hdc, obj: 1
		self.assertTrue(renderer.setFont("Segoe UI", 36, 96))
		self.assertEqual(renderer.fontKey, ("Segoe UI", 36, 96))
		baseCalls = gdi.measureCalls
		first = renderer.measure("Hello")
		second = renderer.measure("Hello")
		self.assertEqual(first, second)
		self.assertEqual(gdi.measureCalls, baseCalls + 1)
		renderer.measure("World")
		self.assertEqual(gdi.measureCalls, baseCalls + 2)
		self.assertEqual(renderer.widthCacheSize, 2)
		# Same font key keeps the cache.
		self.assertTrue(renderer.setFont("Segoe UI", 36, 96))
		self.assertEqual(renderer.widthCacheSize, 2)
		# DPI/font change invalidates cache.
		self.assertTrue(renderer.setFont("Tahoma", 48, 144))
		self.assertEqual(renderer.widthCacheSize, 0)
		self.assertEqual(gdi.measureCalls, baseCalls + 3)
		renderer.measure("Hello")
		self.assertEqual(gdi.measureCalls, baseCalls + 4)
		self.assertTrue(renderer.drawRun(99, [("Hello", 10)], 5, 0x112233))
		self.assertEqual(gdi.textOut, [(10, 5, "Hello")])
		renderer.close()
		self.assertIsNone(renderer.fontKey)


if __name__ == "__main__":
	unittest.main()
