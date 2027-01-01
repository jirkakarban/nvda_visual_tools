# SPDX-License-Identifier: GPL-2.0-or-later
# Test-only NVDA global plugin: verifies scroll-drift-aware magnifier tracking inside a live
# NVDA process for tools/verify/magnifier-drift.ps1. Never bundled.
#
# Phase 0 (settle): a focused list becomes the tracked position; the tracker is waited on
#   until it has picked the focused item up.
# Phase 1 (wheel): the list is wheel-scrolled without moving the mouse (wheel messages are
#   posted straight to the list). This reproduces the user scenario: scrolling moves the
#   focused item on screen without any NVDA event. While the item stays inside the magnified
#   view the view must stay still (the drift is absorbed by the safety poll).
# Phase 2 (inject in view): the review position is replaced with a fake point inside the view;
#   the poll-only change must be absorbed (view still, no drift follow).
# Phase 3 (inject out of view): the fake review point moves outside the view; the view must
#   follow with the minimal pan (geometry.includeSourceRect), not a re-center.
#
# All cross-phase waits are retry loops, not fixed sleeps: live poll cadence (200 ms safety
# poll, 2 s exception backoff windows, event settling) varies between runs.

import ctypes
import json
import os
import sys
import time
from types import SimpleNamespace

import wx

import globalPluginHandler
from logHandler import log

WM_MOUSEWHEEL = 0x020A
WHEEL_DELTA = 120
POLL_STEP_MS = 120
WHEEL_STEP_MS = 120


def _errorType():
	"""Return only the exception type name: probe reports never contain source messages."""
	error = sys.exc_info()[1]
	return type(error).__name__ if error is not None else "Exception"


def _pointOf(location):
	center = getattr(location, "center", None)
	if center is not None:
		return [int(center.x), int(center.y)]
	return None


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._done = False
		self._started = time.monotonic()
		self._magnifier = None
		self._frame = None
		self._list = None
		self._originalGetReviewPosition = None
		self._fakeReview = None
		self._result = {"ok": False, "errors": []}
		wx.CallLater(1500, self._waitForMagnifier)

	# --- helpers ---------------------------------------------------------------------------

	def _finish(self):
		self._done = True
		if self._originalGetReviewPosition is not None:
			try:
				import api

				api.getReviewPosition = self._originalGetReviewPosition
			except Exception:
				log.debugWarning("vtDriftProbe: could not restore getReviewPosition", exc_info=True)
			self._originalGetReviewPosition = None
		if self._frame is not None:
			try:
				self._frame.Destroy()
			except Exception:
				pass
			self._frame = None
		outPath = os.environ.get("VT_DRIFT_PROBE_OUT", "")
		if not outPath:
			addonRoot = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
			outPath = os.path.join(os.path.dirname(addonRoot), "drift-probe.json")
		try:
			with open(outPath, "w", encoding="utf-8") as stream:
				json.dump(self._result, stream, ensure_ascii=False, indent=1)
		except Exception:
			log.error("vtDriftProbe: could not write result file", exc_info=True)

	def _fail(self, message):
		self._result["errors"].append(message)
		self._finish()

	def _waitUntil(self, predicate, timeout, nextStep, label):
		"""Retry a predicate on the main loop until it holds, then continue with nextStep."""
		started = time.monotonic()

		def tick():
			if self._done:
				return
			try:
				if predicate():
					nextStep()
					return
			except Exception:
				self._result["errors"].append(label + ": " + _errorType())
				self._finish()
				return
			if time.monotonic() - started > timeout:
				self._fail(label + ": timed out")
				return
			wx.CallLater(POLL_STEP_MS, tick)

		tick()

	def _transform(self):
		magnifier = self._magnifier
		value = getattr(getattr(magnifier, "_api", None), "_lastTransform", None)
		if value is None:
			return None
		return [float(value[0])] + [int(item) for item in value[1:]]

	def _viewRect(self, transform):
		if not transform:
			return None
		# (zoomRatio, left, top, width, height)
		return [int(transform[1]), int(transform[2]), int(transform[3]), int(transform[4])]

	def _trackedPoints(self):
		"""Screen points of the real tracking inputs (focus/review/navigator objects)."""
		import api

		points = {}
		try:
			focus = api.getFocusObject()
			points["focus"] = _pointOf(getattr(focus, "location", None))
			points["focusName"] = getattr(focus, "name", "")
		except Exception:
			points["focus"] = None
		try:
			review = api.getReviewPosition()
			point = getattr(review, "pointAtStart", None) if review is not None else None
			points["review"] = [int(point.x), int(point.y)] if point is not None else None
		except Exception:
			points["review"] = None
		try:
			navigator = api.getNavigatorObject()
			points["navigator"] = _pointOf(getattr(navigator, "location", None))
		except Exception:
			points["navigator"] = None
		return points

	def _trackerLasts(self):
		tracker = getattr(self._magnifier, "_tracker", None)
		if tracker is None:
			return None
		values = {}
		for name in ("focus", "review", "navigator"):
			value = getattr(tracker, "_last" + name.capitalize(), None)
			values[name] = [int(value.x), int(value.y)] if value is not None else None
		values["lastReported"] = None
		reported = getattr(tracker, "_lastReported", None)
		if reported is not None:
			values["lastReported"] = [int(reported.x), int(reported.y)]
		return values

	@staticmethod
	def _samePoint(left, right):
		return left is not None and right is not None and [int(v) for v in left] == [
			int(v) for v in right
		]

	# --- phase 0: wait for the magnifier and the focused list -------------------------------

	def _waitForMagnifier(self):
		if self._done:
			return
		try:
			from globalPlugins.nvdaVisualTools import shared

			coordinator = shared.getCoordinator()
			magnifier = getattr(coordinator, "magnifier", None)
		except Exception:
			coordinator = None
			magnifier = None
		if magnifier is None or not magnifier.isActive:
			if time.monotonic() - self._started > 25.0:
				self._fail("magnifier did not start within the probe timeout")
			else:
				wx.CallLater(500, self._waitForMagnifier)
			return
		self._magnifier = magnifier
		self._result["coordinatorAvailable"] = coordinator is not None
		self._buildFixture()

	def _buildFixture(self):
		try:
			self._frame = wx.Frame(None, title="vt drift probe", pos=(80, 80), size=(420, 320))
			self._list = wx.ListBox(self._frame, pos=(10, 10), size=(400, 300), choices=[
				"drift probe item %02d" % index for index in range(80)
			])
			self._frame.Show()
			self._frame.Raise()
			self._list.SetSelection(35)
			self._list.SetFocus()
		except Exception:
			self._result["errors"].append("fixture: " + _errorType())
			self._finish()
			return

		listPos = self._list.ClientToScreen((0, 0))
		listSize = self._list.GetSize()
		self._listRect = (
			int(listPos[0]),
			int(listPos[1]),
			int(listPos[0] + listSize[0]),
			int(listPos[1] + listSize[1]),
		)

		# The frame activation (and with it the OS focus) can arrive seconds late; until then
		# the tracker legitimately follows whatever else is focused on the desktop.
		def focusOnItem():
			points = self._trackedPoints()
			item = points.get("focus")
			name = points.get("focusName") or ""
			if "drift probe item" not in name or not item:
				return False
			return (
				self._listRect[0] <= item[0] < self._listRect[2]
				and self._listRect[1] <= item[1] < self._listRect[3]
			)

		self._waitUntil(focusOnItem, 15.0, lambda: self._alignTracker(1), "focus the probe list item")

	def _centeredState(self):
		"""Return (item, expectedRect, transform) when the focus is the probe list item and
		the magnified view is exactly centered on it; otherwise None."""
		from globalPlugins.nvdaVisualTools.magnifier import geometry

		points = self._trackedPoints()
		item = points.get("focus")
		if not item or "drift probe item" not in (points.get("focusName") or ""):
			return None
		tracker = self._trackerLasts() or {}
		if not self._samePoint(tracker.get("lastReported"), item):
			return None
		displayWidth, displayHeight = self._magnifier._api.displaySize
		zoom = self._magnifier.settings.zoomLevel
		expected = geometry.centerSourceRect(item[0], item[1], displayWidth, displayHeight, zoom)
		transform = self._transform()
		if transform is None or list(transform[1:]) != [int(value) for value in expected]:
			return None
		return item, expected, transform

	def _alignTracker(self, attempt):
		"""Neutralize pre-focus tracking state so the wheel baseline is clean.

		Whatever window had focus before the probe frame can leave its navigator object
		behind; a live desktop object drifting there would move the view during the wheel
		phase for reasons unrelated to the probe. Pin the navigator to the list item via the
		public api.setNavigatorObject and re-center the view with applySettings() (the same
		path a real settings change takes). The wheel phase afterwards is fully live: no
		events fire during the scroll, only the 200 ms safety poll runs.
		"""
		if self._done:
			return
		try:
			import api

			focus = api.getFocusObject()
			setNavigator = getattr(api, "setNavigatorObject", None)
			if callable(setNavigator) and focus is not None:
				setNavigator(focus)
		except Exception:
			self._result["navigatorAlignNote"] = "setNavigatorObject unavailable"
		try:
			self._magnifier.applySettings()
		except Exception:
			self._result["errors"].append("align: " + _errorType())
			self._finish()
			return

		stable = {"count": 0}

		def centeredOnItem():
			if self._centeredState() is None:
				stable["count"] = 0
				return False
			stable["count"] += 1
			return stable["count"] >= 2

		self._waitUntil(
			centeredOnItem,
			8.0,
			lambda: self._wheelBaseline(attempt),
			"center the view on the item",
		)

	# --- phase 1: wheel scroll of the focused list ------------------------------------------

	def _wheelBaseline(self, attempt):
		if self._done:
			return
		try:
			if self._centeredState() is None:
				# Something moved the view (or the focus) between the alignment and this
				# baseline; re-align once instead of recording a broken baseline.
				if attempt < 2:
					self._result.setdefault("wheelRetries", []).append(
						"baseline moved before the wheel scroll",
					)
					self._alignTracker(attempt + 1)
					return
			self._result["wheel"] = {
				"transformBefore": self._transform(),
				"pointsBefore": self._trackedPoints(),
				"trackerBefore": self._trackerLasts(),
			}
			hwnd = self._list.GetHandle()
			size = self._list.GetSize()
			center = self._list.ClientToScreen((size[0] // 2, size[1] // 2))
			lparam = ((int(center[1]) & 0xFFFF) << 16) | (int(center[0]) & 0xFFFF)
			# Two notches move the selected item by roughly one list row triplet; the item
			# stays inside the list and inside the magnified view, so the drift must be
			# absorbed (the view must not move at all). The wheel messages are posted
			# straight to the list: the real mouse never moves, so the mouse tracking source
			# cannot be the cause of any view movement. The notches are spaced with
			# wx.CallLater so this probe never blocks NVDA's main thread with a sleep.
			wparam = ((-WHEEL_DELTA) & 0xFFFF) << 16
		except Exception:
			self._result["errors"].append("wheel: " + _errorType())
			self._finish()
			return

		def postWheel(remaining):
			if self._done:
				return
			try:
				ctypes.windll.user32.PostMessageW(hwnd, WM_MOUSEWHEEL, wparam, lparam)
			except Exception:
				self._result["errors"].append("wheel: " + _errorType())
				self._finish()
				return
			if remaining > 1:
				wx.CallLater(WHEEL_STEP_MS, postWheel, remaining - 1)
			else:
				self._waitForWheelPickup(attempt)

		postWheel(2)

	def _waitForWheelPickup(self, attempt):
		def driftPickedUp():
			points = self._trackedPoints()
			before = self._result["wheel"]["pointsBefore"]
			tracker = self._trackerLasts() or {}
			moved = [
				source
				for source in ("focus", "review", "navigator")
				if points.get(source) and before.get(source) and points[source] != before[source]
			]
			self._wheelMoved = moved
			if not moved:
				return False
			return all(self._samePoint(tracker.get(source), points[source]) for source in moved)

		self._waitUntil(
			driftPickedUp,
			10.0,
			lambda: self._wheelCheck(attempt),
			"pick up the wheel-scrolled item",
		)

	def _wheelCheck(self, attempt):
		if self._done:
			return
		try:
			wheel = self._result["wheel"]
			wheel["movedSources"] = getattr(self, "_wheelMoved", [])
			wheel["transformAfter"] = self._transform()
			wheel["pointsAfter"] = self._trackedPoints()
			wheel["trackerAfter"] = self._trackerLasts()
			viewRect = wheel["transformBefore"][1:]
			viewStable = wheel["transformAfter"] == wheel["transformBefore"]
			movedInside = all(
				self._pointInside(viewRect, wheel["pointsAfter"].get(source))
				for source in wheel["movedSources"]
			)
			if (not viewStable or not movedInside) and attempt < 2:
				# Environmental interference (a desktop window's focus event or an unrelated
				# drift) broke this attempt's preconditions; retry once from a clean
				# alignment. Both the retry note and the final attempt stay in the report.
				self._result.setdefault("wheelRetries", []).append(
					"attempt %d preconditions broke (viewStable=%s movedInside=%s)"
					% (attempt, viewStable, movedInside)
				)
				self._alignTracker(attempt + 1)
				return
		except Exception:
			self._result["errors"].append("wheelCheck: " + _errorType())
			self._finish()
			return
		wx.CallLater(200, self._injectInView)

	@staticmethod
	def _pointInside(rect, point):
		if rect is None or point is None:
			return False
		return rect[0] <= point[0] < rect[0] + rect[2] and rect[1] <= point[1] < rect[1] + rect[3]

	# --- phase 2/3: poll-only review drift, in view then out of view ------------------------

	def _farPointOutside(self, viewRect):
		displayWidth, displayHeight = self._magnifier._api.displaySize
		centerX = viewRect[0] + viewRect[2] // 2
		centerY = viewRect[1] + viewRect[3] // 2
		x = displayWidth - 10 if centerX < displayWidth / 2 else 10
		y = displayHeight - 10 if centerY < displayHeight / 2 else 10
		return x, y

	def _injectInView(self):
		if self._done:
			return
		try:
			import api

			viewRect = self._viewRect(self._transform())
			if not viewRect:
				self._fail("no applied transform before the in-view injection")
				return
			centerX = viewRect[0] + viewRect[2] // 2
			centerY = viewRect[1] + viewRect[3] // 2
			self._fakeReview = SimpleNamespace(
				pointAtStart=SimpleNamespace(x=centerX, y=centerY),
			)
			self._originalGetReviewPosition = api.getReviewPosition
			api.getReviewPosition = lambda: self._fakeReview
			self._result["injectInView"] = {
				"viewRect": viewRect,
				"point": [centerX, centerY],
				"transformBefore": self._transform(),
			}
		except Exception:
			self._result["errors"].append("injectInView: " + _errorType())
			self._finish()
			return

		def absorbed():
			tracker = self._trackerLasts() or {}
			return self._samePoint(tracker.get("review"), self._result["injectInView"]["point"])

		# The real review query can be inside a 2 s exception backoff window; retry long
		# enough to span it. Absorption never moves the view, so waiting is safe.
		self._waitUntil(absorbed, 12.0, self._injectInViewCheck, "absorb the in-view review drift")

	def _injectInViewCheck(self):
		if self._done:
			return
		try:
			inject = self._result["injectInView"]
			inject["transformAfter"] = self._transform()
			inject["trackerAfter"] = self._trackerLasts()
			inject["driftFollowPending"] = bool(
				getattr(self._magnifier._tracker, "_pendingDriftFollow", False),
			)
			outX, outY = self._farPointOutside(inject["viewRect"])
			self._fakeReview.pointAtStart = SimpleNamespace(x=outX, y=outY)
			self._result["injectOutOfView"] = {
				"viewRect": inject["viewRect"],
				"point": [outX, outY],
				"transformBefore": self._transform(),
			}
		except Exception:
			self._result["errors"].append("injectInViewCheck: " + _errorType())
			self._finish()
			return

		def viewFollowed():
			transform = self._transform()
			before = self._result["injectOutOfView"]["transformBefore"]
			return transform is not None and before is not None and transform[1:] != before[1:]

		self._waitUntil(viewFollowed, 12.0, self._injectOutOfViewCheck, "follow the out-of-view drift")

	def _injectOutOfViewCheck(self):
		if self._done:
			return
		try:
			from globalPlugins.nvdaVisualTools.magnifier import geometry

			out = self._result["injectOutOfView"]
			out["transformAfter"] = self._transform()
			out["manualSource"] = self._magnifier._manualSource
			out["trackerAfter"] = self._trackerLasts()
			displayWidth, displayHeight = self._magnifier._api.displaySize
			out["expectedMinimalPan"] = list(
				geometry.includeSourceRect(
					out["point"][0],
					out["point"][1],
					*(out["viewRect"]),
					displayWidth,
					displayHeight,
				),
			)
			self._result["ok"] = not self._result["errors"]
		except Exception:
			self._result["errors"].append("injectOutOfViewCheck: " + _errorType())
		self._finish()
