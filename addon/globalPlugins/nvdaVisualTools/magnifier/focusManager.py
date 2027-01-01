# SPDX-License-Identifier: GPL-2.0-or-later
"""Public-API tracking for the full-screen magnifier (focus/caret, review, navigator, mouse)."""

import time
from collections import namedtuple

import api
import textInfos
from logHandler import log

from .. import nvdaCompat
from .trackingHealth import TrackingHealth

winUser = nvdaCompat.winUser

Point = namedtuple("Point", ("x", "y"))

#: Re-query cadence in seconds for focus/review/navigator when no NVDA event marked them changed.
#: Pure mouse-wheel scrolling often fires no NVDA event, so a slow safety poll is kept; caret,
#: focus, and review changes that do fire events are refreshed immediately via markSourceChanged.
TEXT_SOURCE_REFRESH_INTERVAL = 0.2
#: A single query slower than this marks its source expensive; the safety poll then skips it.
EXPENSIVE_QUERY_BUDGET = 0.05
#: How long an expensive source is skipped by the safety poll (event refreshes still apply).
EXPENSIVE_QUERY_BACKOFF = 1.0


class FocusManager:
	"""Tracks the point the magnifier centers on, using only public NVDA/OS APIs.

	Priority (behavioral reference): mouse drag/move → focus/caret → review → navigator. A source is
	only considered when its follow toggle is enabled. If nothing eligible changed, the last point is
	kept (frozen).

	Focus/review/navigator positions come from cross-process textInfo queries that can cost tens of
	milliseconds in large documents, so their results are cached between refreshes: an NVDA event
	(markSourceChanged) refreshes a source immediately, and a slow safety poll
	(TEXT_SOURCE_REFRESH_INTERVAL) catches event-less movement such as mouse-wheel scrolling. The
	mouse is always queried because reading the cursor position is a trivial call.

	A change discovered only by the safety poll (no NVDA event announced it) is treated as scroll
	drift: while the drifted point stays inside the magnified view (see setViewportProvider) it is
	absorbed and the view stays still, so wheel-scrolling a list no longer drags the magnifier with
	the focused item. When the point leaves the view, it is reported as a drift follow (the
	controller pans minimally instead of re-centering). Event-announced changes always behave as
	before and re-center immediately.
	"""

	def __init__(self, settings):
		self._settings = settings
		self._lastMouse = None
		self._lastFocus = None
		self._lastReview = None
		self._lastNavigator = None
		self._lastValidReview = None
		self._lastValidNavigator = None
		self._lastReported = None
		self._warned = {}
		self._lastSource = None
		self._caretBlockedUntil = 0.0
		self._reviewBlockedUntil = 0.0
		self._available = {}
		self._health = TrackingHealth()
		self._pendingUnavailableAnnouncement = False
		self._dirtySources = set()
		self._lastTextQuery = {}
		self._textBackoffUntil = {}
		self._textPointCache = {}
		self._viewportProvider = None
		self._refreshEventDriven = {}
		self._driftChanges = {}
		self._pendingDriftFollow = False

	def reset(self):
		self._lastMouse = None
		self._lastFocus = None
		self._lastReview = None
		self._lastNavigator = None
		self._lastValidReview = None
		self._lastValidNavigator = None
		self._lastReported = None
		self._lastSource = None
		self._caretBlockedUntil = 0.0
		self._reviewBlockedUntil = 0.0
		self._available = {}
		self._health.reset()
		self._pendingUnavailableAnnouncement = False
		self._dirtySources = set()
		self._lastTextQuery = {}
		self._textBackoffUntil = {}
		self._textPointCache = {}
		self._refreshEventDriven = {}
		self._driftChanges = {}
		self._pendingDriftFollow = False

	def markSourceChanged(self, source):
		"""Note that an NVDA event indicates this tracking source may have moved.

		The next getCurrentPoint call re-queries it even while the safety-poll interval or an
		expensive-query backoff would otherwise keep the cached point. Event-announced changes
		re-center the magnifier immediately; they are never treated as scroll drift.
		"""
		if source in ("focus", "review", "navigator"):
			self._dirtySources.add(source)

	def setViewportProvider(self, provider):
		"""Set a callable returning the magnified view rectangle (left, top, width, height).

		The controller installs this so scroll-drift detection knows which screen area is
		currently visible. A provider returning None or failing means the viewport is
		unknown; drift is then followed (the pre-existing behavior) rather than absorbed.
		"""
		self._viewportProvider = provider

	def takeDriftFollow(self):
		"""Return True once when the reported point is scroll drift that left the view.

		The controller consumes this to pan the view minimally (keeping the drifted
		position visible) instead of re-centering on it.
		"""
		pending = self._pendingDriftFollow
		self._pendingDriftFollow = False
		return pending

	def _viewportRect(self):
		if self._viewportProvider is None:
			return None
		try:
			rect = self._viewportProvider()
		except Exception:
			log.debugWarning("Visual Tools tracking: viewport lookup failed", exc_info=True)
			return None
		if not rect:
			return None
		try:
			left, top, width, height = (int(value) for value in rect)
		except Exception:
			log.debugWarning("Visual Tools tracking: invalid viewport rectangle %r", rect)
			return None
		if width <= 0 or height <= 0:
			return None
		return left, top, width, height

	def _driftInView(self, point):
		"""Return True when a poll-only drifted point stays inside the magnified view."""
		rect = self._viewportRect()
		if rect is None:
			return False
		left, top, width, height = rect
		return left <= point.x < left + width and top <= point.y < top + height

	def _refreshTextSource(self, source, query):
		"""Return the tracked point for a text source, refreshing it only when due.

		Returns the cached point while the safety-poll interval is running and no event marked
		the source changed. A query slower than EXPENSIVE_QUERY_BUDGET temporarily suspends the
		safety poll for that source so one slow application cannot load NVDA's main thread.
		"""
		now = time.monotonic()
		eventDriven = source in self._dirtySources
		self._refreshEventDriven[source] = eventDriven
		if not eventDriven:
			if now < self._textBackoffUntil.get(source, 0.0):
				return self._textPointCache.get(source)
			if now - self._lastTextQuery.get(source, 0.0) < TEXT_SOURCE_REFRESH_INTERVAL:
				return self._textPointCache.get(source)
		started = now
		try:
			point = query()
		finally:
			finished = time.monotonic()
			self._lastTextQuery[source] = finished
			self._dirtySources.discard(source)
			elapsed = finished - started
			if elapsed > EXPENSIVE_QUERY_BUDGET:
				self._textBackoffUntil[source] = finished + EXPENSIVE_QUERY_BACKOFF
				log.debug(
					"Visual Tools tracking: slow %s query (%d ms); safety poll backed off",
					source,
					int(elapsed * 1000),
				)
		if point is not None:
			self._textPointCache[source] = point
		return point

	def takeUnavailableAnnouncement(self):
		"""Return True once per failure period when tracking should be announced unavailable."""
		pending = self._pendingUnavailableAnnouncement
		self._pendingUnavailableAnnouncement = False
		return pending

	def _warnOnce(self, key, message, exc_info=False):
		now = time.monotonic()
		last = self._warned.get(key)
		if last is not None and now - last < 30.0:
			return
		self._warned[key] = now
		# Expected on objects without caret/review support; keep it out of warning logs.
		log.debug("Visual Tools tracking: " + message, exc_info=exc_info)

	def _caretPoint(self):
		now = time.monotonic()
		if now < self._caretBlockedUntil:
			return None
		try:
			caret = api.getCaretPosition()
		except Exception:
			self._caretBlockedUntil = now + 2.0
			self._warnOnce("caret", "getCaretPosition failed", exc_info=True)
			return None
		if caret is None:
			return None
		try:
			point = caret.pointAtStart
			if point is not None and (point.x or point.y):
				return Point(point.x, point.y)
		except Exception:
			self._warnOnce("caretPoint", "caret pointAtStart failed", exc_info=True)
		# End-of-line / exclusive-offset fallback: right edge of the previous character, public API.
		try:
			previous = caret.copy()
			previous.move(textInfos.UNIT_CHARACTER, -1)
			rects = previous.boundingRects
			if rects:
				topRight = rects[-1].topRight
				return Point(topRight.x, topRight.y)
		except Exception:
			self._warnOnce("caretRect", "caret previous-character fallback failed", exc_info=True)
		return None

	def _focusPoint(self):
		if self._settings.preferCaret:
			caret = self._caretPoint()
			if caret is not None:
				self._available["focus"] = True
				return caret
		try:
			focus = api.getFocusObject()
			if focus and focus.location:
				center = focus.location.center
				self._available["focus"] = True
				return Point(center.x, center.y)
		except Exception:
			self._warnOnce("focus", "focus object location failed", exc_info=True)
		self._available["focus"] = False
		return None

	def _reviewPoint(self):
		now = time.monotonic()
		if now < self._reviewBlockedUntil:
			self._available["review"] = False
			return self._lastValidReview
		try:
			position = api.getReviewPosition()
			if position:
				point = position.pointAtStart
				if point is not None:
					result = Point(point.x, point.y)
					if result != Point(0, 0):
						self._lastValidReview = result
						self._available["review"] = True
						return result
		except Exception:
			self._reviewBlockedUntil = now + 2.0
			self._warnOnce("review", "review position failed", exc_info=True)
		self._available["review"] = False
		return self._lastValidReview

	def _navigatorPoint(self):
		try:
			navigator = api.getNavigatorObject()
			if navigator and navigator.location:
				center = navigator.location.center
				result = Point(center.x, center.y)
				self._lastValidNavigator = result
				self._available["navigator"] = True
				return result
		except Exception:
			self._warnOnce("navigator", "navigator location failed", exc_info=True)
		self._available["navigator"] = False
		return self._lastValidNavigator

	def _mousePoint(self):
		try:
			x, y = winUser.getCursorPos()
			self._available["mouse"] = True
			return Point(int(x), int(y))
		except Exception:
			self._warnOnce("mouse", "cursor position failed", exc_info=True)
			self._available["mouse"] = False
			return self._lastMouse

	def _mousePressed(self):
		try:
			return winUser.getAsyncKeyState(winUser.VK_LBUTTON) < 0
		except Exception:
			return False

	def getCurrentPoint(self):
		now = time.monotonic()
		followMouse = self._settings.followMouse
		followFocus = self._settings.followFocus
		followReview = self._settings.followReview
		followNavigator = self._settings.followNavigator
		# Query only enabled sources: disabled tracking must not pay for expensive caret,
		# review, focus, navigator, or mouse lookups on every timer tick.
		mouse = self._mousePoint() if followMouse else None
		focus = self._refreshTextSource("focus", self._focusPoint) if followFocus else None
		review = self._refreshTextSource("review", self._reviewPoint) if followReview else None
		navigator = (
			self._refreshTextSource("navigator", self._navigatorPoint) if followNavigator else None
		)
		if not followMouse:
			self._lastMouse = None
		if not followFocus:
			self._lastFocus = None
		if not followReview:
			self._lastReview = None
		if not followNavigator:
			self._lastNavigator = None
		enabledSources = []
		if followMouse:
			enabledSources.append("mouse")
		if followFocus:
			enabledSources.append("focus")
		if followReview:
			enabledSources.append("review")
		if followNavigator:
			enabledSources.append("navigator")
		# With no tracking source enabled the user chose not to track; do not report a failure.
		trackingAvailable = not enabledSources or any(
			self._available.get(source, False) for source in enabledSources
		)
		self._pendingUnavailableAnnouncement = self._health.update(trackingAvailable, now)

		mouseChanged = mouse is not None and mouse != self._lastMouse
		self._driftChanges = {}
		focusChanged, self._lastFocus = self._textChange("focus", focus, self._lastFocus)
		reviewChanged, self._lastReview = self._textChange("review", review, self._lastReview)
		navigatorChanged, self._lastNavigator = self._textChange(
			"navigator", navigator, self._lastNavigator
		)

		if mouseChanged:
			self._lastMouse = mouse

		if self._settings.followMouse and (mouseChanged or self._mousePressed()) and mouse is not None:
			return self._remember(mouse, "mouse")
		# Numpad table navigation: navigator and focus change together, review does not.
		if (
			navigatorChanged
			and focusChanged
			and not reviewChanged
			and self._settings.followNavigator
			and navigator is not None
		):
			return self._remember(navigator, "navigator")
		if focusChanged and self._settings.followFocus and focus is not None:
			return self._remember(focus, "focus")
		if reviewChanged and self._settings.followReview and review is not None:
			return self._remember(review, "review")
		if navigatorChanged and self._settings.followNavigator and navigator is not None:
			return self._remember(navigator, "navigator")
		if self._lastReported is not None:
			return self._lastReported
		return self._remember(focus or review or navigator or mouse or Point(0, 0), "fallback")

	def _textChange(self, source, point, lastPoint):
		"""Classify a text-source change, absorbing scroll drift that stays inside the view.

		Returns (changed, newLastPoint): a poll-only change (no NVDA event announced it) whose
		point remains inside the magnified view is absorbed — it does not move the magnifier,
		but it still replaces the stored point so the drift is not re-detected on every later
		poll. Poll-only drift that left the view is marked for a minimal-pan follow
		(takeDriftFollow); event-announced changes always report as changed so they re-center
		the magnifier immediately, exactly as before.
		"""
		if point is None or point == lastPoint:
			return False, lastPoint
		if self._refreshEventDriven.get(source):
			return True, point
		if self._driftInView(point):
			log.debug(
				"Visual Tools tracking: absorbed %s scroll drift inside the view (point=%s)",
				source,
				point,
			)
			return False, point
		self._driftChanges[source] = True
		return True, point

	def _remember(self, point, source=None):
		self._lastReported = point
		if source is not None and self._driftChanges.pop(source, False):
			self._pendingDriftFollow = True
			log.debug(
				"Visual Tools tracking: %s drift left the magnified view (point=%s)",
				source,
				point,
			)
		if source is not None and source != self._lastSource:
			self._lastSource = source
			log.debug("Visual Tools tracking source=%s point=%s", source, point)
		return point
