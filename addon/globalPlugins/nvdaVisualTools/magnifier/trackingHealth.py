# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure tracking-unavailable state (no NVDA imports; unit-testable)."""

#: Announce once after all enabled tracking sources have failed for this long.
TRACKING_UNAVAILABLE_ANNOUNCE_SECONDS = 1.0


class TrackingHealth:
	"""Tracks continuous tracking unavailability and emits one notification per failure period."""

	def __init__(self, thresholdSeconds=TRACKING_UNAVAILABLE_ANNOUNCE_SECONDS):
		self._thresholdSeconds = thresholdSeconds
		self._unavailableSince = None
		self._announced = False

	def reset(self):
		self._unavailableSince = None
		self._announced = False

	def update(self, available, now):
		"""Feed one sample; return True exactly once when the failure threshold is reached."""
		if available:
			self.reset()
			return False
		if self._unavailableSince is None:
			self._unavailableSince = now
			return False
		if not self._announced and (now - self._unavailableSince) >= self._thresholdSeconds:
			self._announced = True
			return True
		return False
