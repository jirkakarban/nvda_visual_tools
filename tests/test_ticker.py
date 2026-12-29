# SPDX-License-Identifier: GPL-2.0-or-later
"""C (Ticker) tests: bounded document, elapsed clock, fixed strip, magnifier, rendering snapshots (M8)."""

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


def _loadTickerModules():
	saved = {
		name: sys.modules.get(name)
		for name in ("addonHandler", "logHandler", "vt_m8pkg", "vt_m8pkg.reading")
	}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		error=lambda *a, **k: None,
	)
	sys.modules["addonHandler"] = addonHandler
	sys.modules["logHandler"] = logHandler
	parent = types.ModuleType("vt_m8pkg")
	parent.__path__ = []
	reading = types.ModuleType("vt_m8pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	sys.modules["vt_m8pkg"] = parent
	sys.modules["vt_m8pkg.reading"] = reading
	parent.reading = reading
	modules = {}
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		for name in ("model", "settings", "ticker"):
			spec = importlib.util.spec_from_file_location(
				f"vt_m8pkg.reading.{name}",
				ROOT / f"addon/globalPlugins/nvdaVisualTools/reading/{name}.py",
			)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			setattr(reading, name, module)
			spec.loader.exec_module(module)
			modules[name] = module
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
		for name in list(sys.modules):
			if name.startswith("vt_m8pkg"):
				sys.modules.pop(name, None)
	return SimpleNamespace(**modules)


MODS = _loadTickerModules()
model = MODS.model
settingsMod = MODS.settings
tickerMod = MODS.ticker


def makeChunk(text, index=0, generation=0):
	import re

	words = tuple(model.WordSpan(match.start(), match.end()) for match in re.finditer(r"\S+", text))
	return model.SourceChunk(
		index=index,
		text=text,
		startInfo=SimpleNamespace(),
		rangeInfo=SimpleNamespace(),
		bookmark=None,
		words=words,
		generation=generation,
	)


def makeSnapshot(chunks=None):
	chunks = tuple(chunks or [makeChunk("Hello world. Druhá věta.")])
	return model.SourceSnapshot(
		chunks=chunks,
		generation=0,
		truncated=False,
		startInfo=SimpleNamespace(),
		endpointInfo=SimpleNamespace(),
		limitInfo=None,
		object=SimpleNamespace(),
		kind="caret",
		totalCharacters=sum(len(chunk.text) for chunk in chunks),
	)


def makeSettings(**tickerOverrides):
	ticker = settingsMod.TickerSettings(**tickerOverrides)
	return settingsMod.ReadingSettings(ticker=ticker, followMagnifier=True)


class FakeClock:
	def __init__(self, value=0.0):
		self.value = float(value)

	def __call__(self):
		return self.value

	def advance(self, seconds):
		self.value += float(seconds)


class FakeTimer:
	def __init__(self, delay, callback):
		self.delay = delay
		self.callback = callback
		self.stopped = False

	def Stop(self):
		self.stopped = True


class FakeScheduler:
	def __init__(self, clock):
		self.clock = clock
		self.timers = []

	def __call__(self, delay, callback):
		timer = FakeTimer(delay, callback)
		self.timers.append(timer)
		return timer

	def live(self):
		return [timer for timer in self.timers if not timer.stopped]

	def fireLatest(self):
		live = self.live()
		if not live:
			return False
		timer = live[-1]
		timer.stopped = True
		timer.callback()
		return True

	def fire(self, timer):
		if not timer.stopped:
			timer.stopped = True
			timer.callback()


class FakeLease:
	def __init__(self, reason, windowClass):
		self.reason = reason
		self.windowClass = windowClass
		self.snapshots = []
		self.shows = 0
		self.hides = 0
		self.releaseCalls = 0
		self.errorType = None
		self.isReleased = False
		self.releaseRequested = False

	def update(self, snapshot):
		if self.isReleased:
			return False
		self.snapshots.append(snapshot)
		return True

	def show(self):
		if self.isReleased:
			return False
		self.shows += 1
		return True

	def hide(self):
		self.hides += 1
		return True

	def release(self):
		self.releaseCalls += 1
		self.releaseRequested = True
		self.isReleased = True
		return True


class FakeRenderService:
	def __init__(self):
		self.leases = []

	def acquireLease(self, reason, windowClass):
		lease = FakeLease(reason, windowClass)
		self.leases.append(lease)
		return lease


class FakeMagnifier:
	def __init__(self):
		self.beginCalls = 0
		self.targets = []
		self.clears = 0
		self.followCalls = 0
		self.returnValue = True

	def beginReadingSession(self):
		self.beginCalls += 1

	def setReadingTarget(self, target):
		self.targets.append(target)
		return self.returnValue

	def clearReadingTarget(self, resetLatch=False):
		self.clears += 1

	def followReadingPosition(self):
		self.followCalls += 1
		return True


class FakeController:
	def __init__(self):
		self.announcements = []
		self.anchors = []
		self.ends = 0
		self.failures = []

	def _announce(self, message):
		self.announcements.append(message)

	def _onTickerAnchor(self, presenter, linear, chunkIndex, localWordIndex):
		self.anchors.append((linear, chunkIndex, localWordIndex))

	def _onTickerEnd(self, presenter):
		self.ends += 1

	def _onTickerFailed(self, presenter, reason):
		self.failures.append(reason)


class FakeMetrics:
	def __init__(
		self,
		widths=None,
		defaultWidth=100,
		spaceWidth=0,
		referenceUnitWidth=100.0,
		failFont=False,
		failWidths=(),
	):
		self.widths = dict(widths or {})
		self.defaultWidth = defaultWidth
		self.spaceWidth = spaceWidth
		self.referenceUnitWidth = referenceUnitWidth
		self.failFont = failFont
		self.failWidths = set(failWidths)
		self.fontCalls = []
		self.measured = []
		self.closed = False

	def setFont(self, family, pt, dpi):
		self.fontCalls.append((family, pt, dpi))
		return not self.failFont

	def width(self, text):
		self.measured.append(text)
		if text in self.failWidths:
			return None
		return self.widths.get(text, self.defaultWidth)

	def close(self):
		self.closed = True


class FakeMetricsGdi:
	def __init__(self, averageCharWidth=26, spaceWidth=13):
		self.averageCharWidth = averageCharWidth
		self.spaceWidth = spaceWidth
		self.measureCalls = 0
		self.fonts = []
		self.deleted = []
		self._nextFont = 23

	def CreateCompatibleDC(self, hdc):
		return 11

	def CreateFontW(self, *args):
		self.fonts.append(args)
		handle = self._nextFont
		self._nextFont += 1
		return handle

	def SelectObject(self, hdc, obj):
		return 1

	def DeleteObject(self, obj):
		self.deleted.append(obj)
		return 1

	def DeleteDC(self, dc):
		self.deleted.append(dc)
		return 1

	def GetTextExtentPoint32W(self, hdc, text, length, ptr):
		self.measureCalls += 1
		width = self.spaceWidth if text == " " else max(1, int(length) * 10)
		size = wintypes.SIZE(width, 20)
		ctypes.memmove(ptr, ctypes.byref(size), ctypes.sizeof(size))
		return 1

	def GetTextMetricsW(self, hdc, ptr):
		metrics = tickerMod._TextMetricW()
		metrics.tmAveCharWidth = self.averageCharWidth
		ctypes.memmove(ptr, ctypes.byref(metrics), ctypes.sizeof(metrics))
		return 1


class TickerUtilityTests(unittest.TestCase):
	def test_display_text_handles_unicode_and_rejects_unrenderable(self):
		self.assertEqual(tickerMod.displayWordText("Příliš"), "Příliš")
		self.assertEqual(tickerMod.displayWordText("😀"), "😀")
		self.assertEqual(tickerMod.displayWordText("e\u0301"), "e\u0301")
		self.assertEqual(tickerMod.displayWordText("a\x01b"), "a b")
		with self.assertRaises(tickerMod.TickerError):
			tickerMod.displayWordText("")
		with self.assertRaises(tickerMod.TickerError):
			tickerMod.displayWordText("\ud800")

	def test_document_bounded_lookup_and_lookahead(self):
		text = " ".join("Word%d" % index for index in range(200))
		snapshot = makeSnapshot([makeChunk("První věta. " + text), makeChunk("Poslední odstavec.")])
		document = tickerMod.TickerDocument(snapshot)
		self.assertEqual(document.chunkCount, 2)
		self.assertEqual(document.wordCount, snapshot.wordCount)
		self.assertEqual(document.locate(0)[2], "První")
		self.assertEqual(document.locate(1)[2], "věta.")
		located = document.locate(document.wordCount - 1)
		self.assertEqual(located[0], 1)
		self.assertEqual(located[2], "odstavec.")
		run = document.wordsFrom(0, maxWords=10, maxChars=40)
		self.assertLessEqual(len(run), 10)
		self.assertEqual(run[0], "První")
		self.assertLessEqual(sum(len(word) for word in run[:-1]), 40)
		# A long first word is still included (clipped at paint time), while look-ahead stays bounded.
		longSnapshot = makeSnapshot([makeChunk("Supercalifragilisticexpialidocious " + text)])
		longDoc = tickerMod.TickerDocument(longSnapshot)
		longRun = longDoc.wordsFrom(0, maxWords=4, maxChars=8)
		self.assertEqual(longRun, ("Supercalifragilisticexpialidocious",))
		self.assertIsNone(document.locate(-1))
		self.assertIsNone(document.linearFor(5, 0))

	def test_compute_bounds_positions_dpi_and_clamping(self):
		info = (-1920, 0, 1920, 1040, 144)
		settings = makeSettings(position="top", fontSizePt=36)
		rect = tickerMod.computeTickerBounds(settings, None, monitorInfoProvider=lambda pref, obj: info)
		self.assertEqual((rect.left, rect.top, rect.width), (-1920, 0, 1920))
		self.assertGreater(rect.height, 0)
		self.assertLessEqual(rect.bottom, 1040)
		settings = makeSettings(position="bottom")
		rectBottom = tickerMod.computeTickerBounds(settings, None, monitorInfoProvider=lambda pref, obj: info)
		self.assertEqual(rectBottom.bottom, 1040)
		settings = makeSettings(position="center")
		rectCenter = tickerMod.computeTickerBounds(settings, None, monitorInfoProvider=lambda pref, obj: info)
		self.assertAlmostEqual(rectCenter.top + rectCenter.height / 2.0, 520, delta=2)
		# Full-screen Ticker covers the entire selected monitor and ignores strip position;
		# the renderer vertically centers the single line in that full-monitor rectangle.
		for position in ("top", "bottom", "center"):
			full = tickerMod.computeTickerBounds(
				makeSettings(position=position, fullscreen=True, fontSizePt=36),
				None,
				monitorInfoProvider=lambda pref, obj: (-1920, 0, 1920, 1080, 144),
			)
			self.assertEqual((full.left, full.top, full.width, full.height), (-1920, 0, 1920, 1080))
		# Very small work areas clamp the strip inside it.
		tiny = tickerMod.computeTickerBounds(
			makeSettings(position="bottom", fontSizePt=100),
			None,
			monitorInfoProvider=lambda pref, obj: (10, 20, 300, 30, 96),
		)
		self.assertEqual((tiny.left, tiny.top, tiny.width, tiny.height), (10, 20, 300, 30))
		with self.assertRaises(tickerMod.TickerError):
			tickerMod.computeTickerBounds(makeSettings(), None, monitorInfoProvider=lambda p, o: (0, 0, 0, 0, 96))
		with self.assertRaises(tickerMod.TickerError):
			tickerMod.computeTickerBounds(makeSettings(foregroundColor="red"), None)
		with self.assertRaises(tickerMod.TickerError):
			tickerMod.computeTickerBounds(makeSettings(fullscreen="yes"), None)

	def test_clock_monotonic_pause_seek_rate_and_end(self):
		clock = FakeClock(100.0)
		tickerClock = tickerMod.TickerClock(3, wordsPerMinute=120, clock=clock)
		self.assertAlmostEqual(tickerClock.wordDurationMs, 500.0)
		self.assertEqual(tickerClock.current(), (0, 0.0, False))
		self.assertTrue(tickerClock.play())
		clock.advance(0.25)
		index, progress, finished = tickerClock.current()
		self.assertEqual(index, 0)
		self.assertAlmostEqual(progress, 0.5)
		self.assertFalse(finished)
		# Repeated queries at the same time never advance by tick count.
		self.assertEqual(tickerClock.current(), (index, progress, False))
		self.assertTrue(tickerClock.pause())
		pausedPos = tickerClock.position()
		clock.advance(30.0)
		self.assertAlmostEqual(tickerClock.position(), pausedPos)
		self.assertTrue(tickerClock.play())
		clock.advance(0.25)
		self.assertEqual(tickerClock.current()[0], 1)
		self.assertAlmostEqual(tickerClock.current()[1], 0.0, delta=0.01)
		tickerClock.seek(2, playing=True)
		self.assertEqual(tickerClock.current(), (2, 0.0, False))
		clock.advance(1.0)
		self.assertTrue(tickerClock.finished())
		self.assertEqual(tickerClock.current(), (2, 1.0, True))
		tickerClock.pause()
		self.assertFalse(tickerClock.play())
		# Rate changes preserve the current continuous position.
		clock2 = FakeClock(0.0)
		c2 = tickerMod.TickerClock(10, wordsPerMinute=60, clock=clock2)
		c2.seek(2)
		c2.play()
		clock2.advance(0.5)
		before = c2.position()
		c2.setWordsPerMinute(240)
		self.assertAlmostEqual(c2.position(), before, places=5)
		clock2.advance(0.25)
		self.assertAlmostEqual(c2.position(), before + 1.0, places=5)

	def test_clock_constant_velocity_with_measured_widths(self):
		clock = FakeClock(0.0)
		widths = {0: 50.0, 1: 200.0, 2: 50.0}
		tickerClock = tickerMod.TickerClock(
			3,
			wordsPerMinute=60,
			clock=clock,
			unitWidthProvider=lambda index: widths[index],
			referenceUnitWidth=100.0,
		)
		# Constant velocity = reference width * WPM / 60 = 100 px/s.
		self.assertAlmostEqual(tickerClock.pixelsPerSecond, 100.0)
		self.assertEqual(tickerClock.current(), (0, 0.0, False))
		self.assertTrue(tickerClock.play())
		clock.advance(0.25)
		word, progress, finished = tickerClock.current()
		self.assertEqual((word, finished), (0, False))
		self.assertAlmostEqual(progress, 0.5)
		# A 50 px word takes 0.5 s at 100 px/s.
		clock.advance(0.25)
		word, progress, finished = tickerClock.current()
		self.assertEqual((word, finished), (1, False))
		self.assertAlmostEqual(progress, 0.0, places=6)
		# A 200 px word takes 2.0 s: velocity stays 100 px/s while progress runs slower.
		clock.advance(0.5)
		word, progress, finished = tickerClock.current()
		self.assertEqual((word, finished), (1, False))
		self.assertAlmostEqual(progress, 0.25)
		clock.advance(1.0)
		word, progress, finished = tickerClock.current()
		self.assertEqual((word, finished), (1, False))
		self.assertAlmostEqual(progress, 0.75)
		clock.advance(0.5)
		word, progress, finished = tickerClock.current()
		self.assertEqual((word, finished), (2, False))
		self.assertAlmostEqual(progress, 0.0, places=6)
		clock.advance(0.5)
		self.assertTrue(tickerClock.finished())
		self.assertEqual(tickerClock.current(), (2, 1.0, True))
		# Rate changes preserve the continuous word/progress position and scale velocity.
		clock2 = FakeClock(10.0)
		c2 = tickerMod.TickerClock(
			3,
			wordsPerMinute=60,
			clock=clock2,
			unitWidthProvider=lambda index: widths[index],
			referenceUnitWidth=100.0,
		)
		c2.play()
		clock2.advance(0.5)
		word, progress, _finished = c2.current()
		self.assertEqual((word, round(progress, 6)), (1, 0.0))
		c2.setWordsPerMinute(120)
		self.assertAlmostEqual(c2.pixelsPerSecond, 200.0)
		clock2.advance(0.125)
		word, progress, _finished = c2.current()
		self.assertEqual(word, 1)
		self.assertAlmostEqual(progress, 0.125)
		self.assertTrue(c2.setReferenceUnitWidth(200.0))
		self.assertAlmostEqual(c2.pixelsPerSecond, 400.0)


class TickerLayoutFallbackTests(unittest.TestCase):
	def test_primary_monitor_info_resolves_real_monitor_and_dpi(self):
		class MonitorInfo(ctypes.Structure):
			_fields_ = [
				("cbSize", wintypes.DWORD),
				("rcMonitor", wintypes.RECT),
				("rcWork", wintypes.RECT),
				("dwFlags", wintypes.DWORD),
			]

		fakeUser32 = SimpleNamespace()
		fakeShcore = SimpleNamespace()

		def monitorFromPoint(point, flag):
			fakeUser32.point = (point.x, point.y)
			fakeUser32.flag = flag
			return 12345

		def getMonitorInfoW(hmon, pointer):
			info = ctypes.cast(pointer, ctypes.POINTER(MonitorInfo)).contents
			info.rcMonitor = wintypes.RECT(0, 0, 2560, 1440)
			info.rcWork = wintypes.RECT(0, 0, 2560, 1400)
			info.dwFlags = 1
			return 1

		def getDpiForMonitor(hmon, dpiType, dpiX, dpiY):
			ctypes.cast(dpiX, ctypes.POINTER(wintypes.UINT))[0] = 144
			ctypes.cast(dpiY, ctypes.POINTER(wintypes.UINT))[0] = 144
			return 0

		fakeUser32.MonitorFromPoint = monitorFromPoint
		fakeUser32.GetMonitorInfoW = getMonitorInfoW
		fakeUser32.GetDpiForSystem = lambda: 96
		fakeShcore.GetDpiForMonitor = getDpiForMonitor
		originalWinDLL = tickerMod.ctypes.WinDLL

		def fakeWinDLL(name, *args, **kwargs):
			return fakeUser32 if name == "user32" else fakeShcore

		tickerMod.ctypes.WinDLL = fakeWinDLL
		try:
			info = tickerMod._primaryMonitorInfo(fullscreen=True)
		finally:
			tickerMod.ctypes.WinDLL = originalWinDLL
		self.assertEqual(info, (0, 0, 2560, 1440, 144))
		self.assertEqual(fakeUser32.point, (0, 0))
		self.assertEqual(fakeUser32.flag, 1)


class TickerClockBoundedAdvanceTests(unittest.TestCase):
	def test_delayed_tick_bounds_measurement_and_carries_backlog(self):
		clock = FakeClock(0.0)
		measured = []

		def widthProvider(index):
			measured.append(index)
			return 10.0 + (index % 5)

		words = 100000
		tickerClock = tickerMod.TickerClock(
			words,
			wordsPerMinute=120,
			clock=clock,
			unitWidthProvider=widthProvider,
			referenceUnitWidth=100.0,
		)
		self.assertTrue(tickerClock.play(0))
		clock.value = 1000.0
		firstWord, _firstProgress, finished = tickerClock.current()
		self.assertFalse(finished)
		self.assertLessEqual(len(measured), tickerMod.MAX_CLOCK_STEPS_PER_QUERY)
		self.assertLess(firstWord, words - 1)
		measured.clear()
		clock.value += 0.033
		secondWord, _secondProgress, finished = tickerClock.current()
		self.assertFalse(finished)
		self.assertLessEqual(len(measured), tickerMod.MAX_CLOCK_STEPS_PER_QUERY)
		self.assertGreater(secondWord, firstWord)
		# Pausing stops at the bounded position and drops the unbounded backlog.
		measured.clear()
		self.assertTrue(tickerClock.pause())
		self.assertLessEqual(len(measured), tickerMod.MAX_CLOCK_STEPS_PER_QUERY)
		pausedWord = tickerClock.current()[0]
		self.assertGreaterEqual(pausedWord, secondWord)
		self.assertLess(pausedWord, words - 1)
		self.assertTrue(tickerClock.play())
		clock.value += 0.033
		resumedWord = tickerClock.current()[0]
		self.assertLessEqual(resumedWord - pausedWord, tickerMod.MAX_CLOCK_STEPS_PER_QUERY)


class TickerMetricsTests(unittest.TestCase):
	def test_metrics_measure_cache_reference_and_close(self):
		metrics = tickerMod.TickerMetrics()
		gdi = FakeMetricsGdi(averageCharWidth=26, spaceWidth=13)
		metrics._gdi32 = gdi
		metrics._hDc = 11
		metrics._hFont = 22
		self.assertTrue(metrics.setFont("Segoe UI", 36, 96))
		self.assertEqual(metrics.fontKey, ("Segoe UI", 36, 96))
		self.assertEqual(metrics.spaceWidth, 13)
		self.assertEqual(metrics.fontHeight, 20)
		self.assertEqual(metrics.referenceUnitWidth, 5 * 26 + 13)
		self.assertEqual(gdi.measureCalls, 1)
		self.assertEqual(metrics.width("Hello"), 50)
		self.assertEqual(metrics.width("Hello"), 50)
		self.assertEqual(gdi.measureCalls, 2)
		self.assertEqual(metrics.widthCacheSize, 1)
		self.assertIsNone(metrics.width(""))
		self.assertIsNone(metrics.width(None))
		# Same font key keeps cache; font/DPI change clears and re-measures.
		self.assertTrue(metrics.setFont("Segoe UI", 36, 96))
		self.assertEqual(metrics.widthCacheSize, 1)
		self.assertEqual(gdi.measureCalls, 2)
		self.assertTrue(metrics.setFont("Tahoma", 48, 144))
		self.assertEqual(metrics.fontKey, ("Tahoma", 48, 144))
		self.assertEqual(metrics.widthCacheSize, 0)
		self.assertEqual(metrics.width("Hello"), 50)
		self.assertEqual(gdi.measureCalls, 4)
		metrics.close()
		self.assertIsNone(metrics.fontKey)
		self.assertEqual(metrics.widthCacheSize, 0)
		self.assertEqual(metrics.referenceUnitWidth, 0.0)
		self.assertIn(11, gdi.deleted)

	def test_metrics_fall_back_to_measured_average_character_width(self):
		metrics = tickerMod.TickerMetrics()
		gdi = FakeMetricsGdi(spaceWidth=13)
		gdi.GetTextMetricsW = lambda hdc, ptr: 0
		metrics._gdi32 = gdi
		metrics._hDc = 11
		metrics._hFont = 22
		self.assertTrue(metrics.setFont("Segoe UI", 36, 96))
		# "n" measured as 10 px; 5 * 10 + 13 = 63.
		self.assertEqual(metrics.referenceUnitWidth, 5 * 10 + 13)


class TickerPresenterTests(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.clock = FakeClock(100.0)
		self.scheduler = FakeScheduler(self.clock)
		self.renderService = FakeRenderService()
		self.magnifier = FakeMagnifier()
		self.controller = FakeController()
		self.bounds = [model.ReadingRect(0, 900, 1280, 90)]
		self.snapshot = makeSnapshot(
			[
				makeChunk("Hello world from the ticker. " * 8),
				makeChunk("Second chunk words here."),
			],
		)
		self.settings = makeSettings(position="bottom", wordsPerMinute=120, updateIntervalMs=33)
		self.metrics = FakeMetrics(defaultWidth=100, spaceWidth=0, referenceUnitWidth=100.0)
		self.presenter = tickerMod.TickerPresenter(
			self.controller,
			self.renderService,
			self.magnifier,
			call_later=self.scheduler,
			clock=self.clock,
			layout_provider=lambda settings, source: self.bounds[0],
			windowClass=type("FakeTickerWindow", (), {}),
			metrics_factory=lambda: self.metrics,
		)

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _open(self):
		self.presenter.prepare(
			settings=self.settings,
			source=SimpleNamespace(object=object()),
			snapshot=self.snapshot,
		)
		self.assertTrue(self.presenter.open(0, visible=True, playing=True))
		return self.renderService.leases[0]

	def test_open_sends_bounded_visible_run_and_fixed_strip_target(self):
		lease = self._open()
		self.assertEqual(len(self.renderService.leases), 1)
		self.assertEqual(lease.reason, "reading")
		self.assertEqual(lease.shows, 1)
		snapshot = lease.snapshots[-1]
		self.assertIsInstance(snapshot, model.TickerSnapshot)
		self.assertEqual(snapshot.bounds, (0, 900, 1280, 90))
		self.assertEqual(snapshot.progress, 0.0)
		self.assertEqual(snapshot.words[0], "Hello")
		self.assertLessEqual(len(snapshot.words), tickerMod.MAX_LOOKAHEAD_WORDS)
		self.assertLessEqual(sum(len(word) for word in snapshot.words), tickerMod.MAX_LOOKAHEAD_CHARACTERS)
		self.assertEqual(snapshot.fontFamily, "Segoe UI")
		self.assertNotIn("Hello", repr(snapshot))
		self.assertEqual(self.magnifier.beginCalls, 1)
		self.assertEqual(len(self.magnifier.targets), 1)
		target = self.magnifier.targets[-1]
		self.assertEqual((target.left, target.top, target.width, target.height), (0, 900, 1280, 90))
		self.assertEqual(self.controller.anchors[-1], (0, 0, 0))
		live = self.scheduler.live()
		self.assertEqual(len(live), 1)
		self.assertEqual(live[0].delay, 33)
		self.assertTrue(self.presenter.playing)

	def test_ticks_are_elapsed_time_driven_and_publish_word_anchors(self):
		lease = self._open()
		# Half a word: progress is computed from monotonic elapsed, not timer count.
		self.clock.advance(0.25)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 0)
		self.assertAlmostEqual(self.presenter.currentProgress, 0.5)
		self.assertAlmostEqual(lease.snapshots[-1].progress, 0.5)
		self.assertEqual(len(self.controller.anchors), 1)
		self.clock.advance(0.25)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 1)
		self.assertEqual(self.controller.anchors[-1], (1, 0, 1))
		self.assertEqual(lease.snapshots[-1].words[0], "world")
		self.assertEqual(len(self.scheduler.live()), 1)

	def test_scroll_velocity_is_constant_across_short_and_long_words(self):
		self.metrics.widths.update({"Hello": 40, "world": 190})
		self.metrics.spaceWidth = 10
		self.metrics.referenceUnitWidth = 100.0
		# 120 WPM * 100 px / 60 = 200 px/s. Hello unit = 50 px (0.25 s),
		# world unit = 200 px (1.0 s), next word "from" unit = 110 px.
		lease = self._open()
		self.clock.advance(0.125)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 0)
		self.assertAlmostEqual(self.presenter.currentProgress, 0.5)
		self.clock.advance(0.125)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 1)
		self.assertEqual(self.controller.anchors[-1], (1, 0, 1))
		self.assertAlmostEqual(self.presenter.currentProgress, 0.0, places=6)
		# 0.5 s into the 1.0 s long word: still current, half scrolled.
		self.clock.advance(0.5)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 1)
		self.assertAlmostEqual(self.presenter.currentProgress, 0.5)
		self.assertAlmostEqual(lease.snapshots[-1].progress, 0.5)
		# Total elapsed 0.75 s * 200 px/s = 150 px = 50 + 100 px scrolled.
		self.clock.advance(0.55)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.presenter.currentWord, 2)
		self.assertAlmostEqual(self.presenter.currentProgress, 10.0 / 110.0, places=5)

	def test_metrics_failure_fails_closed_and_closes_metrics(self):
		self.metrics.failFont = True
		with self.assertRaises(tickerMod.TickerError) as context:
			self.presenter.prepare(
				settings=self.settings,
				source=SimpleNamespace(object=object()),
				snapshot=self.snapshot,
			)
		self.assertEqual(context.exception.reason, "visual_unavailable")
		self.assertTrue(self.metrics.closed)
		self.metrics.failFont = False
		self.metrics.failWidths.add("Hello")
		with self.assertRaises(tickerMod.TickerError) as context:
			self.presenter.prepare(
				settings=self.settings,
				source=SimpleNamespace(object=object()),
				snapshot=self.snapshot,
			)
		self.assertEqual(context.exception.reason, "visual_unavailable")
		self.assertTrue(self.metrics.closed)

	def test_pause_freezes_origin_and_resume_continues_without_speech(self):
		lease = self._open()
		self.clock.advance(0.3)
		self.assertTrue(self.scheduler.fireLatest())
		self.presenter.pause_clock()
		frozenWord = self.presenter.currentWord
		frozenProgress = self.presenter.currentProgress
		self.assertEqual(self.scheduler.live(), [])
		self.assertFalse(self.presenter.playing)
		self.clock.advance(10.0)
		self.assertEqual(self.presenter.clock.current(), (frozenWord, frozenProgress, False))
		self.assertTrue(self.presenter.resume_clock())
		self.assertTrue(self.presenter.playing)
		self.assertEqual(len(self.scheduler.live()), 1)
		self.clock.advance(0.1)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertGreater(self.presenter.currentProgress, frozenProgress)
		self.assertEqual(lease.shows, 1)

	def test_seek_resets_origin_and_navigation_tick_reaches_end(self):
		lease = self._open()
		self.assertTrue(self.presenter.seek(2, playing=True))
		self.assertEqual(self.presenter.currentWord, 2)
		self.assertEqual(self.controller.anchors[-1], (2, 0, 2))
		self.assertEqual(lease.snapshots[-1].words[0], "from")
		self.assertEqual(len(self.scheduler.live()), 1)
		lastWord = self.snapshot.wordCount - 1
		self.presenter.seek(lastWord, playing=True)
		self.clock.advance(0.6)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.controller.ends, 1)
		self.assertEqual(self.scheduler.live(), [])
		self.assertFalse(self.presenter.playing)

	def test_async_stage_and_commit_report_lease_readiness(self):
		class DeferredLease(FakeLease):
			def __init__(self, reason, windowClass):
				super().__init__(reason, windowClass)
				self.readyCallbacks = []

			def whenReady(self, callback):
				self.readyCallbacks.append(callback)
				return True

		class DeferredService:
			def acquireLease(self, reason, windowClass):
				return DeferredLease(reason, windowClass)

		service = DeferredService()
		self.presenter._renderService = service
		self.presenter.prepare(
			settings=self.settings,
			source=SimpleNamespace(object=object()),
			snapshot=self.snapshot,
		)
		results = []
		self.assertTrue(self.presenter.stage_async(results.append, 0))
		lease = self.presenter.lease
		self.assertEqual(len(lease.readyCallbacks), 1)
		self.assertEqual(results, [])
		lease.readyCallbacks.pop(0)(None)
		self.assertEqual(results, [None])
		self.assertFalse(self.presenter.playing)
		self.assertTrue(self.presenter.commit_async(results.append, playing=True, visible=True))
		self.assertEqual(len(lease.readyCallbacks), 1)
		self.assertFalse(self.presenter.playing)
		lease.readyCallbacks.pop(0)(None)
		self.assertEqual(results[-1], None)
		self.assertFalse(self.presenter.playing)
		self.assertTrue(self.presenter.activate_after_show())
		self.assertTrue(self.presenter.playing)
		self.assertEqual(self.controller.anchors[-1], (0, 0, 0))
		self.assertFalse(self.presenter.activate_after_show())
		# A failed show never leaves a pending activation that could later start.
		self.assertTrue(self.presenter.commit_async(results.append, playing=True, visible=True))
		lease.readyCallbacks.pop(0)("show_failed")
		self.assertEqual(results[-1], "show_failed")
		self.assertFalse(self.presenter.activate_after_show())

	def test_stage_hidden_does_not_show_or_touch_magnifier_until_commit(self):
		self.presenter.prepare(
			settings=self.settings,
			source=None,
			snapshot=self.snapshot,
		)
		self.assertTrue(self.presenter.stage(0))
		lease = self.renderService.leases[0]
		self.assertEqual(lease.shows, 0)
		self.assertEqual(self.magnifier.beginCalls, 0)
		self.assertEqual(self.magnifier.targets, [])
		self.assertEqual(self.controller.anchors, [])
		self.assertEqual(self.scheduler.live(), [])
		self.assertTrue(self.presenter.commit(playing=True, visible=True))
		self.assertEqual(lease.shows, 1)
		self.assertEqual(self.magnifier.beginCalls, 1)
		self.assertEqual(len(self.controller.anchors), 1)
		self.assertEqual(len(self.scheduler.live()), 1)

	def test_apply_settings_updates_bounds_font_colors_rate_and_timer(self):
		lease = self._open()
		self.clock.advance(0.25)
		self.assertTrue(self.scheduler.fireLatest())
		self.bounds[0] = model.ReadingRect(-1920, 10, 1920, 120)
		updated = makeSettings(
			position="top",
			monitor="primary",
			wordsPerMinute=240,
			updateIntervalMs=50,
			fontFamily="Tahoma",
			fontSizePt=48,
			foregroundColor="#00FF00",
			backgroundColor="#0000FF",
		)
		positionBefore = self.presenter.clock.position()
		self.assertTrue(self.presenter.apply_settings(settings=updated))
		self.assertAlmostEqual(self.presenter.clock.position(), positionBefore, places=2)
		self.assertEqual(self.presenter.bounds, (-1920, 10, 1920, 120))
		snapshot = lease.snapshots[-1]
		self.assertEqual(snapshot.bounds, (-1920, 10, 1920, 120))
		self.assertEqual(snapshot.fontFamily, "Tahoma")
		self.assertEqual(snapshot.fontSizePt, 48)
		self.assertEqual(snapshot.foregroundColor, "#00FF00")
		self.assertEqual(snapshot.backgroundColor, "#0000FF")
		self.assertEqual(self.scheduler.live()[-1].delay, 50)
		target = self.magnifier.targets[-1]
		self.assertEqual((target.left, target.top, target.width, target.height), (-1920, 10, 1920, 120))
		beforeBounds = self.presenter.bounds
		with self.assertRaises(tickerMod.TickerError):
			self.presenter.apply_settings(settings=makeSettings(foregroundColor="not-a-color"))
		self.assertEqual(self.presenter.bounds, beforeBounds)

	def test_fullscreen_ticker_uses_full_monitor_bounds_and_applies_live(self):
		presenter = tickerMod.TickerPresenter(
			self.controller,
			self.renderService,
			self.magnifier,
			call_later=self.scheduler,
			clock=self.clock,
			monitorInfoProvider=lambda pref, obj: (-1920, 0, 1920, 1080, 144),
			windowClass=type("FakeTickerWindow", (), {}),
			metrics_factory=lambda: self.metrics,
		)
		fullscreen = makeSettings(position="top", fullscreen=True, fontSizePt=36)
		presenter.prepare(
			settings=fullscreen,
			source=SimpleNamespace(object=object()),
			snapshot=self.snapshot,
		)
		self.assertTrue(presenter.open(0, visible=True, playing=True))
		self.assertEqual(presenter.bounds, (-1920, 0, 1920, 1080))
		lease = self.renderService.leases[-1]
		self.assertEqual(lease.snapshots[-1].bounds, (-1920, 0, 1920, 1080))
		target = self.magnifier.targets[-1]
		self.assertEqual((target.left, target.top, target.width, target.height), (-1920, 0, 1920, 1080))
		# Switching back to the strip live restores a bottom strip clamped to the work area.
		strip = makeSettings(position="bottom", fullscreen=False, fontSizePt=36)
		self.assertTrue(presenter.apply_settings(settings=strip))
		left, top, width, height = presenter.bounds
		self.assertEqual(left, -1920)
		self.assertEqual(width, 1920)
		self.assertLess(height, 1080)
		self.assertEqual(top + height, 1080)
		self.assertEqual(lease.snapshots[-1].bounds, presenter.bounds)

	def test_follow_magnifier_secondary_limit_once_and_latch_reset(self):
		self.magnifier.returnValue = False
		lease = self._open()
		for _ in range(3):
			self.clock.advance(0.1)
			self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(
			self.controller.announcements.count(
				"Magnifier reading follow is available on the primary display only.",
			),
			1,
		)
		self.presenter.set_follow_magnifier(False)
		self.assertGreaterEqual(self.magnifier.clears, 1)
		self.magnifier.returnValue = True
		targetCount = len(self.magnifier.targets)
		self.presenter.set_follow_magnifier(True)
		self.assertEqual(len(self.magnifier.targets), targetCount + 1)
		self.presenter.follow_reading_position()
		self.assertEqual(self.magnifier.followCalls, 1)
		self.assertEqual(len(self.magnifier.targets[-1].to_tuple()), 4)

	def test_display_change_recomputes_bounds_and_renderer(self):
		lease = self._open()
		self.bounds[0] = model.ReadingRect(40, 50, 800, 70)
		self.assertTrue(self.presenter.on_display_change())
		self.assertEqual(lease.snapshots[-1].bounds, (40, 50, 800, 70))
		self.assertEqual(self.magnifier.targets[-1].to_tuple(), (40, 50, 800, 70))

	def test_sync_commit_and_update_reject_false_lease_results(self):
		class FailingLease(FakeLease):
			def __init__(self, reason, windowClass):
				super().__init__(reason, windowClass)
				self.failUpdate = False
				self.failShow = False

			def update(self, snapshot):
				if self.failUpdate:
					return False
				return super().update(snapshot)

			def show(self):
				if self.failShow:
					return False
				return super().show()

		class FailingService:
			def __init__(self):
				self.lease = None

			def acquireLease(self, reason, windowClass):
				self.lease = FailingLease(reason, windowClass)
				return self.lease

		service = FailingService()
		self.presenter._renderService = service
		self.presenter.prepare(
			settings=self.settings,
			source=SimpleNamespace(object=object()),
			snapshot=self.snapshot,
		)
		self.presenter.stage(0)
		service.lease.failUpdate = True
		with self.assertRaises(tickerMod.TickerError) as raised:
			self.presenter.stage(0)
		self.assertEqual(raised.exception.reason, "update_failed")
		service.lease.failUpdate = False
		self.presenter.stage(0)
		service.lease.failShow = True
		with self.assertRaises(tickerMod.TickerError) as raised:
			self.presenter.commit(playing=True, visible=True)
		self.assertEqual(raised.exception.reason, "show_failed")

	def test_lease_error_fails_closed_through_controller(self):
		lease = self._open()
		lease.errorType = "update_failed"
		self.clock.advance(0.1)
		self.assertTrue(self.scheduler.fireLatest())
		self.assertEqual(self.controller.failures, ["update_failed"])
		self.assertEqual(self.scheduler.live(), [])
		self.assertFalse(self.presenter.playing)

	def test_hide_show_release_clear_timers_targets_and_text(self):
		lease = self._open()
		self.presenter.hide()
		self.assertFalse(self.presenter.playing)
		self.assertEqual(self.scheduler.live(), [])
		self.assertEqual(lease.hides, 1)
		self.assertGreaterEqual(self.magnifier.clears, 1)
		self.assertTrue(self.presenter.show_strip())
		self.assertEqual(lease.shows, 2)
		self.presenter.release()
		self.assertTrue(lease.isReleased)
		self.assertIsNone(self.presenter.document)
		self.assertIsNone(self.presenter.clock)
		self.assertIsNone(self.presenter.lease)
		self.assertEqual(self.scheduler.live(), [])
		self.assertIsNone(self.presenter._settings)
		self.assertIsNone(self.presenter._snapshot)

	def test_prepare_rejects_empty_and_unrenderable_snapshots(self):
		with self.assertRaises(tickerMod.TickerError):
			self.presenter.prepare(settings=self.settings, source=None, snapshot=makeSnapshot([makeChunk("   ")]))
		bad = makeSnapshot([makeChunk("ok"), makeChunk("\ud800")])
		# The initial bounded look-ahead run is validated without measuring the full snapshot.
		with self.assertRaises(tickerMod.TickerError):
			self.presenter.prepare(settings=self.settings, source=None, snapshot=bad)


if __name__ == "__main__":
	unittest.main()
