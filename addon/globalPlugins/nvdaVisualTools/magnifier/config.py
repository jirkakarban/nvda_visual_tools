# SPDX-License-Identifier: GPL-2.0-or-later
"""Add-on magnifier settings (DESIGN.md 8.1)."""

import config

try:
	from logHandler import log
except Exception:
	log = None

from .. import shared

DEFAULTS = {
	"enabled": False,
	"zoomLevel": 200,
	"zoomStep": 50,
	"colorFilter": "normal",
	"followMouse": True,
	"followFocus": True,
	"followReview": True,
	"followNavigator": True,
	"preferCaret": True,
	"trackingMode": "center",
	"panStepPercent": 10,
	"updateIntervalMs": 30,
	"overviewIdleMs": 5000,
	"announceTrackingFailure": True,
	"conflictCheck": "window",
	"lastError": "",
}

FILTERS = ("normal", "grayscale", "inverted")
TRACKING_MODES = ("center", "relative")


class MagnifierSettings:
	"""Typed, validated view over ``config.conf["nvdaVisualTools"]["magnifier"]``.

	Every value is read through ``shared.toBool/toInt`` because config values can arrive as raw
	strings (M0 finding #51).
	"""

	def __init__(self):
		self._base = ("nvdaVisualTools", "magnifier")

	def _get(self, key):
		return shared.readValue(self._base + (key,), DEFAULTS[key])

	def _set(self, key, value):
		try:
			shared.writeValue(self._base + (key,), value)
		except Exception:
			if log is not None:
				log.debugWarning("Visual Tools: could not store magnifier setting %s", key, exc_info=True)

	def _getBool(self, key):
		return shared.toBool(self._get(key), DEFAULTS[key])

	def _getInt(self, key, minimum, maximum):
		return shared.toInt(self._get(key), DEFAULTS[key], minimum, maximum)

	def _setBool(self, key, value):
		self._set(key, bool(value))

	def save(self):
		try:
			config.conf.save()
		except Exception:
			if log is not None:
				log.debugWarning("Visual Tools: could not save magnifier settings", exc_info=True)

	@property
	def enabled(self):
		return self._getBool("enabled")

	@enabled.setter
	def enabled(self, value):
		self._setBool("enabled", value)

	@property
	def zoomLevel(self):
		return self._getInt("zoomLevel", 100, 5000)

	@zoomLevel.setter
	def zoomLevel(self, value):
		self._set("zoomLevel", shared.toInt(value, DEFAULTS["zoomLevel"], 100, 5000))

	@property
	def zoomStep(self):
		return self._getInt("zoomStep", 10, 100)

	@property
	def colorFilter(self):
		value = str(self._get("colorFilter") or "").lower()
		return value if value in FILTERS else DEFAULTS["colorFilter"]

	@colorFilter.setter
	def colorFilter(self, value):
		self._set("colorFilter", value if value in FILTERS else DEFAULTS["colorFilter"])

	@property
	def followMouse(self):
		return self._getBool("followMouse")

	@followMouse.setter
	def followMouse(self, value):
		self._setBool("followMouse", value)

	@property
	def followFocus(self):
		return self._getBool("followFocus")

	@followFocus.setter
	def followFocus(self, value):
		self._setBool("followFocus", value)

	@property
	def followReview(self):
		return self._getBool("followReview")

	@followReview.setter
	def followReview(self, value):
		self._setBool("followReview", value)

	@property
	def followNavigator(self):
		return self._getBool("followNavigator")

	@followNavigator.setter
	def followNavigator(self, value):
		self._setBool("followNavigator", value)

	@property
	def preferCaret(self):
		return self._getBool("preferCaret")

	@property
	def trackingMode(self):
		value = str(self._get("trackingMode") or "").lower()
		return value if value in TRACKING_MODES else DEFAULTS["trackingMode"]

	@trackingMode.setter
	def trackingMode(self, value):
		self._set("trackingMode", value if value in TRACKING_MODES else DEFAULTS["trackingMode"])

	@property
	def panStepPercent(self):
		return self._getInt("panStepPercent", 1, 100)

	@property
	def updateIntervalMs(self):
		return self._getInt("updateIntervalMs", 10, 1000)

	@property
	def overviewIdleMs(self):
		return self._getInt("overviewIdleMs", 1000, 60000)

	@property
	def announceTrackingFailure(self):
		return self._getBool("announceTrackingFailure")

	@property
	def conflictCheck(self):
		"""Conflict detection mode; every stored value normalizes to the window check.

		The legacy "transform" probe never worked: reading the full-screen transform
		requires calling MagInitialize on the probing thread, which would disturb the
		process-global magnification session shared with Screen Curtain and the add-on
		magnifier itself. The spec keeps accepting the legacy values so existing
		configurations load unchanged.
		"""
		return "window"

	@property
	def lastError(self):
		return str(self._get("lastError") or "")

	@lastError.setter
	def lastError(self, value):
		self._set("lastError", str(value)[:500])
