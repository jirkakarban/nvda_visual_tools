"""Public-API tracking for the full-screen magnifier (focus/caret, review, navigator, mouse)."""

import time
from collections import namedtuple

import api
import textInfos
import winUser
from logHandler import log

Point = namedtuple("Point", ("x", "y"))


class FocusManager:
	"""Tracks the point the magnifier centers on, using only public NVDA/OS APIs.

	Priority (behavioral reference): mouse drag/move → focus/caret → review → navigator. A source is
	only considered when its follow toggle is enabled. If nothing eligible changed, the last point is
	kept (frozen).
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
		self._warned = set()
		self._lastWarnTime = 0.0
		self._lastSource = None
		self._caretBlockedUntil = 0.0
		self._reviewBlockedUntil = 0.0
		self._focusBlockedUntil = 0.0

	def reset(self):
		self._lastMouse = None
		self._lastFocus = None
		self._lastReview = None
		self._lastNavigator = None
		self._lastReported = None

	def _warnOnce(self, key, message, exc_info=False):
		now = time.monotonic()
		if key in self._warned and now - self._lastWarnTime < 30.0:
			return
		self._warned.add(key)
		self._lastWarnTime = now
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
				return caret
		try:
			focus = api.getFocusObject()
			if focus and focus.location:
				center = focus.location.center
				return Point(center.x, center.y)
		except Exception:
			self._warnOnce("focus", "focus object location failed", exc_info=True)
		return None

	def _reviewPoint(self):
		now = time.monotonic()
		if now < self._reviewBlockedUntil:
			return self._lastValidReview
		try:
			position = api.getReviewPosition()
			if position:
				point = position.pointAtStart
				if point is not None:
					result = Point(point.x, point.y)
					if result != Point(0, 0):
						self._lastValidReview = result
					return result
		except Exception:
			self._reviewBlockedUntil = now + 2.0
			self._warnOnce("review", "review position failed", exc_info=True)
		return self._lastValidReview

	def _navigatorPoint(self):
		try:
			navigator = api.getNavigatorObject()
			if navigator and navigator.location:
				center = navigator.location.center
				result = Point(center.x, center.y)
				self._lastValidNavigator = result
				return result
		except Exception:
			self._warnOnce("navigator", "navigator location failed", exc_info=True)
		return self._lastValidNavigator

	def _mousePoint(self):
		try:
			x, y = winUser.getCursorPos()
			return Point(int(x), int(y))
		except Exception:
			self._warnOnce("mouse", "cursor position failed", exc_info=True)
			return self._lastMouse

	def _mousePressed(self):
		try:
			return winUser.getAsyncKeyState(winUser.VK_LBUTTON) < 0
		except Exception:
			return False

	def getCurrentPoint(self):
		mouse = self._mousePoint()
		focus = self._focusPoint()
		review = self._reviewPoint()
		navigator = self._navigatorPoint()

		mouseChanged = mouse is not None and mouse != self._lastMouse
		focusChanged = focus is not None and focus != self._lastFocus
		reviewChanged = review is not None and review != self._lastReview
		navigatorChanged = navigator is not None and navigator != self._lastNavigator

		if mouseChanged:
			self._lastMouse = mouse
		if focusChanged:
			self._lastFocus = focus
		if reviewChanged:
			self._lastReview = review
		if navigatorChanged:
			self._lastNavigator = navigator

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

	def _remember(self, point, source=None):
		self._lastReported = point
		if source is not None and source != self._lastSource:
			self._lastSource = source
			log.debug("Visual Tools tracking source=%s point=%s", source, point)
		return point
