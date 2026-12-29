# SPDX-License-Identifier: GPL-2.0-or-later
"""Validated reading preferences. No active session or document state is persisted."""

from dataclasses import dataclass, field, replace
import re
import time

SCHEMA_VERSION = 1
MAX_FONT_NAME_LENGTH = 100
DEFAULT_MAX_SNAPSHOT_CHARACTERS = 250000
MIN_SNAPSHOT_CHARACTERS = 1000
MAX_SNAPSHOT_CHARACTERS = 500000
MIN_SPEECH_RATE = 50
MAX_SPEECH_RATE = 200
DEFAULT_SPEECH_RATE = 100

GRANULARITIES = ("word", "sentence", "none")
TICKER_POSITIONS = ("top", "bottom", "center")
TICKER_MONITORS = ("source", "primary")

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_TRUE_STRINGS = ("true", "1", "yes", "on")
_FALSE_STRINGS = ("false", "0", "no", "off", "")
_MISSING = object()


@dataclass(frozen=True)
class InPlaceSettings:
	highlightGranularity: str = "word"
	highlightColor: str = "#FFFF00"
	highlightWidth: int = 3


@dataclass(frozen=True)
class TickerSettings:
	position: str = "bottom"
	monitor: str = "source"
	fullscreen: bool = False
	wordsPerMinute: int = 120
	updateIntervalMs: int = 33
	fontFamily: str = "Segoe UI"
	fontSizePt: int = 36
	foregroundColor: str = "#FFFFFF"
	backgroundColor: str = "#000000"


@dataclass(frozen=True)
class ReaderSettings:
	speechEnabled: bool = True
	autoScroll: bool = True
	fullscreen: bool = False
	fontFamily: str = "Segoe UI"
	fontSizePt: int = 28
	foregroundColor: str = "#000000"
	backgroundColor: str = "#FFFFFF"
	highlightColor: str = "#FFFF00"


@dataclass(frozen=True)
class ReadingSettings:
	schemaVersion: int = SCHEMA_VERSION
	followMagnifier: bool = True
	sourceCaretMode: str = "virtual"
	returnToSourceOnStop: bool = False
	maxSnapshotCharacters: int = DEFAULT_MAX_SNAPSHOT_CHARACTERS
	speechRatePercent: int = DEFAULT_SPEECH_RATE
	inPlace: InPlaceSettings = field(default_factory=InPlaceSettings)
	ticker: TickerSettings = field(default_factory=TickerSettings)
	reader: ReaderSettings = field(default_factory=ReaderSettings)

	def to_config_dict(self):
		return {
			"schemaVersion": self.schemaVersion,
			"followMagnifier": self.followMagnifier,
			"sourceCaretMode": self.sourceCaretMode,
			"returnToSourceOnStop": self.returnToSourceOnStop,
			"maxSnapshotCharacters": self.maxSnapshotCharacters,
			"speechRatePercent": self.speechRatePercent,
			"inPlace": {
				"highlightGranularity": self.inPlace.highlightGranularity,
				"highlightColor": self.inPlace.highlightColor,
				"highlightWidth": self.inPlace.highlightWidth,
			},
			"ticker": {
				"position": self.ticker.position,
				"monitor": self.ticker.monitor,
				"fullscreen": self.ticker.fullscreen,
				"wordsPerMinute": self.ticker.wordsPerMinute,
				"updateIntervalMs": self.ticker.updateIntervalMs,
				"fontFamily": self.ticker.fontFamily,
				"fontSizePt": self.ticker.fontSizePt,
				"foregroundColor": self.ticker.foregroundColor,
				"backgroundColor": self.ticker.backgroundColor,
			},
			"reader": {
				"speechEnabled": self.reader.speechEnabled,
				"autoScroll": self.reader.autoScroll,
				"fullscreen": self.reader.fullscreen,
				"fontFamily": self.reader.fontFamily,
				"fontSizePt": self.reader.fontSizePt,
				"foregroundColor": self.reader.foregroundColor,
				"backgroundColor": self.reader.backgroundColor,
				"highlightColor": self.reader.highlightColor,
			},
		}

	def with_updates(self, **changes):
		return replace(self, **changes)


def _section(raw, key, errors):
	if raw is None:
		return {}
	if not hasattr(raw, "get"):
		if key == "":
			errors.append("section")
		else:
			errors.append(key + ".section")
		return {}
	try:
		value = raw.get(key, {})
	except Exception:
		errors.append(key + ".section")
		return {}
	if value is None:
		return {}
	if not hasattr(value, "get"):
		errors.append(key + ".section")
		return {}
	return value


def _section_value(section, key, prefix, errors):
	"""Read one untrusted config field without letting validator exceptions escape."""
	if not hasattr(section, "get"):
		return _MISSING
	try:
		if key not in section:
			return _MISSING
		return section.get(key)
	except Exception:
		errors.append(prefix + key)
		return _MISSING


def _parse_bool(section, key, default, prefix, errors):
	value = _section_value(section, key, prefix, errors)
	if value is _MISSING:
		return default
	if isinstance(value, bool):
		return value
	if isinstance(value, str):
		normalized = value.strip().lower()
		if normalized in _TRUE_STRINGS:
			return True
		if normalized in _FALSE_STRINGS:
			return False
	if isinstance(value, int) and value in (0, 1):
		return bool(value)
	errors.append(prefix + key)
	return default


def _parse_int(section, key, default, minimum, maximum, prefix, errors):
	value = _section_value(section, key, prefix, errors)
	if value is _MISSING:
		return default
	if isinstance(value, bool):
		errors.append(prefix + key)
		return default
	try:
		parsed = int(value)
	except (TypeError, ValueError, OverflowError):
		errors.append(prefix + key)
		return default
	if parsed < minimum or parsed > maximum:
		errors.append(prefix + key)
		return default
	return parsed


def _parse_enum(section, key, allowed, default, prefix, errors, aliases=None):
	value = _section_value(section, key, prefix, errors)
	if value is _MISSING:
		return default
	if not isinstance(value, str):
		errors.append(prefix + key)
		return default
	normalized = value.strip().lower()
	if aliases and normalized in aliases:
		normalized = aliases[normalized]
	if normalized not in allowed:
		errors.append(prefix + key)
		return default
	return normalized


def _parse_color(section, key, default, prefix, errors):
	value = _section_value(section, key, prefix, errors)
	if value is _MISSING:
		return default
	if not isinstance(value, str) or not _COLOR_RE.match(value.strip()):
		errors.append(prefix + key)
		return default
	return value.strip().upper()


def _installed_font_map(installedFonts):
	if installedFonts is None:
		return None
	try:
		result = {}
		for family in installedFonts:
			if not isinstance(family, str):
				continue
			name = family.strip()
			if name:
				result.setdefault(name.casefold(), name)
	except Exception:
		return None
	return result or None


def _parse_font(section, key, default, prefix, errors, installedFonts=None):
	value = _section_value(section, key, prefix, errors)
	if value is _MISSING:
		return default
	if not isinstance(value, str):
		errors.append(prefix + key)
		return default
	normalized = value.strip()
	lower = normalized.lower()
	if (
		not normalized
		or len(normalized) > MAX_FONT_NAME_LENGTH
		or "/" in normalized
		or "\\" in normalized
		or "\0" in normalized
		or any(ord(char) < 32 for char in normalized)
		or lower.endswith((".ttf", ".otf", ".ttc", ".fon"))
	):
		errors.append(prefix + key)
		return default
	if installedFonts is not None:
		canonical = installedFonts.get(normalized.casefold())
		if canonical is None:
			errors.append(prefix + key)
			return default
		return canonical
	return normalized


_availableFontsCache = None


def available_font_families(refresh=False):
	"""Return installed wx font families (cached; empty when wx is unavailable)."""
	global _availableFontsCache
	if not refresh and _availableFontsCache is not None:
		return list(_availableFontsCache)
	try:
		import wx
	except Exception:
		return []
	try:
		enumerator = getattr(wx, "FontEnumerator", None)
		if enumerator is None:
			return []
		families = []
		getter = getattr(enumerator, "GetFacetFamilies", None)
		if callable(getter):
			try:
				families = list(getter(""))
			except Exception:
				families = []
		if not families:
			getter = getattr(enumerator, "GetFacenames", None)
			if callable(getter):
				try:
					families = list(getter())
				except Exception:
					families = []
		result = []
		seen = set()
		for family in families:
			if not isinstance(family, str):
				continue
			name = family.strip()
			if (
				not name
				or name.casefold() in seen
				or len(name) > MAX_FONT_NAME_LENGTH
				or "/" in name
				or "\\" in name
				or any(ord(char) < 32 for char in name)
			):
				continue
			seen.add(name.casefold())
			result.append(name)
		result.sort(key=str.casefold)
		_availableFontsCache = tuple(result)
		return result
	except Exception:
		return []


def clear_available_font_families_cache():
	global _availableFontsCache
	_availableFontsCache = None


def parse_reading_settings(raw, installed_fonts=None):
	"""Validate raw config data and return (ReadingSettings, error field list).

	Missing keys silently use defaults. Present but invalid values fall back per field and
	record a static field path; field values themselves are never logged. When
	``installed_fonts`` is provided, font families must match an installed wx family.
	"""
	errors = []
	installedFonts = _installed_font_map(installed_fonts)
	if raw is None:
		raw = {}
	elif not hasattr(raw, "get"):
		errors.append("section")
		raw = {}
	schema_version = _parse_int(raw, "schemaVersion", SCHEMA_VERSION, 1, 1, "", errors)
	follow_magnifier = _parse_bool(raw, "followMagnifier", True, "", errors)
	source_caret_mode = _parse_enum(
		raw,
		"sourceCaretMode",
		("virtual", "follow"),
		"virtual",
		"",
		errors,
	)
	return_to_source = _parse_bool(raw, "returnToSourceOnStop", False, "", errors)
	max_snapshot = _parse_int(
		raw,
		"maxSnapshotCharacters",
		DEFAULT_MAX_SNAPSHOT_CHARACTERS,
		MIN_SNAPSHOT_CHARACTERS,
		MAX_SNAPSHOT_CHARACTERS,
		"",
		errors,
	)
	speech_rate = _parse_int(
		raw,
		"speechRatePercent",
		DEFAULT_SPEECH_RATE,
		MIN_SPEECH_RATE,
		MAX_SPEECH_RATE,
		"",
		errors,
	)
	in_place_raw = _section(raw, "inPlace", errors)
	in_place = InPlaceSettings(
		highlightGranularity=_parse_enum(
			in_place_raw,
			"highlightGranularity",
			GRANULARITIES,
			"word",
			"inPlace.",
			errors,
		),
		highlightColor=_parse_color(
			in_place_raw,
			"highlightColor",
			"#FFFF00",
			"inPlace.",
			errors,
		),
		highlightWidth=_parse_int(
			in_place_raw,
			"highlightWidth",
			3,
			1,
			20,
			"inPlace.",
			errors,
		),
	)
	ticker_raw = _section(raw, "ticker", errors)
	ticker = TickerSettings(
		position=_parse_enum(
			ticker_raw,
			"position",
			TICKER_POSITIONS,
			"bottom",
			"ticker.",
			errors,
			aliases={"centre": "center"},
		),
		monitor=_parse_enum(
			ticker_raw,
			"monitor",
			TICKER_MONITORS,
			"source",
			"ticker.",
			errors,
		),
		fullscreen=_parse_bool(ticker_raw, "fullscreen", False, "ticker.", errors),
		wordsPerMinute=_parse_int(
			ticker_raw,
			"wordsPerMinute",
			120,
			20,
			1000,
			"ticker.",
			errors,
		),
		updateIntervalMs=_parse_int(
			ticker_raw,
			"updateIntervalMs",
			33,
			20,
			60,
			"ticker.",
			errors,
		),
		fontFamily=_parse_font(
			ticker_raw,
			"fontFamily",
			"Segoe UI",
			"ticker.",
			errors,
			installedFonts,
		),
		fontSizePt=_parse_int(
			ticker_raw,
			"fontSizePt",
			36,
			8,
			200,
			"ticker.",
			errors,
		),
		foregroundColor=_parse_color(
			ticker_raw,
			"foregroundColor",
			"#FFFFFF",
			"ticker.",
			errors,
		),
		backgroundColor=_parse_color(
			ticker_raw,
			"backgroundColor",
			"#000000",
			"ticker.",
			errors,
		),
	)
	reader_raw = _section(raw, "reader", errors)
	reader = ReaderSettings(
		speechEnabled=_parse_bool(reader_raw, "speechEnabled", True, "reader.", errors),
		autoScroll=_parse_bool(reader_raw, "autoScroll", True, "reader.", errors),
		fullscreen=_parse_bool(reader_raw, "fullscreen", False, "reader.", errors),
		fontFamily=_parse_font(
			reader_raw,
			"fontFamily",
			"Segoe UI",
			"reader.",
			errors,
			installedFonts,
		),
		fontSizePt=_parse_int(
			reader_raw,
			"fontSizePt",
			28,
			8,
			200,
			"reader.",
			errors,
		),
		foregroundColor=_parse_color(
			reader_raw,
			"foregroundColor",
			"#000000",
			"reader.",
			errors,
		),
		backgroundColor=_parse_color(
			reader_raw,
			"backgroundColor",
			"#FFFFFF",
			"reader.",
			errors,
		),
		highlightColor=_parse_color(
			reader_raw,
			"highlightColor",
			"#FFFF00",
			"reader.",
			errors,
		),
	)
	settings = ReadingSettings(
		schemaVersion=schema_version,
		followMagnifier=follow_magnifier,
		sourceCaretMode=source_caret_mode,
		returnToSourceOnStop=return_to_source,
		maxSnapshotCharacters=max_snapshot,
		speechRatePercent=speech_rate,
		inPlace=in_place,
		ticker=ticker,
		reader=reader,
	)
	return settings, errors


_lastWarningAt = None
_lastWarningKey = None
_WARNING_INTERVAL = 30.0


def load_reading_settings(warn=None, now=None):
	"""Read validated reading preferences from config and emit a rate-limited static warning."""
	global _lastWarningAt, _lastWarningKey
	from .. import shared

	raw = shared.readValue(("nvdaVisualTools", "reading"), {})
	settings, errors = parse_reading_settings(raw, available_font_families() or None)
	if errors:
		key = tuple(sorted(set(errors)))
		current = now() if now is not None else time.monotonic()
		if _lastWarningKey != key or _lastWarningAt is None or current - _lastWarningAt >= _WARNING_INTERVAL:
			_lastWarningKey = key
			_lastWarningAt = current
			if warn is not None:
				warn(key)
			else:
				try:
					from logHandler import log

					log.warning(
						"Visual Tools: invalid reading settings replaced with defaults (%s)",
						", ".join(key),
					)
				except Exception:
					pass
	return settings


def save_reading_settings(settings):
	"""Write normalized preferences to the add-on reading section."""
	from .. import shared

	normalized, errors = parse_reading_settings(
		settings.to_config_dict(),
		available_font_families() or None,
	)
	if errors:
		return False
	return bool(shared.writeValue(("nvdaVisualTools", "reading"), normalized.to_config_dict()))
