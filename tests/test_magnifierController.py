# SPDX-License-Identifier: GPL-2.0-or-later
"""Behavior tests for magnifier lifecycle: unexpected-stop notification and shutdown."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

STATE = {
	"curtain": False,
	"messages": [],
	"timers": [],
}


class FakeTimer:
	def __init__(self, delay, callback):
		self.delay = delay
		self.callback = callback
		self.stopped = False
		STATE["timers"].append(self)

	def Stop(self):
		self.stopped = True


class FakeMagApi:
	def __init__(self):
		self.initialized = True
		self.resetCalls = 0
		self.releaseCalls = 0
		self.colorCalls = []
		self.transformCalls = []
		self.displaySize = (1920, 1080)

	def initialize(self):
		self.initialized = True

	def reset(self):
		self.resetCalls += 1
		self.initialized = False
		return True

	def releasePreservedInitialization(self):
		self.releaseCalls += 1
		self.initialized = False

	def setColorEffect(self, filterName):
		self.colorCalls.append(filterName)

	def setTransform(self, *args):
		self.transformCalls.append(args)

	def detectsWindowsMagnifier(self):
		return False

	def refreshDisplay(self):
		pass


class FakeTracker:
	def __init__(self, settings):
		self.settings = settings
		self.resetCalls = 0
		self.point = SimpleNamespace(x=0, y=0)
		self.driftFollow = False
		self.viewportProviders = []

	def reset(self):
		self.resetCalls += 1

	def markSourceChanged(self, source):
		pass

	def setViewportProvider(self, provider):
		self.viewportProviders.append(provider)

	def getCurrentPoint(self):
		return self.point

	def takeDriftFollow(self):
		value = self.driftFollow
		self.driftFollow = False
		return value

	def takeUnavailableAnnouncement(self):
		return False


class FakeOverview:
	active = False

	def __init__(self, settings, setZoom, announce):
		self.settings = settings
		self.setZoom = setZoom
		self.announce = announce
		self.cancelCalls = 0

	def cancel(self):
		self.cancelCalls += 1

	def resetIdle(self):
		pass

	def toggle(self):
		pass


def _load_base_module():
	stubNames = ("addonHandler", "ui", "winUser", "wx", "logHandler")
	saved = {name: sys.modules.get(name) for name in stubNames}

	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None

	ui = types.ModuleType("ui")
	ui.message = lambda message: STATE["messages"].append(message)

	winUser = types.ModuleType("winUser")
	winUser.getCursorPos = lambda: (0, 0)
	winUser.getAsyncKeyState = lambda vk: 0
	winUser.VK_LBUTTON = 1

	wx = types.ModuleType("wx")
	wx.CallLater = lambda delay, callback: FakeTimer(delay, callback)

	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		info=lambda *a, **k: None,
		warning=lambda *a, **k: None,
		error=lambda *a, **k: None,
		exception=lambda *a, **k: None,
	)

	for name, module in (
		("addonHandler", addonHandler),
		("ui", ui),
		("winUser", winUser),
		("wx", wx),
		("logHandler", logHandler),
	):
		sys.modules[name] = module

	pkg = types.ModuleType("vt_mctrl_pkg")
	pkg.__path__ = []
	magPkg = types.ModuleType("vt_mctrl_pkg.magnifier")
	magPkg.__path__ = []

	nvdaCompat = types.ModuleType("vt_mctrl_pkg.nvdaCompat")
	nvdaCompat.screenCurtainEnabled = lambda: STATE["curtain"]
	nvdaCompat.winUser = winUser

	geometrySpec = importlib.util.spec_from_file_location(
		"vt_mctrl_pkg.magnifier.geometry",
		ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/geometry.py",
	)
	geometry = importlib.util.module_from_spec(geometrySpec)
	sys.modules["vt_mctrl_pkg.magnifier.geometry"] = geometry
	geometrySpec.loader.exec_module(geometry)

	config = types.ModuleType("vt_mctrl_pkg.magnifier.config")

	class MagnifierSettings:
		pass

	config.MagnifierSettings = MagnifierSettings

	errorHandling = types.ModuleType("vt_mctrl_pkg.magnifier.errorHandling")

	class MagnifierStartError(Exception):
		def __init__(self, message):
			super().__init__(message)
			self.message = message

	class RateLimitedLogger:
		def log(self, key, message, level="warning", exc_info=False):
			pass

	errorHandling.MagnifierStartError = MagnifierStartError
	errorHandling.RateLimitedLogger = RateLimitedLogger

	filterHandler = types.ModuleType("vt_mctrl_pkg.magnifier.filterHandler")
	filterHandler.filterChangeAllowed = lambda *a, **k: True
	filterHandler.nextFilter = lambda name: "normal"

	focusManager = types.ModuleType("vt_mctrl_pkg.magnifier.focusManager")
	focusManager.FocusManager = FakeTracker

	fullscreen = types.ModuleType("vt_mctrl_pkg.magnifier.fullscreen")
	fullscreen.MagApi = FakeMagApi

	spotlight = types.ModuleType("vt_mctrl_pkg.magnifier.spotlight")
	spotlight.OverviewManager = FakeOverview

	modules = {
		"vt_mctrl_pkg": pkg,
		"vt_mctrl_pkg.nvdaCompat": nvdaCompat,
		"vt_mctrl_pkg.magnifier": magPkg,
		"vt_mctrl_pkg.magnifier.geometry": geometry,
		"vt_mctrl_pkg.magnifier.config": config,
		"vt_mctrl_pkg.magnifier.errorHandling": errorHandling,
		"vt_mctrl_pkg.magnifier.filterHandler": filterHandler,
		"vt_mctrl_pkg.magnifier.focusManager": focusManager,
		"vt_mctrl_pkg.magnifier.fullscreen": fullscreen,
		"vt_mctrl_pkg.magnifier.spotlight": spotlight,
	}
	sys.modules.update(modules)
	pkg.__dict__.update(
		nvdaCompat=nvdaCompat,
	)
	magPkg.__dict__.update(
		geometry=geometry,
		config=config,
		errorHandling=errorHandling,
		filterHandler=filterHandler,
		focusManager=focusManager,
		fullscreen=fullscreen,
		spotlight=spotlight,
	)

	try:
		spec = importlib.util.spec_from_file_location(
			"vt_mctrl_pkg.magnifier.base",
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/base.py",
		)
		module = importlib.util.module_from_spec(spec)
		sys.modules[spec.name] = module
		spec.loader.exec_module(module)
		return module
	finally:
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		for name in list(modules) + ["vt_mctrl_pkg.magnifier.base"]:
			sys.modules.pop(name, None)


baseModule = _load_base_module()


def _settings(**overrides):
	values = {
		"enabled": True,
		"zoomLevel": 200,
		"zoomStep": 50,
		"colorFilter": "normal",
		"trackingMode": "center",
		"updateIntervalMs": 30,
		"overviewIdleMs": 5000,
		"panStepPercent": 10,
		"conflictCheck": "all",
		"announceTrackingFailure": True,
		"lastError": "",
		"saveCalls": 0,
	}
	values.update(overrides)
	settings = SimpleNamespace(**values)

	def save():
		settings.saveCalls += 1

	settings.save = save
	return settings


class MagnifierLifecycleTests(unittest.TestCase):
	def setUp(self):
		STATE["curtain"] = False
		STATE["messages"].clear()
		STATE["timers"].clear()
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def test_repeated_errors_notify_unexpected_stop_once(self):
		notifications = []
		settings = _settings()
		controller = baseModule.MagnifierController(
			settings,
			onUnexpectedStop=lambda: notifications.append(True),
		)
		controller._active = True

		def failingTransform():
			raise RuntimeError("transform failed")

		controller._applyTransform = failingTransform
		for _ in range(baseModule._MAX_CONSECUTIVE_ERRORS):
			controller._onTimer()

		self.assertFalse(controller.isActive)
		self.assertEqual(notifications, [True])
		self.assertEqual(controller._api.resetCalls, 1)
		self.assertEqual(controller._overview.cancelCalls, 1)
		self.assertEqual(controller._tracker.resetCalls, 1)
		self.assertEqual(
			settings.lastError,
			"The magnifier stopped because of repeated errors.",
		)
		self.assertEqual(settings.saveCalls, 1)
		self.assertEqual(
			STATE["messages"],
			["The magnifier stopped because of repeated errors."],
		)

	def test_callback_failure_is_isolated(self):
		settings = _settings()
		controller = baseModule.MagnifierController(
			settings,
			onUnexpectedStop=lambda: (_ for _ in ()).throw(RuntimeError("callback failed")),
		)
		controller._active = True
		controller._applyTransform = lambda: (_ for _ in ()).throw(RuntimeError("failed"))
		for _ in range(baseModule._MAX_CONSECUTIVE_ERRORS):
			controller._onTimer()
		self.assertFalse(controller.isActive)
		self.assertEqual(
			STATE["messages"],
			["The magnifier stopped because of repeated errors."],
		)

	def test_clear_last_error_on_start_and_stop(self):
		settings = _settings(lastError="old error")
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._applyFilter = lambda: None
		controller._applyTransform = lambda: None
		controller.start()
		self.assertEqual(settings.lastError, "")
		self.assertEqual(settings.saveCalls, 1)

		settings.lastError = "old error again"
		controller.stop(persist=True)
		self.assertEqual(settings.lastError, "")
		self.assertFalse(settings.enabled)
		self.assertEqual(controller._api.resetCalls, 1)

	def test_stop_reports_incomplete_reset_once(self):
		class FailingResetApi(FakeMagApi):
			def reset(self):
				self.resetCalls += 1
				self.initialized = False
				return False

		settings = _settings()
		controller = baseModule.MagnifierController(settings)
		controller._api = FailingResetApi()
		controller._active = True
		controller.stop(persist=True)
		message = (
			"The magnifier stopped, but the normal view could not be fully restored. "
			"If the screen stays magnified, restart NVDA."
		)
		self.assertEqual(STATE["messages"], [message])
		self.assertEqual(settings.lastError, message)
		self.assertFalse(settings.enabled)
		# Escalated once: a second stop does not repeat the announcement (its own persist
		# save still runs, but no additional escalation save happens).
		saves = settings.saveCalls
		controller._active = True
		controller.stop(persist=True)
		self.assertEqual(STATE["messages"], [message])
		self.assertEqual(settings.saveCalls, saves + 1)

	def test_debounced_settings_save_coalesces_keystrokes(self):
		settings = _settings()
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._active = True
		controller._applyTransform = lambda: None
		controller.zoomIn()
		controller.zoomIn()
		controller.zoomOut()
		# Three keystrokes, no synchronous save, exactly one pending timer.
		self.assertEqual(settings.saveCalls, 0)
		self.assertIsNotNone(controller._saveTimer)
		pending = [t for t in STATE["timers"] if t is controller._saveTimer]
		self.assertEqual(len(pending), 1)
		controller._saveTimer.callback()
		self.assertEqual(settings.saveCalls, 1)
		self.assertIsNone(controller._saveTimer)

	def test_stop_flushes_pending_debounced_save(self):
		settings = _settings()
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._active = True
		controller._applyTransform = lambda: None
		controller.zoomIn()
		self.assertEqual(settings.saveCalls, 0)
		controller.stop(persist=True)
		# The stop's own save flushes the pending zoom write; no deferred timer remains.
		self.assertEqual(settings.saveCalls, 1)
		self.assertIsNone(controller._saveTimer)
		for timer in STATE["timers"]:
			if timer.callback == controller._saveSettingsNow:
				self.assertTrue(timer.stopped)

	def test_zoom_during_reading_preserves_manual_pan_center(self):
		controller = baseModule.MagnifierController(_settings())
		controller._api = FakeMagApi()
		controller._active = True
		controller.beginReadingSession()
		controller.setReadingTarget(SimpleNamespace(left=100, top=100, width=200, height=40))
		controller.pan(10, 10)
		self.assertTrue(controller._readingOverrideSuspended)
		self.assertEqual(controller._api.transformCalls[-1], (200, 96, 54, 960, 540))
		controller.zoomIn()
		# The manual pan survives the zoom at the same center with the new source size
		# instead of jumping back to the frozen pre-reading tracked point.
		self.assertIsNotNone(controller._manualSource)
		self.assertTrue(controller._readingOverrideSuspended)
		ratio = 250 / 100.0
		width = round(1920 / ratio)
		height = round(1080 / ratio)
		centerX = 96 + 960 / 2.0
		centerY = 54 + 540 / 2.0
		expectedLeft = min(max(round(centerX - width / 2), 0), 1920 - width)
		expectedTop = min(max(round(centerY - height / 2), 0), 1080 - height)
		self.assertEqual(
			controller._api.transformCalls[-1],
			(250, expectedLeft, expectedTop, width, height),
		)
		self.assertEqual(controller.settings.zoomLevel, 250)

	def test_drift_follow_pans_minimally_instead_of_recentering(self):
		controller = baseModule.MagnifierController(_settings())
		controller._api = FakeMagApi()
		controller._active = True
		tracker = controller._tracker
		self.assertEqual(len(tracker.viewportProviders), 1)
		tracker.point = SimpleNamespace(x=960, y=540)
		controller._applyTransform()
		# 200% on 1920x1080 centered on (960, 540).
		self.assertEqual(controller._api.transformCalls[-1], (200, 480, 270, 960, 540))
		self.assertEqual(controller._lastAppliedSource, (480, 270, 960, 540))
		# The tracker's viewport provider reports the currently magnified rectangle.
		self.assertEqual(tracker.viewportProviders[-1](), (480, 270, 960, 540))
		# Scroll drift leaves the view past its right edge: pan just enough to keep the
		# point visible instead of re-centering (which would jump by half the view).
		tracker.point = SimpleNamespace(x=1500, y=400)
		tracker.driftFollow = True
		controller._applyTransform()
		self.assertEqual(controller._api.transformCalls[-1], (200, 541, 270, 960, 540))
		self.assertEqual(controller._manualSource, (541, 270, 960, 540))
		self.assertFalse(tracker.driftFollow)
		# An event-announced change afterwards re-centers as before.
		tracker.point = SimpleNamespace(x=100, y=100)
		controller._applyTransform()
		self.assertEqual(controller._api.transformCalls[-1], (200, 0, 0, 960, 540))
		self.assertIsNone(controller._manualSource)

	def test_viewport_is_unknown_before_the_first_transform(self):
		controller = baseModule.MagnifierController(_settings())
		self.assertIsNone(controller._trackingViewport())

	def test_off_primary_tracking_announced_once_per_session(self):
		settings = _settings()
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()

		class OffPrimaryTracker:
			def __init__(self):
				self.resetCalls = 0

			def reset(self):
				self.resetCalls += 1

			def markSourceChanged(self, source):
				pass

			def getCurrentPoint(self):
				return SimpleNamespace(x=2500, y=100)

			def takeDriftFollow(self):
				return False

			def takeUnavailableAnnouncement(self):
				return False

		controller._tracker = OffPrimaryTracker()
		controller._active = True
		controller._applyTransform()
		message = (
			"The tracked position is on another display; "
			"the magnifier shows the primary display only."
		)
		self.assertEqual(STATE["messages"], [message])
		# Announced once per session even if the point stays off the primary display.
		controller._applyTransform()
		self.assertEqual(STATE["messages"], [message])

	def test_runtime_conflict_rescan_stops_magnifier_and_notifies(self):
		class ConflictingApi(FakeMagApi):
			def __init__(self):
				super().__init__()
				self.detectCalls = 0

			def detectsWindowsMagnifier(self):
				self.detectCalls += 1
				return True

		notifications = []
		settings = _settings()
		controller = baseModule.MagnifierController(
			settings,
			onUnexpectedStop=lambda: notifications.append(True),
		)
		controller._api = ConflictingApi()
		controller._active = True
		controller._paused = False
		controller._applyTransform = lambda: None
		controller._onTimer()
		message = "The magnifier stopped because Windows Magnifier was started."
		self.assertFalse(controller.isActive)
		self.assertEqual(STATE["messages"], [message])
		self.assertEqual(settings.lastError, message)
		self.assertEqual(notifications, [True])
		self.assertGreaterEqual(controller._api.resetCalls, 1)

	def test_runtime_conflict_rescan_is_rate_limited(self):
		class CountingApi(FakeMagApi):
			def __init__(self):
				super().__init__()
				self.detectCalls = 0

			def detectsWindowsMagnifier(self):
				self.detectCalls += 1
				return False

		controller = baseModule.MagnifierController(_settings())
		controller._api = CountingApi()
		controller._active = True
		controller._paused = False
		controller._applyTransform = lambda: None
		for _ in range(5):
			controller._onTimer()
		# The scan runs at most once per CONFLICT_RESCAN_SECONDS window.
		self.assertEqual(controller._api.detectCalls, 1)

	def test_shutdown_during_curtain_releases_init_without_restarting(self):
		settings = _settings(enabled=True)
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._api.initialized = True
		STATE["curtain"] = True
		controller._active = True
		controller._schedule()
		mainTimer = controller._timer

		controller.shutdown()

		self.assertTrue(controller._shutdown)
		self.assertFalse(controller.isActive)
		self.assertTrue(mainTimer.stopped)
		self.assertTrue(controller._curtainStopped)
		self.assertIsNotNone(controller._curtainCheckTimer)
		# Shared Magnification API state belongs to Screen Curtain while it is active.
		self.assertEqual(controller._api.resetCalls, 0)
		self.assertEqual(controller._api.releaseCalls, 0)

		# Screen Curtain clears: only our preserved initialization is released, no restart.
		STATE["curtain"] = False
		controller._checkCurtain()
		self.assertEqual(controller._api.releaseCalls, 1)
		self.assertEqual(controller._api.resetCalls, 0)
		self.assertFalse(controller._curtainStopped)
		self.assertFalse(controller.isActive)
		self.assertIsNone(controller._timer)
		self.assertEqual(controller._api.transformCalls, [])

	def test_curtain_clear_restarts_when_enabled_and_releases_when_not(self):
		# Enabled: after the curtain clears, the preserved initialization is released and
		# the magnifier starts again automatically.
		settings = _settings(enabled=True)
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._applyFilter = lambda: None
		controller._applyTransform = lambda: None
		controller._curtainStopped = True
		STATE["curtain"] = False
		controller._checkCurtain()
		self.assertTrue(controller.isActive)
		self.assertFalse(controller._curtainStopped)
		self.assertGreaterEqual(controller._api.releaseCalls, 1)

		# Disabled: only the preserved initialization is balanced; no restart.
		settings2 = _settings(enabled=False)
		controller2 = baseModule.MagnifierController(settings2)
		controller2._api = FakeMagApi()
		controller2._applyFilter = lambda: None
		controller2._applyTransform = lambda: None
		controller2._curtainStopped = True
		controller2._checkCurtain()
		self.assertFalse(controller2.isActive)
		self.assertFalse(controller2._curtainStopped)
		self.assertEqual(controller2._api.releaseCalls, 1)
		self.assertEqual(controller2._api.resetCalls, 0)

	def test_curtain_clear_restart_failure_notifies_unexpected_stop(self):
		settings = _settings(enabled=True)
		unexpected = []
		controller = baseModule.MagnifierController(
			settings,
			onUnexpectedStop=lambda: unexpected.append(True),
		)
		controller._api = FakeMagApi()
		controller._api.initialize = lambda: (_ for _ in ()).throw(
			RuntimeError("synthetic initialization failure")
		)
		controller._curtainStopped = True
		STATE["curtain"] = False
		controller._checkCurtain()
		self.assertFalse(controller.isActive)
		self.assertEqual(unexpected, [True])
		self.assertTrue(settings.lastError)
		self.assertTrue(any("magnifier" in message.lower() for message in STATE["messages"]))

	def test_curtain_clear_calls_curtain_callback_even_when_disabled(self):
		cleared = []
		settings = _settings(enabled=False)
		controller = baseModule.MagnifierController(
			settings,
			onCurtainCleared=lambda: cleared.append(True),
		)
		controller._api = FakeMagApi()
		controller._curtainStopped = True
		STATE["curtain"] = False
		controller._checkCurtain()
		self.assertEqual(cleared, [True])
		self.assertFalse(controller._curtainStopped)

	def test_shutdown_without_curtain_resets_api_and_cancels_timers(self):
		settings = _settings(enabled=True)
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._active = True
		controller._schedule()
		mainTimer = controller._timer
		controller._curtainCheckTimer = FakeTimer(500, controller._checkCurtain)

		controller.shutdown()

		self.assertTrue(controller._shutdown)
		self.assertFalse(controller.isActive)
		self.assertTrue(mainTimer.stopped)
		self.assertTrue(controller._curtainCheckTimer is None)
		self.assertEqual(controller._api.resetCalls, 1)
		self.assertEqual(controller._api.releaseCalls, 0)

	def test_shutdown_after_earlier_curtain_stop_releases_preserved_init(self):
		settings = _settings(enabled=True)
		controller = baseModule.MagnifierController(settings)
		controller._api = FakeMagApi()
		controller._api.initialized = True
		# Simulate having stopped earlier for the curtain, then curtain cleared before shutdown.
		controller._curtainStopped = True
		controller._curtainCheckTimer = FakeTimer(500, controller._checkCurtain)
		controller.shutdown()
		self.assertTrue(controller._curtainCheckTimer is None)
		self.assertEqual(controller._api.releaseCalls, 1)
		self.assertEqual(controller._api.resetCalls, 0)
		self.assertFalse(controller.isActive)


class ReadingLeaseTests(unittest.TestCase):
	def setUp(self):
		STATE["curtain"] = False
		STATE["messages"].clear()
		STATE["timers"].clear()
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _controller(self, **settings):
		controller = baseModule.MagnifierController(_settings(**settings))
		controller._api = FakeMagApi()
		return controller

	def test_reading_target_overrides_relative_mouse_and_other_sources(self):
		controller = self._controller(trackingMode="relative")
		controller._active = True
		controller._lastTracked = SimpleNamespace(x=900, y=900)
		controller.beginReadingSession()
		target = SimpleNamespace(left=100, top=100, width=200, height=40)
		self.assertTrue(controller.setReadingTarget(target))
		self.assertEqual(controller._api.transformCalls[-1], (200, 0, 0, 960, 540))
		# Relative mouse movement or tracked-point changes cannot pull the magnifier away.
		controller._applyTransform()
		self.assertEqual(controller._api.transformCalls[-1], (200, 0, 0, 960, 540))
		latest = controller._api.transformCalls[-1]
		controller.setReadingTarget(SimpleNamespace(left=1000, top=500, width=100, height=30))
		self.assertEqual(controller._api.transformCalls[-1], (200, 570, 245, 960, 540))
		self.assertNotEqual(latest, controller._api.transformCalls[-1])
		controller.clearReadingTarget()
		self.assertIsNone(controller._readingTarget)
		self.assertFalse(controller._readingLeaseActive)

	def test_manual_pan_and_overview_latch_until_follow_or_new_session(self):
		controller = self._controller(trackingMode="relative")
		controller._active = True
		controller.beginReadingSession()
		controller.setReadingTarget(SimpleNamespace(left=100, top=100, width=200, height=40))
		controller.pan(10, 10)
		self.assertTrue(controller._readingOverrideSuspended)
		self.assertEqual(controller._api.transformCalls[-1], (200, 96, 54, 960, 540))
		# A new spoken word updates the target but the latched manual pan is preserved.
		controller.setReadingTarget(SimpleNamespace(left=1000, top=500, width=100, height=30))
		self.assertTrue(controller._readingOverrideSuspended)
		self.assertEqual(controller._api.transformCalls[-1], (200, 96, 54, 960, 540))
		# Explicit follow clears the latch and manual source immediately.
		self.assertTrue(controller.followReadingPosition())
		self.assertFalse(controller._readingOverrideSuspended)
		self.assertIsNone(controller._manualSource)
		self.assertEqual(controller._api.transformCalls[-1], (200, 570, 245, 960, 540))

		# Overview also latches, and a new reading session clears it.
		controller._overview.active = True
		controller.toggleOverview()
		self.assertTrue(controller._readingOverrideSuspended)
		controller._overview.active = False
		controller.beginReadingSession()
		self.assertFalse(controller._readingOverrideSuspended)

	def test_secondary_display_target_refused_and_magnifier_start_keeps_reading_follow(self):
		controller = self._controller()
		controller._active = False
		controller.beginReadingSession()
		self.assertFalse(
			controller.setReadingTarget(SimpleNamespace(left=1900, top=100, width=200, height=40)),
		)
		self.assertFalse(controller._readingLeaseActive)
		self.assertTrue(
			controller.setReadingTarget(SimpleNamespace(left=100, top=100, width=200, height=40)),
		)
		# Setting a target while the magnifier is off is retained for when it starts.
		self.assertEqual(controller._api.transformCalls, [])
		controller.start()
		self.assertTrue(controller.isActive)
		self.assertEqual(controller._api.transformCalls[-1], (200, 0, 0, 960, 540))
		controller.stop(persist=False)
		self.assertIsNone(controller._readingTarget)
		self.assertFalse(controller._readingLeaseActive)
		self.assertFalse(controller._readingOverrideSuspended)

	def test_clear_reading_target_reset_latch_restores_manual_source_reset(self):
		controller = self._controller(trackingMode="relative")
		controller._active = True
		controller.beginReadingSession()
		controller.setReadingTarget(SimpleNamespace(left=100, top=100, width=200, height=40))
		controller._manualSource = (10, 20, 300, 200)
		controller._readingOverrideSuspended = True
		controller.clearReadingTarget(resetLatch=True)
		self.assertFalse(controller._readingOverrideSuspended)
		self.assertIsNone(controller._manualSource)
		self.assertEqual(controller._api.transformCalls[-1], (200, 0, 0, 960, 540))


if __name__ == "__main__":
	unittest.main()
