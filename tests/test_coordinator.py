# SPDX-License-Identifier: GPL-2.0-or-later
"""State-machine tests for the coordinator (suppression, save guard, profiles, restore)."""

import builtins
import copy
import ctypes
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


class FakeEvent:
	def __init__(self):
		self.handlers = []

	def register(self, handler):
		self.handlers.append(handler)

	def unregister(self, handler):
		try:
			self.handlers.remove(handler)
		except ValueError:
			pass

	def notify(self, **kwargs):
		for handler in list(self.handlers):
			handler(**kwargs)


class FakeConf(dict):
	def __init__(self, data=None, configModule=None):
		super().__init__(copy.deepcopy(data or {}))
		self.spec = {}
		self.saved = 0
		self.savedSnapshots = []
		self._configModule = configModule

	def save(self):
		module = self._configModule
		if module is not None:
			module.pre_configSave.notify()
		self.savedSnapshots.append(copy.deepcopy(dict(self)))
		self.saved += 1
		if module is not None:
			module.post_configSave.notify()


class FakeTimer:
	def __init__(self, delay, callback):
		self.delay = delay
		self.callback = callback
		self.stopped = False

	def Stop(self):
		self.stopped = True


class FakeMagnification:
	def __init__(self):
		self.effectActive = True

	class MAGCOLOREFFECT(ctypes.Structure):
		pass

	def MagGetFullscreenColorEffect(self, ref):
		if not self.effectActive:
			raise OSError("inactive")
		return 0


class FakeMagnifierSettings:
	def __init__(self, configModule, shared):
		self._configModule = configModule
		self._shared = shared
		self.lastError = ""

	def _enabled(self):
		return self._shared.toBool(
			self._shared.readValue(("nvdaVisualTools", "magnifier", "enabled"), False),
		)

	@property
	def enabled(self):
		return self._enabled()

	@enabled.setter
	def enabled(self, value):
		self._shared.writeValue(("nvdaVisualTools", "magnifier", "enabled"), bool(value))

	def save(self):
		self._configModule.conf.save()


class FakeMagnifierStartError(Exception):
	def __init__(self, message):
		super().__init__(message)
		self.message = message


class FakeMagnifierController:
	failStart = False
	failWithGeneric = False

	def __init__(self, settings, onUnexpectedStop=None, onCurtainCleared=None):
		self.settings = settings
		self._onUnexpectedStop = onUnexpectedStop
		self._onCurtainCleared = onCurtainCleared
		self.isActive = False
		self.startCalls = 0
		self.stopCalls = []
		self.shutdownCalls = 0
		self.paused = 0
		self.resumed = 0
		self.detectCalls = 0
		self.appliedSettings = 0
		self.refreshedDisplay = 0

	def start(self):
		self.startCalls += 1
		if type(self).failStart:
			raise FakeMagnifierStartError("cannot start")
		if type(self).failWithGeneric:
			raise RuntimeError("raw exception with C:\\secret\\path")
		self.isActive = True

	def stop(self, persist=True):
		self.stopCalls.append(persist)
		self.isActive = False
		if persist:
			self.settings.enabled = False
			self.settings.save()

	def shutdown(self):
		self.shutdownCalls += 1
		self.isActive = False

	def simulateUnexpectedStop(self):
		self.isActive = False
		if self._onUnexpectedStop is not None:
			self._onUnexpectedStop()

	def detectsWindowsMagnifier(self):
		self.detectCalls += 1
		return False

	def pause(self):
		self.paused += 1

	def resume(self):
		self.resumed += 1

	def refreshDisplay(self):
		self.refreshedDisplay += 1

	def applySettings(self):
		self.appliedSettings += 1


class _FakeProviderControl:
	def __init__(self, visionModule, failStart=False):
		self.vision = visionModule
		self.failStart = failStart

	def getProviderInstance(self):
		info = self.vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
		return self.vision.handler.getProviderInstance(info)

	def startProvider(self):
		if self.failStart:
			return False
		info = self.vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
		self.vision.handler.initializeProvider(info)
		return True

	def terminateProvider(self):
		info = self.vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
		if self.vision.handler.getProviderInstance(info) is None:
			return False
		self.vision.handler.terminateProvider(info, saveSettings=False)
		return True


class FakeVisionHandler:
	def __init__(self):
		self.conf = None
		self.reset()

	def reset(self, activeIds=(), instances=()):
		self.activeIds = list(activeIds)
		self.refreshCalls = []
		self.instances = {}
		for providerId in instances:
			self.instances[providerId] = SimpleNamespace(
				providerId=providerId,
				refreshSettings=lambda providerId=providerId: self.refreshCalls.append(providerId),
			)
		self.calls = []

	def getActiveProviderInfos(self):
		return [SimpleNamespace(providerId=providerId) for providerId in self.activeIds]

	def getProviderInfo(self, providerId):
		return SimpleNamespace(providerId=providerId)

	def terminateProvider(self, info, saveSettings=True):
		providerId = info.providerId
		self.calls.append(("terminate", providerId, saveSettings))
		if providerId in self.activeIds:
			self.activeIds.remove(providerId)
		self.instances.pop(providerId, None)
		if self.conf is not None and providerId in self.conf.get("vision", {}):
			# Mirror NVDA's VisionHandler.terminateProvider side effect.
			self.conf["vision"][providerId]["enabled"] = False

	def initializeProvider(self, info):
		providerId = info.providerId
		self.calls.append(("initialize", providerId))
		if providerId not in self.activeIds:
			self.activeIds.append(providerId)
		self.instances[providerId] = SimpleNamespace(
			providerId=providerId,
			refreshSettings=lambda providerId=providerId: self.refreshCalls.append(providerId),
		)
		if self.conf is not None:
			self.conf.setdefault("vision", {}).setdefault(providerId, {})["enabled"] = True

	def getProviderInstance(self, info):
		return self.instances.get(info.providerId)


def _load_coordinator():
	stub_names = (
		"addonHandler",
		"config",
		"globalCommands",
		"ui",
		"wx",
		"logHandler",
	)
	saved = {name: sys.modules.get(name) for name in stub_names}

	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None

	configModule = types.ModuleType("config")
	configModule.pre_configSave = FakeEvent()
	configModule.post_configSave = FakeEvent()
	configModule.post_configProfileSwitch = FakeEvent()
	configModule.post_configReset = FakeEvent()
	configModule.conf = FakeConf({}, configModule)

	globalCommands = types.ModuleType("globalCommands")
	globalCommands.toggleCalls = []

	class FakeCommands:
		def script_toggleMagnifier(self, gesture):
			globalCommands.toggleCalls.append(gesture)
			mag = getattr(globalCommands, "magnification", None)
			if mag is not None:
				mag.effectActive = not mag.effectActive

	globalCommands.commands = FakeCommands()

	ui = types.ModuleType("ui")
	ui.messages = []
	ui.message = lambda message: ui.messages.append(message)

	wx = types.ModuleType("wx")
	wx.timers = []

	def callLater(delay, callback):
		timer = FakeTimer(delay, callback)
		wx.timers.append(timer)
		return timer

	wx.CallLater = callLater

	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		info=lambda *a, **k: None,
		warning=lambda *a, **k: None,
		error=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		debug=lambda *a, **k: None,
	)

	sys.modules["addonHandler"] = addonHandler
	sys.modules["config"] = configModule
	sys.modules["globalCommands"] = globalCommands
	sys.modules["ui"] = ui
	sys.modules["wx"] = wx
	sys.modules["logHandler"] = logHandler

	pkg = types.ModuleType("vt_coord_pkg")
	pkg.__path__ = []
	magPkg = types.ModuleType("vt_coord_pkg.magnifier")
	magPkg.__path__ = []
	nvdaCompat = types.ModuleType("vt_coord_pkg.nvdaCompat")
	secureDesktop = SimpleNamespace(post_secureDesktopStateChange=FakeEvent())
	nvdaCompat.secureDesktop = secureDesktop
	nvdaCompat.preHandleWindowMessage = FakeEvent()

	class WindowMessage:
		DISPLAY_CHANGE = 0x007E

	nvdaCompat.WindowMessage = WindowMessage
	nvdaCompat.magnification = FakeMagnification()
	globalCommands.magnification = nvdaCompat.magnification
	nvdaCompat.screenCurtainEnabled = lambda: False

	base = types.ModuleType("vt_coord_pkg.magnifier.base")
	base.MagnifierController = FakeMagnifierController
	magConfig = types.ModuleType("vt_coord_pkg.magnifier.config")
	errorHandling = types.ModuleType("vt_coord_pkg.magnifier.errorHandling")
	errorHandling.MagnifierStartError = FakeMagnifierStartError

	shared = types.ModuleType("vt_coord_pkg.shared")
	# Replace the placeholder with the real shared.py module.
	spec_shared = importlib.util.spec_from_file_location(
		"vt_coord_pkg.shared",
		ROOT / "addon/globalPlugins/nvdaVisualTools/shared.py",
	)
	shared = importlib.util.module_from_spec(spec_shared)
	sys.modules["addonHandler"] = addonHandler
	sys.modules["config"] = configModule
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		sys.modules["addonHandler"] = addonHandler
		sys.modules["config"] = configModule
		sys.modules["vt_coord_pkg"] = pkg
		sys.modules["vt_coord_pkg.nvdaCompat"] = nvdaCompat
		sys.modules["vt_coord_pkg.shared"] = shared
		sys.modules["vt_coord_pkg.magnifier"] = magPkg

		class RealSettings(FakeMagnifierSettings):
			def __init__(self):
				super().__init__(configModule, shared)

		base.MagnifierController = FakeMagnifierController
		magConfig.MagnifierSettings = RealSettings
		spec_shared.loader.exec_module(shared)
		pkg.shared = shared

		pkg.nvdaCompat = nvdaCompat
		magPkg.base = base
		magPkg.config = magConfig
		magPkg.errorHandling = errorHandling
		sys.modules["vt_coord_pkg.magnifier.base"] = base
		sys.modules["vt_coord_pkg.magnifier.config"] = magConfig
		sys.modules["vt_coord_pkg.magnifier.errorHandling"] = errorHandling

		spec = importlib.util.spec_from_file_location(
			"vt_coord_pkg.coordinator",
			ROOT / "addon/globalPlugins/nvdaVisualTools/coordinator.py",
		)
		module = importlib.util.module_from_spec(spec)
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
		for name in (
			"vt_coord_pkg.coordinator",
			"vt_coord_pkg.magnifier.base",
			"vt_coord_pkg.magnifier.config",
			"vt_coord_pkg.magnifier.errorHandling",
			"vt_coord_pkg.magnifier",
			"vt_coord_pkg.shared",
			"vt_coord_pkg.nvdaCompat",
			"vt_coord_pkg",
		):
			sys.modules.pop(name, None)

	vision = types.ModuleType("vision")
	vision.handler = FakeVisionHandler()
	return module, configModule, globalCommands, ui, wx, nvdaCompat, vision


(
	coordinatorModule,
	configModule,
	globalCommands,
	uiModule,
	wxModule,
	nvdaCompatModule,
	visionModule,
) = _load_coordinator()


def _base_config(
	addonMagnifier=False,
	addonHighlighter=False,
	builtinMagnifier=False,
	builtinHighlighter=False,
	coordinator=None,
):
	data = {
		"magnifier": {"enabled": builtinMagnifier},
		"vision": {
			"NVDAHighlighter": {"enabled": builtinHighlighter},
			"nvdaVisualToolsHighlighter": {"enabled": addonHighlighter},
		},
		"nvdaVisualTools": {
			"magnifier": {"enabled": addonMagnifier},
			"coordinator": dict(coordinator or {}),
		},
	}
	return data


class CoordinatorTestCase(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.oldVisionModule = sys.modules.get("vision")
		sys.modules["vision"] = visionModule
		configModule.pre_configSave = FakeEvent()
		configModule.post_configSave = FakeEvent()
		configModule.post_configProfileSwitch = FakeEvent()
		configModule.post_configReset = FakeEvent()
		globalCommands.toggleCalls.clear()
		uiModule.messages.clear()
		wxModule.timers.clear()
		visionModule.handler.reset()
		FakeMagnifierController.failStart = False
		FakeMagnifierController.failWithGeneric = False

	def tearDown(self):
		if self.oldVisionModule is None:
			sys.modules.pop("vision", None)
		else:
			sys.modules["vision"] = self.oldVisionModule
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _install_config(self, data):
		configModule.conf = FakeConf(data, configModule)
		visionModule.handler.conf = configModule.conf
		return configModule.conf


class StartupAndSuppressionTests(CoordinatorTestCase):
	def test_startup_takeover_snapshots_builtins_and_save_guard_preserves_them(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=True,
				addonHighlighter=True,
				builtinMagnifier=True,
				builtinHighlighter=True,
			),
		)
		visionModule.handler.reset(
			activeIds=["NVDAHighlighter", "nvdaVisualToolsHighlighter"],
			instances=["NVDAHighlighter", "nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()

		self.assertTrue(coordinator._suppressMagnifier)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIs(conf["magnifier"]["enabled"], False)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		coordinatorState = conf["nvdaVisualTools"]["coordinator"]
		self.assertIs(coordinatorState["builtInMagnifierSnapshot"], True)
		self.assertIs(coordinatorState["builtInHighlighterSnapshot"], True)
		self.assertIs(coordinatorState["suppressMagnifier"], True)
		self.assertIs(coordinatorState["suppressHighlighter"], True)
		# The save guard writes the original built-in values to disk, then keeps them
		# suppressed in memory.
		self.assertEqual(len(conf.savedSnapshots), 1)
		saved = conf.savedSnapshots[-1]
		self.assertIs(saved["magnifier"]["enabled"], True)
		self.assertIs(saved["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIs(conf["magnifier"]["enabled"], False)
		# Built-in highlighter was active and had to be terminated.
		self.assertIn(("terminate", "NVDAHighlighter", False), visionModule.handler.calls)
		# The built-in magnifier was active and was stopped via its command.
		self.assertEqual(globalCommands.toggleCalls, [None])

	def test_disabling_addon_magnifier_restores_snapshot_and_saves_enabled_value(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.postStartup()
		self.assertTrue(coordinator.magnifier.isActive)
		startCalls = coordinator.magnifier.startCalls

		globalCommands.toggleCalls.clear()
		coordinator.setMagnifierEnabled(False)

		self.assertFalse(coordinator.magnifier.isActive)
		self.assertEqual(coordinator.magnifier.stopCalls, [True])
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertEqual(globalCommands.toggleCalls, [None])
		self.assertEqual(coordinator.magnifier.startCalls, startCalls)
		# persisted snapshots must contain the restored built-in value, never disabled
		for saved in conf.savedSnapshots:
			self.assertIs(saved["magnifier"]["enabled"], True)
		self.assertIn("Visual Tools magnifier disabled", uiModule.messages)
		self.assertIs(
			conf.savedSnapshots[-1]["nvdaVisualTools"]["coordinator"]["suppressMagnifier"],
			False,
		)

	def test_save_guard_registered_before_builtin_stop_during_takeover(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		coordinator = coordinatorModule.Coordinator()
		original = globalCommands.commands.script_toggleMagnifier

		def togglingAndSaving(gesture):
			original(gesture)
			configModule.conf.save()

		globalCommands.commands.script_toggleMagnifier = togglingAndSaving
		try:
			coordinator.onPluginInit()
		finally:
			globalCommands.commands.script_toggleMagnifier = original
		self.assertTrue(conf.savedSnapshots)
		# The guard must already restore the original built-in value when the built-in
		# stop path happens to save during takeover.
		for saved in conf.savedSnapshots:
			self.assertIs(saved["magnifier"]["enabled"], True)

	def test_manual_builtin_reenable_is_suppressed_announced_once_and_remembered(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertFalse(nvdaCompatModule.magnification.effectActive)
		uiModule.messages.clear()
		globalCommands.toggleCalls.clear()

		# Simulate the user enabling the built-in magnifier while the add-on is active.
		conf["magnifier"]["enabled"] = True
		nvdaCompatModule.magnification.effectActive = True
		conf.save()
		self.assertIs(conf["magnifier"]["enabled"], False)
		self.assertFalse(nvdaCompatModule.magnification.effectActive)
		self.assertIs(coordinator._snapshotMagnifier, True)
		self.assertEqual(globalCommands.toggleCalls, [None])
		self.assertEqual(
			uiModule.messages.count(
				"Built-in magnifier disabled because Visual Tools magnifier is active.",
			),
			1,
		)

		# A second manual attempt is still suppressed but not announced again this session.
		conf["magnifier"]["enabled"] = True
		nvdaCompatModule.magnification.effectActive = True
		conf.save()
		self.assertIs(conf["magnifier"]["enabled"], False)
		self.assertEqual(
			uiModule.messages.count(
				"Built-in magnifier disabled because Visual Tools magnifier is active.",
			),
			1,
		)

		# Disabling the add-on now respects the latest built-in choice (enabled).
		coordinator.setMagnifierEnabled(False)
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertTrue(nvdaCompatModule.magnification.effectActive)

	def test_manual_builtin_reenable_persists_updated_snapshot_for_restart(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=False),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertIs(coordinator._snapshotMagnifier, False)
		# The user turns the built-in magnifier on while the add-on owns the session.
		conf["magnifier"]["enabled"] = True
		nvdaCompatModule.magnification.effectActive = True
		conf.save()
		self.assertIs(conf["magnifier"]["enabled"], False)
		self.assertIs(coordinator._snapshotMagnifier, True)
		savedState = conf.savedSnapshots[-1]["nvdaVisualTools"]["coordinator"]
		self.assertIs(savedState["builtInMagnifierSnapshot"], True)
		self.assertIs(savedState["suppressMagnifier"], True)
		self.assertIs(conf.savedSnapshots[-1]["magnifier"]["enabled"], True)

		# Disabling the add-on restores the user's latest built-in choice.
		coordinator.setMagnifierEnabled(False)
		self.assertIs(conf["magnifier"]["enabled"], True)

	def test_manual_highlighter_reenable_is_suppressed_and_persisted(self):
		conf = self._install_config(
			_base_config(addonHighlighter=True, builtinHighlighter=True),
		)
		visionModule.handler.reset()
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		uiModule.messages.clear()
		# User re-enables the built-in highlighter in NVDA settings during suppression.
		conf["vision"]["NVDAHighlighter"]["enabled"] = True
		visionModule.handler.activeIds.append("NVDAHighlighter")
		conf.save()
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		savedState = conf.savedSnapshots[-1]["nvdaVisualTools"]["coordinator"]
		self.assertIs(savedState["builtInHighlighterSnapshot"], True)
		self.assertEqual(
			uiModule.messages.count(
				"Built-in Visual Highlight disabled because Visual Tools highlighting is active.",
			),
			1,
		)

	def test_post_config_reset_hook_is_registered_and_unregistered(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		conf.save()
		self.assertIn(coordinator._onConfigReset, configModule.post_configReset.handlers)
		coordinator.onPluginTerminate()
		self.assertNotIn(coordinator._onConfigReset, configModule.post_configReset.handlers)

	def test_stale_snapshot_repair_preserves_builtin_if_snapshot_missing(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=False,
				builtinMagnifier=True,
				coordinator={"suppressMagnifier": True},
			),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(
			conf["nvdaVisualTools"]["coordinator"]["suppressMagnifier"],
			False,
		)

	def test_stale_snapshot_is_repaired_before_startup_takeover(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=False,
				addonHighlighter=False,
				builtinMagnifier=False,
				builtinHighlighter=False,
				coordinator={
					"suppressMagnifier": True,
					"builtInMagnifierSnapshot": True,
					"suppressHighlighter": True,
					"builtInHighlighterSnapshot": True,
				},
			),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		state = conf["nvdaVisualTools"]["coordinator"]
		self.assertIs(state["suppressMagnifier"], False)
		self.assertIs(state["suppressHighlighter"], False)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertEqual(len(conf.savedSnapshots), 1)
		self.assertIs(conf.savedSnapshots[0]["magnifier"]["enabled"], True)

	def test_start_failure_persists_only_static_message_and_restores_builtin(self):
		conf = self._install_config(_base_config(builtinMagnifier=True))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		FakeMagnifierController.failWithGeneric = True
		coordinator.setMagnifierEnabled(True)
		self.assertEqual(coordinator.settings.lastError, "The magnifier could not start.")
		self.assertNotIn("secret", coordinator.settings.lastError)
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertIn("The magnifier could not start.", uiModule.messages)

	def test_unexpected_stop_callback_restores_builtin_and_keeps_intent(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.postStartup()
		self.assertTrue(coordinator.magnifier.isActive)
		coordinator.settings.lastError = "The magnifier stopped because of repeated errors."
		globalCommands.toggleCalls.clear()

		coordinator.magnifier.simulateUnexpectedStop()

		self.assertFalse(coordinator.magnifier.isActive)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertTrue(coordinator.settings.enabled)
		self.assertEqual(globalCommands.toggleCalls, [None])
		self.assertEqual(
			coordinator.settings.lastError,
			"The magnifier stopped because of repeated errors.",
		)

	def test_successful_start_and_disable_clear_stale_last_error(self):
		conf = self._install_config(_base_config(builtinMagnifier=False))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.settings.lastError = "old error"
		coordinator.setMagnifierEnabled(True)
		self.assertTrue(coordinator.magnifier.isActive)
		self.assertEqual(coordinator.settings.lastError, "")

		coordinator.settings.lastError = "old error again"
		coordinator.setMagnifierEnabled(False)
		self.assertFalse(coordinator.magnifier.isActive)
		self.assertEqual(coordinator.settings.lastError, "")
		self.assertIs(conf["magnifier"]["enabled"], False)

	def test_post_startup_starts_configured_magnifier_and_schedules_check(self):
		conf = self._install_config(_base_config(addonMagnifier=True))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.postStartup()
		self.assertTrue(coordinator.magnifier.isActive)
		self.assertEqual(coordinator.magnifier.startCalls, 1)
		self.assertEqual(len(wxModule.timers), 1)
		self.assertEqual(wxModule.timers[0].delay, 1500)

	def test_plugin_terminate_restores_builtins(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, addonHighlighter=True, builtinMagnifier=True, builtinHighlighter=True),
		)
		visionModule.handler.reset(
			activeIds=["NVDAHighlighter", "nvdaVisualToolsHighlighter"],
			instances=["NVDAHighlighter", "nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.onPluginTerminate()
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		# Terminating through VisionHandler disables a provider in config as a side effect;
		# shutdown must not erase the user's add-on highlighter setting.
		self.assertIs(conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"], True)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertEqual(coordinator.magnifier.shutdownCalls, 1)
		# save guard unregistered
		self.assertNotIn(coordinator._onPreSave, configModule.pre_configSave.handlers)

	def test_shutdown_for_removal_does_not_wait_for_renderer(self):
		self._install_config(_base_config())
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()

		class FakeRenderService:
			def __init__(self):
				self.shutdownCalls = 0

			def shutdown(self):
				self.shutdownCalls += 1

			def waitForShutdown(self, timeout=None):
				raise AssertionError("must not block NVDA's main thread")

		fakeRender = FakeRenderService()
		coordinator.renderService = fakeRender
		self.assertTrue(coordinator.shutdownForRemoval())
		self.assertEqual(fakeRender.shutdownCalls, 1)

	def test_restore_builtin_magnifier_skips_start_while_screen_curtain_active(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		nvdaCompatModule.screenCurtainEnabled = lambda: True
		try:
			coordinator = coordinatorModule.Coordinator()
			coordinator.onPluginInit()
			coordinator.postStartup()
			self.assertTrue(coordinator.magnifier.isActive)
			globalCommands.toggleCalls.clear()
			coordinator.setMagnifierEnabled(False)
		finally:
			nvdaCompatModule.screenCurtainEnabled = lambda: False
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertFalse(coordinator._suppressMagnifier)
		# The built-in cannot start while the curtain owns the shared API.
		self.assertEqual(globalCommands.toggleCalls, [])
		self.assertTrue(coordinator._deferredBuiltInMagnifierStart)
		# Once the curtain clears, the deferred built-in restore starts it exactly once.
		nvdaCompatModule.magnification.effectActive = False
		coordinator._onCurtainCleared()
		self.assertFalse(coordinator._deferredBuiltInMagnifierStart)
		self.assertEqual(globalCommands.toggleCalls, [None])
		self.assertTrue(coordinator._builtInMagnificationActive())


class ProfileSwitchTests(CoordinatorTestCase):
	def test_profile_switch_keeps_per_profile_snapshots(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, builtinMagnifier=True),
		)
		profileA = object()
		profileB = object()
		conf.profiles = [profileA]
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertTrue(coordinator._suppressMagnifier)
		self.assertTrue(coordinator._snapshotMagnifier)

		# Switch to profile B where the add-on is enabled but the built-in is originally off.
		conf.profiles = [profileA, profileB]
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = True
		conf["magnifier"]["enabled"] = False
		# In a real config each profile has its own coordinator section; profile B has
		# never suppressed the built-in.
		conf["nvdaVisualTools"]["coordinator"]["suppressMagnifier"] = False
		coordinator._onProfileSwitch(None)
		self.assertTrue(coordinator._suppressMagnifier)
		self.assertIs(coordinator._snapshotMagnifier, False)
		self.assertIs(conf["magnifier"]["enabled"], False)

		# Disabling the add-on in profile B restores B's original False, not A's snapshot.
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = False
		coordinator._onProfileSwitch(None)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertIs(conf["magnifier"]["enabled"], False)

		# Switch back to profile A (add-on still enabled there): A's snapshot True is reused.
		conf.profiles = [profileA]
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = True
		conf["magnifier"]["enabled"] = False
		coordinator._onProfileSwitch(None)
		self.assertTrue(coordinator._suppressMagnifier)
		self.assertIs(coordinator._snapshotMagnifier, True)
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = False
		coordinator._onProfileSwitch(None)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertIs(conf["magnifier"]["enabled"], True)

	def test_profile_switch_refreshes_an_already_active_addon_highlighter(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=False,
				addonHighlighter=True,
				builtinMagnifier=False,
				builtinHighlighter=False,
			),
		)
		profileA = object()
		profileB = object()
		conf.profiles = [profileA, profileB]
		visionModule.handler.reset(
			activeIds=["nvdaVisualToolsHighlighter"],
			instances=["nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		visionModule.handler.refreshCalls.clear()
		coordinator._onProfileSwitch(None)
		self.assertIn("nvdaVisualToolsHighlighter", visionModule.handler.refreshCalls)

	def test_profile_switch_restores_persisted_snapshot_when_session_memory_is_empty(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=False,
				addonHighlighter=False,
				builtinMagnifier=False,
				builtinHighlighter=False,
			),
		)
		profileA = object()
		profileB = object()
		conf.profiles = [profileA]
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		# Simulate switching to profile B that was suppressed in an earlier NVDA session:
		# its config still has the original snapshot (True) and suppression flags.
		conf.profiles = [profileA, profileB]
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = True
		conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = True
		conf["magnifier"]["enabled"] = False
		conf["vision"]["NVDAHighlighter"]["enabled"] = False
		conf["nvdaVisualTools"]["coordinator"].update(
			{
				"suppressMagnifier": True,
				"builtInMagnifierSnapshot": True,
				"suppressHighlighter": True,
				"builtInHighlighterSnapshot": True,
			},
		)
		coordinator._onProfileSwitch(None)
		self.assertTrue(coordinator._suppressMagnifier)
		self.assertIs(coordinator._snapshotMagnifier, True)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIs(coordinator._snapshotHighlighter, True)

	def test_profile_switch_activates_and_restores_both_features(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=False,
				addonHighlighter=False,
				builtinMagnifier=True,
				builtinHighlighter=True,
			),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)
		# Simulate the built-in highlighter already running before the profile switch.
		visionModule.handler.reset(
			activeIds=["NVDAHighlighter"],
			instances=["NVDAHighlighter"],
		)

		# Profile switches to one where both add-on features are enabled.
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = True
		conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = True
		conf["magnifier"]["enabled"] = True
		conf["vision"]["NVDAHighlighter"]["enabled"] = True
		coordinator._onProfileSwitch({})

		self.assertTrue(coordinator._suppressMagnifier)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertTrue(coordinator.magnifier.isActive)
		self.assertIs(conf["magnifier"]["enabled"], False)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		state = conf["nvdaVisualTools"]["coordinator"]
		self.assertIs(state["builtInMagnifierSnapshot"], True)
		self.assertIs(state["builtInHighlighterSnapshot"], True)

		# Profile switches back to one where both add-on features are disabled.
		conf["nvdaVisualTools"]["magnifier"]["enabled"] = False
		conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = False
		globalCommands.toggleCalls.clear()
		coordinator._onProfileSwitch({})

		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertFalse(coordinator.magnifier.isActive)
		self.assertEqual(coordinator.magnifier.stopCalls, [False])
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		# The built-in highlighter was terminated when the add-on took over; its config
		# value is restored for the vision handler to reinitialize after the profile switch.
		self.assertIn(("terminate", "NVDAHighlighter", False), visionModule.handler.calls)


class HighlighterRuntimeTests(CoordinatorTestCase):
	def test_runtime_enable_disable_preserves_exclusive_gdiplus_order(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)

		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertIn("nvdaVisualToolsHighlighter", visionModule.handler.activeIds)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		# The saved snapshot kept the user's original built-in choice.
		saved = conf.savedSnapshots[-1]
		self.assertIs(saved["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)

		# Disabling terminates the add-on provider before the built-in is initialized.
		visionModule.handler.calls.clear()
		self.assertTrue(coordinator.setHighlighterEnabled(False, control))
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		calls = visionModule.handler.calls
		addonTerminate = calls.index(("terminate", "nvdaVisualToolsHighlighter", False))
		builtinInitialize = calls.index(("initialize", "NVDAHighlighter"))
		self.assertLess(addonTerminate, builtinInitialize)
		self.assertNotIn("nvdaVisualToolsHighlighter", visionModule.handler.activeIds)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIs(conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"], False)

	def test_runtime_start_failure_restores_builtin(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule, failStart=True)
		self.assertFalse(coordinator.setHighlighterEnabled(True, control))
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIn(
			"Visual Tools highlighting could not start; built-in Visual Highlight restored.",
			uiModule.messages,
		)

	def test_restore_builtin_features_escape_hatch(self):
		conf = self._install_config(
			_base_config(
				addonMagnifier=True,
				addonHighlighter=True,
				builtinMagnifier=True,
				builtinHighlighter=True,
			),
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.postStartup()
		coordinator.restoreBuiltInFeatures()
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertFalse(conf["nvdaVisualTools"]["magnifier"]["enabled"])
		self.assertIs(conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"], False)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)

	def test_runtime_disable_defers_builtin_until_provider_shutdown_completes(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		providerInstance = SimpleNamespace(
			providerId="nvdaVisualToolsHighlighter",
			refreshSettings=lambda: None,
			isShutdownComplete=False,
		)
		visionModule.handler.instances["nvdaVisualToolsHighlighter"] = providerInstance
		wxModule.timers.clear()
		visionModule.handler.calls.clear()

		self.assertTrue(coordinator.setHighlighterEnabled(False, control))
		# Built-in must not be initialized while the add-on window thread still holds GDI+.
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertTrue(wxModule.timers)
		providerInstance.isShutdownComplete = True
		wxModule.timers[-1].callback()
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIn(("initialize", "NVDAHighlighter"), visionModule.handler.calls)
		self.assertFalse(coordinator._suppressHighlighter)

	def test_runtime_enable_schedules_async_thread_failure_check(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		wxModule.timers.clear()
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		self.assertTrue(wxModule.timers)
		self.assertEqual(wxModule.timers[-1].delay, 1500)
		# The provider returned from startProvider, but its paint thread failed later.
		visionModule.handler.instances["nvdaVisualToolsHighlighter"].startupFailed = True
		wxModule.timers[-1].callback()
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIn(
			"Visual Tools highlighting could not start; built-in Visual Highlight restored.",
			uiModule.messages,
		)

	def test_runtime_enable_cancels_pending_deferred_builtin_restore(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		providerInstance = SimpleNamespace(
			providerId="nvdaVisualToolsHighlighter",
			refreshSettings=lambda: None,
			isShutdownComplete=False,
		)
		visionModule.handler.instances["nvdaVisualToolsHighlighter"] = providerInstance
		wxModule.timers.clear()
		visionModule.handler.calls.clear()
		self.assertTrue(coordinator.setHighlighterEnabled(False, control))
		pendingCallback = wxModule.timers[-1].callback
		# Re-enable the add-on highlighter before the old thread signals shutdown completion.
		providerInstance.isShutdownComplete = True
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		pendingCallback()
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIn("nvdaVisualToolsHighlighter", visionModule.handler.activeIds)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)


class BuiltInStateAndExclusivityTests(CoordinatorTestCase):
	def test_builtin_magnifier_state_reflects_config_api_and_snapshot(self):
		conf = self._install_config(_base_config(builtinMagnifier=True))
		coordinator = coordinatorModule.Coordinator()
		self.assertTrue(coordinator.isBuiltInMagnifierActive())

		# Snapshot case: the add-on magnifier suppressed an off built-in (snapshot False).
		conf = self._install_config(_base_config(addonMagnifier=True, builtinMagnifier=False))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertTrue(coordinator._suppressMagnifier)
		self.assertFalse(coordinator.isBuiltInMagnifierActive())

		# Built-in API activity counts only while the add-on magnifier and Screen Curtain do not own it.
		conf = self._install_config(_base_config(builtinMagnifier=False))
		nvdaCompatModule.magnification.effectActive = False
		coordinator = coordinatorModule.Coordinator()
		self.assertFalse(coordinator.isBuiltInMagnifierActive())
		nvdaCompatModule.magnification.effectActive = True
		self.assertTrue(coordinator.isBuiltInMagnifierActive())
		coordinator.magnifier.isActive = True
		self.assertFalse(coordinator.isBuiltInMagnifierActive())

	def test_builtin_state_probe_failure_fails_closed(self):
		self._install_config(_base_config())
		coordinator = coordinatorModule.Coordinator()

		def broken():
			raise RuntimeError("synthetic probe failure")

		coordinator._builtInMagnifierEnabled = broken
		coordinator._builtInHighlighterEnabled = broken
		# Unknown built-in state must look active so the settings panel asks before dismissing it.
		self.assertTrue(coordinator.isBuiltInMagnifierActive())
		self.assertTrue(coordinator.isBuiltInHighlighterActive())

	def test_builtin_highlighter_provider_probe_failure_fails_closed(self):
		self._install_config(_base_config(builtinHighlighter=False))
		coordinator = coordinatorModule.Coordinator()
		original = visionModule.handler.getActiveProviderInfos

		def broken():
			raise RuntimeError("synthetic provider lookup failure")

		visionModule.handler.getActiveProviderInfos = broken
		try:
			self.assertTrue(coordinator.isBuiltInHighlighterActive())
		finally:
			visionModule.handler.getActiveProviderInfos = original

	def test_builtin_highlighter_state_reflects_config_provider_and_snapshot(self):
		conf = self._install_config(_base_config(builtinHighlighter=True))
		coordinator = coordinatorModule.Coordinator()
		self.assertTrue(coordinator.isBuiltInHighlighterActive())

		conf = self._install_config(_base_config(builtinHighlighter=False))
		coordinator = coordinatorModule.Coordinator()
		self.assertFalse(coordinator.isBuiltInHighlighterActive())
		visionModule.handler.activeIds.append("NVDAHighlighter")
		self.assertTrue(coordinator.isBuiltInHighlighterActive())

		# While the add-on highlighter suppresses the built-in, the snapshot is authoritative.
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertTrue(coordinator.isBuiltInHighlighterActive())

	def test_startup_check_arms_recurring_exclusivity_guard(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		self.assertFalse([t for t in wxModule.timers if t.delay == 2000])
		# The 1.5 s startup check confirms the add-on provider runs and arms the guard.
		timers = [t for t in wxModule.timers if t.delay == 1500]
		self.assertEqual(len(timers), 1)
		timers[0].callback()
		guards = [t for t in wxModule.timers if t.delay == 2000 and not t.stopped]
		self.assertEqual(len(guards), 1)

	def test_exclusivity_guard_stops_builtin_started_while_addon_active(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		control = _FakeProviderControl(visionModule)
		self.assertTrue(coordinator.setHighlighterEnabled(True, control))
		startCheck = next(t for t in wxModule.timers if t.delay == 1500)
		startCheck.callback()
		guard = next(t for t in wxModule.timers if t.delay == 2000 and not t.stopped)

		# NVDA's Vision settings dialog starts the built-in provider immediately on checkbox
		# toggle, before the configuration is saved (initializeProvider enables it in config).
		conf["vision"]["NVDAHighlighter"]["enabled"] = True
		visionModule.handler.activeIds.append("NVDAHighlighter")
		visionModule.handler.instances["NVDAHighlighter"] = SimpleNamespace(
			providerId="NVDAHighlighter",
		)
		uiModule.messages.clear()
		visionModule.handler.calls.clear()
		guard.callback()

		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIn("nvdaVisualToolsHighlighter", visionModule.handler.activeIds)
		self.assertIn(("terminate", "NVDAHighlighter", False), visionModule.handler.calls)
		self.assertIn(
			"Built-in Visual Highlight disabled because Visual Tools highlighting is active.",
			uiModule.messages,
		)
		# The user's manual built-in re-enable is remembered as the new snapshot.
		self.assertIs(coordinator._snapshotHighlighter, True)
		self.assertIs(conf.savedSnapshots[-1]["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		# The guard re-arms itself while suppression continues.
		rearmed = [t for t in wxModule.timers if t.delay == 2000 and not t.stopped and t is not guard]
		self.assertEqual(len(rearmed), 1)
		self.assertIsNot(rearmed[0], guard)

		# Disabling the add-on highlighter stops the guard and restores the built-in.
		self.assertTrue(coordinator.setHighlighterEnabled(False, control))
		self.assertTrue(rearmed[0].stopped)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)

	def test_exclusivity_guard_stops_after_plugin_terminate(self):
		conf = self._install_config(
			_base_config(addonHighlighter=True, builtinHighlighter=True),
		)
		visionModule.handler.reset(
			activeIds=["nvdaVisualToolsHighlighter"],
			instances=["nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator._scheduleHighlighterExclusivityCheck()
		self.assertIsNotNone(coordinator._highlighterExclusivityTimer)
		coordinator.onPluginTerminate()
		self.assertTrue(coordinator._highlighterExclusivityTimer is None)

class RenderLeaseSuppressionTests(CoordinatorTestCase):
	@staticmethod
	def _lease(reason):
		return SimpleNamespace(reason=reason)

	def test_reading_lease_suppresses_builtin_and_last_release_restores_it(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		fakeRender = SimpleNamespace(hasOutstandingLeases=True)
		coordinator.renderService = fakeRender
		lease = self._lease("reading")
		visionModule.handler.calls.clear()
		coordinator.onRenderLeaseAcquired(lease)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertTrue(coordinator._snapshotHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertIn(("terminate", "NVDAHighlighter", False), visionModule.handler.calls)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)

		# Another reason still owns a lease: releasing the reading lease must not restore.
		coordinator.onRenderLeaseReleased(lease)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)

		# Last lease released: the built-in is restored after the renderer is drained.
		fakeRender.hasOutstandingLeases = False
		coordinator.onRenderLeaseReleased(lease)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)

	def test_provider_restore_while_reading_active_defers_until_reading_release(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		fakeRender = SimpleNamespace(hasOutstandingLeases=True)
		coordinator.renderService = fakeRender
		lease = self._lease("reading")
		coordinator.onRenderLeaseAcquired(lease)
		# The object feature is disabled while reading still holds its reading lease.
		coordinator._restoreBuiltInHighlighter(start=True, persist=True)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertTrue(coordinator._highlighterRestorePending)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)

		fakeRender.hasOutstandingLeases = False
		coordinator.onRenderLeaseReleased(lease)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertTrue(conf["vision"]["NVDAHighlighter"]["enabled"])
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)

	def test_profile_switch_defers_builtin_until_outstanding_render_lease_drains(self):
		conf = self._install_config(
			_base_config(addonHighlighter=False, builtinHighlighter=True),
		)
		visionModule.handler.reset(activeIds=["NVDAHighlighter"], instances=["NVDAHighlighter"])
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		fakeRender = SimpleNamespace(hasOutstandingLeases=True)
		coordinator.renderService = fakeRender
		lease = self._lease("reading")
		coordinator.onRenderLeaseAcquired(lease)
		wxModule.timers.clear()
		coordinator._onProfileSwitch(None)
		self.assertTrue(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertNotIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertTrue(wxModule.timers)
		fakeRender.hasOutstandingLeases = False
		wxModule.timers[-1].callback()
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)

	def test_secure_desktop_and_display_change_hooks(self):
		self._install_config(_base_config(addonMagnifier=True, addonHighlighter=True))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.postStartup()
		# Register a fake highlighter provider instance so suspend/resume are forwarded.
		records = []
		instance = SimpleNamespace(
			suspend=lambda: records.append("suspend"),
			resume=lambda: records.append("resume"),
		)
		visionModule.handler.instances["nvdaVisualToolsHighlighter"] = instance
		instance.suspend = lambda: records.append("suspend")
		instance.resume = lambda: records.append("resume")
		coordinator._onSecureDesktop(True)
		coordinator._onSecureDesktop(False)
		self.assertEqual(coordinator.magnifier.paused, 1)
		self.assertEqual(coordinator.magnifier.resumed, 1)
		self.assertEqual(records, ["suspend", "resume"])
		coordinator._onWindowMessage(nvdaCompatModule.WindowMessage.DISPLAY_CHANGE, 0, 0)
		self.assertEqual(coordinator.magnifier.refreshedDisplay, 1)


class TrackingEventTests(CoordinatorTestCase):
	def _coordinator(self, **config):
		conf = self._install_config(_base_config(**config))
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		return coordinator

	def test_tracking_event_marks_source_when_magnifier_active(self):
		coordinator = self._coordinator(addonMagnifier=True)
		coordinator.magnifier.isActive = True
		marked = []
		coordinator.magnifier.markTrackingSourceChanged = lambda source: marked.append(source)
		coordinator.onTrackingEvent("review")
		self.assertEqual(marked, ["review"])

	def test_tracking_event_ignored_when_magnifier_inactive(self):
		coordinator = self._coordinator(addonMagnifier=True)
		coordinator.magnifier.isActive = False
		marked = []
		coordinator.magnifier.markTrackingSourceChanged = lambda source: marked.append(source)
		coordinator.onTrackingEvent("focus")
		self.assertEqual(marked, [])

	def test_register_tracking_events_subscribes_to_vision_extension_points(self):
		points = SimpleNamespace(
			post_caretMove=FakeEvent(),
			post_focusChange=FakeEvent(),
			post_foregroundChange=FakeEvent(),
			post_reviewMove=FakeEvent(),
			post_browseModeMove=FakeEvent(),
			post_mathNavigation=FakeEvent(),
		)
		visionModule.handler.extensionPoints = points
		try:
			coordinator = self._coordinator(addonMagnifier=True)
			coordinator._registerTrackingEvents()
			self.assertTrue(coordinator._trackingEventsRegistered)
			for name in (
				"post_caretMove",
				"post_focusChange",
				"post_foregroundChange",
				"post_reviewMove",
				"post_browseModeMove",
			):
				self.assertEqual(len(getattr(points, name).handlers), 1, name)
			# Math navigation is a highlighter-only event; the magnifier does not follow it.
			self.assertEqual(len(points.post_mathNavigation.handlers), 0)
			# A review-move notification reaches the magnifier tracker with the event's
			# own arguments tolerated.
			coordinator.magnifier.isActive = True
			marked = []
			coordinator.magnifier.markTrackingSourceChanged = lambda source: marked.append(source)
			points.post_reviewMove.notify(context=3)
			self.assertEqual(marked, ["review"])
			# A repeat registration is a no-op and unregister removes every handler.
			coordinator._registerTrackingEvents()
			self.assertEqual(len(points.post_reviewMove.handlers), 1)
			coordinator._unregisterTrackingEvents()
			self.assertFalse(coordinator._trackingEventsRegistered)
			self.assertEqual(len(points.post_reviewMove.handlers), 0)
		finally:
			del visionModule.handler.extensionPoints

	def test_register_tracking_events_without_vision_points_is_skipped(self):
		coordinator = self._coordinator(addonMagnifier=True)
		coordinator._registerTrackingEvents()
		self.assertFalse(coordinator._trackingEventsRegistered)
		self.assertEqual(coordinator._trackingEventHandlers, [])


class HighlighterFaultTests(CoordinatorTestCase):
	def test_render_fault_restores_builtin_and_announces(self):
		conf = self._install_config(
			_base_config(addonHighlighter=True, builtinHighlighter=True),
		)
		visionModule.handler.reset(
			activeIds=["nvdaVisualToolsHighlighter"],
			instances=["nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		visionModule.handler.calls.clear()

		coordinator.onHighlighterRenderFault()

		self.assertIn(("terminate", "nvdaVisualToolsHighlighter", False), visionModule.handler.calls)
		self.assertNotIn("nvdaVisualToolsHighlighter", visionModule.handler.activeIds)
		self.assertIn("NVDAHighlighter", visionModule.handler.activeIds)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertIn(
			"Visual Tools highlighting stopped because of a rendering error; "
			"built-in Visual Highlight restored.",
			uiModule.messages,
		)


	def test_plugin_terminate_after_removal_shutdown_is_a_no_op(self):
		conf = self._install_config(
			_base_config(addonMagnifier=True, addonHighlighter=True, builtinMagnifier=True),
		)
		visionModule.handler.reset(
			activeIds=["nvdaVisualToolsHighlighter"],
			instances=["nvdaVisualToolsHighlighter"],
		)
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		self.assertTrue(coordinator.shutdownForRemoval())
		shutdownCalls = coordinator.magnifier.shutdownCalls
		visionModule.handler.calls.clear()
		toggleCalls = list(globalCommands.toggleCalls)

		# A later plugin termination must not re-run the restore: installTasks already
		# restored built-ins and removed the config section.
		coordinator.onPluginTerminate()

		self.assertEqual(coordinator.magnifier.shutdownCalls, shutdownCalls)
		self.assertEqual(visionModule.handler.calls, [])
		self.assertEqual(globalCommands.toggleCalls, toggleCalls)


if __name__ == "__main__":
	unittest.main()
