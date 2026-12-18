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


class FakeMagnifierController:
	failStart = False
	failWithGeneric = False

	def __init__(self, settings):
		self.settings = settings
		self.isActive = False
		self.startCalls = 0
		self.stopCalls = []
		self.paused = 0
		self.resumed = 0
		self.detectCalls = 0
		self.appliedSettings = 0
		self.refreshedDisplay = 0

	def start(self):
		self.startCalls += 1
		if type(self).failStart:
			from vt_coord_error import MagnifierStartError  # replaced below at load time

			raise MagnifierStartError("cannot start")
		if type(self).failWithGeneric:
			raise RuntimeError("raw exception with C:\\secret\\path")
		self.isActive = True

	def stop(self, persist=True):
		self.stopCalls.append(persist)
		self.isActive = False
		if persist:
			self.settings.enabled = False
			self.settings.save()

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
		self.reset()

	def reset(self, activeIds=(), instances=()):
		self.activeIds = list(activeIds)
		self.instances = {
			providerId: SimpleNamespace(providerId=providerId, refreshSettings=lambda: None)
			for providerId in instances
		}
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

	def initializeProvider(self, info):
		providerId = info.providerId
		self.calls.append(("initialize", providerId))
		if providerId not in self.activeIds:
			self.activeIds.append(providerId)
		self.instances[providerId] = SimpleNamespace(
			providerId=providerId,
			refreshSettings=lambda: None,
		)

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
	configModule.conf = FakeConf({}, configModule)

	globalCommands = types.ModuleType("globalCommands")
	globalCommands.toggleCalls = []

	class FakeCommands:
		def script_toggleMagnifier(self, gesture):
			globalCommands.toggleCalls.append(gesture)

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
	nvdaCompat.screenCurtainEnabled = lambda: False

	class MagnifierStartError(Exception):
		def __init__(self, message):
			super().__init__(message)
			self.message = message

	# The lazy import inside FakeMagnifierController.start is replaced by the real
	# exception class once loaded; keep a module-level hook instead.
	pkg.__dict__["_MagnifierStartError"] = MagnifierStartError

	base = types.ModuleType("vt_coord_pkg.magnifier.base")
	base.MagnifierController = FakeMagnifierController
	magConfig = types.ModuleType("vt_coord_pkg.magnifier.config")
	errorHandling = types.ModuleType("vt_coord_pkg.magnifier.errorHandling")
	errorHandling.MagnifierStartError = MagnifierStartError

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

		# Make the error class imported lazily by the test controller point at the real one.
		errorModule = types.ModuleType("vt_coord_error")
		errorModule.MagnifierStartError = MagnifierStartError
		sys.modules["vt_coord_error"] = errorModule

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
			"vt_coord_error",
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
		coordinator = coordinatorModule.Coordinator()
		coordinator.onPluginInit()
		coordinator.onPluginTerminate()
		self.assertIs(conf["magnifier"]["enabled"], True)
		self.assertIs(conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertFalse(coordinator._suppressMagnifier)
		self.assertFalse(coordinator._suppressHighlighter)
		self.assertEqual(coordinator.magnifier.stopCalls, [False])
		# save guard unregistered
		self.assertNotIn(coordinator._onPreSave, configModule.pre_configSave.handlers)


class ProfileSwitchTests(CoordinatorTestCase):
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


if __name__ == "__main__":
	unittest.main()
