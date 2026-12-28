# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for uninstall restoration, using lightweight NVDA module stubs."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_install_tasks(config):
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	logHandler = types.ModuleType("logHandler")
	logHandler.log = types.SimpleNamespace(
		info=lambda *args, **kwargs: None,
		error=lambda *args, **kwargs: None,
		warning=lambda *args, **kwargs: None,
		debugWarning=lambda *args, **kwargs: None,
	)
	saved = {}
	for name, module in (
		("addonHandler", addonHandler),
		("config", config),
		("logHandler", logHandler),
	):
		saved[name] = sys.modules.get(name)
		sys.modules[name] = module
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_install_tasks",
			ROOT / "addon/installTasks.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module
	finally:
		for name, module in saved.items():
			if module is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = module


def _config():
	config = types.ModuleType("config")
	config.conf = {
		"magnifier": {"enabled": True},
		"vision": {"NVDAHighlighter": {"enabled": True}},
		"nvdaVisualTools": {
			"coordinator": {
				"suppressMagnifier": True,
				"suppressHighlighter": False,
				"builtInMagnifierSnapshot": True,
				"builtInHighlighterSnapshot": False,
			},
		},
	}
	config.conf["save"] = lambda: None
	# A dict subclass is closer to ConfigObj and supports pop/save.
	config.conf = type("Conf", (dict,), {"save": lambda self: None})(config.conf)
	return config


class _Profile(dict):
	name = "profile"


class _ConfigManagerLike:
	"""Mimic NVDA's ConfigManager: get/set/contains, but no pop or __delitem__."""

	def __init__(self, sections):
		self.profiles = [_Profile(sections)]
		self.spec = {"nvdaVisualTools": {}}
		self.rootSection = types.SimpleNamespace(_cache={"nvdaVisualTools": object()})
		self._dirtyProfiles = set()
		self.saved = 0

	def get(self, key, default=None):
		return self.profiles[0].get(key, default)

	def __getitem__(self, key):
		return self.profiles[0][key]

	def __setitem__(self, key, value):
		self.profiles[0][key] = value

	def __contains__(self, key):
		return key in self.profiles[0]

	def save(self):
		self.saved += 1


class UninstallTests(unittest.TestCase):
	def test_live_coordinator_shutdown_for_removal_runs_before_config_restore(self):
		config = _config()
		config.conf["magnifier"]["enabled"] = False
		tasks = _load_install_tasks(config)
		calls = []
		shared = types.ModuleType("shared")
		shared.getCoordinator = lambda: types.SimpleNamespace(
			shutdownForRemoval=lambda: calls.append(("shutdown", config.conf["magnifier"]["enabled"])),
		)
		pkg = types.ModuleType("globalPlugins")
		pkg.__path__ = []
		addonPkg = types.ModuleType("globalPlugins.nvdaVisualTools")
		addonPkg.__path__ = []
		addonPkg.shared = shared
		pkg.nvdaVisualTools = addonPkg
		saved = {name: sys.modules.get(name) for name in ("globalPlugins", "globalPlugins.nvdaVisualTools")}
		sys.modules["globalPlugins"] = pkg
		sys.modules["globalPlugins.nvdaVisualTools"] = addonPkg
		try:
			tasks.onUninstall()
		finally:
			for name, old in saved.items():
				if old is None:
					sys.modules.pop(name, None)
				else:
					sys.modules[name] = old
		self.assertEqual(calls, [("shutdown", False)])
		self.assertIs(config.conf["magnifier"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", config.conf)

	def test_only_suppressed_feature_is_restored(self):
		config = _config()
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(config.conf["magnifier"]["enabled"], True)
		self.assertIs(config.conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", config.conf)

	def test_only_suppressed_highlighter_does_not_disable_magnifier(self):
		config = _config()
		config.conf["magnifier"]["enabled"] = True
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
		coordinator = config.conf["nvdaVisualTools"]["coordinator"]
		coordinator["suppressMagnifier"] = False
		coordinator["suppressHighlighter"] = True
		coordinator["builtInMagnifierSnapshot"] = False
		coordinator["builtInHighlighterSnapshot"] = False
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(config.conf["magnifier"]["enabled"], True)
		self.assertIs(config.conf["vision"]["NVDAHighlighter"]["enabled"], False)
		self.assertNotIn("nvdaVisualTools", config.conf)

	def test_legacy_single_flag_still_restores(self):
		config = _config()
		coordinator = config.conf["nvdaVisualTools"]["coordinator"]
		del coordinator["suppressMagnifier"]
		del coordinator["suppressHighlighter"]
		coordinator["suppressBuiltIn"] = True
		coordinator["builtInHighlighterSnapshot"] = True
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(config.conf["magnifier"]["enabled"], True)
		self.assertIs(config.conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", config.conf)

	def test_missing_addon_section_is_safe(self):
		config = _config()
		del config.conf["nvdaVisualTools"]
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(config.conf["magnifier"]["enabled"], True)

	def test_configmanager_without_pop_is_cleared(self):
		config = types.ModuleType("config")
		config.conf = _ConfigManagerLike(
			{
				"magnifier": {"enabled": True},
				"vision": {"NVDAHighlighter": {"enabled": True}},
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"suppressHighlighter": False,
						"builtInMagnifierSnapshot": False,
						"builtInHighlighterSnapshot": False,
					},
				},
			},
		)
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertNotIn("nvdaVisualTools", config.conf)
		self.assertNotIn("nvdaVisualTools", config.conf.spec)
		self.assertNotIn("nvdaVisualTools", config.conf.rootSection._cache)
		self.assertGreaterEqual(config.conf.saved, 1)

	def test_active_profile_is_marked_dirty_when_removed(self):
		class NamedProfile(dict):
			def __init__(self, data, name):
				super().__init__(data)
				self.name = name

		config = types.ModuleType("config")
		manager = _ConfigManagerLike(
			{
				"magnifier": {"enabled": True},
				"vision": {"NVDAHighlighter": {"enabled": True}},
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"suppressHighlighter": False,
						"builtInMagnifierSnapshot": True,
						"builtInHighlighterSnapshot": False,
					},
				},
			},
		)
		activeProfile = NamedProfile(
			{
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"suppressHighlighter": False,
						"builtInMagnifierSnapshot": True,
						"builtInHighlighterSnapshot": False,
					},
				},
			},
			"work",
		)
		manager.profiles = [manager.profiles[0], activeProfile]
		config.conf = manager
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertNotIn("nvdaVisualTools", manager.profiles[0])
		self.assertNotIn("nvdaVisualTools", activeProfile)
		self.assertIn("work", manager._dirtyProfiles)
		self.assertNotIn("nvdaVisualTools", manager.spec)
		self.assertNotIn("nvdaVisualTools", manager.rootSection._cache)
		self.assertGreaterEqual(manager.saved, 1)

	def test_non_active_profile_is_restored_before_section_removal(self):
		class NamedProfile(dict):
			def __init__(self, data, name):
				super().__init__(data)
				self.name = name

		config = types.ModuleType("config")
		manager = _ConfigManagerLike(
			{
				"magnifier": {"enabled": True},
				"vision": {"NVDAHighlighter": {"enabled": True}},
			},
		)
		# In memory a previously active profile can still hold the suppressed (False)
		# built-in values after the coordinator's post-save guard ran.
		workProfile = NamedProfile(
			{
				"magnifier": {"enabled": False},
				"vision": {"NVDAHighlighter": {"enabled": False}},
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"suppressHighlighter": True,
						"builtInMagnifierSnapshot": True,
						"builtInHighlighterSnapshot": True,
					},
				},
			},
			"work",
		)
		manager.profiles = [manager.profiles[0], workProfile]
		config.conf = manager
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(workProfile["magnifier"]["enabled"], True)
		self.assertIs(workProfile["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", workProfile)
		self.assertIn("work", manager._dirtyProfiles)
		self.assertGreaterEqual(manager.saved, 1)

	def test_missing_snapshot_preserves_current_builtin_values(self):
		config = _config()
		coordinator = config.conf["nvdaVisualTools"]["coordinator"]
		del coordinator["builtInMagnifierSnapshot"]
		del coordinator["builtInHighlighterSnapshot"]
		coordinator["suppressHighlighter"] = True
		config.conf["magnifier"]["enabled"] = True
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(config.conf["magnifier"]["enabled"], True)
		self.assertIs(config.conf["vision"]["NVDAHighlighter"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", config.conf)

	def test_missing_private_cache_still_removes_profiles_safely(self):
		config = types.ModuleType("config")
		manager = _ConfigManagerLike(
			{
				"magnifier": {"enabled": True},
				"vision": {"NVDAHighlighter": {"enabled": True}},
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"builtInMagnifierSnapshot": True,
					},
				},
			},
		)
		# Simulate an NVDA version where the config manager internals are unavailable.
		manager._dirtyProfiles = None
		manager.rootSection = types.SimpleNamespace()  # no _cache attribute
		config.conf = manager
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		self.assertIs(manager["magnifier"]["enabled"], True)
		self.assertNotIn("nvdaVisualTools", manager.profiles[0])

	def test_failed_profile_restore_keeps_coordinator_snapshots(self):
		class FailingMagnifierSection(dict):
			def __setitem__(self, key, value):
				raise RuntimeError("config write refused")

		config = types.ModuleType("config")
		manager = _ConfigManagerLike(
			{
				"magnifier": FailingMagnifierSection(enabled=False),
				"vision": {"NVDAHighlighter": {"enabled": True}},
				"nvdaVisualTools": {
					"coordinator": {
						"suppressMagnifier": True,
						"suppressHighlighter": False,
						"builtInMagnifierSnapshot": True,
						"builtInHighlighterSnapshot": False,
					},
					"magnifier": {"zoomLevel": 200},
				},
			},
		)
		config.conf = manager
		tasks = _load_install_tasks(config)
		tasks.onUninstall()
		profile = manager.profiles[0]
		# The restore failed, so the suppression snapshots survive for a reinstall repair
		# instead of being deleted with the rest of the add-on section.
		self.assertIn("nvdaVisualTools", profile)
		self.assertIn("coordinator", profile["nvdaVisualTools"])
		self.assertIs(profile["nvdaVisualTools"]["coordinator"]["builtInMagnifierSnapshot"], True)
		self.assertIs(profile["nvdaVisualTools"]["coordinator"]["suppressMagnifier"], True)
		# Everything outside the coordinator snapshot section is still removed.
		self.assertNotIn("magnifier", profile["nvdaVisualTools"])
		self.assertNotIn("nvdaVisualTools", manager.spec)


if __name__ == "__main__":
	unittest.main()
