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
		if not coordinator or not hasattr(coordinator, "get"):
			_removeAddonConfig()
			return
		legacySuppress = _toBool(coordinator.get("suppressBuiltIn"), False)
		suppressMagnifier = _toBool(
			coordinator.get("suppressMagnifier"),
			legacySuppress,
		)
		suppressHighlighter = _toBool(
			coordinator.get("suppressHighlighter"),
			legacySuppress,
		)
		if suppressMagnifier:
			config.conf["magnifier"]["enabled"] = _toBool(
				coordinator.get("builtInMagnifierSnapshot"),
				False,
			)
		if suppressHighlighter:
			try:
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = _toBool(
					coordinator.get("builtInHighlighterSnapshot"),
					False,
				)
			except Exception:
				pass
		_removeAddonConfig()
		log.info("Visual Tools: restored built-in features on uninstall")
	except Exception:
		log.error("Visual Tools: uninstall restore failed", exc_info=True)


def _removeAddonConfig():
	"""Remove the add-on's own config so a reinstall never inherits stale suppression state.

	``config.conf`` is NVDA's ConfigManager, which exposes get/set/contains but has no public
	way to delete a section. Removing the section from each underlying ConfigObj profile
	(plus the generated spec and root-section cache) is the only way to persist that deletion,
	including for active non-base profiles where the profile must be marked dirty. Every
	private access is feature-detected and optional: if NVDA's internals change, the public
	fallback clears the section via ``conf.pop`` or replaces it with an empty section, and
	the rest is skipped rather than risking config corruption or a crash during uninstall.
	"""
	conf = config.conf
	try:
		profiles = getattr(conf, "profiles", None)
		if profiles is not None:
			dirtyProfiles = getattr(conf, "_dirtyProfiles", None)
			for index, profile in enumerate(profiles):
				if "nvdaVisualTools" not in profile:
					continue
				del profile["nvdaVisualTools"]
				if index:
					name = getattr(profile, "name", None)
					if name and dirtyProfiles is not None:
						dirtyProfiles.add(name)
			spec = getattr(conf, "spec", None)
			if spec is not None and "nvdaVisualTools" in spec:
				del spec["nvdaVisualTools"]
			rootSection = getattr(conf, "rootSection", None)
			cache = getattr(rootSection, "_cache", None)
			if cache is not None:
				cache.pop("nvdaVisualTools", None)
		else:
			pop = getattr(conf, "pop", None)
			if pop is not None:
				pop("nvdaVisualTools", None)
			else:
				try:
					conf["nvdaVisualTools"] = {}
				except Exception:
					pass
	except Exception:
		log.debugWarning("Visual Tools: could not remove add-on config section completely", exc_info=True)
	try:
		conf.save()
	except Exception:
		pass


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
