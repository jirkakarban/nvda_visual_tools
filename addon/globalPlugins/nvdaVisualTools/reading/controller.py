# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading session controller and state machine (M7-T1/T2/T3/T5/T6)."""

import time

import addonHandler

addonHandler.initTranslation()

from .model import (  # noqa: E402
	ReaderMode,
	ReadingMode,
	ReadingSession,
	ReadingState,
	SpeechAvailability,
	SpeechStartResult,
)
from .settings import (  # noqa: E402
	MAX_SPEECH_RATE,
	MIN_SPEECH_RATE,
	ReadingSettings,
	parse_reading_settings,
)
from .source import OwnCaretGuard, SourceError  # noqa: E402
from .speech import SpeechEngine  # noqa: E402

CURTAIN_POLL_MS = 250
SPEECH_RECHECK_MS = 250


def _defaultCallLater(delay, callback):
	import wx

	return wx.CallLater(delay, callback)


def _defaultCurtainQuery():
	from .. import nvdaCompat

	return bool(nvdaCompat.screenCurtainEnabled())


def _reader_mode_for(speech_enabled, availability):
	if speech_enabled and availability.available:
		return ReaderMode.AUTOMATIC
	return ReaderMode.MANUAL


class SpeechUnavailableDialogMixin:
	pass


class ReadingController:
	def __init__(
		self,
		*,
		source_factory,
		speech_engine=None,
		presenter_factory=None,
		settings_provider=None,
		announce=None,
		show_unavailable_dialog=None,
		call_later=None,
		curtain_query=None,
		on_state_change=None,
		logger=None,
		clock=None,
	):
		self._sourceFactory = source_factory
		self._presenterFactory = presenter_factory
		self._settingsProvider = settings_provider or (lambda: ReadingSettings())
		self._announceCallback = announce
		self._showUnavailableDialog = show_unavailable_dialog
		self._callLater = call_later or _defaultCallLater
		self._curtainQuery = curtain_query or _defaultCurtainQuery
		self._onStateChange = on_state_change
		self._logger = logger
		self._clock = clock or time.monotonic
		self._speechEngine = speech_engine or SpeechEngine()
		if callable(getattr(self._speechEngine, "set_listener", None)):
			self._speechEngine.set_listener(self)
		if callable(getattr(self._speechEngine, "register", None)):
			try:
				self._speechEngine.register()
			except Exception:
				pass
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		self._session = ReadingSession(sessionId=0, mode=None)
		self._source = None
		self._chunk = None
		self._presenter = None
		self._presenterReleased = True
		self._wordIndex = 0
		self._chunkIndex = 0
		self._activeSpeechToken = 0
		self._utteranceActive = False
		self._curtainActive = False
		self._returnAllowed = True
		self._followCaretDisabled = False
		self._speechTimer = None
		self._curtainTimer = None
		self._resuming = False
		self._shutdown = False
		self._dialogOpen = False
		self._ownCaretGuard = OwnCaretGuard(clock=self._clock)
		self._counts = {
			"starts": 0,
			"chunks": 0,
			"boundaries": 0,
			"errors": 0,
			"suspends": 0,
		}

	def _loadSettings(self):
		try:
			value = self._settingsProvider()
		except Exception:
			return ReadingSettings()
		if isinstance(value, ReadingSettings):
			return value
		parsed, _errors = parse_reading_settings(value)
		return parsed

	@property
	def settings(self):
		return self._settings

	@property
	def state(self):
		return self._session.state

	@property
	def mode(self):
		if self._session.state == ReadingState.STOPPED:
			return None
		return self._session.mode

	@property
	def isActive(self):
		return self._session.state != ReadingState.STOPPED

	@property
	def sessionId(self):
		return self._session.sessionId

	def diagnostics(self):
		state = self._session.diagnostic_state()
		state.update(
			{
				"sessionId": self._session.sessionId,
				"followMagnifier": self._followMagnifier,
				"presenterActive": self._presenter is not None,
				"counts": dict(self._counts),
			},
		)
		return state

	def _notifyState(self):
		callback = self._onStateChange
		if callback is None:
			return
		try:
			callback(self.diagnostics())
		except Exception:
			if self._logger is not None:
				self._logger.debug("Visual Tools: reading state listener failed")

	def _announce(self, message):
		callback = self._announceCallback
		if callback is None:
			return
		try:
			self.runOwnAnnouncement(lambda: callback(message))
		except Exception:
			if self._logger is not None:
				self._logger.debug("Visual Tools: reading announcement failed")

	def runOwnAnnouncement(self, callback):
		"""Run an add-on status announcement under the speech engine re-entrancy guard."""
		runner = getattr(self._speechEngine, "runOwnAnnouncement", None)
		if callable(runner):
			try:
				return runner(callback)
			except Exception:
				if self._logger is not None:
					self._logger.debug("Visual Tools: reading announcement guard failed")
		return callback()

	def _runModalDialog(self, callback):
		runner = getattr(self._speechEngine, "runModalDialog", None)
		if callable(runner):
			return runner(callback)
		return callback()

	def _speechAvailability(self):
		try:
			result = self._speechEngine.availability()
		except Exception:
			return SpeechAvailability(False, "error")
		if isinstance(result, SpeechAvailability):
			return result
		return SpeechAvailability(bool(getattr(result, "available", False)), str(getattr(result, "reason", "error")))

	def _refuseSpeechUnavailable(self, reason):
		message = _("Speech is not available for reading right now.")
		pauseState = None
		capture = getattr(self._speechEngine, "captureGlobalPause", None)
		if callable(capture):
			try:
				pauseState = capture()
			except Exception:
				pauseState = None
		self._dialogOpen = True
		try:
			if callable(self._showUnavailableDialog):
				try:
					self._runModalDialog(lambda: self._showUnavailableDialog(message))
					return
				except Exception:
					if self._logger is not None:
						self._logger.debug("Visual Tools: reading error dialog failed")
			self._announce(message)
		finally:
			self._dialogOpen = False
			if pauseState:
				restore = getattr(self._speechEngine, "restoreGlobalPause", None)
				if callable(restore):
					try:
						restore(pauseState)
					except Exception:
						pass

	def _createPresenter(self):
		if self._presenterFactory is None:
			raise RuntimeError("presenter unavailable")
		presenter = self._presenterFactory(self)
		if presenter is None:
			raise RuntimeError("presenter unavailable")
		prepare = getattr(presenter, "prepare", None)
		if callable(prepare):
			prepare(settings=self._settings, source=self._source)
		self._presenter = presenter
		self._presenterReleased = False
		return presenter

	def _showChunk(self, chunk, wordIndex):
		presenter = self._presenter
		if presenter is None:
			return True
		granularity = self._settings.inPlace.highlightGranularity
		rangeInfo = None
		if granularity == "sentence":
			rangeInfo = chunk.rangeInfo
		elif granularity == "word" and chunk.words:
			if wordIndex < 0 or wordIndex >= len(chunk.words):
				return False
			if self._source is None:
				return False
			rangeInfo = self._source.resolve_word(chunk, wordIndex)
			if rangeInfo is None:
				return False
		show = getattr(presenter, "show", None)
		if callable(show):
			try:
				result = show(
					chunk=chunk,
					wordIndex=wordIndex,
					rangeInfo=rangeInfo,
					settings=self._settings,
					followMagnifier=self._followMagnifier,
				)
			except Exception:
				return False
			if result is False:
				return False
		return True

	def _hidePresenter(self):
		presenter = self._presenter
		if presenter is None:
			return
		hide = getattr(presenter, "hide", None)
		if callable(hide):
			try:
				hide()
			except Exception:
				pass

	def _releasePresenter(self):
		presenter = self._presenter
		self._presenter = None
		self._presenterReleased = True
		if presenter is None:
			return
		for methodName in ("release", "hide"):
			method = getattr(presenter, methodName, None)
			if callable(method):
				try:
					method()
				except Exception:
					pass
				if methodName == "release":
					break

	def _stopTimer(self, timer):
		if timer is not None:
			try:
				timer.Stop()
			except Exception:
				pass

	def _stopSpeechTimer(self):
		self._stopTimer(self._speechTimer)
		self._speechTimer = None

	def _stopCurtainTimer(self):
		self._stopTimer(self._curtainTimer)
		self._curtainTimer = None

	def _scheduleSpeechTimer(self):
		self._stopSpeechTimer()
		if self._session.state != ReadingState.PLAYING:
			return
		try:
			self._speechTimer = self._callLater(SPEECH_RECHECK_MS, self._pollSpeech)
		except Exception:
			self._speechTimer = None

	def _scheduleCurtainTimer(self):
		self._stopCurtainTimer()
		if self._session.state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return
		try:
			self._curtainTimer = self._callLater(CURTAIN_POLL_MS, self._pollCurtain)
		except Exception:
			self._curtainTimer = None

	def _startTimers(self):
		self._scheduleSpeechTimer()
		self._scheduleCurtainTimer()

	def _invalidateSpeechToken(self):
		self._activeSpeechToken += 1
		return self._activeSpeechToken

	def _currentSpeechToken(self):
		return self._activeSpeechToken

	def _isCurrentSpeech(self, token):
		return (
			token == self._activeSpeechToken
			and self._utteranceActive
			and self._session.state == ReadingState.PLAYING
		)

	def _speakCurrentChunk(self, startWordIndex=0):
		if self._source is None or self._chunk is None:
			return SpeechStartResult(False, "no_source")
		token = self._invalidateSpeechToken()
		try:
			result = self._speechEngine.speak_chunk(
				token=token,
				text=self._chunk.text,
				words=self._chunk.words,
				startWordIndex=startWordIndex,
				ratePercent=self._settings.speechRatePercent,
			)
		except Exception:
			result = SpeechStartResult(False, "error")
		if not isinstance(result, SpeechStartResult):
			ok = bool(getattr(result, "ok", result))
			reason = str(getattr(result, "reason", "ok" if ok else "error"))
			result = SpeechStartResult(ok, reason)
		if result.ok:
			self._utteranceActive = True
		else:
			self._utteranceActive = False
			self._session.speechAvailable = False
			self._session.speechReason = result.reason
		return result

	def _resetStopped(self, errorId=""):
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		self._releasePresenter()
		self._source = None
		self._chunk = None
		self._utteranceActive = False
		self._wordIndex = 0
		self._chunkIndex = 0
		self._invalidateSpeechToken()
		self._ownCaretGuard.reset()
		self._returnAllowed = False
		self._followCaretDisabled = False
		self._session.mode = None
		self._session.state = ReadingState.STOPPED
		self._session.generation = 0
		self._session.readerMode = None
		self._session.pausedReason = ""
		self._session.errorId = errorId
		self._session.wordIndex = 0
		self._session.chunkIndex = 0
		if errorId:
			self._counts["errors"] += 1
		self._notifyState()

	def start(self, mode=ReadingMode.IN_PLACE):
		if self._shutdown:
			return False
		try:
			mode = mode if isinstance(mode, ReadingMode) else ReadingMode(mode)
		except Exception:
			return False
		if self._session.state != ReadingState.STOPPED:
			if self._session.mode == mode:
				return True
			return self.switch_mode(mode)
		if mode != ReadingMode.IN_PLACE or self._presenterFactory is None:
			self._announce(_("This reading mode is not available yet."))
			return False
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		self._followCaretDisabled = False
		self._counts["starts"] += 1
		sessionId = self._session.sessionId + 1
		self._session = ReadingSession(
			sessionId=sessionId,
			mode=mode,
			state=ReadingState.STARTING,
			followMagnifier=self._followMagnifier,
		)
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if mode == ReadingMode.IN_PLACE and not availability.available:
			self._refuseSpeechUnavailable(availability.reason)
			self._resetStopped("speech_unavailable")
			return False
		if mode == ReadingMode.READER:
			self._session.readerMode = _reader_mode_for(
				self._settings.reader.speechEnabled,
				availability,
			)
		try:
			source = self._sourceFactory()
		except SourceError as error:
			if error.reason == "protected":
				self._announce(_("No readable text is available at the current position."))
			else:
				self._announce(_("No readable text is available at the current position."))
			self._resetStopped(error.reason)
			return False
		except Exception:
			self._announce(_("No readable text is available at the current position."))
			self._resetStopped("source_error")
			return False
		if source is None:
			self._announce(_("No readable text is available at the current position."))
			self._resetStopped("no_text")
			return False
		self._source = source
		self._session.generation = int(getattr(source, "generation", 0))
		try:
			self._createPresenter()
		except Exception:
			self._resetStopped("presenter_error")
			return False
		try:
			chunk = self._source.next_chunk()
		except SourceError as error:
			self._resetStopped(error.reason)
			self._announce(_("No readable text is available at the current position."))
			return False
		except Exception:
			self._resetStopped("source_error")
			self._announce(_("No readable text is available at the current position."))
			return False
		if chunk is None:
			self._resetStopped("no_text")
			self._announce(_("No readable text is available at the current position."))
			return False
		self._chunk = chunk
		self._wordIndex = 0
		self._chunkIndex = int(getattr(chunk, "index", 0) or 0)
		self._session.chunkIndex = self._chunkIndex
		self._counts["chunks"] += 1
		if not self._showChunk(chunk, 0):
			self._resetStopped("mapping_failed")
			self._announce(_("The reading position could not be mapped."))
			return False
		result = self._speakCurrentChunk(0)
		if not result.ok:
			if result.reason in (
				"mode_off",
				"mode_beeps",
				"mode_on_demand",
				"paused",
				"silence",
				"no_synth",
				"unsupported",
			):
				self._refuseSpeechUnavailable(result.reason)
			self._resetStopped("speech_unavailable" if not result.ok else "start_error")
			return False
		self._session.state = ReadingState.PLAYING
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._returnAllowed = True
		self._startTimers()
		self._notifyState()
		return True

	def stop(self, reason="user", return_to_source=None):
		if self._session.state == ReadingState.STOPPED:
			return False
		if return_to_source is None:
			return_to_source = (
				reason == "user"
				and bool(self._settings.returnToSourceOnStop)
				and self._returnAllowed
			)
		if return_to_source and self._returnAllowed and self._source is not None and self._chunk is not None:
			try:
				self._ownCaretGuard.expect()
				wordIndex = self._wordIndex if self._settings.inPlace.highlightGranularity == "word" else None
				self._source.return_to_position(self._chunk, word_index=wordIndex)
			except Exception:
				pass
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		self._releasePresenter()
		self._source = None
		self._chunk = None
		self._utteranceActive = False
		self._wordIndex = 0
		self._chunkIndex = 0
		self._invalidateSpeechToken()
		self._ownCaretGuard.reset()
		self._returnAllowed = False
		self._followCaretDisabled = False
		self._session.mode = None
		self._session.state = ReadingState.STOPPED
		self._session.generation = 0
		self._session.readerMode = None
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._session.wordIndex = 0
		self._session.chunkIndex = 0
		if reason == "end":
			self._announce(_("Reading finished."))
		self._notifyState()
		return True

	def toggle_in_place(self):
		if self._session.state != ReadingState.STOPPED and self._session.mode == ReadingMode.IN_PLACE:
			return self.stop("user")
		if self._session.state != ReadingState.STOPPED:
			return self.switch_mode(ReadingMode.IN_PLACE)
		return self.start(ReadingMode.IN_PLACE)

	def switch_mode(self, mode=ReadingMode.IN_PLACE):
		if not self.isActive:
			return self.start(mode)
		if mode == self._session.mode:
			return True
		if self._session.state in (ReadingState.STARTING, ReadingState.SWITCHING, ReadingState.SUSPENDED):
			return False
		oldState = self._session.state
		oldPausedReason = self._session.pausedReason
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		# M7 has only the A presenter. A future mode is prepared hidden before commit;
		# failure rolls back to the old view paused at the same logical position.
		if mode != ReadingMode.IN_PLACE or self._presenterFactory is None:
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "switch_failed"
			self._session.errorId = "mode_unavailable"
			self._counts["errors"] += 1
			if oldState == ReadingState.PAUSED and oldPausedReason:
				self._session.pausedReason = oldPausedReason
			self._announce(_("This reading mode is not available yet."))
			self._notifyState()
			return False
		self._session.state = oldState
		return True

	def pause(self, reason="user"):
		state = self._session.state
		if state == ReadingState.PAUSED:
			return True
		if state != ReadingState.PLAYING:
			return False
		if reason == "user":
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "user"
			self._stopSpeechTimer()
			try:
				paused, _reason = self._speechEngine.pause()
			except Exception:
				paused = False
			if not paused:
				try:
					self._speechEngine.cancel_owned()
				except Exception:
					pass
				self._utteranceActive = False
			self._notifyState()
			return True
		return self._pauseSession(reason)

	def _pauseSession(
		self,
		reason,
		*,
		cancelOwned=False,
		hide=False,
		releasePresenter=False,
		errorId="",
		announceMessage=None,
	):
		if self._session.state not in (ReadingState.PLAYING, ReadingState.STARTING):
			return False
		if cancelOwned:
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				pass
			self._utteranceActive = False
		if hide:
			self._hidePresenter()
		if releasePresenter:
			self._releasePresenter()
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = reason
		if errorId:
			self._session.errorId = errorId
			self._counts["errors"] += 1
		self._stopSpeechTimer()
		if announceMessage:
			self._announce(announceMessage)
		self._notifyState()
		return True

	def _curtainActiveCheck(self):
		try:
			result = self._curtainQuery()
		except Exception:
			return True
		if result is None:
			return True
		return bool(result)

	def _pollCurtain(self):
		self._curtainTimer = None
		if self._session.state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return
		if self._curtainActiveCheck():
			self.suspend("screen_curtain")
			return
		self._scheduleCurtainTimer()

	def _pollSpeech(self):
		self._speechTimer = None
		if self._session.state != ReadingState.PLAYING:
			return
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not availability.available:
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				pass
			self._utteranceActive = False
			self._pauseSession(
				"speech_unavailable",
				errorId="speech_unavailable",
			)
			return
		self._scheduleSpeechTimer()

	def resume(self):
		state = self._session.state
		if state not in (ReadingState.PAUSED, ReadingState.SUSPENDED):
			return False
		if self._curtainActiveCheck():
			if state != ReadingState.SUSPENDED:
				self.suspend("screen_curtain")
			return False
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if self._session.mode == ReadingMode.IN_PLACE and not availability.available:
			self._refuseSpeechUnavailable(availability.reason)
			return False
		if self._source is None or self._chunk is None:
			self._announce(_("The reading position is no longer available."))
			self.stop("source_invalid", return_to_source=False)
			return False
		try:
			sourceGeneration = int(getattr(self._source, "generation", 0))
		except Exception:
			sourceGeneration = -1
		if sourceGeneration != self._session.generation or getattr(self._source, "_invalidated", False):
			self._announce(_("The reading position is no longer available."))
			self.stop("source_invalid", return_to_source=False)
			return False
		if self._presenter is None or self._presenterReleased:
			try:
				self._createPresenter()
			except Exception:
				self._announce(_("Reading could not resume."))
				return False
			if not self._showChunk(self._chunk, self._wordIndex):
				self._releasePresenter()
				self._announce(_("The reading position could not be mapped."))
				return False
		self._resuming = True
		try:
			if self._utteranceActive and state == ReadingState.PAUSED:
				try:
					ok, reason = self._speechEngine.resume()
				except Exception:
					ok, reason = False, "error"
				if ok:
					self._session.state = ReadingState.PLAYING
					self._session.pausedReason = ""
					self._session.errorId = ""
					self._startTimers()
					self._notifyState()
					return True
				if reason == "paused":
					self._session.speechReason = reason
					return False
			result = self._speakCurrentChunk(self._wordIndex)
			if not result.ok:
				self._session.speechAvailable = False
				self._session.speechReason = result.reason
				self._session.errorId = "speech_unavailable"
				self._utteranceActive = False
				self._notifyState()
				return False
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._session.errorId = ""
			self._returnAllowed = True
			self._startTimers()
			self._notifyState()
			return True
		finally:
			self._resuming = False

	def toggle_pause(self):
		if self._session.state == ReadingState.PLAYING:
			return self.pause("user")
		if self._session.state in (ReadingState.PAUSED, ReadingState.SUSPENDED):
			return self.resume()
		return False

	def suspend(self, reason="suspend"):
		state = self._session.state
		if state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return False
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._utteranceActive = False
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		self._releasePresenter()
		self._session.state = ReadingState.SUSPENDED
		self._session.pausedReason = reason
		self._returnAllowed = False
		self._counts["suspends"] += 1
		self._notifyState()
		return True

	def on_secure_desktop(self, isSecureDesktop):
		if isSecureDesktop:
			return self.suspend("secure_desktop")
		# Never auto-resume after secure desktop; explicit resume is required.
		return False

	def on_profile_switch(self):
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		state = self._session.state
		if state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return False
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._utteranceActive = False
		self._stopSpeechTimer()
		self._releasePresenter()
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = "profile_switch"
		self._returnAllowed = False
		self._notifyState()
		return True

	def on_config_reset(self):
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		state = self._session.state
		if state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return False
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._utteranceActive = False
		self._stopSpeechTimer()
		self._releasePresenter()
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = "config_reset"
		self._returnAllowed = False
		self._notifyState()
		return True

	def _sourceChanged(self, reason):
		if self._session.state == ReadingState.STOPPED or self._dialogOpen:
			return False
		if self._source is not None:
			try:
				self._source.invalidate(reason)
			except Exception:
				pass
		self._returnAllowed = False
		if self._session.state == ReadingState.PLAYING:
			return self._pauseSession(
				"source_changed",
				cancelOwned=True,
				hide=True,
				errorId="source_changed",
			)
		if self._session.state == ReadingState.PAUSED:
			self._session.pausedReason = "source_changed"
			self._session.errorId = "source_changed"
			self._hidePresenter()
			self._notifyState()
			return True
		return False

	def on_foreground_change(self):
		return self._sourceChanged("foreground_changed")

	def on_focus_change(self):
		return self._sourceChanged("focus_changed")

	def on_caret_event(self):
		if self._ownCaretGuard.consume():
			return False
		if (
			self._settings.sourceCaretMode == "follow"
			and not self._followCaretDisabled
			and self._session.state == ReadingState.PLAYING
		):
			# A caret event arrived outside the own-caret window (for example a delayed
			# source event competing with follow-mode scrolling). Fall back to virtual
			# reading for the rest of this session instead of repeatedly pausing.
			self._followCaretDisabled = True
			return False
		return self._sourceChanged("caret_changed")

	def on_document_reload(self):
		return self._sourceChanged("document_reload")

	def on_source_invalidated(self, reason="source_invalid"):
		return self._sourceChanged(reason)

	# --- SpeechEngine listener callbacks ---------------------------------------------------

	def on_external_speech(self):
		if self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		self._pauseSession("external_speech")

	def on_speech_paused(self, switch, owned=False):
		if self._resuming:
			return
		if switch:
			if self._session.state == ReadingState.PLAYING:
				self._utteranceActive = bool(getattr(self._speechEngine, "ownsUtterance", True))
				self._pauseSession("speech_paused")
		else:
			if self._session.state == ReadingState.PAUSED and self._session.pausedReason == "speech_paused":
				if self._utteranceActive:
					self._session.state = ReadingState.PLAYING
					self._session.pausedReason = ""
					self._startTimers()
					self._notifyState()

	def on_speech_canceled(self, owned=False):
		if self._session.state == ReadingState.PLAYING:
			self._utteranceActive = False
			self._pauseSession("speech_canceled", errorId="speech_canceled")
		elif owned and self._session.state == ReadingState.PAUSED:
			self._utteranceActive = False
			self._session.pausedReason = "speech_canceled"
			self._notifyState()

	def on_synth_changed(self):
		state = self._session.state
		if state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if state == ReadingState.PLAYING:
			self._utteranceActive = False
			self._pauseSession(
				"synth_changed",
				errorId="" if availability.available else "speech_unavailable",
			)
		else:
			self._notifyState()

	def on_speech_boundary(self, token, wordIndex):
		if not self._isCurrentSpeech(token):
			return
		chunk = self._chunk
		if chunk is None or self._source is None:
			return
		if wordIndex < 0 or wordIndex >= len(chunk.words):
			return
		if not self._showChunk(chunk, wordIndex):
			self._pauseSession(
				"mapping_failed",
				cancelOwned=True,
				errorId="mapping_failed",
				announceMessage=_("The reading position could not be mapped."),
			)
			return
		self._wordIndex = wordIndex
		self._session.wordIndex = wordIndex
		self._counts["boundaries"] += 1

	def on_speech_complete(self, token, reason):
		if token != self._activeSpeechToken or self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		chunk = self._chunk
		if chunk is None or self._source is None:
			return
		if self._settings.sourceCaretMode == "follow" and not self._followCaretDisabled:
			self._ownCaretGuard.expect()
			try:
				ok = self._source.update_caret_at_chunk_end(chunk)
			except Exception:
				ok = False
			if not ok:
				self._followCaretDisabled = True
		try:
			sourceGeneration = int(getattr(self._source, "generation", 0))
		except Exception:
			sourceGeneration = -1
		if sourceGeneration != self._session.generation or getattr(self._source, "_invalidated", False):
			self._pauseSession(
				"source_changed",
				hide=True,
				errorId="source_changed",
			)
			return
		try:
			nextChunk = self._source.next_chunk()
		except SourceError as error:
			self.stop("source_error", return_to_source=False)
			self._session.errorId = error.reason
			self._notifyState()
			return
		except Exception:
			self.stop("source_error", return_to_source=False)
			self._session.errorId = "source_error"
			self._notifyState()
			return
		if nextChunk is None:
			self.stop("end", return_to_source=False)
			return
		self._chunk = nextChunk
		self._wordIndex = 0
		self._chunkIndex = int(getattr(nextChunk, "index", self._chunkIndex + 1) or 0)
		self._session.chunkIndex = self._chunkIndex
		self._session.wordIndex = 0
		self._counts["chunks"] += 1
		if not self._showChunk(nextChunk, 0):
			self._pauseSession(
				"mapping_failed",
				errorId="mapping_failed",
				announceMessage=_("The reading position could not be mapped."),
			)
			return
		result = self._speakCurrentChunk(0)
		if not result.ok:
			self._session.speechAvailable = False
			self._session.speechReason = result.reason
			self._pauseSession(
				"speech_unavailable",
				errorId="speech_unavailable",
			)
			return
		self._session.state = ReadingState.PLAYING
		self._notifyState()

	# --- navigation / rate / follow / source return ----------------------------------------

	def _navigate(self, direction, unitName):
		state = self._session.state
		if state not in (ReadingState.PLAYING, ReadingState.PAUSED):
			return False
		if self._source is None or self._chunk is None:
			return False
		wasPlaying = state == ReadingState.PLAYING
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._utteranceActive = False
		try:
			nextChunk = self._source.seek_chunk(self._chunk, direction, unitName)
		except Exception:
			nextChunk = None
		if nextChunk is None:
			if direction > 0:
				self.stop("end", return_to_source=False)
				return False
			if wasPlaying:
				result = self._speakCurrentChunk(self._wordIndex)
				if result.ok:
					self._session.state = ReadingState.PLAYING
					self._startTimers()
					self._notifyState()
				else:
					self._pauseSession("speech_unavailable", errorId="speech_unavailable")
			return False
		self._chunk = nextChunk
		self._chunkIndex = int(getattr(nextChunk, "index", self._chunkIndex + 1) or 0)
		self._wordIndex = 0
		self._session.chunkIndex = self._chunkIndex
		self._session.wordIndex = 0
		self._counts["chunks"] += 1
		if not self._showChunk(nextChunk, 0):
			if state == ReadingState.PAUSED:
				self._session.pausedReason = "mapping_failed"
				self._session.errorId = "mapping_failed"
				self._counts["errors"] += 1
				self._announce(_("The reading position could not be mapped."))
				self._notifyState()
				return False
			self._pauseSession(
				"mapping_failed",
				errorId="mapping_failed",
				announceMessage=_("The reading position could not be mapped."),
			)
			return False
		if wasPlaying:
			result = self._speakCurrentChunk(0)
			if not result.ok:
				self._pauseSession("speech_unavailable", errorId="speech_unavailable")
				return False
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._startTimers()
		self._notifyState()
		return True

	def next_sentence(self):
		return self._navigate(1, "UNIT_SENTENCE")

	def previous_sentence(self):
		return self._navigate(-1, "UNIT_SENTENCE")

	def next_paragraph(self):
		return self._navigate(1, "UNIT_PARAGRAPH")

	def previous_paragraph(self):
		return self._navigate(-1, "UNIT_PARAGRAPH")

	def change_rate(self, delta):
		old = int(self._settings.speechRatePercent)
		new = max(MIN_SPEECH_RATE, min(MAX_SPEECH_RATE, old + int(delta)))
		if new == old:
			return False
		self._settings = self._settings.with_updates(speechRatePercent=new)
		self._announce(_("Speech rate {rate} percent").format(rate=new))
		return True

	def update_settings(self, settings):
		if not isinstance(settings, ReadingSettings):
			parsed, _errors = parse_reading_settings(settings)
			settings = parsed
		if self.isActive:
			# Source-affecting options take effect on the next session; presentation-safe
			# options (rate, colors, width, granularity, follow) apply live.
			settings = settings.with_updates(
				sourceCaretMode=self._settings.sourceCaretMode,
				maxSnapshotCharacters=self._settings.maxSnapshotCharacters,
				returnToSourceOnStop=self._settings.returnToSourceOnStop,
			)
		previousFollow = self._followMagnifier
		self._settings = settings
		if not self.isActive:
			self._followMagnifier = bool(settings.followMagnifier)
		elif bool(settings.followMagnifier) != previousFollow:
			self.set_follow_magnifier(settings.followMagnifier)
		apply = getattr(self._presenter, "apply_settings", None) if self._presenter is not None else None
		if callable(apply):
			try:
				apply(settings=self._settings)
			except Exception:
				pass
		return True

	def reload_settings(self):
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		return self._settings

	def follow_reading_position(self):
		if not self.isActive:
			return False
		self._followMagnifier = True
		self._session.followMagnifier = True
		if self._presenter is not None:
			method = getattr(self._presenter, "follow_reading_position", None)
			if callable(method):
				try:
					method()
				except Exception:
					pass
		self._announce(_("Following reading position."))
		self._notifyState()
		return True

	def set_follow_magnifier(self, enabled):
		self._followMagnifier = bool(enabled)
		self._session.followMagnifier = self._followMagnifier
		self._settings = self._settings.with_updates(followMagnifier=self._followMagnifier)
		if self._presenter is not None:
			method = getattr(self._presenter, "set_follow_magnifier", None)
			if callable(method):
				try:
					method(self._followMagnifier)
				except Exception:
					pass
		self._notifyState()
		return True

	def return_to_source(self):
		if (
			self._session.state in (ReadingState.STOPPED, ReadingState.SUSPENDED)
			or not self._returnAllowed
			or self._source is None
			or self._chunk is None
		):
			self._announce(_("The reading position is no longer available."))
			return False
		try:
			sourceGeneration = int(getattr(self._source, "generation", 0))
		except Exception:
			sourceGeneration = -1
		if sourceGeneration != self._session.generation:
			self._announce(_("The reading position is no longer available."))
			return False
		self._ownCaretGuard.expect()
		try:
			wordIndex = self._wordIndex if self._settings.inPlace.highlightGranularity == "word" else None
			ok = self._source.return_to_position(self._chunk, word_index=wordIndex)
		except Exception:
			ok = False
		if ok:
			self._announce(_("Returned to the reading position."))
			return True
		self._announce(_("The reading position is no longer available."))
		return False

	def shutdown(self):
		self._shutdown = True
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		try:
			if callable(getattr(self._speechEngine, "unregister", None)):
				self._speechEngine.unregister()
		except Exception:
			pass
		self._releasePresenter()
		self._source = None
		self._chunk = None
		self._utteranceActive = False
		self._invalidateSpeechToken()
		self._ownCaretGuard.reset()
		self._session.mode = None
		self._session.state = ReadingState.STOPPED
		self._session.generation = 0
		self._session.readerMode = None
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._session.wordIndex = 0
		self._session.chunkIndex = 0
		self._notifyState()

	def shutdown_for_removal(self):
		self.shutdown()
		return True

	def on_plugin_terminate(self):
		self.shutdown()
