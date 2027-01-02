# SPDX-License-Identifier: GPL-2.0-or-later
"""Behavior tests for magnifier settings, overview state, and the Magnification API wrapper."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


class FakeConf(dict):
	def __init__(self, data=None):
		super().__init__(data or {})
		self.spec = {}
		self.saved = 0

	def save(self):
		self.saved += 1


def _load_settings_module():
	old_modules = {name: sys.modules.get(name) for name in ("addonHandler", "config")}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	config = types.ModuleType("config")
	config.conf = FakeConf({"nvdaVisualTools": {"magnifier": {}}})
	sys.modules["addonHandler"] = addonHandler
	sys.modules["config"] = config
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value

	pkg = types.ModuleType("vt_magpkg")
	pkg.__path__ = []
	magPkg = types.ModuleType("vt_magpkg.magnifier")
	magPkg.__path__ = []
	sys.modules["vt_magpkg"] = pkg
	sys.modules["vt_magpkg.magnifier"] = magPkg
	try:
		spec_shared = importlib.util.spec_from_file_location(
			"vt_magpkg.shared",
			ROOT / "addon/globalPlugins/nvdaVisualTools/shared.py",
		)
		shared = importlib.util.module_from_spec(spec_shared)
		sys.modules["vt_magpkg.shared"] = shared
		spec_shared.loader.exec_module(shared)
		pkg.shared = shared
		spec = importlib.util.spec_from_file_location(
			"vt_magpkg.magnifier.config",
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/config.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module, config, shared
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		# Keep the loaded parent package importable for the relative import, then restore.
		for name in list(old_modules):
			old = old_modules[name]
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		sys.modules.pop("vt_magpkg.magnifier.config", None)
		sys.modules.pop("vt_magpkg.magnifier", None)
		sys.modules.pop("vt_magpkg.shared", None)
		sys.modules.pop("vt_magpkg", None)


settingsModule, configModule, sharedModule = _load_settings_module()


class MagnifierSettingsTests(unittest.TestCase):
	def setUp(self):
		configModule.conf = FakeConf({"nvdaVisualTools": {"magnifier": {}}})

	def test_defaults(self):
		settings = settingsModule.MagnifierSettings()
		self.assertFalse(settings.enabled)
		self.assertEqual(settings.zoomLevel, 200)
		self.assertEqual(settings.zoomStep, 50)
		self.assertEqual(settings.colorFilter, "normal")
		self.assertTrue(settings.followMouse)
		self.assertTrue(settings.followFocus)
		self.assertTrue(settings.followReview)
		self.assertTrue(settings.followNavigator)
		self.assertTrue(settings.preferCaret)
		self.assertEqual(settings.trackingMode, "center")
		self.assertEqual(settings.panStepPercent, 10)
		self.assertEqual(settings.updateIntervalMs, 30)
		self.assertEqual(settings.overviewIdleMs, 5000)
		self.assertTrue(settings.announceTrackingFailure)
		# Every stored value normalizes to the window check; the legacy transform probe
		# could not work without disturbing the shared magnification session.
		self.assertEqual(settings.conflictCheck, "window")
		self.assertEqual(settings.lastError, "")

	def test_raw_and_invalid_values_are_parsed_and_clamped(self):
		configModule.conf["nvdaVisualTools"]["magnifier"] = {
			"enabled": "True",
			"zoomLevel": "9999",
			"zoomStep": "not-a-number",
			"colorFilter": "INVERTED",
			"trackingMode": "RELATIVE",
			"conflictCheck": "process",
			"updateIntervalMs": "-5",
			"overviewIdleMs": "999999",
			"panStepPercent": "0",
			"lastError": 123,
		}
		settings = settingsModule.MagnifierSettings()
		self.assertTrue(settings.enabled)
		self.assertEqual(settings.zoomLevel, 5000)
		self.assertEqual(settings.zoomStep, 50)
		self.assertEqual(settings.colorFilter, "inverted")
		self.assertEqual(settings.trackingMode, "relative")
		self.assertEqual(settings.conflictCheck, "window")
		self.assertEqual(settings.updateIntervalMs, 10)
		self.assertEqual(settings.overviewIdleMs, 60000)
		self.assertEqual(settings.panStepPercent, 1)
		self.assertEqual(settings.lastError, "123")

	def test_legacy_conflict_check_values_normalize_to_window(self):
		# The transform probe never worked (it requires MagInitialize, which would disturb
		# the shared magnification session), so every stored value maps to the window scan.
		for legacy in ("all", "transform", "process", "window", "bogus"):
			configModule.conf["nvdaVisualTools"]["magnifier"] = {"conflictCheck": legacy}
			settings = settingsModule.MagnifierSettings()
			self.assertEqual(settings.conflictCheck, "window", legacy)

	def test_setters_clamp_and_save(self):
		settings = settingsModule.MagnifierSettings()
		settings.zoomLevel = 50
		self.assertEqual(settings.zoomLevel, 100)
		settings.zoomLevel = 99999
		self.assertEqual(settings.zoomLevel, 5000)
		settings.colorFilter = "bogus"
		self.assertEqual(settings.colorFilter, "normal")
		settings.trackingMode = "bogus"
		self.assertEqual(settings.trackingMode, "center")
		settings.enabled = True
		self.assertTrue(settings.enabled)
		settings.lastError = "x" * 600
		self.assertEqual(len(settings.lastError), 500)
		self.assertEqual(configModule.conf.saved, 0)
		settings.save()
		self.assertEqual(configModule.conf.saved, 1)

	def test_malformed_parent_section_does_not_raise(self):
		configModule.conf["nvdaVisualTools"] = "not-a-section"
		settings = settingsModule.MagnifierSettings()
		self.assertEqual(settings.zoomLevel, 200)
		settings.enabled = True
		settings.lastError = "static"
		self.assertFalse(sharedModule.writeValue(("nvdaVisualTools", "magnifier", "enabled"), True))


class FakeTimer:
	def __init__(self, delay, callback):
		self.delay = delay
		self.callback = callback
		self.stopped = False

	def Stop(self):
		self.stopped = True


def _load_spotlight_module():
	oldModules = {
		name: sys.modules.get(name) for name in ("addonHandler", "logHandler", "wx")
	}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debugWarning=lambda *a, **k: None,
		info=lambda *a, **k: None,
	)
	wx = types.ModuleType("wx")
	wx.timers = []

	def callLater(delay, callback):
		timer = FakeTimer(delay, callback)
		wx.timers.append(timer)
		return timer

	wx.CallLater = callLater
	sys.modules["addonHandler"] = addonHandler
	sys.modules["logHandler"] = logHandler
	sys.modules["wx"] = wx
	sys.modules["__vt_spotlight_wx__"] = wx
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_spotlight",
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/spotlight.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module, wx
	finally:
		for name, old in oldModules.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		sys.modules.pop("vt_spotlight", None)


spotlight, wxStub = _load_spotlight_module()


class OverviewManagerTests(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _make(self):
		zooms = []
		announcements = []
		settings = SimpleNamespace(zoomLevel=200, overviewIdleMs=5000)
		manager = spotlight.OverviewManager(settings, zooms.append, announcements.append)
		return manager, zooms, announcements

	def test_start_idle_reset_stop_and_cancel(self):
		manager, zooms, announcements = self._make()
		manager.start()
		self.assertTrue(manager.active)
		self.assertEqual(zooms, [100])
		self.assertEqual(announcements, ["Entire screen overview"])
		firstTimer = manager._timer
		self.assertEqual(firstTimer.delay, 5000)
		self.assertFalse(firstTimer.stopped)

		manager.resetIdle()
		self.assertTrue(firstTimer.stopped)
		secondTimer = manager._timer
		self.assertIsNot(secondTimer, firstTimer)
		self.assertEqual(secondTimer.delay, 5000)

		manager.toggle()
		self.assertFalse(manager.active)
		self.assertTrue(secondTimer.stopped)
		self.assertEqual(zooms, [100, 200])
		self.assertEqual(announcements, ["Entire screen overview", "Back to normal view"])

		# cancel ends silently and does not touch the magnification API or announce.
		manager.toggle()
		thirdTimer = manager._timer
		manager.cancel()
		self.assertFalse(manager.active)
		self.assertTrue(thirdTimer.stopped)
		self.assertEqual(zooms, [100, 200, 100])
		self.assertEqual(
			announcements,
			["Entire screen overview", "Back to normal view", "Entire screen overview"],
		)
		manager.stop()  # inactive stop is a no-op
		self.assertEqual(len(zooms), 3)

	def test_failed_start_keeps_manager_inactive(self):
		def failingZoom(value):
			raise RuntimeError("cannot zoom")

		manager = spotlight.OverviewManager(
			SimpleNamespace(zoomLevel=200, overviewIdleMs=5000),
			failingZoom,
			lambda message: None,
		)
		with self.assertRaises(RuntimeError):
			manager.start()
		self.assertFalse(manager.active)
		self.assertIsNone(manager._savedZoom)
		self.assertIsNone(manager._timer)


class _FakeEffect:
	def __init__(self):
		self.transform = [[0.0] * 5 for _ in range(5)]


def _load_fullscreen_module():
	oldModules = {
		name: sys.modules.get(name) for name in ("addonHandler", "logHandler", "wx")
	}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		info=lambda *a, **k: None,
		warning=lambda *a, **k: None,
		error=lambda *a, **k: None,
		exception=lambda *a, **k: None,
	)
	wx = types.ModuleType("wx")
	sys.modules["wx"] = wx
	state = {
		"transformCalls": [],
		"inputCalls": [],
		"colorCalls": [],
		"magInitializeCalls": 0,
		"magUninitializeCalls": 0,
		"failTransform": False,
		"failInputWinError": None,
		"failUninitialize": False,
		"secureDesktopHookReady": True,
	}

	class FakeMagnification:
		MAGCOLOREFFECT = _FakeEffect

		def MagInitialize(self):
			state["magInitializeCalls"] += 1

		def MagUninitialize(self):
			state["magUninitializeCalls"] += 1
			if state["failUninitialize"]:
				raise OSError("uninitialize failed")

		def MagSetFullscreenColorEffect(self, effect):
			state["colorCalls"].append(effect)

	magnification = FakeMagnification()

	def magSetFullscreenTransform(level, x, y):
		if state["failTransform"]:
			raise OSError("transform failed")
		state["transformCalls"].append((level, x, y))
		return True

	def magSetInputTransform(enabled, source, destination):
		state["inputCalls"].append(bool(enabled))
		winerror = state["failInputWinError"]
		if winerror is not None:
			error = OSError("input transform failed")
			error.winerror = winerror
			raise error
		return True

	nvdaCompat = types.ModuleType("vt_fs.nvdaCompat")
	nvdaCompat.hasUiAccess = lambda: True
	nvdaCompat.magnificationAvailable = lambda: True
	nvdaCompat.magnification = magnification
	nvdaCompat.magSetFullscreenTransform = magSetFullscreenTransform
	nvdaCompat.magSetInputTransform = magSetInputTransform
	nvdaCompat.secureDesktop = object()
	nvdaCompat.secureDesktopHookReady = lambda: state["secureDesktopHookReady"]

	pkg = types.ModuleType("vt_fs")
	pkg.__path__ = []
	magPkg = types.ModuleType("vt_fs.magnifier")
	magPkg.__path__ = []
	pkg.nvdaCompat = nvdaCompat
	sys.modules["vt_fs"] = pkg
	sys.modules["vt_fs.nvdaCompat"] = nvdaCompat
	sys.modules["vt_fs.magnifier"] = magPkg
	sys.modules["addonHandler"] = addonHandler
	sys.modules["logHandler"] = logHandler
	try:
		for name, relative in (
			("filterHandler", "addon/globalPlugins/nvdaVisualTools/magnifier/filterHandler.py"),
			("errorHandling", "addon/globalPlugins/nvdaVisualTools/magnifier/errorHandling.py"),
		):
			spec = importlib.util.spec_from_file_location(f"vt_fs.magnifier.{name}", ROOT / relative)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			spec.loader.exec_module(module)
			setattr(magPkg, name, module)
		spec = importlib.util.spec_from_file_location(
			"vt_fs.magnifier.fullscreen",
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/fullscreen.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module, nvdaCompat, state
	finally:
		for name, old in oldModules.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		for name in (
			"vt_fs.magnifier.fullscreen",
			"vt_fs.magnifier.errorHandling",
			"vt_fs.magnifier.filterHandler",
			"vt_fs.magnifier",
			"vt_fs.nvdaCompat",
			"vt_fs",
		):
			sys.modules.pop(name, None)


fullscreen, nvdaCompatStub, MAG_STATE = _load_fullscreen_module()


def _reset_mag_state():
	MAG_STATE["transformCalls"].clear()
	MAG_STATE["inputCalls"].clear()
	MAG_STATE["colorCalls"].clear()
	MAG_STATE["magInitializeCalls"] = 0
	MAG_STATE["magUninitializeCalls"] = 0
	MAG_STATE["failTransform"] = False
	MAG_STATE["failInputWinError"] = None
	MAG_STATE["failUninitialize"] = False
	MAG_STATE["secureDesktopHookReady"] = True


def _ready_api():
	api = fullscreen.MagApi()
	api._initialized = True
	api._displayWidth = 1920
	api._displayHeight = 1080
	api._inputTransformSupported = True
	api._lastTransform = None
	api._lastFilter = None
	return api


class MagApiTests(unittest.TestCase):
	def setUp(self):
		_reset_mag_state()

	def test_conflict_scan_skips_own_process_windows(self):
		import ctypes

		classes = {
			11: "MagUIClass",
			22: "ScreenMagnifierUIWnd",
			33: "Button",
			44: "SomeMagnifierApp",
			55: "MagUIClass",
		}
		processes = {11: 100, 22: 200, 33: 100, 44: 200, 55: 200}

		class FakeUser32:
			def GetClassNameW(self, hwnd, buffer, size):
				buffer.value = classes.get(int(hwnd), "Other")
				return 1

			def GetWindowThreadProcessId(self, hwnd, processIdRef):
				processIdRef._obj.value = processes[int(hwnd)]
				return 1

			def EnumWindows(self, callback, lparam):
				for hwnd in (11, 22, 33, 44, 55):
					if not callback(hwnd, lparam):
						break
				return 1

		class FakeKernel32:
			def GetCurrentProcessId(self):
				return 100

		class FakeWindll:
			user32 = FakeUser32()
			kernel32 = FakeKernel32()

		realWindll = ctypes.windll
		ctypes.windll = FakeWindll()
		try:
			matches = fullscreen._detectWindowsMagnifierWindows()
		finally:
			ctypes.windll = realWindll
		# The Magnification API creates its host window (MagUIClass) inside this process
		# once the full-screen transform is active; a running magnifier must never
		# self-detect through it. Only foreign Magnifier-like windows count.
		self.assertEqual(matches, ["ScreenMagnifierUIWnd", "MagUIClass"])

	def test_initialize_clears_state_and_reads_display(self):
		api = fullscreen.MagApi()
		api._readDisplaySize = lambda: (1920, 1080)
		api.initialize()
		self.assertTrue(api.initialized)
		self.assertEqual(api.displaySize, (1920, 1080))
		self.assertEqual(MAG_STATE["magInitializeCalls"], 1)
		self.assertEqual(len(MAG_STATE["colorCalls"]), 1)
		self.assertEqual(MAG_STATE["transformCalls"], [(1.0, 0, 0)])
		api.initialize()
		self.assertEqual(MAG_STATE["magInitializeCalls"], 1)

	def test_transform_dedupes_and_commits_after_success(self):
		api = _ready_api()
		api.setTransform(200, 100, 50, 960, 540)
		self.assertEqual(MAG_STATE["transformCalls"], [(2.0, 100, 50)])
		self.assertEqual(MAG_STATE["inputCalls"], [True])
		self.assertEqual(api._lastTransform, (2.0, 100, 50, 960, 540))

		api.setTransform(200, 100, 50, 960, 540)
		self.assertEqual(len(MAG_STATE["transformCalls"]), 1)
		self.assertEqual(len(MAG_STATE["inputCalls"]), 1)

		# A failed transform leaves the cache untouched so the next tick retries.
		MAG_STATE["failTransform"] = True
		with self.assertRaises(OSError):
			api.setTransform(250, 120, 60, 768, 432)
		self.assertEqual(api._lastTransform, (2.0, 100, 50, 960, 540))
		MAG_STATE["failTransform"] = False
		api.setTransform(250, 120, 60, 768, 432)
		self.assertEqual(api._lastTransform, (2.5, 120, 60, 768, 432))
		self.assertEqual(MAG_STATE["transformCalls"][-1], (2.5, 120, 60))

	def test_initialize_disables_input_transform_without_secure_desktop_hook(self):
		previous = nvdaCompatStub.secureDesktop
		nvdaCompatStub.secureDesktop = None
		try:
			api = fullscreen.MagApi()
			api._readDisplaySize = lambda: (1920, 1080)
			api.initialize()
			self.assertFalse(api._inputTransformSupported)
			api.setTransform(200, 100, 50, 960, 540)
			self.assertEqual(MAG_STATE["transformCalls"], [(1.0, 0, 0), (2.0, 100, 50)])
			self.assertEqual(MAG_STATE["inputCalls"], [])
		finally:
			nvdaCompatStub.secureDesktop = previous

	def test_input_transform_access_denied_disables_it_for_session(self):
		api = _ready_api()
		MAG_STATE["failInputWinError"] = 5
		api.setTransform(200, 100, 50, 960, 540)
		self.assertFalse(api._inputTransformSupported)
		self.assertEqual(api._lastTransform, (2.0, 100, 50, 960, 540))
		self.assertEqual(len(MAG_STATE["inputCalls"]), 1)
		self.assertEqual(MAG_STATE["transformCalls"], [(2.0, 100, 50)])

		MAG_STATE["failInputWinError"] = None
		api.setTransform(250, 120, 60, 768, 432)
		self.assertEqual(MAG_STATE["inputCalls"], [True])
		self.assertEqual(MAG_STATE["transformCalls"], [(2.0, 100, 50), (2.5, 120, 60)])

	def test_failed_input_update_after_success_disables_or_rolls_back_without_stale_mapping(self):
		api = _ready_api()
		api.setTransform(200, 100, 50, 960, 540)
		self.assertTrue(api._inputTransformActive)
		# First failure leaves the previous mapping active; disable also fails in this
		# fault injection, so the visual transform must roll back and the error propagate.
		MAG_STATE["failInputWinError"] = 5
		with self.assertRaises(OSError):
			api.setTransform(250, 120, 60, 768, 432)
		self.assertEqual(api._lastTransform, (2.0, 100, 50, 960, 540))
		self.assertTrue(api._inputTransformActive)
		self.assertTrue(api._inputTransformSupported)
		self.assertEqual(MAG_STATE["transformCalls"][-1], (2.0, 100, 50))
		self.assertEqual(MAG_STATE["inputCalls"][-1], False)
		# Once disabling succeeds, reset must explicitly turn the mapping off.
		MAG_STATE["failInputWinError"] = None
		self.assertTrue(api.reset())
		self.assertFalse(api._inputTransformActive)
		self.assertEqual(MAG_STATE["inputCalls"][-1], False)
		self.assertEqual(MAG_STATE["magUninitializeCalls"], 1)

	def test_failed_uninitialize_is_retried_and_not_forgotten(self):
		api = _ready_api()
		MAG_STATE["failUninitialize"] = True
		self.assertFalse(api.reset())
		self.assertTrue(api._needsUninitialize)
		self.assertTrue(api._needsCleanup)
		MAG_STATE["failUninitialize"] = False
		self.assertTrue(api.reset())
		self.assertFalse(api._needsUninitialize)
		self.assertFalse(api._needsCleanup)
		self.assertEqual(MAG_STATE["magUninitializeCalls"], 2)

	def test_secure_desktop_hook_registration_failure_disables_input_transform(self):
		nvdaCompatStub.secureDesktopHookReady = lambda: False
		try:
			api = fullscreen.MagApi()
			api._readDisplaySize = lambda: (1920, 1080)
			api.initialize()
			self.assertFalse(api._inputTransformSupported)
			api.setTransform(200, 100, 50, 960, 540)
			self.assertEqual(MAG_STATE["inputCalls"], [])
		finally:
			nvdaCompatStub.secureDesktopHookReady = lambda: MAG_STATE["secureDesktopHookReady"]

	def test_color_effect_dedupes(self):
		api = _ready_api()
		api.setColorEffect("grayscale")
		api.setColorEffect("grayscale")
		self.assertEqual(len(MAG_STATE["colorCalls"]), 1)
		api.setColorEffect("inverted")
		self.assertEqual(len(MAG_STATE["colorCalls"]), 2)

	def test_reset_restores_neutral_state_and_uninitializes(self):
		api = _ready_api()
		api.reset()
		self.assertFalse(api.initialized)
		self.assertIsNone(api._lastTransform)
		self.assertIsNone(api._lastFilter)
		self.assertEqual(MAG_STATE["inputCalls"], [False])
		self.assertEqual(MAG_STATE["transformCalls"], [(1.0, 0, 0)])
		self.assertEqual(len(MAG_STATE["colorCalls"]), 1)
		self.assertEqual(MAG_STATE["magUninitializeCalls"], 1)
		api.reset()  # second reset is a no-op
		self.assertEqual(MAG_STATE["magUninitializeCalls"], 1)

	def test_refresh_display_updates_size_and_reapplies_transform(self):
		api = _ready_api()
		api.setTransform(200, 100, 50, 960, 540)
		self.assertEqual(len(MAG_STATE["transformCalls"]), 1)
		api._readDisplaySize = lambda: (2560, 1440)
		api.refreshDisplay()
		self.assertEqual(api.displaySize, (2560, 1440))
		self.assertIsNone(api._lastTransform)
		api.setTransform(200, 100, 50, 960, 540)
		self.assertEqual(len(MAG_STATE["transformCalls"]), 2)
		self.assertEqual(MAG_STATE["transformCalls"][-1], (2.0, 100, 50))

	def test_refresh_display_before_initialize_is_noop(self):
		api = fullscreen.MagApi()
		api._readDisplaySize = lambda: (2560, 1440)
		api.refreshDisplay()
		self.assertEqual(api.displaySize, (0, 0))
		self.assertFalse(api.initialized)


if __name__ == "__main__":
	unittest.main()
