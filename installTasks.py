"""Restore built-in Vision features when the add-on is uninstalled (DESIGN.md 7.8)."""

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
from logHandler import log  # noqa: E402


def onInstall():
	pass


def onUninstall():
	try:
		section = config.conf.get("nvdaVisualTools")
		if not section:
			return
		coordinator = section.get("coordinator")
		if not coordinator:
			return
		suppress = _toBool(coordinator.get("suppressBuiltIn"), False)
		if suppress:
			config.conf["magnifier"]["enabled"] = _toBool(
				coordinator.get("builtInMagnifierSnapshot"),
				False,
			)
			try:
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = _toBool(
					coordinator.get("builtInHighlighterSnapshot"),
					False,
				)
			except Exception:
				pass
		config.conf.save()
		log.info("Visual Tools: restored built-in features on uninstall")
	except Exception:
		log.error("Visual Tools: uninstall restore failed", exc_info=True)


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
