"""Session-scoped coordination between the add-on magnifier and NVDA's built-in features."""

import datetime

import ctypes

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
import globalCommands  # noqa: E402
import ui  # noqa: E402
import wx  # noqa: E402
from logHandler import log  # noqa: E402

from . import nvdaCompat, shared
from .magnifier.base import MagnifierController
from .magnifier.config import MagnifierSettings
from .magnifier.errorHandling import MagnifierStartError

COORDINATOR_PATH = ("nvdaVisualTools", "coordinator")


class Coordinator:
	def __init__(self):
		self.settings = MagnifierSettings()
		self.magnifier = MagnifierController(self.settings)
		self._suppressMagnifier = False
		self._snapshotMagnifier = None
		self._suppressHighlighter = False
		self._snapshotHighlighter = None
		self._saveGuardRegistered = False
		self._secureDesktopRegistered = False
		self._profileSwitchRegistered = False
		self._displayChangeRegistered = False
		self._highlighterCheckTimer = None

	# --- lifecycle -------------------------------------------------------------------------

	def onPluginInit(self):
		"""Runs before `_magnifier.initialize()` in core.py; only config changes are safe here."""
		shared.ensureVisionSpecs()
		self._repairStaleSnapshot()
		self._takeOverAtStartup()
		self._registerSecureDesktop()
		self._registerProfileSwitch()
		self._registerDisplayChange()

	def _takeOverAtStartup(self):
		"""Take over both built-ins atomically; their snapshots must not overwrite each other."""
		magnifierEnabled = self.settings.enabled
		highlighterEnabled = self._addonHighlighterEnabled()
		if not magnifierEnabled and not highlighterEnabled:
			return
		legacySuppress = shared.toBool(
			shared.readValue(COORDINATOR_PATH + ("suppressBuiltIn",), False),
		)
		storedSuppressMagnifier = shared.toBool(
			shared.readValue(
				COORDINATOR_PATH + ("suppressMagnifier",),
				legacySuppress and magnifierEnabled,
			),
		)
		storedSuppressHighlighter = shared.toBool(
			shared.readValue(
				COORDINATOR_PATH + ("suppressHighlighter",),
				legacySuppress and highlighterEnabled,
			),
		)
		if magnifierEnabled:
			self._snapshotMagnifier = (
				shared.toBool(shared.readValue(COORDINATOR_PATH + ("builtInMagnifierSnapshot",), False))
				if storedSuppressMagnifier
				else self._builtInMagnifierEnabled()
			)
			self._stopActiveBuiltInMagnifier()
			config.conf["magnifier"]["enabled"] = False
			self._suppressMagnifier = True
		if highlighterEnabled:
			self._snapshotHighlighter = (
				shared.toBool(shared.readValue(COORDINATOR_PATH + ("builtInHighlighterSnapshot",), False))
				if storedSuppressHighlighter
				else self._builtInHighlighterEnabled()
			)
			self._terminateActiveBuiltInHighlighter()
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			self._suppressHighlighter = True
		self._registerSaveGuard()
		self._writeSnapshot()
		log.info(
			"Visual Tools: startup suppression magnifier=%s(%s) highlighter=%s(%s)",
			self._suppressMagnifier,
			self._snapshotMagnifier,
			self._suppressHighlighter,
			self._snapshotHighlighter,
		)

	def postStartup(self):
		"""Runs after the core event loop starts; safe to touch wx/GUI and the Magnification API."""
		log.info("Visual Tools: post-startup (enabled=%s)", self.settings.enabled)
		if self.settings.enabled and not self.magnifier.isActive:
			self._startMagnifier()
		# The vision framework initializes providers from a queued postGuiInit action.
		self._highlighterCheckTimer = wx.CallLater(1500, self._checkHighlighterStart)

	def onPluginTerminate(self):
		if self._highlighterCheckTimer is not None:
			try:
				self._highlighterCheckTimer.Stop()
			except Exception:
				pass
			self._highlighterCheckTimer = None
		try:
			self._terminateAddonHighlighter()
			self.magnifier.stop(persist=False)
		finally:
			self._restoreBuiltInMagnifier(start=False)
			self._restoreBuiltInHighlighter(start=False)
			self._unregisterSaveGuard()
			self._unregisterSecureDesktop()
			self._unregisterProfileSwitch()
			self._unregisterDisplayChange()

	# --- magnifier user intent -------------------------------------------------------------

	def setMagnifierEnabled(self, enabled):
		if enabled:
			if self.magnifier.isActive:
				if not self.settings.enabled:
					self.settings.enabled = True
					self.settings.save()
				return
			self._takeOverMagnifier()
			self.settings.enabled = True
			self.settings.save()
			self._startMagnifier()
		else:
			if not self.magnifier.isActive:
				if self._suppressMagnifier:
					self._restoreBuiltInMagnifier(start=True)
				self.settings.enabled = False
				self.settings.save()
				return
			self.magnifier.stop(persist=True)
			self._restoreBuiltInMagnifier(start=True)
			# Translators: Announced when the Visual Tools magnifier is disabled.
			ui.message(_("Visual Tools magnifier disabled"))

	def toggleMagnifier(self):
		self.setMagnifierEnabled(not self.settings.enabled)

	def _startMagnifier(self):
		try:
			self.magnifier.start()
		except MagnifierStartError as error:
			# Keep user intent (settings.enabled) unchanged so the user can retry after the
			# conflict or screen-curtain condition clears.
			self.settings.lastError = error.message
			self.settings.save()
			log.warning("Visual Tools magnifier start failed: %s", error.message)
			self._restoreBuiltInMagnifier(start=True)
			ui.message(error.message)
		except Exception:
			log.error("Visual Tools magnifier failed to start", exc_info=True)
			# Persist only a static identifier, never an arbitrary exception message that
			# could contain application content or paths.
			# Translators: Announced when the magnifier fails unexpectedly.
			message = _("The magnifier could not start.")
			self.settings.lastError = message
			self.settings.save()
			self._restoreBuiltInMagnifier(start=True)
			ui.message(message)
		else:
			# Translators: Announced when the Visual Tools magnifier starts.
			ui.message(_("Visual Tools magnifier enabled"))

	# --- built-in suppression --------------------------------------------------------------

	def _takeOverMagnifier(self):
		if self._suppressMagnifier:
			self._stopActiveBuiltInMagnifier()
			return
		if self._storedSuppress("suppressMagnifier"):
			# Preserve the original snapshot across a crash/restart.
			self._snapshotMagnifier = shared.toBool(
				shared.readValue(COORDINATOR_PATH + ("builtInMagnifierSnapshot",), False),
			)
		else:
			self._snapshotMagnifier = self._builtInMagnifierEnabled()
		self._stopActiveBuiltInMagnifier()
		config.conf["magnifier"]["enabled"] = False
		self._suppressMagnifier = True
		self._registerSaveGuard()
		self._writeSnapshot()
		log.info("Visual Tools: built-in magnifier suppressed (snapshot=%s)", self._snapshotMagnifier)

	def _restoreBuiltInMagnifier(self, start):
		if self._snapshotMagnifier is None:
			return
		config.conf["magnifier"]["enabled"] = self._snapshotMagnifier
		wasSuppressed = self._suppressMagnifier
		self._suppressMagnifier = False
		if start and wasSuppressed and self._snapshotMagnifier:
			if self.magnifier.detectsWindowsMagnifier():
				log.info("Visual Tools: Windows Magnifier is running; not starting the built-in magnifier")
			else:
				try:
					globalCommands.commands.script_toggleMagnifier(None)
				except Exception:
					log.debugWarning("Visual Tools: could not restore the built-in magnifier", exc_info=True)
		self._writeSnapshot(active=self._suppressHighlighter)

	@staticmethod
	def _builtInMagnifierEnabled():
		return shared.toBool(shared.readValue(["magnifier", "enabled"], False))

	@staticmethod
	def _builtInHighlighterEnabled():
		return shared.toBool(shared.readValue(["vision", "NVDAHighlighter", "enabled"], False))

	@staticmethod
	def _addonHighlighterEnabled():
		return shared.toBool(shared.readValue(["vision", "nvdaVisualToolsHighlighter", "enabled"], False))

	@staticmethod
	def _activeHighlighterIds():
		try:
			import vision

			return [info.providerId for info in vision.handler.getActiveProviderInfos()]
		except Exception:
			return []

	@staticmethod
	def _storedSuppress(key):
		legacy = shared.toBool(
			shared.readValue(COORDINATOR_PATH + ("suppressBuiltIn",), False),
		)
		return shared.toBool(shared.readValue(COORDINATOR_PATH + (key,), legacy))

	@staticmethod
	def _stopActiveBuiltInMagnifier():
		try:
			if not Coordinator._builtInMagnificationActive():
				return
			globalCommands.commands.script_toggleMagnifier(None)
		except Exception:
			log.debugWarning("Visual Tools: could not stop the built-in magnifier", exc_info=True)

	@classmethod
	def _terminateActiveBuiltInHighlighter(cls):
		try:
			import vision

			if "NVDAHighlighter" not in cls._activeHighlighterIds():
				return
			info = vision.handler.getProviderInfo("NVDAHighlighter")
			vision.handler.terminateProvider(info, saveSettings=False)
		except Exception:
			log.debugWarning("Visual Tools: could not terminate the built-in highlighter", exc_info=True)

	@classmethod
	def _terminateAddonHighlighter(cls):
		try:
			import vision

			if "nvdaVisualToolsHighlighter" not in cls._activeHighlighterIds():
				return
			info = vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
			vision.handler.terminateProvider(info, saveSettings=False)
		except Exception:
			log.debugWarning("Visual Tools: could not terminate the add-on highlighter", exc_info=True)

	@staticmethod
	def _activeHighlighterInstance():
		try:
			import vision

			info = vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
			return vision.handler.getProviderInstance(info)
		except Exception:
			return None

	def _checkHighlighterStart(self):
		"""Post-start configured-vs-active check (DESIGN.md 6.7)."""
		if not self._suppressHighlighter:
			return
		active = self._activeHighlighterIds()
		if "nvdaVisualToolsHighlighter" in active:
			if "NVDAHighlighter" in active:
				# Strict exclusivity: the two highlighter instances share one GDI+ token.
				log.warning("Visual Tools: both highlighters are active; stopping the built-in")
				self._terminateActiveBuiltInHighlighter()
			return
		log.warning("Visual Tools: add-on highlighter did not start; restoring the built-in")
		self._restoreBuiltInHighlighter(start=True)
		# Translators: The add-on highlighter did not start; the built-in was restored.
		ui.message(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))

	def _restoreBuiltInHighlighter(self, start):
		if self._snapshotHighlighter is None:
			return
		# Strict GDI+ ordering: the add-on instance must be gone before the built-in starts.
		self._terminateAddonHighlighter()
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = self._snapshotHighlighter
		wasSuppressed = self._suppressHighlighter
		self._suppressHighlighter = False
		if start and wasSuppressed and self._snapshotHighlighter:
			try:
				import vision

				if "NVDAHighlighter" not in self._activeHighlighterIds():
					info = vision.handler.getProviderInfo("NVDAHighlighter")
					vision.handler.initializeProvider(info)
			except Exception:
				log.debugWarning("Visual Tools: could not restore the built-in highlighter", exc_info=True)
		self._writeSnapshot(active=self._suppressMagnifier)

	# --- runtime highlighter control (settings panel) ---------------------------------------

	def setHighlighterEnabled(self, enabled, providerControl):
		"""Enable/disable the add-on provider through the vision panel, preserving exclusivity."""
		if enabled:
			if providerControl.getProviderInstance() is not None:
				if "NVDAHighlighter" in self._activeHighlighterIds():
					self._terminateActiveBuiltInHighlighter()
				return True
			if not self._suppressHighlighter:
				self._snapshotHighlighter = self._builtInHighlighterEnabled()
				self._terminateActiveBuiltInHighlighter()
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
				self._suppressHighlighter = True
				self._registerSaveGuard()
				self._writeSnapshot()
			try:
				ok = providerControl.startProvider()
			except Exception:
				log.error("Visual Tools: could not start the highlighter provider", exc_info=True)
				ok = False
			if not ok:
				self._restoreBuiltInHighlighter(start=True)
				# Translators: The add-on highlighter did not start; the built-in was restored.
				ui.message(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))
			return ok
		if providerControl.getProviderInstance() is not None:
			try:
				if not providerControl.terminateProvider():
					log.warning("Visual Tools: highlighter provider termination failed")
					return False
			except Exception:
				log.error("Visual Tools: could not terminate the highlighter provider", exc_info=True)
				return False
		self._restoreBuiltInHighlighter(start=True)
		return True

	def restoreBuiltInFeatures(self):
		"""Manual escape hatch: stop both add-on features, persist them as disabled, and restore the
		built-in values. Persisting matters: otherwise the next NVDA start takes over again even
		though the settings panel shows the add-on features as unchecked."""
		try:
			self.settings.enabled = False
			config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = False
		except Exception:
			log.debugWarning("Visual Tools: could not persist disabled state on restore", exc_info=True)
		try:
			if self.magnifier.isActive:
				self.magnifier.stop(persist=False)
			self._restoreBuiltInMagnifier(start=True)
		except Exception:
			log.error("Visual Tools: restore magnifier failed", exc_info=True)
		try:
			self._terminateAddonHighlighter()
			self._restoreBuiltInHighlighter(start=True)
		except Exception:
			log.error("Visual Tools: restore highlighter failed", exc_info=True)
		try:
			config.conf.save()
		except Exception:
			pass
		# Translators: Announced when the user restores the built-in magnifier and highlighter.
		ui.message(_("Built-in magnifier and highlight restored."))

	@staticmethod
	def _builtInMagnificationActive():
		try:
			effect = nvdaCompat.magnification.MAGCOLOREFFECT()
			nvdaCompat.magnification.MagGetFullscreenColorEffect(ctypes.byref(effect))
			return True
		except Exception:
			return False

	# --- save guard ------------------------------------------------------------------------

	def _registerSaveGuard(self):
		if self._saveGuardRegistered:
			return
		config.pre_configSave.register(self._onPreSave)
		config.post_configSave.register(self._onPostSave)
		self._saveGuardRegistered = True

	def _unregisterSaveGuard(self):
		if not self._saveGuardRegistered:
			return
		try:
			config.pre_configSave.unregister(self._onPreSave)
			config.post_configSave.unregister(self._onPostSave)
		except Exception:
			pass
		self._saveGuardRegistered = False

	def _onPreSave(self):
		if self._suppressMagnifier and self._snapshotMagnifier is not None:
			config.conf["magnifier"]["enabled"] = self._snapshotMagnifier
		if self._suppressHighlighter and self._snapshotHighlighter is not None:
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = self._snapshotHighlighter

	def _onPostSave(self):
		if self._suppressMagnifier:
			config.conf["magnifier"]["enabled"] = False
		if self._suppressHighlighter:
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False

	# --- persisted snapshot / repair -------------------------------------------------------

	def _writeSnapshot(self, active=None):
		try:
			shared.writeValue(
				COORDINATOR_PATH + ("builtInMagnifierSnapshot",),
				bool(self._snapshotMagnifier),
			)
			shared.writeValue(
				COORDINATOR_PATH + ("builtInHighlighterSnapshot",),
				bool(self._snapshotHighlighter),
			)
			shared.writeValue(
				COORDINATOR_PATH + ("suppressMagnifier",),
				bool(self._suppressMagnifier),
			)
			shared.writeValue(
				COORDINATOR_PATH + ("suppressHighlighter",),
				bool(self._suppressHighlighter),
			)
			# Legacy flag kept for downgrades; restore logic uses the per-feature flags.
			shared.writeValue(
				COORDINATOR_PATH + ("suppressBuiltIn",),
				bool(self._suppressMagnifier or self._suppressHighlighter),
			)
			shared.writeValue(
				COORDINATOR_PATH + ("snapshotTimestamp",),
				datetime.datetime.now().isoformat(timespec="seconds"),
			)
			if self._suppressMagnifier or self._suppressHighlighter:
				config.conf.save()
		except Exception:
			log.debugWarning("Visual Tools: could not write coordinator snapshot", exc_info=True)

	def _repairStaleSnapshot(self):
		"""If an add-on feature is off but its suppression flag survived, restore that built-in."""
		try:
			repaired = False
			if self._storedSuppress("suppressMagnifier") and not self.settings.enabled:
				config.conf["magnifier"]["enabled"] = shared.toBool(
					shared.readValue(COORDINATOR_PATH + ("builtInMagnifierSnapshot",), False),
				)
				shared.writeValue(COORDINATOR_PATH + ("suppressMagnifier",), False)
				repaired = True
			if self._storedSuppress("suppressHighlighter") and not self._addonHighlighterEnabled():
				try:
					config.conf["vision"]["NVDAHighlighter"]["enabled"] = shared.toBool(
						shared.readValue(
							COORDINATOR_PATH + ("builtInHighlighterSnapshot",),
							False,
						),
					)
				except Exception:
					pass
				shared.writeValue(COORDINATOR_PATH + ("suppressHighlighter",), False)
				repaired = True
			if repaired:
				shared.writeValue(
					COORDINATOR_PATH + ("suppressBuiltIn",),
					bool(self._suppressMagnifier or self._suppressHighlighter),
				)
				try:
					config.conf.save()
				except Exception:
					pass
				log.info("Visual Tools: repaired stale built-in suppression")
		except Exception:
			log.debugWarning("Visual Tools: stale snapshot repair failed", exc_info=True)

	# --- secure desktop --------------------------------------------------------------------

	def _registerSecureDesktop(self):
		if self._secureDesktopRegistered or nvdaCompat.secureDesktop is None:
			return
		try:
			nvdaCompat.secureDesktop.post_secureDesktopStateChange.register(self._onSecureDesktop)
			self._secureDesktopRegistered = True
		except Exception:
			log.debugWarning("Visual Tools: secure desktop hook failed", exc_info=True)

	def _unregisterSecureDesktop(self):
		if not self._secureDesktopRegistered:
			return
		try:
			nvdaCompat.secureDesktop.post_secureDesktopStateChange.unregister(self._onSecureDesktop)
		except Exception:
			pass
		self._secureDesktopRegistered = False

	def _onSecureDesktop(self, isSecureDesktop):
		instance = self._activeHighlighterInstance()
		if isSecureDesktop:
			self.magnifier.pause()
			if instance is not None and hasattr(instance, "suspend"):
				try:
					instance.suspend()
				except Exception:
					log.debugWarning("Visual Tools: could not suspend the highlighter", exc_info=True)
		else:
			self.magnifier.resume()
			if instance is not None and hasattr(instance, "resume"):
				try:
					instance.resume()
				except Exception:
					log.debugWarning("Visual Tools: could not resume the highlighter", exc_info=True)

	# --- display changes -------------------------------------------------------------------

	def _registerDisplayChange(self):
		if self._displayChangeRegistered or nvdaCompat.preHandleWindowMessage is None:
			return
		try:
			nvdaCompat.preHandleWindowMessage.register(self._onWindowMessage)
			self._displayChangeRegistered = True
		except Exception:
			log.debugWarning("Visual Tools: display-change hook failed", exc_info=True)

	def _unregisterDisplayChange(self):
		if not self._displayChangeRegistered:
			return
		try:
			nvdaCompat.preHandleWindowMessage.unregister(self._onWindowMessage)
		except Exception:
			pass
		self._displayChangeRegistered = False

	def _onWindowMessage(self, msg, wParam, lParam):
		if nvdaCompat.WindowMessage is not None and msg == nvdaCompat.WindowMessage.DISPLAY_CHANGE:
			try:
				self.magnifier.refreshDisplay()
			except Exception:
				log.debugWarning("Visual Tools: display refresh failed", exc_info=True)

	# --- profile switches ------------------------------------------------------------------

	def _registerProfileSwitch(self):
		if self._profileSwitchRegistered:
			return
		try:
			config.post_configProfileSwitch.register(self._onProfileSwitch)
			self._profileSwitchRegistered = True
		except Exception:
			log.debugWarning("Visual Tools: profile switch hook failed", exc_info=True)

	def _unregisterProfileSwitch(self):
		if not self._profileSwitchRegistered:
			return
		try:
			config.post_configProfileSwitch.unregister(self._onProfileSwitch)
		except Exception:
			pass
		self._profileSwitchRegistered = False

	def _onProfileSwitch(self, prevConf=None):
		"""Keep suppression aligned with the newly active profile before the vision handler syncs."""
		try:
			magnifierEnabled = self.settings.enabled
			if magnifierEnabled:
				if not self._suppressMagnifier:
					self._snapshotMagnifier = self._builtInMagnifierEnabled()
					self._registerSaveGuard()
				self._suppressMagnifier = True
				self._stopActiveBuiltInMagnifier()
				config.conf["magnifier"]["enabled"] = False
				if not self.magnifier.isActive:
					self._startMagnifier()
			elif self._suppressMagnifier:
				if self.magnifier.isActive:
					self.magnifier.stop(persist=False)
				self._restoreBuiltInMagnifier(start=True)
			highlighterEnabled = self._addonHighlighterEnabled()
			if highlighterEnabled:
				if not self._suppressHighlighter:
					self._snapshotHighlighter = self._builtInHighlighterEnabled()
					self._registerSaveGuard()
				self._suppressHighlighter = True
				self._terminateActiveBuiltInHighlighter()
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			elif self._suppressHighlighter:
				self._terminateAddonHighlighter()
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = self._snapshotHighlighter or False
				self._suppressHighlighter = False
			self._writeSnapshot(active=self._suppressMagnifier or self._suppressHighlighter)
		except Exception:
			log.debugWarning("Visual Tools: profile switch handling failed", exc_info=True)
