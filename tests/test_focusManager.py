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

		# Mouse unchanged; focus change (delivered as an NVDA event) wins over
		# unchanged review/navigator.
		state["focus"] = (210, 210)
		manager.markSourceChanged("focus")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(210, 210))
		self.assertEqual(manager._lastSource, "focus")

		# Review change after focus is stable.
		state["review"] = (310, 310)
		manager.markSourceChanged("review")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(310, 310))
		self.assertEqual(manager._lastSource, "review")

		# Navigator change alone.
		state["navigator"] = (410, 410)
		manager.markSourceChanged("navigator")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(410, 410))
		self.assertEqual(manager._lastSource, "navigator")

		# Focus and review change together: focus has priority.
		state["focus"] = (250, 250)
		state["review"] = (350, 350)
		manager.markSourceChanged("focus")
		manager.markSourceChanged("review")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))
		self.assertEqual(manager._lastSource, "focus")

		# Numpad table navigation: navigator and focus change together while review stays put.
		state["navigator"] = (500, 500)
		state["focus"] = (500, 500)
		manager.markSourceChanged("navigator")
		manager.markSourceChanged("focus")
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
		# A (0, 0) caret point is treated as unavailable; the caret event still marks the
		# source changed, and the query falls back to the focus object.
		caret_point[:] = [0, 0]
		manager.markSourceChanged("focus")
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


class TextSourceCachingTests(unittest.TestCase):
	"""Event-driven refresh semantics: caches between refreshes, safety poll, backoff."""

	def setUp(self):
		LOGMESSAGES.clear()
		STATE = {
			"mouse": (100, 100),
			"focus": (200, 200),
			"review": (300, 300),
			"navigator": (400, 400),
		}
		self.state = STATE
		StatefulApi(STATE).install()
		self.now = [1000.0]
		self.originalTime = fm.time
		fm.time = SimpleNamespace(monotonic=lambda: self.now[0])

	def tearDown(self):
		fm.time = self.originalTime

	def _manager(self, **overrides):
		return fm.FocusManager(_settings(**overrides))

	def test_text_sources_are_cached_between_safety_polls(self):
		api = StatefulApi(self.state)
		api.install()
		manager = self._manager()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		focusQueries = lambda: api.api_calls.count("focus")
		queried = focusQueries()
		self.state["focus"] = (250, 250)
		# No event and the safety-poll interval has not elapsed: the cached focus point is
		# reused and the focus query is not repeated.
		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		self.assertEqual(focusQueries(), queried)
		# Advance past the safety-poll interval: the change is picked up.
		self.now[0] += fm.TEXT_SOURCE_REFRESH_INTERVAL + 0.01
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))
		self.assertEqual(manager._lastSource, "focus")

	def test_mark_source_changed_refreshes_immediately(self):
		manager = self._manager(followMouse=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (250, 250)
		manager.markSourceChanged("focus")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))

	def test_caret_end_of_line_falls_back_to_previous_character_rect(self):
		previous = SimpleNamespace(
			move=lambda unit, amount: None,
			boundingRects=[SimpleNamespace(topRight=SimpleNamespace(x=123, y=45))],
		)
		# No pointAtStart: an exclusive-end caret at the end of a line.
		caret = SimpleNamespace(pointAtStart=None, copy=lambda: previous)
		API.getCaretPosition = lambda: caret
		WINUSER.getCursorPos = _fail("mouse")
		API.getReviewPosition = _fail("review")
		API.getNavigatorObject = _fail("navigator")
		API.getFocusObject = _fail("focus")
		manager = fm.FocusManager(
			_settings(
				followMouse=False,
				followFocus=True,
				followReview=False,
				followNavigator=False,
				preferCaret=True,
			),
		)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(123, 45))

	def test_mouse_is_always_queried_without_events(self):
		manager = self._manager(followMouse=True)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		self.state["mouse"] = (150, 120)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(150, 120))
		self.assertEqual(manager._lastSource, "mouse")

	def test_slow_query_backs_off_the_safety_poll(self):
		manager = self._manager(followMouse=False)
		originalFocus = API.getFocusObject
		try:
			def slowFocus():
				# The query itself advances the fake clock past the budget.
				self.now[0] += fm.EXPENSIVE_QUERY_BUDGET + 0.01
				return _location_obj(*self.state["focus"])

			API.getFocusObject = slowFocus
			manager.getCurrentPoint()
			self.assertGreaterEqual(
				manager._textBackoffUntil.get("focus", 0.0),
				self.now[0],
			)
			# Within the backoff window the safety poll skips the source even though the
			# interval elapsed; the cached point is returned instead.
			self.now[0] += fm.TEXT_SOURCE_REFRESH_INTERVAL + 0.01
			self.state["focus"] = (900, 900)
			self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
			# An NVDA event still refreshes immediately despite the backoff.
			manager.markSourceChanged("focus")
			self.assertEqual(manager.getCurrentPoint(), fm.Point(900, 900))
			# After the backoff expires the safety poll resumes.
			self.now[0] += fm.EXPENSIVE_QUERY_BACKOFF + 0.01
			self.state["focus"] = (950, 950)
			self.now[0] += fm.TEXT_SOURCE_REFRESH_INTERVAL + 0.01
			self.assertEqual(manager.getCurrentPoint(), fm.Point(950, 950))
		finally:
			API.getFocusObject = originalFocus

	def test_reset_clears_caches_and_dirty_state(self):
		manager = self._manager(followMouse=False)
		manager.getCurrentPoint()
		manager.markSourceChanged("review")
		self.state["focus"] = (250, 250)
		manager.reset()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))


class ScrollDriftTests(unittest.TestCase):
	"""Poll-only scroll drift: absorbed while inside the view, followed once it leaves it."""

	def setUp(self):
		LOGMESSAGES.clear()
		state = {
			"mouse": (100, 100),
			"focus": (200, 200),
			"review": (300, 300),
			"navigator": (400, 400),
		}
		self.state = state
		StatefulApi(state).install()
		self.now = [1000.0]
		self.originalTime = fm.time
		fm.time = SimpleNamespace(monotonic=lambda: self.now[0])
		self.viewport = [0, 0, 960, 540]

	def tearDown(self):
		fm.time = self.originalTime

	def _manager(self, **overrides):
		manager = fm.FocusManager(_settings(**overrides))
		manager.setViewportProvider(lambda: tuple(self.viewport))
		return manager

	def _poll(self):
		self.now[0] += fm.TEXT_SOURCE_REFRESH_INTERVAL + 0.01

	def test_focus_drift_inside_the_view_is_absorbed(self):
		manager = self._manager(followMouse=False, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		# Wheel-scrolling moves the focused item, but it stays inside the magnified view:
		# the reported point is frozen and no drift follow is requested.
		self.state["focus"] = (250, 250)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.assertFalse(manager.takeDriftFollow())
		self.assertEqual(manager._lastReported, fm.Point(200, 200))
		# The absorbed point is remembered, so a later poll does not re-report it.
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.assertFalse(manager.takeDriftFollow())

	def test_focus_drift_outside_the_view_is_a_drift_follow(self):
		manager = self._manager(followMouse=False, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (250, 250)
		self.viewport[:] = [0, 0, 220, 220]
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))
		self.assertTrue(manager.takeDriftFollow())
		self.assertFalse(manager.takeDriftFollow())

	def test_absorbed_drift_is_followed_once_it_leaves_the_view(self):
		manager = self._manager(followMouse=False, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (250, 250)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		# Continuing to scroll eventually moves the focused item out of the view.
		self.state["focus"] = (600, 600)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(600, 600))
		self.assertTrue(manager.takeDriftFollow())

	def test_event_driven_change_recenters_even_inside_the_view(self):
		manager = self._manager(followMouse=False, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (250, 250)
		# A real NVDA focus event (arrow keys, Tab) is not scroll drift.
		manager.markSourceChanged("focus")
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))
		self.assertFalse(manager.takeDriftFollow())
		self.assertEqual(manager._lastSource, "focus")

	def test_review_and_navigator_drift_is_absorbed_inside_the_view(self):
		reviewManager = self._manager(
			followMouse=False, followFocus=False, followReview=True, followNavigator=False,
		)
		self.assertEqual(reviewManager.getCurrentPoint(), fm.Point(300, 300))
		self.state["review"] = (310, 310)
		self._poll()
		self.assertEqual(reviewManager.getCurrentPoint(), fm.Point(300, 300))
		self.assertFalse(reviewManager.takeDriftFollow())

		navigatorManager = self._manager(
			followMouse=False, followFocus=False, followReview=False, followNavigator=True,
		)
		self.assertEqual(navigatorManager.getCurrentPoint(), fm.Point(400, 400))
		self.state["navigator"] = (420, 420)
		self._poll()
		self.assertEqual(navigatorManager.getCurrentPoint(), fm.Point(400, 400))
		self.assertFalse(navigatorManager.takeDriftFollow())
		# Leaving the view is followed for these sources as well.
		self.state["navigator"] = (1200, 100)
		self._poll()
		self.assertEqual(navigatorManager.getCurrentPoint(), fm.Point(1200, 100))
		self.assertTrue(navigatorManager.takeDriftFollow())

	def test_unknown_viewport_follows_drift_like_before(self):
		# Without a viewport (or with a failing one) drift cannot be classified; the
		# pre-existing behavior of following poll-detected movement is kept.
		manager = fm.FocusManager(_settings(followMouse=False, followReview=False, followNavigator=False))
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (250, 250)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(250, 250))

		manager.setViewportProvider(lambda: None)
		self.state["focus"] = (260, 260)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(260, 260))

		def broken():
			raise RuntimeError("viewport unavailable")

		manager.setViewportProvider(broken)
		self.state["focus"] = (270, 270)
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(270, 270))

	def test_mouse_tracking_stays_immediate_during_drift(self):
		manager = self._manager(followMouse=True, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(100, 100))
		self.state["focus"] = (250, 250)
		self._poll()
		# Absorbed focus drift does not block a direct mouse action.
		self.state["mouse"] = (150, 120)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(150, 120))
		self.assertEqual(manager._lastSource, "mouse")
		self.assertFalse(manager.takeDriftFollow())

	def test_reset_clears_drift_state(self):
		manager = self._manager(followMouse=False, followReview=False, followNavigator=False)
		self.assertEqual(manager.getCurrentPoint(), fm.Point(200, 200))
		self.state["focus"] = (600, 600)
		self.viewport[:] = [0, 0, 220, 220]
		self._poll()
		self.assertEqual(manager.getCurrentPoint(), fm.Point(600, 600))
		self.assertTrue(manager._pendingDriftFollow)
		manager.reset()
		self.assertFalse(manager._pendingDriftFollow)
		self.assertEqual(manager._driftChanges, {})
		self.assertEqual(manager._refreshEventDriven, {})


if __name__ == "__main__":
	unittest.main()
