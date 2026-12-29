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
	"""Restore built-in values from one profile's suppression snapshot.

	Returns True when restoration completed (or nothing needed restoring). Returns
	False when a restore attempt failed: the caller must then preserve this profile's
	coordinator snapshot section so a reinstall can repair the built-in settings.
	"""
	if not section or not hasattr(section, "get"):
		return True
	coordinator = section.get("coordinator")
	if not coordinator or not hasattr(coordinator, "get"):
		return True
	legacySuppress = _toBool(coordinator.get("suppressBuiltIn"), False)
	suppressMagnifier = _toBool(
		coordinator.get("suppressMagnifier"),
		legacySuppress,
	)
	suppressHighlighter = _toBool(
		coordinator.get("suppressHighlighter"),
		legacySuppress,
	)
	ok = True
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
				ok = False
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
				ok = False
	return ok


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
		# Profiles whose restore attempt failed keep their coordinator snapshot section so
		# a reinstall can repair the built-in settings; deleting those snapshots would
		# permanently lose the user's original built-in values with no repair path.
		failedProfiles = []
		if profiles is not None:
			# Restore every loaded profile from its own suppression snapshot. Non-active
			# profiles may still hold the post-save in-memory suppressed value, so only
			# restoring the active profile before deleting the snapshot would persist a
			# disabled built-in setting for those profiles.
			for profile in profiles:
				try:
					if not _restoreBuiltInsFromSection(profile.get("nvdaVisualTools"), profile):
						failedProfiles.append(profile)
				except Exception:
					log.error(
						"Visual Tools: uninstall restore failed for a configuration profile",
						exc_info=True,
					)
					failedProfiles.append(profile)
		else:
			if not _restoreBuiltInsFromSection(conf.get("nvdaVisualTools"), conf):
				failedProfiles.append(conf)
		_removeAddonConfig(keepSnapshotsFor=failedProfiles)
		if failedProfiles:
			log.warning(
				"Visual Tools: uninstall restore incomplete; suppression snapshots kept for %d profile(s)",
				len(failedProfiles),
			)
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


def _removeAddonConfig(keepSnapshotsFor=()):
	"""Remove the add-on's own config so a reinstall never inherits stale suppression state.

	``config.conf`` is NVDA's ConfigManager, which exposes get/set/contains but has no public
	way to delete a section. Removing the section from each underlying ConfigObj profile
	(plus the generated spec and root-section cache) is the only way to persist that deletion,
	including for active non-base profiles where the profile must be marked dirty. Every
	private access is feature-detected and optional: if NVDA's internals change, the public
	fallback clears the section via ``conf.pop`` or replaces it with an empty section, and
	the rest is skipped rather than risking config corruption or a crash during uninstall.

	Profiles listed in ``keepSnapshotsFor`` keep their ``nvdaVisualTools\\coordinator``
	snapshot section (everything else is still removed): their restore attempt failed, and
	the snapshots are the only record of the user's original built-in settings.
	"""
	conf = config.conf
	keepSnapshotsFor = list(keepSnapshotsFor)
	try:
		profiles = getattr(conf, "profiles", None)
		if profiles is not None:
			dirtyProfiles = getattr(conf, "_dirtyProfiles", None)
			for index, profile in enumerate(profiles):
				if "nvdaVisualTools" not in profile:
					continue
				if profile in keepSnapshotsFor:
					section = profile["nvdaVisualTools"]
					for key in list(section.keys()):
						if key != "coordinator":
							del section[key]
					log.debugWarning(
						"Visual Tools: kept coordinator snapshots for a profile whose restore failed",
					)
				else:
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
				if keepSnapshotsFor:
					# Preserve the cached coordinator sections for the failed profiles.
					for profile in keepSnapshotsFor:
						if "nvdaVisualTools" in profile:
							cache["nvdaVisualTools"] = profile["nvdaVisualTools"]
				else:
					cache.pop("nvdaVisualTools", None)
		else:
			if conf in keepSnapshotsFor and "nvdaVisualTools" in conf:
				section = conf["nvdaVisualTools"]
				for key in list(section.keys()):
					if key != "coordinator":
						del section[key]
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
