# SPDX-License-Identifier: GPL-2.0-or-later
"""Magnifier errors and rate-limited logging."""

import time

from logHandler import log


class MagnifierError(Exception):
	pass


class MagnifierStartError(MagnifierError):
	def __init__(self, message):
		super().__init__(message)
		self.message = message


class RateLimitedLogger:
	"""Log at most once per interval for a given key (avoids log flooding)."""

	def __init__(self, intervalSeconds=30.0):
		self._interval = intervalSeconds
		self._last = {}

	def log(self, key, message, level="warning", exc_info=False):
		now = time.monotonic()
		last = self._last.get(key)
		if last is not None and now - last < self._interval:
			return
		self._last[key] = now
		getattr(log, level)(message, exc_info=exc_info)
