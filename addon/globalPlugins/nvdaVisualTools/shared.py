# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared constants and configuration helpers for NVDA Visual Tools.

This module must not import the vision provider or the global-plugin package itself; the provider
imports only this module to avoid circular imports (DESIGN.md 4).
"""

import re

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402

try:
	from logHandler import log  # noqa: E402
except Exception:
	log = None

ADDON_NAME = "nvdaVisualTools"
ADDON_CONFIG_SECTION = "nvdaVisualTools"

# Translators: Script category shown in NVDA's Input Gestures dialog.
SCRCAT_VISUAL_TOOLS = _("Visual Tools")

#: Add-on settings schema. Keys are stable English identifiers; values are never translated.
CONFIG_SPEC = {
	"magnifier": {
		"enabled": "boolean(default=false)",
		"zoomLevel": "integer(min=100, max=5000, default=200)",
		"zoomStep": "integer(min=10, max=100, default=50)",
		"colorFilter": 'option("normal", "grayscale", "inverted", default="normal")',
		"followMouse": "boolean(default=true)",
		"followFocus": "boolean(default=true)",
		"followReview": "boolean(default=true)",
		"followNavigator": "boolean(default=true)",
		"preferCaret": "boolean(default=true)",
		"trackingMode": 'option("center", "relative", default="center")',
		"panStepPercent": "integer(min=1, max=100, default=10)",
		"updateIntervalMs": "integer(min=10, max=1000, default=30)",
		"overviewIdleMs": "integer(min=1000, max=60000, default=5000)",
		"announceTrackingFailure": "boolean(default=true)",
		# Legacy values ("process", "transform", "all") stay valid so existing configs load
		# unchanged; the conflict check always normalizes to the window scan.
		"conflictCheck": 'option("process", "window", "transform", "all", default="window")',
		"lastError": 'string(default="")',
	},
	"coordinator": {
		"schemaVersion": "integer(min=1, max=1, default=1)",
		"builtInMagnifierSnapshot": "boolean(default=false)",
		"builtInHighlighterSnapshot": "boolean(default=false)",
		"snapshotTimestamp": 'string(default="")',
		"suppressMagnifier": "boolean(default=false)",
		"suppressHighlighter": "boolean(default=false)",
		"suppressBuiltIn": "boolean(default=false)",
	},
	"reading": {
		"schemaVersion": "integer(min=1, max=1, default=1)",
		"followMagnifier": "boolean(default=true)",
		"sourceCaretMode": 'option("virtual", "follow", default="virtual")',
		"returnToSourceOnStop": "boolean(default=false)",
		"maxSnapshotCharacters": "integer(min=1000, max=500000, default=250000)",
		"speechRatePercent": "integer(min=50, max=200, default=100)",
		"inPlace": {
			"highlightGranularity": 'option("word", "sentence", "none", default="word")',
			"highlightColor": 'string(default="#FFFF00")',
			"highlightWidth": "integer(min=1, max=20, default=3)",
		},
		"ticker": {
			"position": 'option("top", "bottom", "center", default="bottom")',
			"monitor": 'option("source", "primary", default="source")',
			"fullscreen": "boolean(default=false)",
			"wordsPerMinute": "integer(min=20, max=1000, default=120)",
			"updateIntervalMs": "integer(min=20, max=60, default=33)",
			"fontFamily": 'string(default="Segoe UI")',
			"fontSizePt": "integer(min=8, max=200, default=36)",
			"foregroundColor": 'string(default="#FFFFFF")',
			"backgroundColor": 'string(default="#000000")',
		},
		"reader": {
			"speechEnabled": "boolean(default=true)",
			"autoScroll": "boolean(default=true)",
			"fullscreen": "boolean(default=false)",
			"fontFamily": 'string(default="Segoe UI")',
			"fontSizePt": "integer(min=8, max=200, default=28)",
			"foregroundColor": 'string(default="#000000")',
			"backgroundColor": 'string(default="#FFFFFF")',
			"highlightColor": 'string(default="#FFFF00")',
		},
	},
}

#: Per-target highlighter switch config keys in settings panel display order.
HIGHLIGHTER_TARGET_KEYS = (
	"highlightFocus",
	"highlightNavigator",
	"highlightBrowseMode",
	"highlightReview",
)

#: Spec entries for the vision provider's own settings section. Registered early so config
#: validation applies to the add-on's keys instead of treating them as unvalidated raw strings.
HIGHLIGHTER_PROVIDER_SPEC = {
	"enabled": "boolean(default=False)",
	"defaultColor": 'string(default="#FF0000")',
	"defaultWidth": "integer(min=1, max=20, default=3)",
	"defaultStyle": (
		'option("solid", "dash", "dot", "dash-dot", "dash-dot-dot", default="solid")'
	),
	"defaultMargin": "integer(min=0, max=20, default=5)",
	**{key: "boolean(default=True)" for key in HIGHLIGHTER_TARGET_KEYS},
	"suppressCaretOutlineInEditableFields": "boolean(default=True)",
	"schemaVersion": "integer(min=1, max=1, default=1)",
}

# Register the add-on section as early as possible (module import).
config.conf.spec[ADDON_CONFIG_SECTION] = CONFIG_SPEC

_coordinator = None


def setCoordinator(coordinator):
	global _coordinator
	_coordinator = coordinator


def getCoordinator():
	return _coordinator


def _section(path):
	node = config.conf
	for key in path:
		node = node[key]
	return node


def readValue(path, default=None):
	"""Read a nested config value without raising; never trust truthiness of the result.

	NVDA's config validator can raise VdtValueError/VdtTypeError/ValueError for a malformed
	user-edited value; every such failure must fall back to the caller's default (guardrail 5).
	"""
	node = config.conf
	for key in path:
		try:
			node = node[key]
		except KeyError:
			# Optional keys such as an absent `rules` section are normal; only malformed
			# values or non-section parents are worth warning about.
			return default
		except Exception:
			if log is not None:
				section = path[0] if path else "unknown"
				log.debugWarning("Visual Tools: invalid or missing config value in section %s; using default", section)
			return default
	return node


def writeValue(path, value):
	"""Write a nested config value without raising on malformed config sections.

	Returns True on success and False when the path cannot be written (for example a
	hand-edited config where a parent is a scalar instead of a section).
	"""
	try:
		node = _section(path[:-1])
		node[path[-1]] = value
		return True
	except Exception:
		if log is not None:
			section = path[0] if path else "unknown"
			log.debugWarning("Visual Tools: could not write config value in section %s", section)
		return False


def toBool(value, default=False):
	"""Convert config values (which may be raw strings) to a real bool."""
	if isinstance(value, bool):
		return value
	if value is None:
		return default
	if isinstance(value, str):
		normalized = value.strip().lower()
		if normalized in ("true", "1", "yes", "on"):
			return True
		if normalized in ("false", "0", "no", "off", ""):
			return False
		return default
	if isinstance(value, (int, float)):
		return bool(value)
	return default


def toInt(value, default=0, minimum=None, maximum=None):
	try:
		result = int(value)
	except (TypeError, ValueError):
		return default
	if minimum is not None:
		result = max(minimum, result)
	if maximum is not None:
		result = min(maximum, result)
	return result


COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def isValidColor(value):
	return isinstance(value, str) and bool(COLOR_RE.match(value))


def ensureVisionProviderSpec(providerId):
	"""The vision framework registers a provider's `enabled` spec only when its settings are first
	instantiated. Reading it earlier caches the raw string ("False" is truthy in NVDA's
	isEnabledInConfig()). Add the boolean spec before any read (M0 finding #51, DESIGN.md 7.5)."""
	try:
		spec = {"enabled": "boolean(default=False)"}
		if providerId == "nvdaVisualToolsHighlighter":
			spec.update(HIGHLIGHTER_PROVIDER_SPEC)
		config.conf["vision"][providerId].spec.update(spec)
	except Exception:
		# A missing section is fine; the vision framework creates it on first load.
		if log is not None:
			log.debugWarning("Visual Tools: could not register vision provider config spec")


def ensureVisionSpecs():
	for providerId in ("NVDAHighlighter", "nvdaVisualToolsHighlighter"):
		ensureVisionProviderSpec(providerId)
