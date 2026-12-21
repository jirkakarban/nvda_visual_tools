# SPDX-License-Identifier: GPL-2.0-or-later
"""Restore built-in Vision features when the add-on is uninstalled (DESIGN.md 7.8)."""

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
from logHandler import log  # noqa: E402


def onInstall():
	pass


def _setNestedValue(target, path, value):
	node = target
	for key in path[:-1]:
		try:
			node = node[key]
		except (KeyError, TypeError):
			node[key] = {}
			node = node[key]
	node[path[-1]] = value


def _restoreBuiltInsFromSection(section, target):
	if not section or not hasattr(section, "get"):
		return
	coordinator = section.get("coordinator")
	if not coordinator or not hasattr(coordinator, "get"):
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
		snapshot = _snapshotBool(coordinator.get("builtInMagnifierSnapshot"))
		if snapshot is None:
			log.warning(
				"Visual Tools: missing magnifier snapshot on uninstall; preserving current built-in value",
			)
		else:
			try:
				_setNestedValue(target, ("magnifier", "enabled"), snapshot)
			except Exception:
				log.error(
					"Visual Tools: failed to restore built-in magnifier on uninstall",
					exc_info=True,
				)
	if suppressHighlighter:
		snapshot = _snapshotBool(coordinator.get("builtInHighlighterSnapshot"))
		if snapshot is None:
			log.warning(
				"Visual Tools: missing highlighter snapshot on uninstall; preserving current built-in value",
			)
		else:
			try:
				_setNestedValue(target, ("vision", "NVDAHighlighter", "enabled"), snapshot)
			except Exception:
				log.error(
					"Visual Tools: failed to restore built-in highlighter on uninstall",
					exc_info=True,
				)


def onUninstall():
	try:
		# When the add-on is still loaded, tear down live reading/rendering/provider state
		# before restoring config snapshots. If unavailable (for example a deferred
		# removal), config-only restoration defers active changes to the next NVDA restart.
		try:
			from globalPlugins.nvdaVisualTools import shared

			coordinator = shared.getCoordinator()
			if coordinator is not None and hasattr(coordinator, "shutdownForRemoval"):
				coordinator.shutdownForRemoval()
		except Exception:
			log.debugWarning("Visual Tools: live shutdown unavailable on uninstall; restoring config only")
		conf = config.conf
		profiles = getattr(conf, "profiles", None)
		if profiles is not None:
			# Restore every loaded profile from its own suppression snapshot. Non-active
			# profiles may still hold the post-save in-memory suppressed value, so only
			# restoring the active profile before deleting the snapshot would persist a
			# disabled built-in setting for those profiles.
			for profile in profiles:
				try:
					_restoreBuiltInsFromSection(profile.get("nvdaVisualTools"), profile)
				except Exception:
					log.error(
						"Visual Tools: uninstall restore failed for a configuration profile",
						exc_info=True,
					)
		else:
			_restoreBuiltInsFromSection(conf.get("nvdaVisualTools"), conf)
		_removeAddonConfig()
		log.info("Visual Tools: restored built-in features on uninstall")
	except Exception:
		log.error("Visual Tools: uninstall restore failed", exc_info=True)
		try:
			_removeAddonConfig()
		except Exception:
			log.debugWarning("Visual Tools: uninstall config cleanup failed", exc_info=True)


def _snapshotBool(value):
	if isinstance(value, bool):
		return value
	if isinstance(value, str):
		normalized = value.strip().lower()
		if normalized in ("true", "1", "yes", "on"):
			return True
		if normalized in ("false", "0", "no", "off", ""):
			return False
	return None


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
					elif name:
						log.debugWarning(
							"Visual Tools: active profile internals unavailable during uninstall",
						)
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
					log.error(
						"Visual Tools: could not clear add-on config section on uninstall",
						exc_info=True,
					)
	except Exception:
		log.debugWarning("Visual Tools: could not remove add-on config section completely", exc_info=True)
	try:
		conf.save()
	except Exception:
		log.error("Visual Tools: could not save configuration after uninstall cleanup", exc_info=True)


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
