# SPDX-License-Identifier: GPL-2.0-or-later
"""Tests for shared config helpers, using lightweight NVDA module stubs."""

import builtins
import importlib.util
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_shared():
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value

	config = types.ModuleType("config")

	class Conf(dict):
		def __init__(self):
			super().__init__()
			self.spec = {}
			self.saves = 0

		def save(self):
			self.saves += 1

	config.conf = Conf()

	saved = {}
	for name, module in (("addonHandler", addonHandler), ("config", config)):
		saved[name] = sys.modules.get(name)
		sys.modules[name] = module
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_shared",
			ROOT / "addon/globalPlugins/nvdaVisualTools/shared.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
		return module, config
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, module in saved.items():
			if module is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = module


shared, config = _load_shared()


class SharedHelperTests(unittest.TestCase):
	def test_to_bool_accepts_raw_config_strings(self):
		self.assertTrue(shared.toBool("True"))
		self.assertFalse(shared.toBool("False"))
		self.assertTrue(shared.toBool("1"))
		self.assertFalse(shared.toBool("0"))
		self.assertEqual(shared.toBool("garbage", "fallback"), "fallback")

	def test_to_int_clamps_and_falls_back(self):
		self.assertEqual(shared.toInt("250", 200, 100, 5000), 250)
		self.assertEqual(shared.toInt("9999", 200, 100, 5000), 5000)
		self.assertEqual(shared.toInt("bad", 200), 200)

	def test_color_validation(self):
		self.assertTrue(shared.isValidColor("#00FF00"))
		self.assertTrue(shared.isValidColor("#abcdef"))
		self.assertFalse(shared.isValidColor("00FF00"))
		self.assertFalse(shared.isValidColor("#00FF0"))
		self.assertFalse(shared.isValidColor(None))

	def test_read_value_survives_malformed_sections(self):
		class FakeLog:
			def __init__(self):
				self.warnings = []

			def debugWarning(self, *args, **kwargs):
				self.warnings.append(args)

			def debug(self, *args, **kwargs):
				pass

		oldLog = shared.log
		fakeLog = FakeLog()
		shared.log = fakeLog
		try:
			config.conf["nvdaVisualTools"] = {"magnifier": {}}
			self.assertEqual(
				shared.readValue(("nvdaVisualTools", "magnifier", "missingKey"), 123),
				123,
			)
			self.assertEqual(fakeLog.warnings, [])
			config.conf["nvdaVisualTools"] = "not-a-section"
			self.assertEqual(
				shared.readValue(("nvdaVisualTools", "magnifier", "zoomLevel"), 200),
				200,
			)
			self.assertEqual(len(fakeLog.warnings), 1)
		finally:
			shared.log = oldLog
			del config.conf["nvdaVisualTools"]

	def test_config_spec_includes_per_feature_suppression(self):
		coordinator = shared.CONFIG_SPEC["coordinator"]
		self.assertIn("suppressMagnifier", coordinator)
		self.assertIn("suppressHighlighter", coordinator)
		self.assertIn("suppressBuiltIn", coordinator)
		self.assertIn("defaultColor", shared.HIGHLIGHTER_PROVIDER_SPEC)
		self.assertIn("suppressCaretOutlineInEditableFields", shared.HIGHLIGHTER_PROVIDER_SPEC)

	def test_write_value_fails_soft_on_malformed_section(self):
		config.conf["nvdaVisualTools"] = "not-a-section"
		try:
			self.assertFalse(
				shared.writeValue(("nvdaVisualTools", "magnifier", "enabled"), True),
			)
		finally:
			del config.conf["nvdaVisualTools"]

	def test_dead_helpers_removed(self):
		self.assertFalse(hasattr(shared, "toFloat"))
		self.assertNotIn("restoreOnStartup", shared.CONFIG_SPEC["coordinator"])


if __name__ == "__main__":
	unittest.main()
