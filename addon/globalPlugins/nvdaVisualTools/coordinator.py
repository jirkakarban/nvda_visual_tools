# SPDX-License-Identifier: GPL-2.0-or-later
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
		self.magnifier = MagnifierController(
			self.settings,
			onUnexpectedStop=self._onMagnifierUnexpectedStop,
			onCurtainCleared=self._onCurtainCleared,
		)
		self._deferredBuiltInMagnifierStart = False
		self._deferredBuiltInMagnifierPersist = False
		self._suppressMagnifier = False
		self._snapshotMagnifier = None
		self._suppressHighlighter = False
		self._snapshotHighlighter = None
		self._magnifierSnapshots = {}
		self._highlighterSnapshots = {}
		self._activeProfileKey = self._currentProfileKey()
		self._magnifierManualRequest = False
		self._highlighterManualRequest = False
		self._magnifierSuppressedAnnounced = False
		self._highlighterSuppressedAnnounced = False
		self._saveGuardRegistered = False
		self._secureDesktopRegistered = False
		self._profileSwitchRegistered = False
		self._displayChangeRegistered = False
		self._highlighterCheckTimer = None
		self._highlighterExclusivityTimer = None
		self._highlighterRestoreSerial = 0
		self._highlighterRestorePending = False
		self._highlighterRestorePersist = False
		self._lastWrittenSnapshotKey = None
		self._terminated = False
		self.reading = None
		self.renderService = None
		self._trackingEventsRegistered = False
		self._trackingEventHandlers = []
		self._initReading()

	def _initReading(self):
		try:
			from . import renderService as renderServiceModule

			self.renderService = renderServiceModule.sharedRenderService()
			callAfter = getattr(wx, "CallAfter", None)
			if callable(callAfter):
				self.renderService.setDispatchToMain(callAfter)
			self.renderService.setListener(self)
		except Exception:
			self.renderService = None
			log.error("Visual Tools: render service unavailable", exc_info=True)
		try:
			from .reading.controller import ReadingController
			from .reading.settings import load_reading_settings
			from .reading.speech import SpeechEngine

			self.reading = ReadingController(
				source_factory=self._createReadingSource,
				speech_engine=SpeechEngine(logger=log),
				presenter_factory=self._createReadingPresenter,
				settings_provider=load_reading_settings,
				announce=self._announceReading,
				show_unavailable_dialog=self._showReadingUnavailableDialog,
				call_later=wx.CallLater,
				logger=log,
			)
		except Exception:
			self.reading = None
			log.error("Visual Tools: reading controller unavailable", exc_info=True)

	# --- render-service lease listener (M7-T4) ---------------------------------------------

	def _ensureHighlighterSuppressedForLease(self):
		"""Take over the built-in Visual Highlight before any add-on render window is created."""
		if self._terminated:
			return
		activeIds = self._activeHighlighterIds()
		builtInActive = "NVDAHighlighter" in activeIds
		if self._suppressHighlighter:
			if builtInActive:
				self._terminateActiveBuiltInHighlighter()
			self._scheduleHighlighterExclusivityCheck()
			return
		snapshot = bool(self._builtInHighlighterEnabled() or builtInActive)
		self._rememberHighlighterSnapshot(snapshot)
		self._registerSaveGuard()
		self._suppressHighlighter = True
		try:
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
		except Exception:
			log.debugWarning("Visual Tools: could not suppress built-in highlighter for lease", exc_info=True)
		if builtInActive:
			self._terminateActiveBuiltInHighlighter()
		self._writeSnapshot()
		self._scheduleHighlighterExclusivityCheck()
		log.info("Visual Tools: built-in highlighter suppressed for active render lease")

	def onRenderLeaseAcquired(self, lease):
		reason = getattr(lease, "reason", "")
		if reason in ("object", "reading"):
			self._ensureHighlighterSuppressedForLease()

	def onRenderLeaseReleased(self, lease):
		if self._terminated:
			return
		service = self.renderService
		if service is not None and getattr(service, "hasOutstandingLeases", False):
			return
		if not self._suppressHighlighter:
			return
		pendingRestore = self._highlighterRestorePending
		# Object-highlight provider lifecycle owns suppression while that feature is configured
		# or active; a reading-only lease release restores the built-in highlighter.
		if not pendingRestore and (
			self._addonHighlighterEnabled() or "nvdaVisualToolsHighlighter" in self._activeHighlighterIds()
		):
			return
		persist = self._highlighterRestorePersist if pendingRestore else True
		self._restoreBuiltInHighlighter(start=True, persist=persist)

	def _renderLeasesDrained(self):
		service = self.renderService
		if service is None:
			return True
		try:
			return not bool(service.hasOutstandingLeases)
		except Exception:
			return False

	def _announceMessage(self, message):
		"""Route add-on status messages through the reading speech re-entrancy guard."""
		controller = self.reading
		if controller is not None:
			runner = getattr(controller, "runOwnAnnouncement", None)
			if callable(runner):
				try:
					return runner(lambda: ui.message(message))
				except Exception:
					log.debugWarning(
						"Visual Tools: reading announcement guard failed; announcing directly",
						exc_info=True,
					)
		ui.message(message)

	def _createReadingSource(self):
		from . import nvdaCompat
		from .reading.source import ReadingSource, resolve_start_position

		resolved = resolve_start_position(
			nvdaCompat.api,
			nvdaCompat.textInfos,
			nvdaCompat.controlTypes,
		)
		return ReadingSource(
			resolved.startInfo,
			resolved.limitInfo,
			textInfos=nvdaCompat.textInfos,
			kind=resolved.kind,
			object=resolved.object,
			controlTypes=nvdaCompat.controlTypes,
		)

	def _createReadingPresenter(self, controller, mode=None):
		from .reading.model import ReadingMode

		if mode == ReadingMode.TICKER:
			from .reading.ticker import TickerPresenter

			return TickerPresenter(
				controller,
				self.renderService,
				self.magnifier,
				call_later=wx.CallLater,
			)
		if mode == ReadingMode.READER:
			from .reading.readerWindow import ReaderPresenter

			return ReaderPresenter(controller)
		from .reading.inPlace import InPlacePresenter

		return InPlacePresenter(controller, self.renderService, self.magnifier)

	def onRenderWindowDpiChanged(self, lease):
		if self._terminated:
			return
		try:
			if self.reading is not None:
				self.reading.on_display_change()
		except Exception:
			log.debugWarning("Visual Tools: reading DPI change handling failed", exc_info=True)

	def _announceReading(self, message):
		try:
			self._announceMessage(message)
		except Exception:
			log.debugWarning("Visual Tools: could not announce reading message")

	def _showReadingUnavailableDialog(self, message):
		try:
			import gui
			from gui.message import DialogType, MessageDialog, displayDialogAsModal

			# Translators: Title of the static reading speech-unavailable dialog.
			dialog = MessageDialog(
				getattr(gui, "mainFrame", None),
				message,
				_("Visual Tools Reading"),
				DialogType.WARNING,
			)
			displayDialogAsModal(dialog)
		except Exception:
			log.debugWarning("Visual Tools: could not show the reading dialog", exc_info=True)
			try:
				self._announceMessage(message)
			except Exception:
				log.error("Visual Tools: could not announce the reading-unavailable message", exc_info=True)

	@staticmethod
	def _currentProfileKey():
		try:
			profiles = getattr(config.conf, "profiles", None)
			if profiles:
				return tuple(
					getattr(profile, "name", None) if hasattr(profile, "name") else id(profile)
					for profile in profiles
				)
		except Exception:
			log.debugWarning("Visual Tools: could not determine the active configuration profile", exc_info=True)
		return None

	def _rememberMagnifierSnapshot(self, value):
		self._snapshotMagnifier = bool(value)
		self._magnifierSnapshots[self._activeProfileKey] = self._snapshotMagnifier

	def _rememberHighlighterSnapshot(self, value):
		self._snapshotHighlighter = bool(value)
		self._highlighterSnapshots[self._activeProfileKey] = self._snapshotHighlighter

	@staticmethod
	def _readStoredSnapshot(key):
		raw = shared.readValue(COORDINATOR_PATH + (key,), None)
		if raw is None:
			return None
		if isinstance(raw, bool):
			return raw
		if isinstance(raw, str):
			normalized = raw.strip().lower()
			if normalized in ("true", "1", "yes", "on"):
				return True
			if normalized in ("false", "0", "no", "off", ""):
				return False
		return None

	def _announceBuiltInSuppressed(self, feature):
		if feature == "magnifier":
			if self._magnifierSuppressedAnnounced:
				return
			self._magnifierSuppressedAnnounced = True
			# Translators: The built-in magnifier was re-enabled while the add-on magnifier is active.
			message = _("Built-in magnifier disabled because Visual Tools magnifier is active.")
		else:
			if self._highlighterSuppressedAnnounced:
				return
			self._highlighterSuppressedAnnounced = True
			# Translators: The built-in visual highlight was re-enabled while add-on highlighting is active.
			message = _("Built-in Visual Highlight disabled because Visual Tools highlighting is active.")
		try:
			self._announceMessage(message)
		except Exception:
			log.debugWarning("Visual Tools: could not announce built-in suppression", exc_info=True)

	def _announceRestoreFailure(self, feature):
		try:
			if feature == "magnifier":
				# Translators: The built-in magnifier could not be restored.
				message = _("The built-in magnifier could not be restored.")
			else:
				# Translators: The built-in visual highlight could not be restored.
				message = _("The built-in Visual Highlight could not be restored.")
			self._announceMessage(message)
		except Exception:
			log.debugWarning("Visual Tools: could not announce restore failure", exc_info=True)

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
		self._activeProfileKey = self._currentProfileKey()
		# Register the guard before stopping/terminating built-ins or writing their config,
		# so any intermediate save during takeover still persists the original values.
		self._registerSaveGuard()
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
			storedSnapshot = (
				self._readStoredSnapshot("builtInMagnifierSnapshot")
				if storedSuppressMagnifier
				else None
			)
			self._rememberMagnifierSnapshot(
				storedSnapshot
				if storedSnapshot is not None
				else self._builtInMagnifierEnabled(),
			)
			self._suppressMagnifier = True
			# Register before stopping the built-in so any save triggered by its toggle
			# persists the original value via the save guard.
			self._registerSaveGuard()
			config.conf["magnifier"]["enabled"] = False
			self._stopActiveBuiltInMagnifier()
		if highlighterEnabled:
			storedSnapshot = (
				self._readStoredSnapshot("builtInHighlighterSnapshot")
				if storedSuppressHighlighter
				else None
			)
			self._rememberHighlighterSnapshot(
				storedSnapshot
				if storedSnapshot is not None
				else self._builtInHighlighterEnabled(),
			)
			self._suppressHighlighter = True
			self._registerSaveGuard()
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			self._terminateActiveBuiltInHighlighter()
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
		if self._terminated:
			return
		log.info("Visual Tools: post-startup (enabled=%s)", self.settings.enabled)
		self._registerTrackingEvents()
		if self.settings.enabled and not self.magnifier.isActive:
			self._startMagnifier()
		# The vision framework initializes providers from a queued postGuiInit action.
		self._scheduleHighlighterCheck()

	def _scheduleHighlighterCheck(self, delay=1500):
		if self._terminated:
			return
		if self._highlighterCheckTimer is not None:
			try:
				self._highlighterCheckTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop highlighter check timer", exc_info=True)
			self._highlighterCheckTimer = None
		try:
			self._highlighterCheckTimer = wx.CallLater(delay, self._checkHighlighterStart)
		except Exception:
			self._highlighterCheckTimer = None
			log.debugWarning("Visual Tools: could not schedule highlighter check", exc_info=True)

	def onPluginTerminate(self):
		if getattr(self, "_removalShutDown", False):
			# Uninstall already ran the full removal teardown and installTasks restored the
			# built-ins and removed the config section; re-running the restore here would
			# rewrite built-in values and recreate the deleted section in memory.
			return
		self._terminated = True
		self._highlighterRestoreSerial += 1
		if self._highlighterCheckTimer is not None:
			try:
				self._highlighterCheckTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop highlighter check timer", exc_info=True)
			self._highlighterCheckTimer = None
		self._stopHighlighterExclusivityTimer()
		try:
			if self.reading is not None:
				self.reading.shutdown()
		except Exception:
			log.error("Visual Tools: reading shutdown failed", exc_info=True)
		try:
			self._terminateAddonHighlighter()
			self.magnifier.shutdown()
		except Exception:
			log.error("Visual Tools: plugin termination cleanup failed", exc_info=True)
		try:
			if self.renderService is not None:
				self.renderService.shutdown()
		except Exception:
			log.debugWarning("Visual Tools: render service shutdown failed", exc_info=True)
		try:
			self._restoreBuiltInMagnifier(start=False)
		except Exception:
			log.error("Visual Tools: restore magnifier on terminate failed", exc_info=True)
		try:
			self._restoreBuiltInHighlighter(start=False)
		except Exception:
			log.error("Visual Tools: restore highlighter on terminate failed", exc_info=True)
		for unregister in (
			self._unregisterSaveGuard,
			self._unregisterSecureDesktop,
			self._unregisterProfileSwitch,
			self._unregisterDisplayChange,
			self._unregisterTrackingEvents,
		):
			try:
				unregister()
			except Exception:
				log.debugWarning("Visual Tools: hook unregister failed", exc_info=True)

	# --- magnifier user intent -------------------------------------------------------------

	def _clearMagnifierLastError(self):
		try:
			if not self.settings.lastError:
				return
			self.settings.lastError = ""
			self.settings.save()
		except Exception:
			log.debugWarning("Visual Tools: could not clear magnifier last error", exc_info=True)

	def _onMagnifierUnexpectedStop(self):
		"""Restore the built-in magnifier when the add-on stops itself after repeated errors."""
		if not self._suppressMagnifier:
			return
		self._restoreBuiltInMagnifier(start=True, persist=True)
		log.warning("Visual Tools magnifier stopped unexpectedly; built-in magnifier restored")

	def _onCurtainCleared(self):
		if self._terminated or not self._deferredBuiltInMagnifierStart:
			return
		persist = self._deferredBuiltInMagnifierPersist
		self._deferredBuiltInMagnifierStart = False
		self._deferredBuiltInMagnifierPersist = False
		if self.settings.enabled or self.magnifier.isActive:
			return
		if nvdaCompat.screenCurtainEnabled():
			self._deferredBuiltInMagnifierStart = True
			self._deferredBuiltInMagnifierPersist = persist
			return
		self._restoreBuiltInMagnifier(start=True, persist=persist)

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
					self._restoreBuiltInMagnifier(start=True, persist=True)
				self.settings.enabled = False
				if getattr(self.settings, "lastError", ""):
					self.settings.lastError = ""
				self.settings.save()
				return
			self.magnifier.stop(persist=True)
			self._restoreBuiltInMagnifier(start=True, persist=True)
			self._clearMagnifierLastError()
			# Translators: Announced when the Visual Tools magnifier is disabled.
			self._announceMessage(_("Visual Tools magnifier disabled"))

	def toggleMagnifier(self):
		self.setMagnifierEnabled(not self.settings.enabled)

	# --- magnifier event-driven tracking ----------------------------------------------------

	#: Vision extension-point event name → magnifier tracking source it may change.
	_TRACKING_EVENT_SOURCES = {
		"post_caretMove": "focus",
		"post_focusChange": "focus",
		"post_foregroundChange": "focus",
		"post_reviewMove": "review",
		"post_browseModeMove": "review",
	}

	def onTrackingEvent(self, source):
		"""Mark a magnifier tracking source as changed so its cache is refreshed."""
		if not self.magnifier.isActive:
			return
		try:
			self.magnifier.markTrackingSourceChanged(source)
		except Exception:
			log.debugWarning("Visual Tools: magnifier tracking notification failed", exc_info=True)

	def _registerTrackingEvents(self):
		"""Subscribe to vision event extension points for event-driven magnifier tracking.

		Object events (caret/focus) also arrive through the global plugin's event handlers;
		the vision extension points additionally cover review-cursor and browse-mode moves,
		which fire no object event. Registration is retried on the next magnifier start when
		the vision framework is not ready yet.
		"""
		if self._trackingEventsRegistered or self._terminated:
			return
		try:
			import vision

			points = getattr(getattr(vision, "handler", None), "extensionPoints", None)
		except Exception:
			points = None
		if points is None:
			return
		registered = []
		for eventName, source in self._TRACKING_EVENT_SOURCES.items():
			point = getattr(points, eventName, None)
			if point is None:
				continue

			def handler(source=source, *_args, **_kwargs):
				self.onTrackingEvent(source)

			try:
				point.register(handler)
			except Exception:
				log.debugWarning("Visual Tools: could not register %s tracking", eventName, exc_info=True)
				continue
			self._trackingEventHandlers.append((point, handler))
			registered.append(eventName)
		if registered:
			self._trackingEventsRegistered = True
			log.debug("Visual Tools: magnifier tracking events registered: %s", ",".join(registered))

	def _unregisterTrackingEvents(self):
		for point, handler in self._trackingEventHandlers:
			try:
				point.unregister(handler)
			except Exception:
				log.debugWarning("Visual Tools: could not unregister magnifier tracking", exc_info=True)
		self._trackingEventHandlers = []
		self._trackingEventsRegistered = False

	def _startMagnifier(self):
		try:
			self._registerTrackingEvents()
			self.magnifier.start()
		except MagnifierStartError as error:
			# Keep user intent (settings.enabled) unchanged so the user can retry after the
			# conflict or screen-curtain condition clears.
			self.settings.lastError = error.message
			self.settings.save()
			log.warning("Visual Tools magnifier start failed: %s", error.message)
			self._restoreBuiltInMagnifier(start=True, persist=True)
			self._announceMessage(error.message)
		except Exception:
			log.error("Visual Tools magnifier failed to start", exc_info=True)
			# Persist only a static identifier, never an arbitrary exception message that
			# could contain application content or paths.
			# Translators: Announced when the magnifier fails unexpectedly.
			message = _("The magnifier could not start.")
			self.settings.lastError = message
			self.settings.save()
			self._restoreBuiltInMagnifier(start=True, persist=True)
			self._announceMessage(message)
		else:
			self._clearMagnifierLastError()
			# Translators: Announced when the Visual Tools magnifier starts.
			self._announceMessage(_("Visual Tools magnifier enabled"))

	# --- built-in suppression --------------------------------------------------------------

	def _takeOverMagnifier(self):
		self._activeProfileKey = self._currentProfileKey()
		self._deferredBuiltInMagnifierStart = False
		self._deferredBuiltInMagnifierPersist = False
		if self._suppressMagnifier:
			self._stopActiveBuiltInMagnifier()
			return
		storedSnapshot = (
			self._readStoredSnapshot("builtInMagnifierSnapshot")
			if self._storedSuppress("suppressMagnifier")
			else None
		)
		self._rememberMagnifierSnapshot(
			storedSnapshot if storedSnapshot is not None else self._builtInMagnifierEnabled(),
		)
		self._registerSaveGuard()
		self._suppressMagnifier = True
		config.conf["magnifier"]["enabled"] = False
		self._stopActiveBuiltInMagnifier()
		self._writeSnapshot()
		log.info("Visual Tools: built-in magnifier suppressed (snapshot=%s)", self._snapshotMagnifier)

	def _restoreBuiltInMagnifier(self, start, target=None, persist=False):
		if self._snapshotMagnifier is None and target is None:
			return
		if target is None:
			target = self._snapshotMagnifier
			# Respect a built-in value the user changed while suppression was active.
			if self._suppressMagnifier and self._builtInMagnifierEnabled():
				target = True
		target = bool(target)
		wasSuppressed = self._suppressMagnifier
		self._suppressMagnifier = False
		self._snapshotMagnifier = target
		self._magnifierSnapshots.pop(self._activeProfileKey, None)
		config.conf["magnifier"]["enabled"] = target
		active = self._builtInMagnificationActive()
		if not target or not start:
			self._deferredBuiltInMagnifierStart = False
			self._deferredBuiltInMagnifierPersist = False
		if not target:
			if active:
				self._stopActiveBuiltInMagnifier()
		elif start and not active:
			if nvdaCompat.screenCurtainEnabled():
				# Screen Curtain also uses the full-screen magnification API, so the built-in
				# magnifier cannot start right now. Restore its config value and start it once
				# the curtain clears.
				self._deferredBuiltInMagnifierStart = True
				self._deferredBuiltInMagnifierPersist = (
					self._deferredBuiltInMagnifierPersist or bool(persist)
				)
				log.debug("Visual Tools: built-in magnifier start deferred while screen curtain is active")
			elif self.magnifier.detectsWindowsMagnifier():
				self._deferredBuiltInMagnifierStart = False
				self._deferredBuiltInMagnifierPersist = False
				log.warning("Visual Tools: Windows Magnifier is running; not starting the built-in magnifier")
				self._announceRestoreFailure("magnifier")
			else:
				self._deferredBuiltInMagnifierStart = False
				self._deferredBuiltInMagnifierPersist = False
				try:
					globalCommands.commands.script_toggleMagnifier(None)
				except Exception:
					log.error("Visual Tools: could not restore the built-in magnifier", exc_info=True)
					self._announceRestoreFailure("magnifier")
				else:
					if not self._builtInMagnificationActive():
						log.warning("Visual Tools: built-in magnifier did not start after restore")
		self._writeSnapshot(forceSave=persist)
		if wasSuppressed:
			log.info("Visual Tools: built-in magnifier suppression cleared")

	@staticmethod
	def _builtInMagnifierEnabled():
		return shared.toBool(shared.readValue(["magnifier", "enabled"], False))

	@staticmethod
	def _builtInHighlighterEnabled():
		return shared.toBool(shared.readValue(["vision", "NVDAHighlighter", "enabled"], False))

	def isBuiltInMagnifierActive(self):
		"""Return True when NVDA's built-in magnifier is running or enabled for this profile.

		Used by the settings panel to warn before the add-on magnifier suppresses it.
		"""
		try:
			if self._suppressMagnifier and self._snapshotMagnifier is not None:
				return bool(self._snapshotMagnifier)
			if self._builtInMagnifierEnabled():
				return True
			if self.magnifier.isActive or nvdaCompat.screenCurtainEnabled():
				# The full-screen Magnification API belongs to the add-on magnifier or Screen
				# Curtain, not to NVDA's built-in magnifier.
				return False
			return self._builtInMagnificationActive()
		except Exception:
			log.debugWarning("Visual Tools: could not determine built-in magnifier state", exc_info=True)
			# Fail closed for the takeover confirmation: assume the built-in is active and let
			# the settings panel ask the user before suppressing it.
			return True

	def isBuiltInHighlighterActive(self):
		"""Return True when NVDA's built-in Visual Highlight is running or enabled for this profile.

		Used by the settings panel to warn before the add-on highlighter suppresses it.
		"""
		try:
			if self._suppressHighlighter and self._snapshotHighlighter is not None:
				return bool(self._snapshotHighlighter)
			if self._builtInHighlighterEnabled():
				return True
			# Query the active providers directly instead of the fail-soft
			# _activeHighlighterIds helper: a lookup failure must reach the fail-closed
			# handler below and not look like "not running".
			import vision

			return any(
				getattr(info, "providerId", None) == "NVDAHighlighter"
				for info in vision.handler.getActiveProviderInfos()
			)
		except Exception:
			log.debugWarning("Visual Tools: could not determine built-in highlighter state", exc_info=True)
			# Fail closed for the takeover confirmation: assume the built-in is active and let
			# the settings panel ask the user before suppressing it.
			return True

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
		"""Terminate the add-on provider and return its previous instance for shutdown polling."""
		try:
			import vision

			if "nvdaVisualToolsHighlighter" not in cls._activeHighlighterIds():
				return None
			info = vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
			instance = vision.handler.getProviderInstance(info)
			# VisionHandler.terminateProvider unconditionally disables the provider in config.
			# Coordinator-initiated teardown (shutdown, profile switch, failure recovery) must
			# not overwrite the user's add-on highlighter setting; explicit disable via the
			# settings panel updates the config before calling this helper.
			addonEnabled = shared.toBool(
				shared.readValue(("vision", "nvdaVisualToolsHighlighter", "enabled"), False),
			)
			try:
				vision.handler.terminateProvider(info, saveSettings=False)
			finally:
				shared.writeValue(("vision", "nvdaVisualToolsHighlighter", "enabled"), addonEnabled)
			return instance
		except Exception:
			log.debugWarning("Visual Tools: could not terminate the add-on highlighter", exc_info=True)
			return None

	@staticmethod
	def _activeHighlighterInstance():
		try:
			import vision

			info = vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")
			return vision.handler.getProviderInstance(info)
		except Exception:
			return None

	def onHighlighterRenderFault(self):
		"""Mid-session add-on highlighter render fault: restore the built-in highlighter.

		Without this, a GDI+ fault after startup leaves every lease faulted, all overlay
		windows hidden, and the built-in Visual Highlight still suppressed — the user would
		have no outlining at all, silently, until NVDA restarts.
		"""
		if self._terminated:
			return
		log.warning("Visual Tools: add-on highlighter render fault; restoring the built-in")
		self._restoreBuiltInHighlighter(start=True, persist=True)
		# Translators: The add-on highlighter stopped because of a rendering error;
		# the built-in was restored.
		self._announceMessage(
			_(
				"Visual Tools highlighting stopped because of a rendering error; "
				"built-in Visual Highlight restored."
			),
		)

	def _checkHighlighterStart(self):
		"""Post-start configured-vs-active check (DESIGN.md 6.7)."""
		self._highlighterCheckTimer = None
		if self._terminated or not self._suppressHighlighter:
			return
		active = self._activeHighlighterIds()
		if "nvdaVisualToolsHighlighter" in active:
			instance = self._activeHighlighterInstance()
			if instance is not None and (
				getattr(instance, "startupFailed", False)
				or getattr(instance, "isShutdownComplete", False)
			):
				log.warning("Visual Tools: add-on highlighter thread failed; restoring the built-in")
				self._restoreBuiltInHighlighter(start=True, persist=True)
				# Translators: The add-on highlighter did not start; the built-in was restored.
				self._announceMessage(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))
				return
			if "NVDAHighlighter" in active:
				# Strict exclusivity: the two highlighter instances share one GDI+ token.
				log.warning("Visual Tools: both highlighters are active; stopping the built-in")
				self._terminateActiveBuiltInHighlighter()
			self._scheduleHighlighterExclusivityCheck()
			return
		log.warning("Visual Tools: add-on highlighter did not start; restoring the built-in")
		self._restoreBuiltInHighlighter(start=True, persist=True)
		# Translators: The add-on highlighter did not start; the built-in was restored.
		self._announceMessage(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))

	def _stopHighlighterExclusivityTimer(self):
		if self._highlighterExclusivityTimer is not None:
			try:
				self._highlighterExclusivityTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop highlighter exclusivity timer", exc_info=True)
			self._highlighterExclusivityTimer = None

	def _scheduleHighlighterExclusivityCheck(self, delay=2000):
		"""Re-check that NVDA's built-in Visual Highlight never runs alongside add-on outlining.

		The save guard stops a built-in re-enable on config save, but NVDA's Vision settings
		dialog starts the built-in provider immediately on checkbox toggle (before OK). This
		lightweight recurring check closes that window while suppression is active.
		"""
		if self._terminated or self._highlighterExclusivityTimer is not None:
			return
		try:
			self._highlighterExclusivityTimer = wx.CallLater(delay, self._checkHighlighterExclusivity)
		except Exception:
			self._highlighterExclusivityTimer = None
			log.debugWarning("Visual Tools: could not schedule highlighter exclusivity check", exc_info=True)

	def _checkHighlighterExclusivity(self):
		self._highlighterExclusivityTimer = None
		if self._terminated or not self._suppressHighlighter:
			return
		if "NVDAHighlighter" in self._activeHighlighterIds():
			log.warning(
				"Visual Tools: built-in highlighter started while Visual Tools highlighting is active; "
				"stopping the built-in",
			)
			if self._builtInHighlighterEnabled():
				# The user turned NVDA's built-in Visual Highlight back on: remember that choice
				# as the snapshot for when the add-on highlighter is disabled, then let the save
				# guard stop the built-in on the resulting save.
				self._rememberHighlighterSnapshot(True)
				self._writeSnapshot(forceSave=True)
			if "NVDAHighlighter" in self._activeHighlighterIds():
				self._terminateActiveBuiltInHighlighter()
				self._announceBuiltInSuppressed("highlighter")
		self._scheduleHighlighterExclusivityCheck()

	def _startBuiltInHighlighterWhenStopped(self, instance, attempt=0, serial=None):
		"""Initialize the built-in highlighter only after the add-on window thread released GDI+."""
		if self._terminated:
			return
		if serial is None:
			serial = self._highlighterRestoreSerial
		if serial != self._highlighterRestoreSerial:
			return
		shutdownComplete = True
		if instance is not None:
			try:
				shutdownComplete = getattr(instance, "isShutdownComplete", True)
				if callable(shutdownComplete):
					shutdownComplete = shutdownComplete()
			except Exception:
				shutdownComplete = True
		leasesDrained = self._renderLeasesDrained()
		if not shutdownComplete or not leasesDrained:
			if attempt < 200:
				try:
					wx.CallLater(
						10,
						lambda: self._startBuiltInHighlighterWhenStopped(
							instance,
							attempt + 1,
							serial,
						),
					)
				except Exception:
					log.error("Visual Tools: could not schedule built-in highlighter restore", exc_info=True)
					self._announceRestoreFailure("highlighter")
			else:
				log.error("Visual Tools: add-on renderer did not finish shutdown; built-in not started")
				self._announceRestoreFailure("highlighter")
			return
		try:
			import vision

			if "NVDAHighlighter" not in self._activeHighlighterIds():
				info = vision.handler.getProviderInfo("NVDAHighlighter")
				vision.handler.initializeProvider(info)
				if "NVDAHighlighter" not in self._activeHighlighterIds():
					log.warning("Visual Tools: built-in highlighter did not start after restore")
		except Exception:
			log.error("Visual Tools: could not restore the built-in highlighter", exc_info=True)
			self._announceRestoreFailure("highlighter")

	def _restoreBuiltInHighlighter(self, start, previousInstance=None, target=None, persist=False):
		if self._snapshotHighlighter is None and target is None:
			return
		# Strict GDI+ ordering: the add-on instance must be gone before the built-in starts.
		stoppedInstance = self._terminateAddonHighlighter()
		if previousInstance is None:
			previousInstance = stoppedInstance
		if target is None:
			target = self._snapshotHighlighter
			# Respect a built-in value the user changed while suppression was active.
			if self._suppressHighlighter and self._builtInHighlighterEnabled():
				target = True
		target = bool(target)
		if start and target and not self._renderLeasesDrained():
			# Another add-on render reason (for example an active reading outline) still owns
			# a lease. Keep the built-in suppressed without starting a restore loop; the last
			# lease release completion restores it after its windows were destroyed.
			self._highlighterRestorePending = True
			self._highlighterRestorePersist = self._highlighterRestorePersist or bool(persist)
			self._suppressHighlighter = True
			try:
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			except Exception:
				log.debugWarning("Visual Tools: could not keep built-in highlighter suppressed", exc_info=True)
			self._scheduleHighlighterExclusivityCheck()
			return
		self._highlighterRestorePending = False
		self._highlighterRestorePersist = False
		self._stopHighlighterExclusivityTimer()
		wasSuppressed = self._suppressHighlighter
		self._suppressHighlighter = False
		self._snapshotHighlighter = target
		self._highlighterSnapshots.pop(self._activeProfileKey, None)
		self._highlighterRestoreSerial += 1
		if target:
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
			if start:
				self._startBuiltInHighlighterWhenStopped(
					previousInstance,
					0,
					self._highlighterRestoreSerial,
				)
		else:
			self._terminateActiveBuiltInHighlighter()
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
		self._writeSnapshot(forceSave=persist)
		if wasSuppressed:
			log.info("Visual Tools: built-in highlighter suppression cleared")

	# --- runtime highlighter control (settings panel) ---------------------------------------

	def setHighlighterEnabled(self, enabled, providerControl):
		"""Enable/disable the add-on provider through the vision panel, preserving exclusivity."""
		if enabled:
			# Cancel any pending deferred built-in restore before starting the add-on provider.
			self._highlighterRestoreSerial += 1
			self._highlighterRestorePending = False
			self._highlighterRestorePersist = False
			self._activeProfileKey = self._currentProfileKey()
			if providerControl.getProviderInstance() is not None:
				if "NVDAHighlighter" in self._activeHighlighterIds():
					self._terminateActiveBuiltInHighlighter()
				if self._suppressHighlighter:
					self._scheduleHighlighterExclusivityCheck()
				return True
			if not self._suppressHighlighter:
				self._rememberHighlighterSnapshot(self._builtInHighlighterEnabled())
				self._registerSaveGuard()
				self._suppressHighlighter = True
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
				self._terminateActiveBuiltInHighlighter()
				self._writeSnapshot()
			try:
				ok = providerControl.startProvider()
			except Exception:
				log.error("Visual Tools: could not start the highlighter provider", exc_info=True)
				ok = False
			if not ok:
				self._restoreBuiltInHighlighter(start=True, persist=True)
				# Translators: The add-on highlighter did not start; the built-in was restored.
				self._announceMessage(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))
			else:
				# Catch an asynchronous paint-thread failure even when provider construction
				# itself returned successfully.
				self._scheduleHighlighterCheck()
			return ok
		previousInstance = providerControl.getProviderInstance()
		if previousInstance is not None:
			try:
				if not providerControl.terminateProvider():
					log.warning("Visual Tools: highlighter provider termination failed")
					return False
			except Exception:
				log.error("Visual Tools: could not terminate the highlighter provider", exc_info=True)
				return False
		self._restoreBuiltInHighlighter(
			start=True,
			previousInstance=previousInstance,
			persist=True,
		)
		return True

	def shutdownForRemoval(self):
		"""Idempotent full teardown used before Add-on Manager removal/restore."""
		if getattr(self, "_removalShutDown", False):
			return True
		self._removalShutDown = True
		self._terminated = True
		self._highlighterRestoreSerial += 1
		if self._highlighterCheckTimer is not None:
			try:
				self._highlighterCheckTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop highlighter check timer", exc_info=True)
			self._highlighterCheckTimer = None
		self._stopHighlighterExclusivityTimer()
		try:
			if self.reading is not None:
				self.reading.shutdown_for_removal()
		except Exception:
			log.debugWarning("Visual Tools: reading removal shutdown failed", exc_info=True)
		try:
			self._terminateAddonHighlighter()
		except Exception:
			log.debugWarning("Visual Tools: highlighter removal shutdown failed", exc_info=True)
		try:
			self.magnifier.shutdown()
		except Exception:
			log.debugWarning("Visual Tools: magnifier removal shutdown failed", exc_info=True)
		try:
			if self.renderService is not None:
				# Signal renderer shutdown without blocking NVDA's main thread. The render
				# thread destroys its own windows and completes lease teardown asynchronously;
				# installTasks restores built-in config and actual startup is deferred to restart.
				self.renderService.shutdown()
		except Exception:
			log.debugWarning("Visual Tools: render service removal shutdown failed", exc_info=True)
		for unregister in (
			self._unregisterSaveGuard,
			self._unregisterSecureDesktop,
			self._unregisterProfileSwitch,
			self._unregisterDisplayChange,
			self._unregisterTrackingEvents,
		):
			try:
				unregister()
			except Exception:
				log.debugWarning("Visual Tools: removal hook unregister failed", exc_info=True)
		# installTasks now restores built-ins from the persisted per-profile snapshots;
		# clear in-memory suppression so no hook or save guard can reapply it later.
		self._suppressMagnifier = False
		self._suppressHighlighter = False
		self._highlighterRestorePending = False
		self._highlighterRestorePersist = False
		try:
			shared.setCoordinator(None)
		except Exception:
			log.debugWarning("Visual Tools: could not clear the coordinator reference", exc_info=True)
		return True

	def restoreBuiltInFeatures(self):
		"""Manual escape hatch: stop both add-on features, persist them as disabled, and restore the
		built-in values. Persisting matters: otherwise the next NVDA start takes over again even
		though the settings panel shows the add-on features as unchecked."""
		try:
			if self.reading is not None and self.reading.isActive:
				self.reading.stop("restore_builtin", return_to_source=False)
		except Exception:
			log.debugWarning("Visual Tools: could not stop reading before restoring built-ins", exc_info=True)
		try:
			self.settings.enabled = False
			try:
				if self.settings.lastError:
					self.settings.lastError = ""
			except Exception:
				log.debugWarning("Visual Tools: could not clear magnifier last error", exc_info=True)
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
			previousInstance = self._terminateAddonHighlighter()
			self._restoreBuiltInHighlighter(start=True, previousInstance=previousInstance)
		except Exception:
			log.error("Visual Tools: restore highlighter failed", exc_info=True)
		try:
			config.conf.save()
		except Exception:
			log.error("Visual Tools: could not save config after restoring built-in features", exc_info=True)
		# Translators: Announced when the user restores the built-in magnifier and highlighter.
		self._announceMessage(_("Built-in magnifier and highlight restored."))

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
		preReset = getattr(config, "pre_configReset", None)
		if preReset is not None:
			preReset.register(self._onPreConfigReset)
		config.post_configReset.register(self._onConfigReset)
		self._saveGuardRegistered = True

	def _unregisterSaveGuard(self):
		if not self._saveGuardRegistered:
			return
		preReset = getattr(config, "pre_configReset", None)
		events = [
			(config.pre_configSave, self._onPreSave),
			(config.post_configSave, self._onPostSave),
			(config.post_configReset, self._onConfigReset),
		]
		if preReset is not None:
			events.append((preReset, self._onPreConfigReset))
		for event, handler in events:
			try:
				event.unregister(handler)
			except Exception:
				log.debugWarning("Visual Tools: could not unregister config guard", exc_info=True)
		self._saveGuardRegistered = False

	def _onPreConfigReset(self):
		try:
			if self.reading is not None:
				self.reading.on_config_reset()
		except Exception:
			log.debugWarning("Visual Tools: could not suspend reading before config reset", exc_info=True)

	def _onPreSave(self):
		if self._suppressMagnifier and self._snapshotMagnifier is not None:
			if self._builtInMagnifierEnabled():
				self._magnifierManualRequest = True
				self._rememberMagnifierSnapshot(True)
			config.conf["magnifier"]["enabled"] = self._snapshotMagnifier
		if self._suppressHighlighter and self._snapshotHighlighter is not None:
			if self._builtInHighlighterEnabled():
				self._highlighterManualRequest = True
				self._rememberHighlighterSnapshot(True)
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = self._snapshotHighlighter
		if self._suppressMagnifier or self._suppressHighlighter:
			# Keep the persisted snapshot keys in sync with a manual built-in re-enable made
			# while suppression is active so a restart remembers the user's latest choice.
			self._writeSnapshotFields()

	def _onPostSave(self):
		if self._suppressMagnifier:
			config.conf["magnifier"]["enabled"] = False
			if self._magnifierManualRequest:
				self._magnifierManualRequest = False
				self._stopActiveBuiltInMagnifier()
				self._announceBuiltInSuppressed("magnifier")
		if self._suppressHighlighter:
			config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			if self._highlighterManualRequest:
				self._highlighterManualRequest = False
				self._terminateActiveBuiltInHighlighter()
				self._announceBuiltInSuppressed("highlighter")

	def _onConfigReset(self, factoryDefaults=False):
		log.info("Visual Tools: configuration reset; reconciling built-in suppression")
		try:
			if self.reading is not None:
				self.reading.on_config_reset()
		except Exception:
			log.debugWarning("Visual Tools: could not suspend reading after config reset", exc_info=True)
		# Config.reset() replaces all profile objects; drop session snapshot keys so stale
		# object ids can never match new profiles.
		self._magnifierSnapshots.clear()
		self._highlighterSnapshots.clear()
		self._magnifierManualRequest = False
		self._highlighterManualRequest = False
		self._onProfileSwitch(None)

	# --- persisted snapshot / repair -------------------------------------------------------

	def _writeSnapshotFields(self):
		# Versioned, per-feature crash metadata: only built-in snapshot booleans and
		# configured suppression flags; never reading/session/document state.
		shared.writeValue(COORDINATOR_PATH + ("schemaVersion",), 1)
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

	def _writeSnapshot(self, forceSave=False):
		try:
			key = (
				bool(self._snapshotMagnifier),
				bool(self._snapshotHighlighter),
				bool(self._suppressMagnifier),
				bool(self._suppressHighlighter),
			)
			if not forceSave and key == self._lastWrittenSnapshotKey:
				return
			self._writeSnapshotFields()
			shared.writeValue(
				COORDINATOR_PATH + ("snapshotTimestamp",),
				datetime.datetime.now().isoformat(timespec="seconds"),
			)
			if forceSave or self._suppressMagnifier or self._suppressHighlighter:
				config.conf.save()
			self._lastWrittenSnapshotKey = key
		except Exception:
			log.debugWarning("Visual Tools: could not write coordinator snapshot", exc_info=True)

	def _repairStaleSnapshot(self):
		"""If an add-on feature is off but its suppression flag survived, restore that built-in."""
		try:
			repaired = False
			if self._storedSuppress("suppressMagnifier") and not self.settings.enabled:
				snapshot = self._readStoredSnapshot("builtInMagnifierSnapshot")
				if snapshot is not None:
					config.conf["magnifier"]["enabled"] = snapshot
				else:
					log.warning(
						"Visual Tools: stale magnifier snapshot missing; preserving current built-in value",
					)
				shared.writeValue(COORDINATOR_PATH + ("suppressMagnifier",), False)
				repaired = True
			if self._storedSuppress("suppressHighlighter") and not self._addonHighlighterEnabled():
				snapshot = self._readStoredSnapshot("builtInHighlighterSnapshot")
				if snapshot is not None:
					try:
						config.conf["vision"]["NVDAHighlighter"]["enabled"] = snapshot
					except Exception:
						log.debugWarning(
							"Visual Tools: could not repair built-in highlighter config",
							exc_info=True,
						)
				else:
					log.warning(
						"Visual Tools: stale highlighter snapshot missing; preserving current built-in value",
					)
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
					log.error("Visual Tools: could not save repaired configuration", exc_info=True)
				log.info("Visual Tools: repaired stale built-in suppression")
		except Exception:
			log.debugWarning("Visual Tools: stale snapshot repair failed", exc_info=True)

	# --- secure desktop --------------------------------------------------------------------

	def _setSecureDesktopHookReady(self, ready):
		setter = getattr(nvdaCompat, "setSecureDesktopHookRegistered", None)
		if callable(setter):
			try:
				setter(bool(ready))
			except Exception:
				log.debugWarning("Visual Tools: could not update secure desktop hook state", exc_info=True)

	def _registerSecureDesktop(self):
		if self._secureDesktopRegistered:
			self._setSecureDesktopHookReady(True)
			return
		if nvdaCompat.secureDesktop is None:
			self._setSecureDesktopHookReady(False)
			log.warning("Visual Tools: secure desktop hook unavailable; input transform remapping disabled")
			return
		try:
			nvdaCompat.secureDesktop.post_secureDesktopStateChange.register(self._onSecureDesktop)
			self._secureDesktopRegistered = True
			self._setSecureDesktopHookReady(True)
		except Exception:
			self._secureDesktopRegistered = False
			self._setSecureDesktopHookReady(False)
			log.error("Visual Tools: secure desktop hook failed", exc_info=True)

	def _unregisterSecureDesktop(self):
		if not self._secureDesktopRegistered:
			self._setSecureDesktopHookReady(False)
			return
		try:
			nvdaCompat.secureDesktop.post_secureDesktopStateChange.unregister(self._onSecureDesktop)
		except Exception:
			log.debugWarning("Visual Tools: could not unregister secure desktop hook", exc_info=True)
		self._secureDesktopRegistered = False
		self._setSecureDesktopHookReady(False)

	def _onSecureDesktop(self, isSecureDesktop):
		instance = self._activeHighlighterInstance()
		if isSecureDesktop:
			try:
				if self.reading is not None:
					self.reading.on_secure_desktop(True)
			except Exception:
				log.error("Visual Tools: could not suspend reading for secure desktop", exc_info=True)
			try:
				self.magnifier.pause()
			except Exception:
				log.error("Visual Tools: could not pause magnifier for secure desktop", exc_info=True)
			if instance is not None and hasattr(instance, "suspend"):
				try:
					instance.suspend()
				except Exception:
					log.error("Visual Tools: could not suspend the highlighter", exc_info=True)
		else:
			try:
				if self.reading is not None:
					self.reading.on_secure_desktop(False)
					if self.reading.isActive:
						self.magnifier.clearReadingTarget(resetLatch=True)
			except Exception:
				log.error("Visual Tools: could not clear stale reading target", exc_info=True)
			try:
				if not nvdaCompat.screenCurtainEnabled():
					self.magnifier.resume()
			except Exception:
				log.error("Visual Tools: could not resume magnifier after secure desktop", exc_info=True)
			if instance is not None and hasattr(instance, "resume"):
				try:
					instance.resume()
				except Exception:
					log.error("Visual Tools: could not resume the highlighter", exc_info=True)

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
			log.debugWarning("Visual Tools: could not unregister display-change hook", exc_info=True)
		self._displayChangeRegistered = False

	def _onWindowMessage(self, msg, wParam, lParam):
		if nvdaCompat.WindowMessage is not None and msg == nvdaCompat.WindowMessage.DISPLAY_CHANGE:
			try:
				self.magnifier.refreshDisplay()
			except Exception:
				log.debugWarning("Visual Tools: display refresh failed", exc_info=True)
			try:
				if self.reading is not None:
					self.reading.on_display_change()
			except Exception:
				log.debugWarning("Visual Tools: reading display refresh failed", exc_info=True)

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
			log.debugWarning("Visual Tools: could not unregister profile switch hook", exc_info=True)
		self._profileSwitchRegistered = False

	def _resolveSnapshot(self, feature, snapshots, current):
		"""Return the stored snapshot for the active profile, preferring session memory."""
		key = self._activeProfileKey
		if key in snapshots:
			return snapshots[key]
		stored = None
		if feature == "magnifier":
			if self._storedSuppress("suppressMagnifier"):
				stored = self._readStoredSnapshot("builtInMagnifierSnapshot")
		elif self._storedSuppress("suppressHighlighter"):
			stored = self._readStoredSnapshot("builtInHighlighterSnapshot")
		if stored is not None:
			return stored
		return current()

	def _onProfileSwitch(self, prevConf=None):
		"""Keep per-profile suppression aligned with the newly active profile before vision syncs."""
		try:
			if self.reading is not None:
				self.reading.on_profile_switch()
		except Exception:
			log.debugWarning("Visual Tools: could not pause reading on profile switch", exc_info=True)
		try:
			# Any pending deferred built-in restore belongs to the previous profile.
			self._highlighterRestoreSerial += 1
			newKey = self._currentProfileKey()
			oldKey = self._activeProfileKey
			self._activeProfileKey = newKey
			magnifierEnabled = self.settings.enabled
			if magnifierEnabled:
				if not self._suppressMagnifier or newKey != oldKey or newKey not in self._magnifierSnapshots:
					if newKey != oldKey and newKey in self._magnifierSnapshots:
						snapshot = self._magnifierSnapshots[newKey]
					elif self._suppressMagnifier and newKey == oldKey:
						snapshot = self._snapshotMagnifier
					else:
						snapshot = self._resolveSnapshot(
							"magnifier",
							self._magnifierSnapshots,
							self._builtInMagnifierEnabled,
						)
					self._rememberMagnifierSnapshot(snapshot)
				self._registerSaveGuard()
				self._suppressMagnifier = True
				config.conf["magnifier"]["enabled"] = False
				self._stopActiveBuiltInMagnifier()
				if not self.magnifier.isActive:
					self._startMagnifier()
			else:
				hadSnapshot = newKey in self._magnifierSnapshots or self._storedSuppress("suppressMagnifier")
				target = self._resolveSnapshot(
					"magnifier",
					self._magnifierSnapshots,
					self._builtInMagnifierEnabled,
				)
				if self._suppressMagnifier or self.magnifier.isActive or hadSnapshot:
					if self.magnifier.isActive:
						self.magnifier.stop(persist=False)
					self._restoreBuiltInMagnifier(start=True, target=target, persist=False)
			highlighterEnabled = self._addonHighlighterEnabled()
			if highlighterEnabled:
				if not self._suppressHighlighter or newKey != oldKey or newKey not in self._highlighterSnapshots:
					if newKey != oldKey and newKey in self._highlighterSnapshots:
						snapshot = self._highlighterSnapshots[newKey]
					elif self._suppressHighlighter and newKey == oldKey:
						snapshot = self._snapshotHighlighter
					else:
						snapshot = self._resolveSnapshot(
							"highlighter",
							self._highlighterSnapshots,
							self._builtInHighlighterEnabled,
						)
					self._rememberHighlighterSnapshot(snapshot)
				self._registerSaveGuard()
				self._highlighterRestorePending = False
				self._highlighterRestorePersist = False
				self._suppressHighlighter = True
				config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
				self._terminateActiveBuiltInHighlighter()
				self._scheduleHighlighterCheck()
			else:
				hadSnapshot = newKey in self._highlighterSnapshots or self._storedSuppress("suppressHighlighter")
				target = self._resolveSnapshot(
					"highlighter",
					self._highlighterSnapshots,
					self._builtInHighlighterEnabled,
				)
				addonActive = "nvdaVisualToolsHighlighter" in self._activeHighlighterIds()
				if self._suppressHighlighter or addonActive or hadSnapshot:
					previousInstance = self._terminateAddonHighlighter()
					self._highlighterSnapshots.pop(newKey, None)
					self._snapshotHighlighter = bool(target)
					serial = self._highlighterRestoreSerial
					shutdownComplete = True
					if previousInstance is not None:
						try:
							shutdownComplete = getattr(previousInstance, "isShutdownComplete", True)
							if callable(shutdownComplete):
								shutdownComplete = shutdownComplete()
						except Exception:
							shutdownComplete = True
					if target and (not shutdownComplete or not self._renderLeasesDrained()):
						# Keep suppression/config off until the add-on window thread releases
						# every lease; the vision handler runs after this hook and must not start
						# the built-in yet.
						self._suppressHighlighter = True
						self._highlighterRestorePending = True
						self._highlighterRestorePersist = False
						config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
						self._scheduleDeferredHighlighterRestore(previousInstance, serial)
						self._scheduleHighlighterExclusivityCheck()
					else:
						self._stopHighlighterExclusivityTimer()
						self._suppressHighlighter = False
						if target:
							config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
						else:
							self._terminateActiveBuiltInHighlighter()
							config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
			if highlighterEnabled:
				# An already-active provider survived the profile switch; reload its cached
				# rules, styles, target switches and suppression options for the new profile.
				instance = self._activeHighlighterInstance()
				refresh = getattr(instance, "refreshSettings", None) if instance is not None else None
				if callable(refresh):
					try:
						refresh()
					except Exception:
						log.error(
							"Visual Tools: could not refresh highlighter after profile switch",
							exc_info=True,
						)
			self._writeSnapshot()
		except Exception:
			log.debugWarning("Visual Tools: profile switch handling failed", exc_info=True)

	def _scheduleDeferredHighlighterRestore(self, instance, serial, attempt=0):
		if self._terminated or serial != self._highlighterRestoreSerial:
			return
		shutdownComplete = True
		if instance is not None:
			try:
				shutdownComplete = getattr(instance, "isShutdownComplete", True)
				if callable(shutdownComplete):
					shutdownComplete = shutdownComplete()
			except Exception:
				shutdownComplete = True
		leasesDrained = self._renderLeasesDrained()
		if not shutdownComplete or not leasesDrained:
			if attempt < 200:
				try:
					wx.CallLater(
						10,
						lambda: self._scheduleDeferredHighlighterRestore(
							instance,
							serial,
							attempt + 1,
						),
					)
				except Exception:
					log.error(
						"Visual Tools: could not schedule deferred highlighter restore",
						exc_info=True,
					)
					self._announceRestoreFailure("highlighter")
			else:
				log.error(
					"Visual Tools: add-on renderer did not finish shutdown; built-in not started",
				)
				self._announceRestoreFailure("highlighter")
			return
		self._highlighterRestoreSerial += 1
		serial = self._highlighterRestoreSerial
		self._highlighterRestorePending = False
		self._highlighterRestorePersist = False
		self._suppressHighlighter = False
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
		self._startBuiltInHighlighterWhenStopped(None, 0, serial)
		self._writeSnapshot()
