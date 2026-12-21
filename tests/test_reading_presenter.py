# SPDX-License-Identifier: GPL-2.0-or-later
"""A presenter tests: rectangle fallback, leases, magnifier follow, and scroll behavior (M7-T5)."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def _loadPresenterModule():
	saved = {
		name: sys.modules.get(name)
		for name in (
			"addonHandler",
			"logHandler",
			"vt_presenter_pkg",
			"vt_presenter_pkg.reading",
		)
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

	pkg = types.ModuleType("vt_presenter_pkg")
	pkg.__path__ = []
	reading = types.ModuleType("vt_presenter_pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	sys.modules["vt_presenter_pkg"] = pkg
	sys.modules["vt_presenter_pkg.reading"] = reading
	pkg.reading = reading
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		for name in ("model", "readingOverlay"):
			path = ROOT / f"addon/globalPlugins/nvdaVisualTools/reading/{name}.py"
			if name == "readingOverlay":
				overlay = types.ModuleType("vt_presenter_pkg.reading.readingOverlay")
				overlay.ReadingOverlayWindow = type("ReadingOverlayWindow", (), {})
				sys.modules[overlay.__name__] = overlay
				reading.readingOverlay = overlay
				continue
			spec = importlib.util.spec_from_file_location(
				f"vt_presenter_pkg.reading.{name}",
				path,
			)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			setattr(reading, name, module)
			spec.loader.exec_module(module)
		spec = importlib.util.spec_from_file_location(
			"vt_presenter_pkg.reading.inPlace",
			ROOT / "addon/globalPlugins/nvdaVisualTools/reading/inPlace.py",
		)
		module = importlib.util.module_from_spec(spec)
		sys.modules[spec.name] = module
		reading.inPlace = module
		spec.loader.exec_module(module)
		return module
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
			if name.startswith("vt_presenter_pkg"):
				sys.modules.pop(name, None)


inPlace = _loadPresenterModule()


class RawRect:
	def __init__(self, left, top, width, height):
		self.left = left
		self.top = top
		self.width = width
		self.height = height


class FakeRangeInfo:
	def __init__(self, rects=None, obj=None):
		self.boundingRects = list(rects or [])
		self.obj = obj


class FakeChunk:
	def __init__(self, rangeInfo=None, text="Hello", words=()):
		self.rangeInfo = rangeInfo
		self.text = text
		self.words = tuple(words)
		self.index = 0
		self.generation = 0
		self.startInfo = None
		self.bookmark = None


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
		self.clears = []
		self.followCalls = 0
		self.returnValue = True

	def beginReadingSession(self):
		self.beginCalls += 1

	def setReadingTarget(self, target):
		self.targets.append(target)
		return self.returnValue

	def clearReadingTarget(self, resetLatch=False):
		self.clears.append(resetLatch)

	def followReadingPosition(self):
		self.followCalls += 1
		return True


def _settings(
	granularity="word",
	color="#FFFF00",
	width=3,
	sourceCaretMode="virtual",
):
	return SimpleNamespace(
		inPlace=SimpleNamespace(
			highlightGranularity=granularity,
			highlightColor=color,
			highlightWidth=width,
		),
		sourceCaretMode=sourceCaretMode,
	)


class FakeController:
	def __init__(self):
		self.announcements = []

	def _announce(self, message):
		self.announcements.append(message)


class InPlacePresenterTests(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.controller = FakeController()
		self.renderService = FakeRenderService()
		self.magnifier = FakeMagnifier()
		self.presenter = inPlace.InPlacePresenter(
			self.controller,
			self.renderService,
			self.magnifier,
		)

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def test_zero_height_rects_use_neighbor_spacing_and_are_deduplicated(self):
		rangeInfo = FakeRangeInfo(
			[
				RawRect(10, 10, 100, 0),
				RawRect(10, 30, 100, 0),
				RawRect(10, 10, 100, 0),
			],
		)
		chunk = FakeChunk(rangeInfo)
		settings = _settings(color="#00FF00", width=4)
		self.presenter.prepare(settings=settings, source=None)
		self.assertTrue(
			self.presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=settings,
				followMagnifier=True,
			),
		)
		self.assertEqual(len(self.renderService.leases), 1)
		lease = self.renderService.leases[0]
		self.assertEqual(lease.reason, "reading")
		self.assertEqual(lease.shows, 1)
		snapshot = lease.snapshots[-1]
		self.assertEqual(
			[rect.to_tuple() for rect in snapshot.rects],
			[(10, 10, 100, 20), (10, 30, 100, 20)],
		)
		self.assertEqual(snapshot.color, "#00FF00")
		self.assertEqual(snapshot.width, 4)
		self.assertEqual(snapshot.margin, inPlace.DEFAULT_MARGIN)
		self.assertEqual(len(self.magnifier.targets), 1)
		target = self.magnifier.targets[-1]
		self.assertEqual((target.left, target.top, target.width, target.height), (10, 10, 100, 20))

	def test_zero_height_without_neighbors_uses_font_metric_fallback(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 0)], obj=object())
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		original = inPlace._fontLineHeight
		inPlace._fontLineHeight = lambda obj: 18
		try:
			self.presenter.prepare(settings=settings, source=None)
			self.presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=settings,
				followMagnifier=True,
			)
		finally:
			inPlace._fontLineHeight = original
		snapshot = self.renderService.leases[0].snapshots[-1]
		self.assertEqual([rect.to_tuple() for rect in snapshot.rects], [(10, 10, 100, 18)])

	def test_zero_height_without_metrics_reports_limitation_once(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 0)])
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		self.presenter.prepare(settings=settings, source=None)
		for _ in range(2):
			self.assertTrue(
				self.presenter.show(
					chunk=chunk,
					wordIndex=0,
					rangeInfo=rangeInfo,
					settings=settings,
					followMagnifier=True,
				),
			)
		self.assertEqual(self.renderService.leases, [])
		self.assertEqual(
			self.controller.announcements,
			["Reading outline is unavailable for this text."],
		)
		# Magnifier target is cleared because there is no valid rectangle.
		self.assertTrue(self.magnifier.clears)

	def test_virtual_mode_scrolls_into_view_before_retrying_rectangles(self):
		class Source:
			def __init__(self):
				self.calls = 0

			def scroll_range_into_view(self, chunk):
				self.calls += 1
				chunk.rangeInfo.boundingRects = [RawRect(5, 6, 40, 12)]
				return True

		rangeInfo = FakeRangeInfo([])
		chunk = FakeChunk(rangeInfo)
		source = Source()
		settings = _settings()
		self.presenter.prepare(settings=settings, source=source)
		self.assertTrue(
			self.presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=settings,
				followMagnifier=True,
			),
		)
		self.assertEqual(source.calls, 1)
		self.assertEqual(len(self.renderService.leases), 1)
		snapshot = self.renderService.leases[0].snapshots[-1]
		self.assertEqual([rect.to_tuple() for rect in snapshot.rects], [(5, 6, 40, 12)])

	def test_granularity_none_releases_lease_and_back_reacquires(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 20)])
		chunk = FakeChunk(rangeInfo)
		word = _settings(granularity="word")
		self.presenter.prepare(settings=word, source=None)
		self.presenter.show(
			chunk=chunk,
			wordIndex=0,
			rangeInfo=rangeInfo,
			settings=word,
			followMagnifier=True,
		)
		self.assertEqual(len(self.renderService.leases), 1)
		first = self.renderService.leases[0]
		none = _settings(granularity="none")
		self.presenter.apply_settings(settings=none)
		self.assertTrue(first.isReleased)
		self.assertEqual(first.releaseCalls, 1)
		self.assertIsNone(self.presenter._lease)
		# Magnifier follow still works from the chunk range even without an outline lease.
		self.assertTrue(self.magnifier.targets[-1] is not None)
		# Re-enabling word outlines acquires a fresh reading lease.
		self.presenter.apply_settings(settings=word)
		self.assertEqual(len(self.renderService.leases), 2)
		self.assertFalse(self.presenter._lease.isReleased)

	def test_secondary_display_follow_limitation_announced_once(self):
		self.magnifier.returnValue = False
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 20)])
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		self.presenter.prepare(settings=settings, source=None)
		for _ in range(3):
			self.presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=settings,
				followMagnifier=True,
			)
		self.assertEqual(
			self.controller.announcements.count(
				"Magnifier reading follow is available on the primary display only.",
			),
			1,
		)

	def test_follow_setting_and_explicit_follow_command(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 20)])
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		self.presenter.prepare(settings=settings, source=None)
		self.presenter.show(
			chunk=chunk,
			wordIndex=0,
			rangeInfo=rangeInfo,
			settings=settings,
			followMagnifier=False,
		)
		self.assertEqual(self.magnifier.targets, [])
		self.assertIn(False, self.magnifier.clears)
		self.presenter.follow_reading_position()
		self.assertEqual(self.magnifier.followCalls, 1)
		self.assertTrue(self.magnifier.targets)
		self.presenter.set_follow_magnifier(False)
		self.assertIn(False, self.magnifier.clears)

	def test_lease_error_releases_and_announces_limitation_without_failing_speech(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 20)])
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		originalAcquire = self.renderService.acquireLease

		def acquireWithError(reason, windowClass):
			lease = originalAcquire(reason, windowClass)
			lease.errorType = "window_create_failed"
			return lease

		self.renderService.acquireLease = acquireWithError
		self.presenter.prepare(settings=settings, source=None)
		self.assertTrue(
			self.presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=settings,
				followMagnifier=True,
			),
		)
		lease = self.renderService.leases[0]
		self.assertTrue(lease.isReleased)
		self.assertEqual(lease.snapshots, [])
		self.assertEqual(
			self.controller.announcements,
			["Reading outline is unavailable for this text."],
		)

	def test_release_clears_lease_and_magnifier_target(self):
		rangeInfo = FakeRangeInfo([RawRect(10, 10, 100, 20)])
		chunk = FakeChunk(rangeInfo)
		settings = _settings()
		self.presenter.prepare(settings=settings, source=None)
		self.presenter.show(
			chunk=chunk,
			wordIndex=0,
			rangeInfo=rangeInfo,
			settings=settings,
			followMagnifier=True,
		)
		lease = self.renderService.leases[0]
		self.presenter.release()
		self.assertTrue(lease.isReleased)
		self.assertIsNone(self.presenter._lease)
		self.assertTrue(self.magnifier.clears)


if __name__ == "__main__":
	unittest.main()
