# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading session controller and state machine (M7-T1/T2/T3/T5/T6)."""

from dataclasses import replace
import inspect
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


class _ReasonProxy(Exception):
	def __init__(self, reason):
		super().__init__(reason)
		self.reason = reason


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
		self._snapshot = None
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
			"words": 0,
			"switches": 0,
			"continues": 0,
			"snapshots": 0,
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

	def _callPresenterFactory(self, factory, mode):
		acceptsMode = True
		try:
			signature = inspect.signature(factory)
			varargs = False
			positional = 0
			for parameter in signature.parameters.values():
				if parameter.kind == inspect.Parameter.VAR_POSITIONAL:
					varargs = True
				elif parameter.kind in (
					inspect.Parameter.POSITIONAL_ONLY,
					inspect.Parameter.POSITIONAL_OR_KEYWORD,
				):
					positional += 1
			acceptsMode = varargs or positional >= 2
		except (TypeError, ValueError):
			acceptsMode = True
		if acceptsMode:
			return factory(self, mode)
		return factory(self)

	def _instantiatePresenter(self, mode, *, source, snapshot=None):
		if self._presenterFactory is None:
			raise RuntimeError("presenter unavailable")
		presenter = self._callPresenterFactory(self._presenterFactory, mode)
		if presenter is None:
			raise RuntimeError("presenter unavailable")
		prepare = getattr(presenter, "prepare", None)
		if callable(prepare):
			kwargs = {"settings": self._settings, "source": source}
			if mode == ReadingMode.TICKER:
				kwargs["snapshot"] = snapshot
			try:
				prepare(**kwargs)
			except Exception:
				for methodName in ("release", "hide"):
					method = getattr(presenter, methodName, None)
					if callable(method):
						try:
							method()
						except Exception:
							pass
						if methodName == "release":
							break
				raise
		return presenter

	def _createPresenter(self, mode=None):
		if mode is None:
			mode = self._session.mode
		presenter = self._instantiatePresenter(
			mode,
			source=self._source,
			snapshot=self._snapshot if mode == ReadingMode.TICKER else None,
		)
		self._presenter = presenter
		self._presenterReleased = False
		return presenter

	def _showChunkOn(self, presenter, chunk, wordIndex):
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

	def _showChunk(self, chunk, wordIndex):
		presenter = self._presenter
		if presenter is None:
			return True
		return self._showChunkOn(presenter, chunk, wordIndex)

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
		if self._session.state != ReadingState.PLAYING or self._session.mode != ReadingMode.IN_PLACE:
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

	def _speakChunkWith(self, chunk, startWordIndex=0):
		if self._source is None or chunk is None:
			return SpeechStartResult(False, "no_source")
		token = self._invalidateSpeechToken()
		try:
			result = self._speechEngine.speak_chunk(
				token=token,
				text=chunk.text,
				words=chunk.words,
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

	def _speakCurrentChunk(self, startWordIndex=0):
		return self._speakChunkWith(self._chunk, startWordIndex)

	def _applySnapshotSession(self, snapshot):
		self._session.snapshotTruncated = bool(getattr(snapshot, "truncated", False))
		self._session.snapshotCharacters = int(getattr(snapshot, "totalCharacters", 0) or 0)

	def _linearForCurrentPosition(self):
		snapshot = self._snapshot
		if snapshot is None or self._chunk is None:
			return 0
		linear = 0
		for chunk in snapshot.chunks:
			if chunk is self._chunk:
				return linear + max(0, min(int(self._wordIndex), max(0, len(chunk.words) - 1)))
			linear += len(chunk.words)
		return 0

	def _cancelSpeechOwned(self):
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			pass
		self._utteranceActive = False

	def _pauseTickerPresentation(self):
		presenter = self._presenter
		if presenter is None:
			return
		pauseClock = getattr(presenter, "pause_clock", None)
		if callable(pauseClock):
			try:
				pauseClock()
			except Exception:
				pass

	def _restoreOldSettingsFollow(self):
		presenter = self._presenter
		if presenter is None:
			return
		method = getattr(presenter, "set_follow_magnifier", None)
		if callable(method):
			try:
				method(self._followMagnifier)
			except Exception:
				pass

	def _resetStopped(self, errorId=""):
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		self._releasePresenter()
		self._source = None
		self._snapshot = None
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
		self._session.snapshotTruncated = False
		self._session.snapshotCharacters = 0
		if errorId:
			self._counts["errors"] += 1
		self._notifyState()

	def _tickerFailureMessage(self, reason):
		if reason in ("empty", "invalid_snapshot"):
			return _("No readable text is available at the current position.")
		if reason in ("mapping_failed", "unrenderable"):
			return _("The reading position could not be mapped.")
		if reason in (
			"layout",
			"visual_unavailable",
			"update_failed",
			"window_create_failed",
			"show_failed",
			"gdiplus_fault",
			"gdiplus_unavailable",
			"service_shutdown",
			"invalid_settings",
		):
			return _("Ticker is unavailable for this text.")
		return _("Reading could not resume.")

	def _staticFailureReason(self, error, default="presenter_error"):
		reason = getattr(error, "reason", None)
		allowed = {
			"empty",
			"invalid_snapshot",
			"mapping_failed",
			"unrenderable",
			"layout",
			"visual_unavailable",
			"update_failed",
			"window_create_failed",
			"show_failed",
			"gdiplus_fault",
			"gdiplus_unavailable",
			"service_shutdown",
			"invalid_settings",
			"stale",
			"stale_endpoint",
			"no_text",
			"speech_unavailable",
		}
		if isinstance(reason, str) and reason in allowed:
			return reason
		return default

	def _startTickerFromSource(self, source):
		genericUnavailable = _("No readable text is available at the current position.")
		try:
			snapshot = source.load_snapshot(self._settings.maxSnapshotCharacters)
		except SourceError as error:
			reason = getattr(error, "reason", "source_error")
			if reason in ("invalid_limit", "mapping_failed", "stale"):
				message = _("The reading position could not be mapped.")
				errorId = "mapping_failed"
			else:
				message = genericUnavailable
				errorId = reason if isinstance(reason, str) and reason in ("protected", "unavailable") else "source_error"
			self._announce(message)
			self._resetStopped(errorId)
			return False
		except Exception:
			self._announce(genericUnavailable)
			self._resetStopped("source_error")
			return False
		if snapshot is None or not getattr(snapshot, "chunks", ()):
			self._announce(genericUnavailable)
			self._resetStopped("no_text")
			return False
		self._snapshot = snapshot
		self._session.generation = int(getattr(snapshot, "generation", 0))
		self._applySnapshotSession(snapshot)
		try:
			presenter = self._instantiatePresenter(
				ReadingMode.TICKER,
				source=source,
				snapshot=snapshot,
			)
		except Exception as error:
			reason = self._staticFailureReason(error, "presenter_error")
			self._announce(self._tickerFailureMessage(reason))
			self._resetStopped(reason)
			return False
		self._presenter = presenter
		self._presenterReleased = False
		firstChunk = snapshot.chunks[0]
		self._chunk = firstChunk
		self._wordIndex = 0
		self._chunkIndex = 0
		self._session.chunkIndex = self._chunkIndex
		self._session.wordIndex = 0
		try:
			openMethod = getattr(presenter, "open", None)
			if not callable(openMethod):
				raise RuntimeError("presenter unavailable")
			result = openMethod(0, visible=True, playing=True)
			if result is False:
				raise RuntimeError("presenter unavailable")
		except Exception as error:
			reason = self._staticFailureReason(error, "presenter_error")
			self._announce(self._tickerFailureMessage(reason))
			self._resetStopped(reason)
			return False
		self._counts["chunks"] += len(snapshot.chunks)
		self._counts["snapshots"] += 1
		self._session.state = ReadingState.PLAYING
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._returnAllowed = True
		self._startTimers()
		self._notifyState()
		return True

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
		if mode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER) or self._presenterFactory is None:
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
		if mode == ReadingMode.IN_PLACE:
			availability = self._speechAvailability()
			self._session.speechAvailable = availability.available
			self._session.speechReason = availability.reason
			if not availability.available:
				self._refuseSpeechUnavailable(availability.reason)
				self._resetStopped("speech_unavailable")
				return False
		else:
			self._session.speechAvailable = False
			self._session.speechReason = "not_applicable"
		try:
			source = self._sourceFactory()
		except SourceError as error:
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
		if mode == ReadingMode.TICKER:
			return self._startTickerFromSource(source)
		self._snapshot = None
		try:
			self._createPresenter(ReadingMode.IN_PLACE)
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
				wordIndex = self._returnWordIndexForStop()
				self._source.return_to_position(self._chunk, word_index=wordIndex)
			except Exception:
				pass
		if self._session.mode != ReadingMode.TICKER:
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				pass
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		self._releasePresenter()
		self._source = None
		self._snapshot = None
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
		self._session.snapshotTruncated = False
		self._session.snapshotCharacters = 0
		if reason == "end":
			self._announce(_("Reading finished."))
		self._notifyState()
		return True

	def _returnWordIndexForStop(self):
		if self._session.mode == ReadingMode.TICKER:
			return self._wordIndex
		return self._wordIndex if self._settings.inPlace.highlightGranularity == "word" else None

	def toggle_in_place(self):
		if self._session.state != ReadingState.STOPPED and self._session.mode == ReadingMode.IN_PLACE:
			return self.stop("user")
		if self._session.state != ReadingState.STOPPED:
			return self.switch_mode(ReadingMode.IN_PLACE)
		return self.start(ReadingMode.IN_PLACE)

	def toggle_ticker(self):
		if self._session.state != ReadingState.STOPPED and self._session.mode == ReadingMode.TICKER:
			return self.stop("user")
		if self._session.state != ReadingState.STOPPED:
			return self.switch_mode(ReadingMode.TICKER)
		return self.start(ReadingMode.TICKER)

	def _freezeForSwitch(self):
		if self._session.mode == ReadingMode.TICKER:
			if self._session.state == ReadingState.PLAYING:
				self._pauseTickerPresentation()
			return
		if self._session.state == ReadingState.PLAYING:
			try:
				paused, _reason = self._speechEngine.pause()
			except Exception:
				paused = False
			if not paused:
				self._cancelSpeechOwned()
			self._stopSpeechTimer()

	def _failSwitch(
		self,
		oldMode,
		oldState,
		oldPausedReason,
		reason,
		message,
	):
		self._session.mode = oldMode
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = (
			oldPausedReason if oldState == ReadingState.PAUSED and oldPausedReason else "switch_failed"
		)
		self._session.errorId = reason
		self._counts["errors"] += 1
		self._restoreOldSettingsFollow()
		self._announce(message)
		self._notifyState()

	def switch_mode(self, mode=ReadingMode.IN_PLACE):
		try:
			mode = mode if isinstance(mode, ReadingMode) else ReadingMode(mode)
		except Exception:
			return False
		if not self.isActive:
			return self.start(mode)
		if mode == self._session.mode:
			return True
		if self._session.state in (ReadingState.STARTING, ReadingState.SWITCHING, ReadingState.SUSPENDED):
			return False
		oldMode = self._session.mode
		oldState = self._session.state
		oldPausedReason = self._session.pausedReason
		oldReturnAllowed = self._returnAllowed
		if (
			mode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER)
			or self._presenterFactory is None
			or oldMode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER)
		):
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "switch_failed"
			self._session.errorId = "mode_unavailable"
			self._counts["errors"] += 1
			if oldState == ReadingState.PAUSED and oldPausedReason:
				self._session.pausedReason = oldPausedReason
			self._announce(_("This reading mode is not available yet."))
			self._notifyState()
			return False
		if mode == ReadingMode.IN_PLACE:
			availability = self._speechAvailability()
			self._session.speechAvailable = availability.available
			self._session.speechReason = availability.reason
			if not availability.available:
				self._session.state = ReadingState.SWITCHING
				self._notifyState()
				self._freezeForSwitch()
				self._failSwitch(
					oldMode,
					oldState,
					oldPausedReason,
					"speech_unavailable",
					_("Speech is not available for reading right now."),
				)
				return False
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		self._freezeForSwitch()
		newPresenter = None
		newSource = None
		newSnapshot = None
		newChunk = None
		newWordIndex = 0
		newChunkIndex = 0
		speechStarted = False
		try:
			if oldMode == ReadingMode.IN_PLACE and mode == ReadingMode.TICKER:
				if self._source is None or self._chunk is None:
					raise SourceError("mapping_failed")
				if self._chunk.words:
					wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
				else:
					wordRange = self._chunk.rangeInfo
				if wordRange is None:
					raise SourceError("mapping_failed")
				newSource = self._source.source_from_range(
					wordRange,
					generation=int(getattr(self._source, "generation", 0)) + 1,
				)
				newSnapshot = newSource.load_snapshot(self._settings.maxSnapshotCharacters)
				if not getattr(newSnapshot, "chunks", ()):
					raise SourceError("no_text")
				newPresenter = self._instantiatePresenter(
					ReadingMode.TICKER,
					source=newSource,
					snapshot=newSnapshot,
				)
				stageMethod = getattr(newPresenter, "stage", None)
				if not callable(stageMethod):
					raise RuntimeError("presenter unavailable")
				if stageMethod(0) is False:
					raise RuntimeError("presenter unavailable")
				newChunk = newSnapshot.chunks[0]
				newWordIndex = 0
				newChunkIndex = 0
			elif oldMode == ReadingMode.TICKER and mode == ReadingMode.IN_PLACE:
				if self._source is None or self._snapshot is None or self._chunk is None:
					raise SourceError("mapping_failed")
				wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
				if wordRange is None:
					raise SourceError("mapping_failed")
				newSource = self._source
				if not newSource.resume_after_chunk(self._chunk):
					raise SourceError("mapping_failed")
				newPresenter = self._instantiatePresenter(
					ReadingMode.IN_PLACE,
					source=newSource,
				)
				if not self._showChunkOn(newPresenter, self._chunk, self._wordIndex):
					raise SourceError("mapping_failed")
				newChunk = self._chunk
				newWordIndex = self._wordIndex
				newChunkIndex = self._chunkIndex
				result = self._speakChunkWith(newChunk, newWordIndex)
				if not result.ok:
					self._cancelSpeechOwned()
					reason = (
						"speech_unavailable"
						if result.reason in (
							"mode_off",
							"mode_beeps",
							"mode_on_demand",
							"paused",
							"silence",
							"no_synth",
							"unsupported",
							"error",
							"no_source",
						)
						else "mapping_failed"
					)
					raise SourceError(reason)
				speechStarted = True
			else:
				raise SourceError("mapping_failed")
			if mode == ReadingMode.TICKER:
				commit = getattr(newPresenter, "commit", None)
				if not callable(commit):
					raise RuntimeError("presenter unavailable")
				if commit(playing=True, visible=True) is False:
					raise RuntimeError("presenter unavailable")
			if oldMode == ReadingMode.IN_PLACE:
				self._cancelSpeechOwned()
				self._stopSpeechTimer()
			oldPresenter = self._presenter
			self._presenter = newPresenter
			self._presenterReleased = False
			self._source = newSource
			self._snapshot = newSnapshot if mode == ReadingMode.TICKER else None
			self._chunk = newChunk
			self._wordIndex = newWordIndex
			self._chunkIndex = newChunkIndex
			self._session.mode = mode
			self._session.generation = int(getattr(newSource, "generation", 0))
			self._session.readerMode = None
			self._session.wordIndex = newWordIndex
			self._session.chunkIndex = newChunkIndex
			if mode == ReadingMode.TICKER:
				self._applySnapshotSession(newSnapshot)
				self._utteranceActive = False
				self._session.speechAvailable = False
				self._session.speechReason = "not_applicable"
				self._counts["snapshots"] += 1
				self._counts["chunks"] += len(newSnapshot.chunks)
			else:
				self._session.snapshotTruncated = False
				self._session.snapshotCharacters = 0
				self._session.speechAvailable = True
				self._session.speechReason = "ok"
				self._utteranceActive = bool(speechStarted)
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._session.errorId = ""
			self._returnAllowed = oldReturnAllowed
			self._counts["switches"] += 1
			if oldPresenter is not None:
				for methodName in ("release", "hide"):
					method = getattr(oldPresenter, methodName, None)
					if callable(method):
						try:
							method()
						except Exception:
							pass
						if methodName == "release":
							break
			reapplyFollow = getattr(newPresenter, "set_follow_magnifier", None)
			if callable(reapplyFollow):
				try:
					reapplyFollow(self._followMagnifier)
				except Exception:
					pass
			self._startTimers()
			self._notifyState()
			return True
		except Exception as error:
			if speechStarted:
				self._cancelSpeechOwned()
			if newPresenter is not None:
				for methodName in ("release", "hide"):
					method = getattr(newPresenter, methodName, None)
					if callable(method):
						try:
							method()
						except Exception:
							pass
						if methodName == "release":
							break
			reason = self._staticFailureReason(error, "mapping_failed")
			if reason in ("no_text", "empty"):
				message = _("No readable text is available at the current position.")
			elif reason == "speech_unavailable":
				message = _("Speech is not available for reading right now.")
			elif reason in ("mapping_failed", "unrenderable", "stale", "stale_endpoint"):
				message = _("The reading position could not be mapped.")
			elif reason in (
				"layout",
				"visual_unavailable",
				"update_failed",
				"window_create_failed",
				"show_failed",
				"gdiplus_fault",
				"gdiplus_unavailable",
				"service_shutdown",
				"invalid_settings",
			):
				message = _("Ticker is unavailable for this text.")
			else:
				message = _("Reading could not resume.")
			self._failSwitch(oldMode, oldState, oldPausedReason, reason, message)
			return False

	def pause(self, reason="user"):
		state = self._session.state
		if state == ReadingState.PAUSED:
			return True
		if state != ReadingState.PLAYING:
			return False
		if reason == "user":
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "user"
			if self._session.mode == ReadingMode.TICKER:
				self._pauseTickerPresentation()
				self._notifyState()
				return True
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
		if self._session.mode == ReadingMode.TICKER:
			self._pauseTickerPresentation()
		elif cancelOwned:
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
			self._returnAllowed = False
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
		if self._session.state != ReadingState.PLAYING or self._session.mode != ReadingMode.IN_PLACE:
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
		if self._session.mode == ReadingMode.TICKER:
			if self._source is None or self._snapshot is None or self._chunk is None:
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
					self._createPresenter(ReadingMode.TICKER)
				except Exception as error:
					reason = self._staticFailureReason(error, "presenter_error")
					self._announce(self._tickerFailureMessage(reason))
					return False
				openMethod = getattr(self._presenter, "open", None)
				try:
					if not callable(openMethod):
						raise RuntimeError("presenter unavailable")
					result = openMethod(
						self._linearForCurrentPosition(),
						visible=True,
						playing=True,
					)
					if result is False:
						raise RuntimeError("presenter unavailable")
				except Exception as error:
					reason = self._staticFailureReason(error, "presenter_error")
					self._releasePresenter()
					self._announce(self._tickerFailureMessage(reason))
					return False
			else:
				showStrip = getattr(self._presenter, "show_strip", None)
				if callable(showStrip):
					try:
						showStrip()
					except Exception:
						pass
				resumeClock = getattr(self._presenter, "resume_clock", None)
				ok = False
				if callable(resumeClock):
					try:
						ok = bool(resumeClock())
					except Exception:
						ok = False
				if not ok:
					self._announce(_("Reading could not resume."))
					return False
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._session.errorId = ""
			self._session.speechAvailable = False
			self._session.speechReason = "not_applicable"
			self._returnAllowed = True
			self._startTimers()
			self._notifyState()
			return True
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not availability.available:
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
				self._createPresenter(ReadingMode.IN_PLACE)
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
		if self._session.mode != ReadingMode.TICKER:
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
		if self._session.mode != ReadingMode.TICKER:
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
		if self._session.mode != ReadingMode.TICKER:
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
			if self._session.mode == ReadingMode.TICKER:
				self._pauseTickerPresentation()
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
			self._session.mode == ReadingMode.IN_PLACE
			and self._settings.sourceCaretMode == "follow"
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
		if self._session.mode != ReadingMode.IN_PLACE:
			return
		if self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		self._pauseSession("external_speech")

	def on_speech_paused(self, switch, owned=False):
		if self._session.mode != ReadingMode.IN_PLACE:
			return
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
		if self._session.mode != ReadingMode.IN_PLACE:
			return
		if self._session.state == ReadingState.PLAYING:
			self._utteranceActive = False
			self._pauseSession("speech_canceled", errorId="speech_canceled")
		elif owned and self._session.state == ReadingState.PAUSED:
			self._utteranceActive = False
			self._session.pausedReason = "speech_canceled"
			self._notifyState()

	def on_synth_changed(self):
		if self._session.mode != ReadingMode.IN_PLACE:
			return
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
		if self._session.mode != ReadingMode.IN_PLACE:
			return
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
		if self._session.mode != ReadingMode.IN_PLACE:
			return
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
		if self._session.mode == ReadingMode.TICKER:
			return self._navigateTicker(direction, wasPlaying)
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

	def _navigateTicker(self, direction, wasPlaying):
		snapshot = self._snapshot
		if snapshot is None or not getattr(snapshot, "chunks", ()):
			return False
		chunks = snapshot.chunks
		currentIndex = -1
		for index, chunk in enumerate(chunks):
			if chunk is self._chunk:
				currentIndex = index
				break
		if currentIndex < 0:
			return False
		targetIndex = currentIndex + (1 if direction > 0 else -1)
		if targetIndex < 0:
			return False
		if targetIndex >= len(chunks):
			self.stop("end", return_to_source=False)
			return False
		targetChunk = chunks[targetIndex]
		if not targetChunk.words:
			return False
		linear = sum(len(chunk.words) for chunk in chunks[:targetIndex])
		presenter = self._presenter
		seek = getattr(presenter, "seek", None)
		if not callable(seek):
			return False
		try:
			result = seek(linear, playing=wasPlaying)
		except Exception as error:
			reason = self._staticFailureReason(error, "mapping_failed")
			self._pauseSession(
				"mapping_failed",
				hide=True,
				errorId="mapping_failed",
				announceMessage=_("The reading position could not be mapped."),
			)
			return False
		if result is False:
			return False
		self._chunk = targetChunk
		self._wordIndex = 0
		self._chunkIndex = targetIndex
		self._session.chunkIndex = self._chunkIndex
		self._session.wordIndex = 0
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
		if self.isActive and self._session.mode == ReadingMode.TICKER:
			old = int(self._settings.ticker.wordsPerMinute)
			step = int(delta)
			if step == 10:
				step = 10
			new = max(20, min(1000, old + step))
			if new == old:
				return False
			ticker = replace(self._settings.ticker, wordsPerMinute=new)
			self._settings = self._settings.with_updates(ticker=ticker)
			presenter = self._presenter
			apply = getattr(presenter, "apply_settings", None) if presenter is not None else None
			if callable(apply):
				try:
					apply(settings=self._settings)
				except Exception:
					pass
			self._announce(_("Ticker speed {speed} words per minute").format(speed=new))
			return True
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
			wordIndex = self._returnWordIndexForStop()
			ok = self._source.return_to_position(self._chunk, word_index=wordIndex)
		except Exception:
			ok = False
		if ok:
			self._announce(_("Returned to the reading position."))
			return True
		self._announce(_("The reading position is no longer available."))
		return False

	def continue_after_snapshot(self):
		if self._session.state not in (ReadingState.PLAYING, ReadingState.PAUSED):
			self._announce(_("No further snapshot is available to continue."))
			return False
		if self._session.mode != ReadingMode.TICKER:
			self._announce(_("No further snapshot is available to continue."))
			return False
		snapshot = self._snapshot
		source = self._source
		if (
			snapshot is None
			or source is None
			or not getattr(snapshot, "truncated", False)
			or getattr(snapshot, "endpointInfo", None) is None
		):
			self._announce(_("No further snapshot is available to continue."))
			return False
		try:
			sourceGeneration = int(getattr(source, "generation", 0))
		except Exception:
			sourceGeneration = -1
		if sourceGeneration != self._session.generation or getattr(source, "_invalidated", False):
			self._announce(_("The reading position is no longer available."))
			return False
		oldState = self._session.state
		oldPausedReason = self._session.pausedReason
		wasPlaying = oldState == ReadingState.PLAYING
		oldPresenter = self._presenter
		oldReturnAllowed = self._returnAllowed
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		if wasPlaying:
			self._pauseTickerPresentation()
		newPresenter = None
		try:
			newSource = source.continue_after_snapshot(snapshot)
			newSnapshot = newSource.load_snapshot(self._settings.maxSnapshotCharacters)
			if newSnapshot is None or not getattr(newSnapshot, "chunks", ()):
				self._session.state = oldState
				self.stop("end", return_to_source=False)
				return False
			newPresenter = self._instantiatePresenter(
				ReadingMode.TICKER,
				source=newSource,
				snapshot=newSnapshot,
			)
			stageMethod = getattr(newPresenter, "stage", None)
			if not callable(stageMethod) or stageMethod(0) is False:
				raise RuntimeError("presenter unavailable")
			commit = getattr(newPresenter, "commit", None)
			if not callable(commit):
				raise RuntimeError("presenter unavailable")
			if commit(playing=wasPlaying, visible=True) is False:
				raise RuntimeError("presenter unavailable")
			firstChunk = newSnapshot.chunks[0]
			self._presenter = newPresenter
			self._presenterReleased = False
			self._source = newSource
			self._snapshot = newSnapshot
			self._chunk = firstChunk
			self._wordIndex = 0
			self._chunkIndex = 0
			self._session.generation = int(getattr(newSource, "generation", 0))
			self._session.wordIndex = 0
			self._session.chunkIndex = self._chunkIndex
			self._applySnapshotSession(newSnapshot)
			self._session.state = ReadingState.PLAYING if wasPlaying else ReadingState.PAUSED
			self._session.pausedReason = "" if wasPlaying else (oldPausedReason or "user")
			self._session.errorId = ""
			self._returnAllowed = oldReturnAllowed
			self._counts["continues"] += 1
			self._counts["snapshots"] += 1
			self._counts["chunks"] += len(newSnapshot.chunks)
			if oldPresenter is not None:
				for methodName in ("release", "hide"):
					method = getattr(oldPresenter, methodName, None)
					if callable(method):
						try:
							method()
						except Exception:
							pass
						if methodName == "release":
							break
			reapplyFollow = getattr(newPresenter, "set_follow_magnifier", None)
			if callable(reapplyFollow):
				try:
					reapplyFollow(self._followMagnifier)
				except Exception:
					pass
			self._startTimers()
			self._notifyState()
			return True
		except Exception as error:
			if newPresenter is not None:
				for methodName in ("release", "hide"):
					method = getattr(newPresenter, methodName, None)
					if callable(method):
						try:
							method()
						except Exception:
							pass
						if methodName == "release":
							break
			reason = self._staticFailureReason(error, "mapping_failed")
			if isinstance(error, SourceError) and error.reason in ("stale", "stale_endpoint"):
				reason = "stale_endpoint"
			if reason in ("stale", "stale_endpoint"):
				message = _("The reading position is no longer available.")
			elif reason in ("mapping_failed", "unrenderable"):
				message = _("The reading position could not be mapped.")
			else:
				message = self._tickerFailureMessage(reason)
			self._session.mode = ReadingMode.TICKER
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = (
				oldPausedReason if oldState == ReadingState.PAUSED and oldPausedReason else "continue_failed"
			)
			self._session.errorId = reason
			self._counts["errors"] += 1
			self._restoreOldSettingsFollow()
			self._announce(message)
			self._notifyState()
			return False

	def _onTickerAnchor(self, presenter, linearIndex, chunkIndex, localWordIndex):
		if presenter is not self._presenter or self._session.mode != ReadingMode.TICKER:
			return
		if self._session.state not in (
			ReadingState.STARTING,
			ReadingState.PLAYING,
			ReadingState.PAUSED,
			ReadingState.SWITCHING,
		):
			return
		snapshot = self._snapshot
		if snapshot is None:
			return
		chunks = getattr(snapshot, "chunks", ())
		if not isinstance(chunkIndex, int) or chunkIndex < 0 or chunkIndex >= len(chunks):
			return
		chunk = chunks[chunkIndex]
		if not isinstance(localWordIndex, int) or localWordIndex < 0 or localWordIndex >= len(chunk.words):
			return
		self._chunk = chunk
		self._wordIndex = localWordIndex
		self._chunkIndex = chunkIndex
		self._session.chunkIndex = self._chunkIndex
		self._session.wordIndex = localWordIndex
		if self._session.state != ReadingState.SWITCHING:
			self._counts["words"] += 1

	def _onTickerEnd(self, presenter):
		if presenter is not self._presenter or self._session.mode != ReadingMode.TICKER:
			return
		if self._session.state != ReadingState.PLAYING:
			return
		self.stop("end", return_to_source=False)

	def _onTickerFailed(self, presenter, reason="visual_unavailable"):
		if presenter is not self._presenter or self._session.mode != ReadingMode.TICKER:
			return
		if self._session.state not in (ReadingState.PLAYING, ReadingState.PAUSED):
			return
		staticReason = self._staticFailureReason(
			_ReasonProxy(reason),
			"visual_unavailable",
		)
		message = self._tickerFailureMessage(staticReason)
		if self._session.state == ReadingState.PAUSED:
			self._pauseTickerPresentation()
			self._hidePresenter()
			self._session.pausedReason = "visual_unavailable"
			self._session.errorId = staticReason
			self._returnAllowed = False
			self._counts["errors"] += 1
			self._announce(message)
			self._notifyState()
			return
		self._pauseSession(
			"visual_unavailable",
			hide=True,
			errorId=staticReason,
			announceMessage=message,
		)

	def on_display_change(self):
		if not self.isActive:
			return False
		presenter = self._presenter
		method = getattr(presenter, "on_display_change", None)
		if not callable(method):
			return False
		try:
			return bool(method())
		except Exception:
			return False

	def shutdown(self):
		self._shutdown = True
		self._stopSpeechTimer()
		self._stopCurtainTimer()
		if self._session.mode != ReadingMode.TICKER:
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
		self._snapshot = None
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
		self._session.snapshotTruncated = False
		self._session.snapshotCharacters = 0
		self._notifyState()

	def shutdown_for_removal(self):
		self.shutdown()
		return True

	def on_plugin_terminate(self):
		self.shutdown()
