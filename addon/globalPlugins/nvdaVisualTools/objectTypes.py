# SPDX-License-Identifier: GPL-2.0-or-later
"""Object-type rules and style resolution (pure logic; no NVDA imports).

Config values arrive as strings (M0 finding #52), so every field is parsed defensively.
"""

import re
from dataclasses import dataclass, field

COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
STYLES = ("solid", "dash", "dot", "dash-dot", "dash-dot-dot")
#: Highlight targets a rule can be limited to; empty string means any target.
CONTEXTS = ("focus", "navigator", "review", "browse", "math")
MAX_RULES = 200
MAX_TEXT_FIELD = 256
#: Reserved layered-window transparency key color (DESIGN.md 6.5). Outlines using this
#: color are nudged at paint time so they stay visible; the UI warns about it.
COLOR_KEY_COLOR = "#FF00FF"


@dataclass
class Style:
	color: str = "#FF0000"
	width: int = 3
	style: str = "solid"
	margin: int = 5

	def clamped(self):
		return Style(
			color=self.color if isinstance(self.color, str) and COLOR_RE.match(self.color) else "#FF0000",
			width=_toInt(self.width, 3, 1, 20),
			style=self.style if self.style in STYLES else "solid",
			margin=_toInt(self.margin, 5, 0, 20),
		)


@dataclass
class Rule:
	priority: int = 50
	context: str = ""
	role: str = ""
	appName: str = ""
	windowClassName: str = ""
	style: Style = field(default_factory=Style)
	enabled: bool = True


def _toInt(value, default, minimum=None, maximum=None):
	try:
		result = int(value)
	except (TypeError, ValueError):
		return default
	if minimum is not None:
		result = max(minimum, result)
	if maximum is not None:
		result = min(maximum, result)
	return result


def _toBool(value, default=False):
	if isinstance(value, bool):
		return value
	if isinstance(value, str):
		normalized = value.strip().lower()
		if normalized in ("true", "1", "yes", "on"):
			return True
		if normalized in ("false", "0", "no", "off", ""):
			return False
	return default


def _text(value):
	if not isinstance(value, str):
		try:
			value = str(value or "")
		except Exception:
			value = ""
	return value.strip()[:MAX_TEXT_FIELD]


def parseStyle(raw):
	raw = raw or {}
	if not hasattr(raw, "get"):
		return Style().clamped()
	return Style(
		color=_text(raw.get("color")) or "#FF0000",
		width=_toInt(raw.get("width"), 3, 1, 20),
		style=_text(raw.get("style")) or "solid",
		margin=_toInt(raw.get("margin"), 5, 0, 20),
	).clamped()


def parseRule(raw, validRoleNames):
	raw = raw or {}
	if not hasattr(raw, "get"):
		return None, "not a rule section"
	role = _text(raw.get("role")).upper()
	if role and validRoleNames and role not in validRoleNames:
		return None, "unknown role %r" % role
	context = _text(raw.get("context")).lower()
	if context and context not in CONTEXTS:
		return None, "unknown context %r" % context
	return (
		Rule(
			priority=_toInt(raw.get("priority"), 50, 0, 10000),
			context=context,
			role=role,
			appName=_text(raw.get("appName")),
			windowClassName=_text(raw.get("windowClassName")),
			style=parseStyle(raw),
			enabled=_toBool(raw.get("enabled"), True),
		),
		None,
	)


def parseRules(rawRules, validRoleNames=frozenset(), maxRules=MAX_RULES):
	"""Return (rules sorted by priority, errors). Invalid rules are skipped, never raised."""
	rules = []
	errors = []
	if rawRules is None:
		return rules, errors
	if hasattr(rawRules, "items"):
		entries = list(rawRules.items())
	elif hasattr(rawRules, "keys"):
		entries = [(key, rawRules[key]) for key in rawRules.keys()]
	else:
		return rules, ["rules is not a section"]
	for name, raw in entries:
		try:
			rule, error = parseRule(raw, validRoleNames)
		except Exception as parseError:
			errors.append("%s: %s" % (name, parseError))
			continue
		if error:
			errors.append("%s: %s" % (name, error))
			continue
		if rule is not None and rule.enabled:
			rules.append(rule)
	rules.sort(key=lambda item: item.priority)
	if len(rules) > maxRules:
		errors.append("too many outline rules; keeping first %d by priority" % maxRules)
		del rules[maxRules:]
	return rules, errors


def _roleName(obj):
	try:
		role = getattr(obj, "role", "")
		return getattr(role, "name", str(role or "")).upper()
	except Exception:
		return ""


def _appName(obj):
	try:
		appModule = getattr(obj, "appModule", None)
		return str(getattr(appModule, "appName", "") or "").casefold()
	except Exception:
		return ""


def _windowClassName(obj):
	try:
		return str(getattr(obj, "windowClassName", "") or "")
	except Exception:
		return ""


def ruleMatches(rule, obj, context=""):
	if rule.context and rule.context != context:
		return False
	if rule.role and rule.role != _roleName(obj):
		return False
	if rule.appName and rule.appName.casefold() != _appName(obj):
		return False
	if rule.windowClassName and rule.windowClassName != _windowClassName(obj):
		return False
	return True


def resolveStyle(obj, rules, default, context=""):
	for rule in rules:
		try:
			if ruleMatches(rule, obj, context):
				return rule.style
		except Exception:
			continue
	return default
