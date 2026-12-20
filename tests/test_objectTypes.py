# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure tests for the object-type rule engine."""

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name, relativePath):
	spec = importlib.util.spec_from_file_location(name, ROOT / relativePath)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


rules = _load("vt_rules", "addon/globalPlugins/nvdaVisualTools/objectTypes.py")


class FakeObject:
	def __init__(self, role="BUTTON", app="notepad.exe", windowClass="Edit"):
		self.role = type("Role", (), {"name": role})()
		self.appModule = type("App", (), {"appName": app})()
		self.windowClassName = windowClass


class RuleTests(unittest.TestCase):
	def test_parse_and_sort(self):
		raw = {
			"a": {"priority": "20", "role": "button", "color": "#00FF00", "width": "4"},
			"b": {"priority": "10", "role": "LINK", "color": "#0000FF"},
		}
		parsed, errors = rules.parseRules(raw, {"BUTTON", "LINK"})
		self.assertEqual(errors, [])
		self.assertEqual([r.priority for r in parsed], [10, 20])
		self.assertEqual(parsed[1].style.color, "#00FF00")
		self.assertEqual(parsed[1].style.width, 4)

	def test_unknown_role_skipped(self):
		parsed, errors = rules.parseRules({"x": {"role": "NOT_A_ROLE"}}, {"BUTTON"})
		self.assertEqual(parsed, [])
		self.assertTrue(errors)

	def test_invalid_values_fall_back(self):
		parsed, errors = rules.parseRules(
			{"x": {"role": "BUTTON", "color": "red", "width": "999", "margin": "-4", "style": "wavy"}},
			{"BUTTON"},
		)
		self.assertEqual(errors, [])
		style = parsed[0].style
		self.assertEqual(style.color, "#FF0000")
		self.assertEqual(style.width, 20)
		self.assertEqual(style.margin, 0)
		self.assertEqual(style.style, "solid")

	def test_matching_precedence(self):
		raw = {
			"global": {"priority": "50", "role": "BUTTON", "color": "#FF0000"},
			"app": {"priority": "10", "role": "BUTTON", "appName": "notepad.exe", "color": "#00FF00"},
		}
		parsed, _ = rules.parseRules(raw, {"BUTTON"})
		obj = FakeObject()
		style = rules.resolveStyle(obj, parsed, rules.Style())
		self.assertEqual(style.color, "#00FF00")
		other = FakeObject(app="explorer.exe")
		self.assertEqual(rules.resolveStyle(other, parsed, rules.Style()).color, "#FF0000")

	def test_disabled_rule_ignored(self):
		parsed, _ = rules.parseRules({"x": {"role": "BUTTON", "enabled": "false"}}, {"BUTTON"})
		self.assertEqual(parsed, [])

	def test_context_rule_only_matches_its_target(self):
		raw = {
			"focus": {"priority": "10", "context": "focus", "color": "#0000FF"},
			"nav": {"priority": "20", "context": "navigator", "color": "#00FF00"},
			"any": {"priority": "30", "color": "#FF0000"},
		}
		parsed, errors = rules.parseRules(raw, {"BUTTON"})
		self.assertEqual(errors, [])
		obj = FakeObject()
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style(), "focus").color, "#0000FF")
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style(), "navigator").color, "#00FF00")
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style(), "browse").color, "#FF0000")
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style()).color, "#FF0000")

	def test_context_and_role_must_both_match(self):
		raw = {"x": {"context": "browse", "role": "BUTTON", "color": "#123456"}}
		parsed, _ = rules.parseRules(raw, {"BUTTON"})
		obj = FakeObject(role="BUTTON")
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style(), "browse").color, "#123456")
		self.assertEqual(rules.resolveStyle(obj, parsed, rules.Style(), "focus").color, "#FF0000")
		self.assertEqual(
			rules.resolveStyle(FakeObject(role="LINK"), parsed, rules.Style(), "browse").color,
			"#FF0000",
		)

	def test_unknown_context_skipped(self):
		parsed, errors = rules.parseRules({"x": {"context": "screen"}}, {"BUTTON"})
		self.assertEqual(parsed, [])
		self.assertTrue(errors)

	def test_rule_cap_keeps_lowest_priorities_and_reports_overflow(self):
		raw = {str(i): {"priority": i} for i in range(rules.MAX_RULES + 20)}
		parsed, errors = rules.parseRules(raw, {"BUTTON"})
		self.assertEqual(len(parsed), rules.MAX_RULES)
		self.assertEqual([rule.priority for rule in parsed], list(range(rules.MAX_RULES)))
		self.assertTrue(any("too many outline rules" in error for error in errors))

	def test_color_key_constant_is_magenta(self):
		self.assertEqual(rules.COLOR_KEY_COLOR, "#FF00FF")

	def test_scalar_rule_is_skipped_not_raised(self):
		parsed, errors = rules.parseRules({"x": "not a section"}, {"BUTTON"})
		self.assertEqual(parsed, [])
		self.assertTrue(errors)

	def test_hostile_object_properties_fall_back(self):
		class BadObject:
			role = "BUTTON"
			appModule = None

			@property
			def windowClassName(self):
				raise RuntimeError("hostile")

		parsed, errors = rules.parseRules(
			{"x": {"role": "BUTTON", "windowClassName": "X", "color": "#00FF00"}},
			{"BUTTON"},
		)
		self.assertEqual(errors, [])
		style = rules.resolveStyle(BadObject(), parsed, rules.Style(color="#FF0000"))
		self.assertEqual(style.color, "#FF0000")


if __name__ == "__main__":
	unittest.main()
