# SPDX-License-Identifier: GPL-2.0-or-later
"""Behavior tests for magnifier tracking source selection and priorities."""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

API = types.ModuleType("api")
TEXTINFOS = types.ModuleType("textInfos")
WINUSER = types.ModuleType("winUser")
LOGHANDLER = types.ModuleType("logHandler")
LOGMESSAGES = []

LOGHANDLER.log = SimpleNamespace(
	debug=lambda message, *args, **kwargs: LOGMESSAGES.append(("debug", message)),
	debugWarning=lambda *args, **kwargs: None,
	info=lambda *args, **kwargs: None,
	warning=lambda *args, **kwargs: None,
	error=lambda *args, **kwargs: None,
)
TEXTINFOS.UNIT_CHARACTER = "character"
WINUSER.VK_LBUTTON = 1


def _load_focus_manager():
	saved = {name: sys.modules.get(name) for name in ("api", "textInfos", "winUser", "logHandler")}
	sys.modules["api"] = API
	sys.modules["textInfos"] = TEXTINFOS
	sys.modules["winUser"] = WINUSER
	sys.modules["logHandler"] = LOGHANDLER

	pkg = types.ModuleType("vt_fm_pkg")
	pkg.__path__ = []
	magPkg = types.ModuleType("vt_fm_pkg.magnifier")
	magPkg.__path__ = []
	nvdaCompat = types.ModuleType("vt_fm_pkg.nvdaCompat")
	nvdaCompat.winUser = WINUSER
	pkg.nvdaCompat = nvdaCompat
	sys.modules["vt_fm_pkg"] = pkg
	sys.modules["vt_fm_pkg.magnifier"] = magPkg
	sys.modules["vt_fm_pkg.nvdaCompat"] = nvdaCompat

	# Load the real trackingHealth helper into the package namespace.
	spec_health = importlib.util.spec_from_file_location(
		"vt_fm_pkg.magnifier.trackingHealth",
		ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/trackingHealth.py",
	)
	trackingHealth = importlib.util.module_from_spec(spec_health)
	sys.modules["vt_fm_pkg.magnifier.trackingHealth"] = trackingHealth
	spec_health.loader.exec_module(trackingHealth)
	magPkg.trackingHealth = trackingHealth

	try:
		spec = importlib.util.spec_from_file_location(
			"vt_fm_pkg.magnifier.focusManager",
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/focusManager.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	finally:
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		for name in (
			"vt_fm_pkg.magnifier.focusManager",
			"vt_fm_pkg.magnifier.trackingHealth",
			"vt_fm_pkg.magnifier",
			"vt_fm_pkg.nvdaCompat",
			"vt_fm_pkg",
		):
			sys.modules.pop(name, None)
	return module


fm = _load_focus_manager()


def _settings(**overrides):
	values = {
		"followMouse": True,
		"followFocus": True,
		"followReview": True,
		"followNavigator": True,
		"preferCaret": False,
	}
	values.update(overrides)
	return SimpleNamespace(**values)


def _location_obj(x, y):
	return SimpleNamespace(location=SimpleNamespace(center=SimpleNamespace(x=x, y=y)))


def _point_obj(x, y):
	return SimpleNamespace(pointAtStart=SimpleNamespace(x=x, y=y))


def _fail(name):
	def fail(*args, **kwargs):
		raise AssertionError(f"{name} should not have been queried")

	return fail


class StatefulApi:
	def __init__(self, state):
		self.state = state
		self.api_calls = []

	def install(self):
		API.getCaretPosition = lambda: self.api_calls.append("caret") or None
		API.getFocusObject = (
			lambda: self.api_calls.append("focus") or _location_obj(*self.state["focus"])
		)
		API.getReviewPosition = (
			lambda: self.api_calls.append("review")
			or _point_obj(*self.state["review"])
		)
		API.getNavigatorObject = (
			lambda: self.api_calls.append("navigator")
			or _location_obj(*self.state["navigator"])
		)
		WINUSER.getCursorPos = (
			lambda: self.api_calls.append("mouse") or tuple(self.state["mouse"])
		)
		WINUSER.getAsyncKeyState = lambda vk: 0


class SourceSelectionTests(unittest.TestCase):
	def setUp(self):
		LOGMESSAGES.clear()
		API.getCaretPosition = _fail("caret")
		API.getFocusObject = _fail("focus")
		API.getReviewPosition = _fail("review")
		API.getNavigatorObject = _fail("navigator")
		WINUSER.getCursorPos = _fail("mouse")
		WINUSER.getAsyncKeyState = _fail("mouse button")

	def test_disabled_sources_are_not_queried(self):
		API.getNavigatorObject = lambda: _location_obj(400, 500)
		settings = _settings(
			followMouse=False,
			followFocus=False,
			followReview=False,
			followNavigator=True,
			preferCaret=True,
		)
		manager = fm.FocusManager(settings)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(400, 500))
		self.assertEqual(manager._lastSource, "navigator")

	def test_all_sources_disabled_does_not_query_anything(self):
		settings = _settings(
			followMouse=False,
			followFocus=False,
			followReview=False,
			followNavigator=False,
		)
		manager = fm.FocusManager(settings)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(0, 0))

	def test_source_priority_and_numpad_table_navigation(self):
		state = {
			"mouse": (100, 100),
			"focus": (200, 200),
			"review": (300, 300),
			"navigator": (400, 400),
		}
		api = StatefulApi(state)
		api.install()
		manager = fm.FocusManager(_settings())

		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		self.assertEqual(manager._lastSource, "mouse")

		# Mouse unchanged; focus change wins over unchanged review/navigator.
		state["focus"] = (210, 210)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(210, 210))
		self.assertEqual(manager._lastSource, "focus")

		# Review change after focus is stable.
		state["review"] = (310, 310)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(310, 310))
		self.assertEqual(manager._lastSource, "review")

		# Navigator change alone.
		state["navigator"] = (410, 410)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(410, 410))
		self.assertEqual(manager._lastSource, "navigator")

		# Focus and review change together: focus has priority.
		state["focus"] = (250, 250)
		state["review"] = (350, 350)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))
		self.assertEqual(manager._lastSource, "focus")

		# Numpad table navigation: navigator and focus change together while review stays put.
		state["navigator"] = (500, 500)
		state["focus"] = (500, 500)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(500, 500))
		self.assertEqual(manager._lastSource, "navigator")

		# Nothing changed: keep the last reported point frozen.
		self.assertEqual(manager.getCurrentPoint(), fm.Point(500, 500))

		# A held mouse button re-takes control even if the pointer did not move.
		WINUSER.getAsyncKeyState = lambda vk: -32767
		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		self.assertEqual(manager._lastSource, "mouse")

	def test_prefer_caret_uses_caret_and_falls_back_to_focus(self):
		WINUSER.getCursorPos = _fail("mouse")
		API.getReviewPosition = _fail("review")
		API.getNavigatorObject = _fail("navigator")
		caret_point = [50, 60]
		API.getCaretPosition = lambda: _point_obj(*caret_point)
		API.getFocusObject = lambda: _location_obj(700, 800)
		settings = _settings(
			followMouse=False,
			followFocus=True,
			followReview=False,
			followNavigator=False,
			preferCaret=True,
		)
		manager = fm.FocusManager(settings)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(50, 60))
		# A (0, 0) caret point is treated as unavailable; fall back to the focus object.
		caret_point[:] = [0, 0]
		self.assertEqual(manager.getCurrentPoint(), fm.Point(700, 800))

	def test_review_zero_point_falls_back_to_last_valid_review(self):
		review_point = [300, 300]
		API.getReviewPosition = lambda: _point_obj(*review_point)
		settings = _settings(
			followMouse=False,
			followFocus=False,
			followReview=True,
			followNavigator=False,
		)
		manager = fm.FocusManager(settings)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(300, 300))
		review_point[:] = [0, 0]
		self.assertEqual(manager._reviewPoint(), fm.Point(300, 300))
		self.assertFalse(manager._available["review"])
		self.assertEqual(manager.getCurrentPoint(), fm.Point(300, 300))

	def test_warning_rate_limit_is_per_key(self):
		now = [100.0]
		original_time = fm.time
		fm.time = SimpleNamespace(monotonic=lambda: now[0])
		try:
			manager = fm.FocusManager(_settings())
			manager._warnOnce("keyA", "message A")
			now[0] = 101.0
			manager._warnOnce("keyB", "message B")
			now[0] = 102.0
			manager._warnOnce("keyA", "message A")
			now[0] = 131.0
			manager._warnOnce("keyA", "message A")
		finally:
			fm.time = original_time
		messages = [message for level, message in LOGMESSAGES if level == "debug"]
		self.assertEqual(
			messages,
			[
				"Visual Tools tracking: message A",
				"Visual Tools tracking: message B",
				"Visual Tools tracking: message A",
			],
		)


if __name__ == "__main__":
	unittest.main()
