# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading session controller and state machine (M7-T1/T2/T3/T5/T6)."""

from dataclasses import dataclass, replace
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
PENDING_OPERATION_TIMEOUT_MS = 2000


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


_TICKER_UNAVAILABLE_REASONS = frozenset(
	(
		"layout",
		"visual_unavailable",
		"update_failed",
		"window_create_failed",
		"show_failed",
		"gdiplus_fault",
		"gdiplus_unavailable",
		"service_shutdown",
	)
)


@dataclass(frozen=True)
class _SessionCheckpoint:
	mode: object
	state: object
	pausedReason: str
	returnAllowed: bool
	readerMode: object


def _releasePresenterSafely(presenter, logger=None):
	if presenter is None:
		return
	for methodName in ("release", "hide"):
		method = getattr(presenter, methodName, None)
		if callable(method):
			try:
				method()
			except Exception:
				if logger is not None:
					logger.debugWarning(
						"Visual Tools: reading presenter %s failed",
						methodName,
						exc_info=True,
					)
			if methodName == "release":
				break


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
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: reading speech engine registration failed",
						exc_info=True,
					)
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
		self._chunkWordSync = True
		self._speechBoundaryIndexes = set()
		self._speechExpectedStart = 0
		self._activeSpeechToken = 0
		self._utteranceActive = False
		self._curtainActive = False
		self._returnAllowed = True
		self._followCaretDisabled = False
		self._speechTimer = None
		self._curtainTimer = None
		self._readerStartTimer = None
		self._inlineStartTimer = None
		self._resuming = False
		self._shutdown = False
		self._dialogOpen = False
		self._readerStaleAnnounced = False
		self._expectedSourceEventDeadline = 0.0
		self._expectedSourceObject = None
		self._expectedSourceHandles = set()
		self._expectedSourceEventReasons = set()
		self._operationSerial = 0
		self._pendingPresenter = None
		self._pendingOperationTimer = None
		self._pendingOperationFailure = None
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
				self._logger.debugWarning(
					"Visual Tools: reading state listener failed",
					exc_info=True,
				)

	def _announce(self, message):
		callback = self._announceCallback
		if callback is None:
			return
		try:
			self.runOwnAnnouncement(lambda: callback(message))
		except Exception:
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: reading announcement failed",
					exc_info=True,
				)

	def runOwnAnnouncement(self, callback):
		"""Run an add-on status announcement under the speech engine re-entrancy guard."""
		runner = getattr(self._speechEngine, "runOwnAnnouncement", None)
		if callable(runner):
			try:
				return runner(callback)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: reading announcement guard failed; announcing directly",
						exc_info=True,
					)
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
						self._logger.debugWarning(
							"Visual Tools: reading error dialog failed; announcing instead",
							exc_info=True,
						)
			self._announce(message)
		finally:
			self._dialogOpen = False
			if pauseState:
				restore = getattr(self._speechEngine, "restoreGlobalPause", None)
				if callable(restore):
					try:
						restore(pauseState)
					except Exception:
						if self._logger is not None:
							self._logger.debugWarning(
								"Visual Tools: could not restore the global speech pause state",
								exc_info=True,
							)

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
			if mode in (ReadingMode.TICKER, ReadingMode.READER):
				kwargs["snapshot"] = snapshot
			try:
				prepare(**kwargs)
			except Exception:
				_releasePresenterSafely(presenter)
				raise
		return presenter

	def _createPresenter(self, mode=None):
		if mode is None:
			mode = self._session.mode
		presenter = self._instantiatePresenter(
			mode,
			source=self._source,
			snapshot=self._snapshot if mode in (ReadingMode.TICKER, ReadingMode.READER) else None,
		)
		self._presenter = presenter
		self._presenterReleased = False
		return presenter

	def _showChunkOn(self, presenter, chunk, wordIndex, source=None):
		if presenter is None:
			return True
		granularity = self._settings.inPlace.highlightGranularity
		rangeInfo = None
		displayWordIndex = wordIndex
		if granularity == "sentence":
			rangeInfo = chunk.rangeInfo
		elif granularity == "word" and chunk.words:
			if wordIndex < 0 or wordIndex >= len(chunk.words):
				return False
			if not self._chunkWordSync:
				rangeInfo = chunk.rangeInfo
				displayWordIndex = 0
			else:
				resolveSource = source if source is not None else self._source
				if resolveSource is None:
					return False
				rangeInfo = resolveSource.resolve_word(chunk, wordIndex)
				if rangeInfo is None:
					return False
		show = getattr(presenter, "show", None)
		if callable(show):
			try:
				result = show(
					chunk=chunk,
					wordIndex=displayWordIndex,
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
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _hidePresenter failed",
						exc_info=True,
					)

	def _presenterHasFocus(self, presenter):
		if presenter is None:
			return False
		isFocused = getattr(presenter, "isFocused", None)
		if not callable(isFocused):
			return False
		try:
			return bool(isFocused())
		except Exception:
			return False

	def _expectSourceFocusRestore(self, source=None, snapshot=None):
		source = source if source is not None else self._source
		snapshot = snapshot if snapshot is not None else self._snapshot
		if source is None:
			return
		sourceObject = getattr(source, "object", None) or getattr(snapshot, "object", None)
		if sourceObject is None:
			return
		handles = set()
		current = sourceObject
		for _ in range(8):
			if current is None:
				break
			try:
				handle = int(getattr(current, "windowHandle", 0) or 0)
			except Exception:
				handle = 0
			if handle > 0:
				handles.add(handle)
			try:
				current = getattr(current, "parent", None)
			except Exception:
				break
		if not handles:
			return
		self._expectedSourceObject = sourceObject
		self._expectedSourceHandles = handles
		self._expectedSourceEventDeadline = self._clock() + 0.35
		self._expectedSourceEventReasons = {"foreground_changed", "focus_changed", "caret_changed"}

	def _sourceEventMatches(self, obj, expectedObject, expectedHandles):
		if obj is None:
			return False
		current = obj
		for _ in range(8):
			if current is None:
				break
			if current is expectedObject:
				return True
			try:
				handle = int(getattr(current, "windowHandle", 0) or 0)
			except Exception:
				handle = 0
			if handle > 0 and handle in expectedHandles:
				return True
			try:
				current = getattr(current, "parent", None)
			except Exception:
				break
		return False

	def _consumeExpectedSourceEvent(self, reason, obj):
		if not self._expectedSourceEventReasons:
			return False
		if self._clock() > self._expectedSourceEventDeadline:
			self._expectedSourceEventReasons.clear()
			self._expectedSourceObject = None
			self._expectedSourceHandles = set()
			return False
		if reason not in self._expectedSourceEventReasons:
			return False
		if not self._sourceEventMatches(
			obj,
			self._expectedSourceObject,
			self._expectedSourceHandles,
		):
			return False
		self._expectedSourceEventReasons.discard(reason)
		if not self._expectedSourceEventReasons:
			self._expectedSourceObject = None
			self._expectedSourceHandles = set()
			self._expectedSourceEventDeadline = 0.0
		return True

	def _releasePresenter(self):
		presenter = self._presenter
		self._presenter = None
		self._presenterReleased = True
		if presenter is None:
			return
		if self._presenterHasFocus(presenter) and not self._sourcePositionInvalid():
			# Closing a focused Document Reader may restore source focus and emit one
			# expected foreground/focus/caret event on that source object only.
			self._expectSourceFocusRestore()
		_releasePresenterSafely(presenter, logger=self._logger)

	def _stopTimer(self, timer):
		if timer is not None:
			try:
				timer.Stop()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not stop a reading timer",
						exc_info=True,
					)

	def _stopPendingOperationTimer(self):
		timer = self._pendingOperationTimer
		self._pendingOperationTimer = None
		self._stopTimer(timer)

	def _cancelPendingOperation(self):
		self._operationSerial += 1
		self._stopPendingOperationTimer()
		self._pendingOperationFailure = None
		presenter = self._pendingPresenter
		self._pendingPresenter = None
		if presenter is not None:
			_releasePresenterSafely(presenter)
		return presenter is not None

	def _beginPendingOperation(self, presenter, failureCallback):
		self._cancelPendingOperation()
		self._operationSerial += 1
		token = self._operationSerial
		self._pendingPresenter = presenter
		self._pendingOperationFailure = failureCallback
		try:
			self._pendingOperationTimer = self._callLater(
				PENDING_OPERATION_TIMEOUT_MS,
				lambda: self._onPendingOperationTimeout(token),
			)
		except Exception:
			self._pendingOperationTimer = None
		return token

	def _onPendingOperationTimeout(self, token):
		self._pendingOperationTimer = None
		if token != self._operationSerial:
			return
		failure = self._pendingOperationFailure
		if callable(failure):
			failure("visual_unavailable")
		else:
			self._cancelPendingOperation()

	def _operationIsCurrent(self, token, presenter, oldPresenter):
		return (
			token == self._operationSerial
			and self._pendingPresenter is presenter
			and not self._shutdown
			and self._session.state == ReadingState.SWITCHING
			and self._presenter is oldPresenter
			and not self._sourcePositionInvalid()
		)

	def _discardPendingOperation(self, token, presenter):
		if token != self._operationSerial or self._pendingPresenter is not presenter:
			return False
		self._operationSerial += 1
		self._stopPendingOperationTimer()
		self._pendingOperationFailure = None
		self._pendingPresenter = None
		_releasePresenterSafely(presenter)
		return True

	def _completePendingOperation(self, token, presenter):
		if token != self._operationSerial or self._pendingPresenter is not presenter:
			return False
		self._operationSerial += 1
		self._stopPendingOperationTimer()
		self._pendingOperationFailure = None
		self._pendingPresenter = None
		return True

	def _stopReaderStartTimer(self):
		self._stopTimer(self._readerStartTimer)
		self._readerStartTimer = None

	def _stopInlineStartTimer(self):
		self._stopTimer(self._inlineStartTimer)
		self._inlineStartTimer = None

	def _stopSpeechTimer(self):
		self._stopTimer(self._speechTimer)
		self._speechTimer = None
		self._stopReaderStartTimer()
		self._stopInlineStartTimer()

	def _stopCurtainTimer(self):
		self._stopTimer(self._curtainTimer)
		self._curtainTimer = None

	def _sessionOwnsSpeechMode(self):
		return self._session.mode == ReadingMode.IN_PLACE or (
			self._session.mode == ReadingMode.READER
			and self._session.readerMode == ReaderMode.AUTOMATIC
		)

	def _scheduleSpeechTimer(self):
		self._stopSpeechTimer()
		if self._session.state != ReadingState.PLAYING or not self._sessionOwnsSpeechMode():
			return
		try:
			self._speechTimer = self._callLater(SPEECH_RECHECK_MS, self._pollSpeech)
		except Exception:
			self._speechTimer = None

	def _scheduleCurtainTimer(self):
		self._stopCurtainTimer()
		if self._session.state in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			return True
		try:
			self._curtainTimer = self._callLater(CURTAIN_POLL_MS, self._pollCurtain)
			return True
		except Exception:
			self._curtainTimer = None
		try:
			# One short fallback retry; if privacy polling cannot be armed, fail closed.
			self._curtainTimer = self._callLater(1000, self._pollCurtain)
			return True
		except Exception:
			self._curtainTimer = None
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: could not schedule screen-curtain polling; suspending reading",
					exc_info=True,
				)
			if self._session.state not in (ReadingState.STOPPED, ReadingState.SUSPENDED):
				self.suspend("screen_curtain")
			return False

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

	def _evaluateSpeechBoundaries(self, chunk, startWordIndex):
		if not self._chunkWordSync or chunk is None:
			return
		words = getattr(chunk, "words", ()) or ()
		if len(words) <= 1:
			return
		try:
			start = max(0, min(int(startWordIndex), len(words)))
		except Exception:
			start = 0
		expected = len(words) - start
		if expected <= 1:
			return
		observed = {
			index
			for index in self._speechBoundaryIndexes
			if isinstance(index, int) and start <= index < len(words)
		}
		if len(observed) < expected:
			self._chunkWordSync = False

	def _speakChunkWith(self, chunk, startWordIndex=0):
		if self._source is None or chunk is None:
			return SpeechStartResult(False, "no_source")
		self._speechBoundaryIndexes = set()
		self._speechExpectedStart = max(0, int(startWordIndex or 0))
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
		try:
			truncated = bool(getattr(snapshot, "truncated", False))
		except Exception:
			truncated = False
		try:
			characters = int(getattr(snapshot, "totalCharacters", 0) or 0)
		except Exception:
			characters = 0
		self._session.snapshotTruncated = truncated
		self._session.snapshotCharacters = max(0, characters)

	def _pauseAtSnapshotEnd(self):
		if self._session.mode == ReadingMode.TICKER:
			self._pauseTickerPresentation()
		self._stopSpeechTimer()
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = "snapshot_end"
		self._session.errorId = ""
		self._announce(_("End of snapshot. Use Continue after snapshot to read further."))
		self._notifyState()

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
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: could not cancel owned speech",
					exc_info=True,
				)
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
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _pauseTickerPresentation failed",
						exc_info=True,
					)

	def _restoreOldSettingsFollow(self):
		presenter = self._presenter
		if presenter is None:
			return
		method = getattr(presenter, "set_follow_magnifier", None)
		if callable(method):
			try:
				method(self._followMagnifier)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _restoreOldSettingsFollow failed",
						exc_info=True,
					)

	# --- Document Reader (B) helpers -------------------------------------------------------

	def _failureMessage(self, reason, mode=None, context="start"):
		if reason in ("empty", "invalid_snapshot", "no_text"):
			return _("No readable text is available at the current position.")
		if context == "continue" and reason in ("stale", "stale_endpoint"):
			return _("The reading position is no longer available.")
		if context == "switch" and reason == "speech_unavailable":
			return _("Speech is not available for reading right now.")
		if reason in ("mapping_failed", "unrenderable", "stale", "stale_endpoint"):
			return _("The reading position could not be mapped.")
		if context == "switch":
			if reason in ("window_unavailable", "reader_unavailable", "invalid_settings"):
				return self._failureMessage(reason, ReadingMode.READER)
			if reason in _TICKER_UNAVAILABLE_REASONS:
				return _("Ticker is unavailable for this text.")
			return _("Reading could not resume.")
		if mode == ReadingMode.READER:
			if reason == "invalid_settings":
				return _("Document Reader settings are invalid.")
			return _("Document Reader is unavailable.")
		if mode == ReadingMode.TICKER:
			if reason in _TICKER_UNAVAILABLE_REASONS or reason == "invalid_settings":
				return _("Ticker is unavailable for this text.")
			return _("Reading could not resume.")
		return _("Document Reader is unavailable.")

	def _readerFailureMessage(self, reason):
		return self._failureMessage(reason, ReadingMode.READER)

	def _readerAvailabilityForStart(self):
		if not self._settings.reader.speechEnabled:
			return ReaderMode.MANUAL, SpeechAvailability(False, "disabled")
		availability = self._speechAvailability()
		if availability.available:
			return ReaderMode.AUTOMATIC, availability
		return ReaderMode.MANUAL, availability

	def _readerCurrentOffset(self):
		presenter = self._presenter
		document = getattr(presenter, "document", None) if presenter is not None else None
		if document is not None and self._chunk is not None:
			try:
				return document.offsetForChunkWord(self._chunk, self._wordIndex)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _readerCurrentOffset failed",
						exc_info=True,
					)
		return 0

	def _readerShowCurrentPosition(self):
		presenter = self._presenter
		if presenter is None or self._chunk is None:
			return False
		method = getattr(presenter, "show_position", None)
		if not callable(method):
			return False
		wordIndex = self._wordIndex if self._chunkWordSync else None
		try:
			return bool(method(self._chunk, wordIndex))
		except Exception:
			return False

	def _scheduleReaderSpeechStart(self):
		self._stopReaderStartTimer()
		sessionId = self._session.sessionId
		generation = self._session.generation
		try:
			self._readerStartTimer = self._callLater(
				50,
				lambda: self._beginDeferredReaderSpeech(sessionId, generation),
			)
		except Exception:
			self._readerStartTimer = None
			self._beginDeferredReaderSpeech(sessionId, generation)

	def _beginDeferredReaderSpeech(self, sessionId, generation):
		self._readerStartTimer = None
		if sessionId != self._session.sessionId or self._session.mode != ReadingMode.READER:
			return
		if self._session.readerMode != ReaderMode.AUTOMATIC or self._session.state != ReadingState.STARTING:
			return
		if generation != self._session.generation or self._source is None or self._snapshot is None or self._chunk is None:
			return
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not self._settings.reader.speechEnabled or not availability.available:
			reason = "speech_disabled" if not self._settings.reader.speechEnabled else "speech_unavailable"
			if not self._settings.reader.speechEnabled:
				availability = SpeechAvailability(False, "disabled")
			self._enterReaderManual(reason, availability, announce=False)
			return
		self._readerShowCurrentPosition()
		result = self._speakChunkWith(self._chunk, self._wordIndex)
		if not result.ok:
			self._session.speechAvailable = False
			self._session.speechReason = result.reason
			self._enterReaderManual(
				"speech_unavailable",
				SpeechAvailability(False, result.reason),
				announce=False,
			)
			return
		self._session.state = ReadingState.PLAYING
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._utteranceActive = True
		self._startTimers()
		self._notifyState()

	def _scheduleInlineSpeechStart(self):
		self._stopInlineStartTimer()
		sessionId = self._session.sessionId
		generation = self._session.generation
		try:
			self._inlineStartTimer = self._callLater(
				50,
				lambda: self._beginDeferredInlineSpeech(sessionId, generation),
			)
		except Exception:
			self._inlineStartTimer = None
			self._beginDeferredInlineSpeech(sessionId, generation)

	def _beginDeferredInlineSpeech(self, sessionId, generation):
		self._inlineStartTimer = None
		if sessionId != self._session.sessionId or self._session.mode != ReadingMode.IN_PLACE:
			return
		if self._session.state != ReadingState.STARTING:
			return
		if generation != self._session.generation or self._source is None or self._chunk is None:
			return
		if self._sourcePositionInvalid():
			self._pauseSession(
				"source_changed",
				hide=True,
				errorId="source_changed",
				announceMessage=_("Reading paused because the source changed."),
			)
			return
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not availability.available:
			self._utteranceActive = False
			self._pauseSession(
				"speech_unavailable",
				errorId="speech_unavailable",
				announceMessage=_("Speech is not available for reading right now."),
			)
			return
		result = self._speakChunkWith(self._chunk, self._wordIndex)
		if not result.ok:
			self._utteranceActive = False
			self._pauseSession(
				"speech_unavailable",
				errorId="speech_unavailable",
				announceMessage=_("Speech is not available for reading right now."),
			)
			return
		self._session.state = ReadingState.PLAYING
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._returnAllowed = True
		self._startTimers()
		self._notifyState()

	def _enterReaderManual(self, reason="speech_unavailable", availability=None, *, announce=True):
		if self._session.mode != ReadingMode.READER:
			return False
		alreadyManual = self._session.readerMode == ReaderMode.MANUAL
		if self._sessionOwnsSpeechMode():
			self._cancelSpeechOwned()
		elif not alreadyManual:
			self._utteranceActive = False
		self._stopSpeechTimer()
		offset = self._readerCurrentOffset()
		if availability is not None:
			self._session.speechAvailable = bool(availability.available)
			self._session.speechReason = str(getattr(availability, "reason", "") or reason)
		self._session.readerMode = ReaderMode.MANUAL
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = reason or "manual"
		self._session.errorId = ""
		presenter = self._presenter
		method = getattr(presenter, "set_reader_mode", None) if presenter is not None else None
		if callable(method):
			try:
				method(ReaderMode.MANUAL, offset=offset)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _enterReaderManual failed",
						exc_info=True,
					)
		if announce and not alreadyManual:
			self._announce(_("Manual reading."))
		self._notifyState()
		return True

	def _startReaderFromSource(self, source):
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
		genericUnavailable = _("No readable text is available at the current position.")
		try:
			snapshot = source.load_snapshot(
				self._settings.maxSnapshotCharacters,
				includeStructure=True,
			)
		except SourceError as error:
			reason = getattr(error, "reason", "source_error")
			if reason in ("invalid_limit", "mapping_failed", "stale"):
				self._announce(_("The reading position could not be mapped."))
				errorId = "mapping_failed"
			else:
				self._announce(genericUnavailable)
				errorId = reason if isinstance(reason, str) and reason in ("protected", "unavailable") else "source_error"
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
		readerMode, availability = self._readerAvailabilityForStart()
		self._session.readerMode = readerMode
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		try:
			presenter = self._instantiatePresenter(
				ReadingMode.READER,
				source=source,
				snapshot=snapshot,
			)
		except Exception as error:
			reason = self._staticFailureReason(error, "presenter_error")
			self._announce(self._readerFailureMessage(reason))
			self._resetStopped(reason)
			return False
		self._presenter = presenter
		self._presenterReleased = False
		firstChunk = snapshot.chunks[0]
		self._chunk = firstChunk
		self._wordIndex = 0
		self._chunkIndex = 0
		self._session.chunkIndex = 0
		self._session.wordIndex = 0
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
		try:
			result = presenter.open(readerMode, offset=0, focus=True)
			if result is False:
				raise RuntimeError("presenter unavailable")
		except Exception as error:
			reason = self._staticFailureReason(error, "presenter_error")
			self._announce(self._readerFailureMessage(reason))
			self._resetStopped(reason)
			return False
		self._counts["snapshots"] += 1
		self._counts["chunks"] += len(snapshot.chunks)
		self._returnAllowed = True
		if readerMode == ReaderMode.MANUAL:
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "manual"
			self._session.errorId = ""
			self._startTimers()
			if self._session.state == ReadingState.SUSPENDED:
				return False
			self._notifyState()
			return True
		if readerMode == ReaderMode.AUTOMATIC:
			# Let the expected reader window/control focus and foreground events settle
			# before taking speech ownership; opening the reader must not self-pause.
			self._session.state = ReadingState.STARTING
			self._session.pausedReason = ""
			self._session.errorId = ""
			if not self._scheduleCurtainTimer():
				return False
			self._scheduleReaderSpeechStart()
			self._notifyState()
			return True

	def _onReaderManualPosition(self, presenter, chunkIndex, localWordIndex, offset):
		if presenter is not self._presenter or self._session.mode != ReadingMode.READER:
			return
		if self._session.readerMode != ReaderMode.MANUAL:
			return
		if self._session.state not in (ReadingState.PAUSED, ReadingState.PLAYING):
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
		self._session.chunkIndex = chunkIndex
		self._session.wordIndex = localWordIndex

	def _onReaderClose(self, presenter):
		if presenter is not self._presenter or self._session.mode != ReadingMode.READER:
			return False
		try:
			return self.stop("user")
		except Exception:
			if self._logger is not None:
				self._logger.error(
					"Visual Tools: reader close stop failed; forcing session clear",
					exc_info=True,
				)
			# The window is released regardless (request_close falls back to release()),
			# so the session must not keep playing against a dead presenter.
			self._cancelSpeechOwned()
			self._clearSession("close_error", countError=True)
			return False

	def _resumeReader(self, state):
		if self._curtainActiveCheck():
			self._suspendForCurtain()
			return False
		if self._source is None or self._snapshot is None or self._chunk is None:
			self._announce(_("The reading position is no longer available."))
			self.stop("source_invalid", return_to_source=False)
			return False
		presenterMissing = self._presenter is None or self._presenterReleased
		if self._session.readerMode == ReaderMode.MANUAL:
			if presenterMissing:
				try:
					self._createPresenter(ReadingMode.READER)
				except Exception as error:
					reason = self._staticFailureReason(error, "presenter_error")
					self._announce(self._readerFailureMessage(reason))
					return False
				openMethod = getattr(self._presenter, "open", None)
				try:
					if not callable(openMethod):
						raise RuntimeError("presenter unavailable")
					result = openMethod(
						ReaderMode.MANUAL,
						offset=self._readerCurrentOffset(),
						focus=True,
					)
					if result is False:
						raise RuntimeError("presenter unavailable")
				except Exception as error:
					reason = self._staticFailureReason(error, "presenter_error")
					self._releasePresenter()
					self._announce(self._readerFailureMessage(reason))
					return False
				self._session.state = ReadingState.PAUSED
				self._session.pausedReason = "manual"
				self._session.errorId = ""
				self._startTimers()
				self._notifyState()
				return True
			return False
		if self._session.pausedReason == "snapshot_end":
			self._announce(_("End of snapshot. Use Continue after snapshot to read further."))
			return False
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not self._settings.reader.speechEnabled or not availability.available:
			reason = "speech_disabled" if not self._settings.reader.speechEnabled else "speech_unavailable"
			if not self._settings.reader.speechEnabled:
				availability = SpeechAvailability(False, "disabled")
			if presenterMissing:
				try:
					self._createPresenter(ReadingMode.READER)
				except Exception as error:
					failureReason = self._staticFailureReason(error, "presenter_error")
					self._announce(self._readerFailureMessage(failureReason))
					return False
				openMethod = getattr(self._presenter, "open", None)
				try:
					if not callable(openMethod):
						raise RuntimeError("presenter unavailable")
					result = openMethod(
						ReaderMode.MANUAL,
						offset=self._readerCurrentOffset(),
						focus=True,
					)
					if result is False:
						raise RuntimeError("presenter unavailable")
				except Exception as error:
					failureReason = self._staticFailureReason(error, "presenter_error")
					self._releasePresenter()
					self._announce(self._readerFailureMessage(failureReason))
					return False
				self._session.readerMode = ReaderMode.MANUAL
				self._session.state = ReadingState.PAUSED
				self._session.pausedReason = reason
				self._session.errorId = ""
				self._session.speechAvailable = bool(availability.available)
				self._session.speechReason = availability.reason
				self._startTimers()
				self._notifyState()
				return False
			self._enterReaderManual(reason, availability)
			return False
		if presenterMissing:
			try:
				self._createPresenter(ReadingMode.READER)
			except Exception as error:
				reason = self._staticFailureReason(error, "presenter_error")
				self._announce(self._readerFailureMessage(reason))
				return False
			openMethod = getattr(self._presenter, "open", None)
			try:
				if not callable(openMethod):
					raise RuntimeError("presenter unavailable")
				result = openMethod(
					ReaderMode.AUTOMATIC,
					offset=self._readerCurrentOffset(),
					focus=True,
				)
				if result is False:
					raise RuntimeError("presenter unavailable")
			except Exception as error:
				reason = self._staticFailureReason(error, "presenter_error")
				self._releasePresenter()
				self._announce(self._readerFailureMessage(reason))
				return False
			self._session.state = ReadingState.STARTING
			self._session.pausedReason = ""
			self._session.errorId = ""
			self._utteranceActive = False
			self._scheduleCurtainTimer()
			self._scheduleReaderSpeechStart()
			self._notifyState()
			return True
		self._resuming = True
		try:
			if (
				self._utteranceActive
				and state == ReadingState.PAUSED
				and self._session.pausedReason not in ("snapshot_end", "speech_disabled")
			):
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
			self._readerShowCurrentPosition()
			result = self._speakChunkWith(self._chunk, self._wordIndex)
			if not result.ok:
				self._session.speechAvailable = False
				self._session.speechReason = result.reason
				self._enterReaderManual(
					"speech_unavailable",
					SpeechAvailability(False, result.reason),
				)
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

	def _captureCheckpoint(self):
		return _SessionCheckpoint(
			mode=self._session.mode,
			state=self._session.state,
			pausedReason=self._session.pausedReason,
			returnAllowed=self._returnAllowed,
			readerMode=self._session.readerMode,
		)

	def _restorePausedCheckpoint(self, checkpoint, fallbackReason):
		self._session.mode = checkpoint.mode
		self._session.readerMode = checkpoint.readerMode
		if checkpoint.mode == ReadingMode.READER and checkpoint.readerMode == ReaderMode.MANUAL:
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = checkpoint.pausedReason or "manual"
		else:
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = (
				checkpoint.pausedReason
				if checkpoint.state == ReadingState.PAUSED and checkpoint.pausedReason
				else fallbackReason
			)
		self._returnAllowed = checkpoint.returnAllowed

	def _clearSession(self, errorId="", *, countError=False):
		self._cancelPendingOperation()
		self._expectedSourceEventReasons.clear()
		self._expectedSourceObject = None
		self._expectedSourceHandles = set()
		self._expectedSourceEventDeadline = 0.0
		self._readerStaleAnnounced = False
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
		self._chunkWordSync = True
		self._speechBoundaryIndexes = set()
		self._speechExpectedStart = 0
		if countError and errorId:
			self._counts["errors"] += 1

	def _resetStopped(self, errorId=""):
		self._clearSession(errorId, countError=True)
		self._notifyState()

	def _tickerFailureMessage(self, reason):
		return self._failureMessage(reason, ReadingMode.TICKER)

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
			"window_unavailable",
			"reader_unavailable",
		}
		if isinstance(reason, str) and reason in allowed:
			return reason
		return default

	def _abortStartForCurtain(self):
		self._announce(_("Reading is not available."))
		self._resetStopped("screen_curtain")
		return False

	def _startTickerFromSource(self, source):
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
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
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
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
		if self._session.state == ReadingState.SUSPENDED:
			return False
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
		if (
			mode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER, ReadingMode.READER)
			or self._presenterFactory is None
		):
			self._announce(_("This reading mode is not available yet."))
			return False
		if self._curtainActiveCheck():
			self._announce(_("Reading is not available."))
			return False
		self._settings = self._loadSettings()
		self._followMagnifier = bool(self._settings.followMagnifier)
		self._followCaretDisabled = False
		self._chunkWordSync = True
		self._speechBoundaryIndexes = set()
		self._speechExpectedStart = 0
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
		if mode == ReadingMode.READER:
			return self._startReaderFromSource(source)
		self._snapshot = None
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
		try:
			self._createPresenter(ReadingMode.IN_PLACE)
		except Exception:
			self._resetStopped("presenter_error")
			return False
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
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
		if self._curtainActiveCheck():
			return self._abortStartForCurtain()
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
			self._resetStopped("speech_unavailable")
			return False
		self._session.state = ReadingState.PLAYING
		self._session.pausedReason = ""
		self._session.errorId = ""
		self._returnAllowed = True
		self._startTimers()
		if self._session.state == ReadingState.SUSPENDED:
			return False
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
				returned = self._source.return_to_position(self._chunk, word_index=wordIndex)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: returning to the reading position failed",
						exc_info=True,
					)
				returned = False
			if returned is False:
				# Translators: The reading position could not be restored in the source
				# document after reading stopped.
				self._announce(_("The reading position is no longer available."))
		if self._sessionOwnsSpeechMode():
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
		self._clearSession("", countError=False)
		if reason == "end":
			self._announce(_("Reading finished."))
		self._notifyState()
		return True

	def _returnWordIndexForStop(self):
		if self._session.mode in (ReadingMode.TICKER, ReadingMode.READER):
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

	def toggle_reader(self):
		if self._session.state != ReadingState.STOPPED and self._session.mode == ReadingMode.READER:
			return self.stop("user")
		if self._session.state != ReadingState.STOPPED:
			return self.switch_mode(ReadingMode.READER)
		return self.start(ReadingMode.READER)

	def _freezeForSwitch(self):
		if self._session.mode == ReadingMode.TICKER:
			if self._session.state == ReadingState.PLAYING:
				self._pauseTickerPresentation()
			return
		if self._session.mode == ReadingMode.READER and self._session.readerMode == ReaderMode.MANUAL:
			return
		if self._session.state == ReadingState.PLAYING:
			try:
				paused, _reason = self._speechEngine.pause()
			except Exception:
				paused = False
			if not paused:
				self._cancelSpeechOwned()
			self._stopSpeechTimer()

	def _failSwitch(self, checkpoint, reason, message):
		self._restorePausedCheckpoint(checkpoint, "switch_failed")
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
		if self._curtainActiveCheck():
			self._suspendForCurtain()
			return False
		oldCheckpoint = self._captureCheckpoint()
		oldMode = oldCheckpoint.mode
		oldReturnAllowed = oldCheckpoint.returnAllowed
		oldReaderMode = oldCheckpoint.readerMode
		if (
			mode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER, ReadingMode.READER)
			or self._presenterFactory is None
			or oldMode not in (ReadingMode.IN_PLACE, ReadingMode.TICKER, ReadingMode.READER)
		):
			self._restorePausedCheckpoint(oldCheckpoint, "switch_failed")
			self._session.errorId = "mode_unavailable"
			self._counts["errors"] += 1
			self._announce(_("This reading mode is not available yet."))
			self._notifyState()
			return False
		if self._sourcePositionInvalid():
			self._session.state = ReadingState.SWITCHING
			self._notifyState()
			self._freezeForSwitch()
			self._failSwitch(
				oldCheckpoint,
				"source_changed",
				_("The reading position is no longer available. Stop reading, then start again."),
			)
			return False
		if mode == ReadingMode.IN_PLACE:
			availability = self._speechAvailability()
			if not availability.available:
				if oldMode == ReadingMode.READER:
					self._announce(_("Speech is not available for reading right now."))
					return False
				self._session.speechAvailable = availability.available
				self._session.speechReason = availability.reason
				self._session.state = ReadingState.SWITCHING
				self._notifyState()
				self._freezeForSwitch()
				self._failSwitch(
					oldCheckpoint,
					"speech_unavailable",
					_("Speech is not available for reading right now."),
				)
				return False
			self._session.speechAvailable = availability.available
			self._session.speechReason = availability.reason
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		self._freezeForSwitch()
		newPresenter = None
		newSource = None
		newSnapshot = None
		newChunk = None
		newWordIndex = 0
		newChunkIndex = 0
		newReaderMode = None
		newSpeechAvailability = None
		speechStarted = False
		deferInlineSpeech = False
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
			elif oldMode in (ReadingMode.IN_PLACE, ReadingMode.TICKER) and mode == ReadingMode.READER:
				if self._source is None or self._chunk is None:
					raise SourceError("mapping_failed")
				if oldMode == ReadingMode.IN_PLACE:
					if self._chunk.words:
						wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
					else:
						wordRange = self._chunk.rangeInfo
				else:
					wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
				if wordRange is None:
					raise SourceError("mapping_failed")
				newSource = self._source.source_from_range(
					wordRange,
					generation=int(getattr(self._source, "generation", 0)) + 1,
				)
				newSnapshot = newSource.load_snapshot(
					self._settings.maxSnapshotCharacters,
					includeStructure=True,
				)
				if not getattr(newSnapshot, "chunks", ()):
					raise SourceError("no_text")
				newReaderMode, newSpeechAvailability = self._readerAvailabilityForStart()
				newPresenter = self._instantiatePresenter(
					ReadingMode.READER,
					source=newSource,
					snapshot=newSnapshot,
				)
				stageMethod = getattr(newPresenter, "stage", None)
				if not callable(stageMethod):
					raise RuntimeError("presenter unavailable")
				if stageMethod(newReaderMode, 0) is False:
					raise RuntimeError("presenter unavailable")
				newChunk = newSnapshot.chunks[0]
				newWordIndex = 0
				newChunkIndex = 0
			elif oldMode == ReadingMode.READER and mode == ReadingMode.IN_PLACE:
				if self._source is None or self._snapshot is None or self._chunk is None:
					raise SourceError("mapping_failed")
				wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
				if wordRange is None:
					raise SourceError("mapping_failed")
				newSource = self._source.source_from_range(
					wordRange,
					generation=int(getattr(self._source, "generation", 0)) + 1,
				)
				newChunk = newSource.next_chunk()
				if newChunk is None:
					raise SourceError("no_text")
				newWordIndex = 0
				newChunkIndex = 0
				newPresenter = self._instantiatePresenter(
					ReadingMode.IN_PLACE,
					source=newSource,
				)
				if not self._showChunkOn(newPresenter, newChunk, 0, source=newSource):
					raise SourceError("mapping_failed")
				# Closing the focused reader restores source focus, which NVDA
				# announces asynchronously. Delay taking speech ownership until that
				# expected focus event has settled, just like automatic B start.
				deferInlineSpeech = True
			elif oldMode == ReadingMode.READER and mode == ReadingMode.TICKER:
				if self._source is None or self._snapshot is None or self._chunk is None:
					raise SourceError("mapping_failed")
				wordRange = self._source.resolve_word(self._chunk, self._wordIndex)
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
				newChunk = newSnapshot.chunks[0]
				newWordIndex = 0
				newChunkIndex = 0
			else:
				raise SourceError("mapping_failed")

			def applyCommit(pendingToken=None):
				if self._curtainActiveCheck():
					raise SourceError("screen_curtain")
				oldPresenterRef = self._presenter
				if pendingToken is not None and not self._operationIsCurrent(
					pendingToken,
					newPresenter,
					oldPresenterRef,
				):
					return False
				if oldMode == ReadingMode.IN_PLACE or (
					oldMode == ReadingMode.READER and oldReaderMode == ReaderMode.AUTOMATIC
				):
					self._cancelSpeechOwned()
					self._stopSpeechTimer()
				oldPresenter = self._presenter
				oldSource = self._source
				oldSnapshot = self._snapshot
				oldChunk = self._chunk
				oldWordIndex = self._wordIndex
				oldChunkIndex = self._chunkIndex
				oldSession = (
					self._session.mode,
					self._session.state,
					self._session.generation,
					self._session.readerMode,
					self._session.pausedReason,
					self._session.errorId,
					self._session.wordIndex,
					self._session.chunkIndex,
					self._session.snapshotTruncated,
					self._session.snapshotCharacters,
					self._session.speechAvailable,
					self._session.speechReason,
				)
				oldUtteranceActive = self._utteranceActive
				oldReturnAllowed = self._returnAllowed
				oldWordSync = self._chunkWordSync
				oldBoundaryIndexes = set(self._speechBoundaryIndexes)
				oldExpectedStart = self._speechExpectedStart
				try:
					self._presenter = newPresenter
					self._presenterReleased = False
					self._source = newSource
					self._snapshot = newSnapshot if mode in (ReadingMode.TICKER, ReadingMode.READER) else None
					self._chunk = newChunk
					self._wordIndex = newWordIndex
					self._chunkIndex = newChunkIndex
					self._session.mode = mode
					self._session.generation = int(getattr(newSource, "generation", 0))
					self._session.readerMode = newReaderMode if mode == ReadingMode.READER else None
					self._session.wordIndex = newWordIndex
					self._session.chunkIndex = newChunkIndex
					if mode == ReadingMode.TICKER:
						self._applySnapshotSession(newSnapshot)
						self._utteranceActive = False
						self._session.speechAvailable = False
						self._session.speechReason = "not_applicable"
						self._session.state = ReadingState.PLAYING
						self._session.pausedReason = ""
						self._session.errorId = ""
						if pendingToken is not None:
							activate = getattr(newPresenter, "activate_after_show", None)
							if callable(activate) and activate() is False:
								raise RuntimeError("presenter unavailable")
					elif mode == ReadingMode.READER:
						self._applySnapshotSession(newSnapshot)
						self._utteranceActive = False
						if newReaderMode == ReaderMode.AUTOMATIC and newSpeechAvailability is not None:
							self._session.speechAvailable = newSpeechAvailability.available
							self._session.speechReason = newSpeechAvailability.reason
						else:
							self._session.speechAvailable = bool(
								newSpeechAvailability.available if newSpeechAvailability is not None else False
							)
							self._session.speechReason = (
								newSpeechAvailability.reason if newSpeechAvailability is not None else "disabled"
							)
						self._session.state = ReadingState.PAUSED
						self._session.pausedReason = "manual"
						self._session.errorId = ""
					else:
						self._session.snapshotTruncated = False
						self._session.snapshotCharacters = 0
						self._session.speechAvailable = True
						self._session.speechReason = "ok"
						self._utteranceActive = bool(speechStarted)
						if deferInlineSpeech:
							self._session.state = ReadingState.STARTING
						else:
							self._session.state = ReadingState.PLAYING
						self._session.pausedReason = ""
						self._session.errorId = ""
					if pendingToken is not None and not self._completePendingOperation(
						pendingToken,
						newPresenter,
					):
						raise RuntimeError("presenter unavailable")
				except Exception:
					self._presenter = oldPresenter
					self._presenterReleased = oldPresenter is None
					self._source = oldSource
					self._snapshot = oldSnapshot
					self._chunk = oldChunk
					self._wordIndex = oldWordIndex
					self._chunkIndex = oldChunkIndex
					(
						self._session.mode,
						self._session.state,
						self._session.generation,
						self._session.readerMode,
						self._session.pausedReason,
						self._session.errorId,
						self._session.wordIndex,
						self._session.chunkIndex,
						self._session.snapshotTruncated,
						self._session.snapshotCharacters,
						self._session.speechAvailable,
						self._session.speechReason,
					) = oldSession
					self._utteranceActive = oldUtteranceActive
					self._returnAllowed = oldReturnAllowed
					self._chunkWordSync = oldWordSync
					self._speechBoundaryIndexes = oldBoundaryIndexes
					self._speechExpectedStart = oldExpectedStart
					raise
				if mode in (ReadingMode.TICKER, ReadingMode.READER):
					self._counts["snapshots"] += 1
					self._counts["chunks"] += len(newSnapshot.chunks)
				self._counts["switches"] += 1
				self._chunkWordSync = True
				self._speechBoundaryIndexes = set()
				self._speechExpectedStart = 0
				if oldMode == ReadingMode.READER and self._presenterHasFocus(oldPresenter):
					self._expectSourceFocusRestore(oldSource, oldSnapshot)
				_releasePresenterSafely(oldPresenter)
				reapplyFollow = getattr(newPresenter, "set_follow_magnifier", None)
				if callable(reapplyFollow):
					try:
						reapplyFollow(self._followMagnifier)
					except Exception:
						if self._logger is not None:
							self._logger.debugWarning(
								"Visual Tools: applyCommit failed",
								exc_info=True,
							)
				if mode == ReadingMode.READER and newReaderMode == ReaderMode.AUTOMATIC:
					self._session.state = ReadingState.STARTING
					self._session.pausedReason = ""
					self._session.errorId = ""
					self._scheduleCurtainTimer()
					self._scheduleReaderSpeechStart()
				elif deferInlineSpeech:
					self._scheduleCurtainTimer()
					self._scheduleInlineSpeechStart()
				else:
					self._startTimers()
				self._notifyState()
				return True

			asyncOutcome = {"done": False, "ok": False}
			operationToken = None
			oldPresenterRef = self._presenter

			def failAsync(error):
				if operationToken is None:
					return
				if isinstance(error, SourceError) and error.reason == "screen_curtain":
					if self._discardPendingOperation(operationToken, newPresenter):
						if speechStarted:
							self._cancelSpeechOwned()
						self._suspendForCurtain()
						asyncOutcome["done"] = True
						asyncOutcome["ok"] = False
					return
				if not self._discardPendingOperation(operationToken, newPresenter):
					return
				if speechStarted:
					self._cancelSpeechOwned()
				if isinstance(error, BaseException):
					reason = self._staticFailureReason(error, "visual_unavailable")
				else:
					reason = self._staticFailureReason(
						_ReasonProxy(str(error or "visual_unavailable")),
						"visual_unavailable",
					)
				message = self._failureMessage(reason, context="switch")
				self._failSwitch(oldCheckpoint, reason, message)
				asyncOutcome["done"] = True
				asyncOutcome["ok"] = False

			if mode == ReadingMode.TICKER:
				stageAsync = getattr(newPresenter, "stage_async", None)
				commitAsync = getattr(newPresenter, "commit_async", None)
				if callable(stageAsync) and callable(commitAsync):
					def afterCommit(error):
						if not self._operationIsCurrent(operationToken, newPresenter, oldPresenterRef):
							return
						if error is not None:
							failAsync(error)
							return
						try:
							if not applyCommit(operationToken):
								return
						except Exception as asyncError:
							failAsync(asyncError)
							return
						asyncOutcome["done"] = True
						asyncOutcome["ok"] = True

					def afterStage(error):
						if not self._operationIsCurrent(operationToken, newPresenter, oldPresenterRef):
							return
						if error is not None:
							failAsync(error)
							return
						if self._curtainActiveCheck():
							failAsync(SourceError("screen_curtain"))
							return
						try:
							result = commitAsync(afterCommit, playing=True, visible=True)
						except Exception as asyncError:
							failAsync(asyncError)
							return
						if result is False:
							failAsync("visual_unavailable")

					operationToken = self._beginPendingOperation(newPresenter, failAsync)
					if self._curtainActiveCheck():
						failAsync(SourceError("screen_curtain"))
						return False
					try:
						scheduled = stageAsync(afterStage, 0)
					except Exception as asyncError:
						failAsync(asyncError)
						return False
					if scheduled is False:
						failAsync("visual_unavailable")
						return False
					if asyncOutcome["done"]:
						return asyncOutcome["ok"]
					return True
				if self._curtainActiveCheck():
					raise SourceError("screen_curtain")
				stageMethod = getattr(newPresenter, "stage", None)
				if not callable(stageMethod):
					raise RuntimeError("presenter unavailable")
				if stageMethod(0) is False:
					raise RuntimeError("presenter unavailable")
				if self._curtainActiveCheck():
					raise SourceError("screen_curtain")
				commit = getattr(newPresenter, "commit", None)
				if not callable(commit):
					raise RuntimeError("presenter unavailable")
				if commit(playing=True, visible=True) is False:
					raise RuntimeError("presenter unavailable")
			elif mode == ReadingMode.READER:
				if self._curtainActiveCheck():
					raise SourceError("screen_curtain")
				commit = getattr(newPresenter, "commit", None)
				if not callable(commit):
					raise RuntimeError("presenter unavailable")
				if commit(focus=True) is False:
					raise RuntimeError("presenter unavailable")
			applyCommit()
			return True
		except Exception as error:
			if speechStarted:
				self._cancelSpeechOwned()
			_releasePresenterSafely(newPresenter)
			if isinstance(error, SourceError) and error.reason == "screen_curtain":
				self._suspendForCurtain()
				return False
			reason = self._staticFailureReason(error, "mapping_failed")
			message = self._failureMessage(reason, context="switch")
			self._failSwitch(oldCheckpoint, reason, message)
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
					if self._logger is not None:
						self._logger.debugWarning(
							"Visual Tools: could not cancel owned speech after a refused pause",
							exc_info=True,
						)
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
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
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

	def _suspendForCurtain(self):
		if self._session.state not in (ReadingState.STOPPED, ReadingState.SUSPENDED):
			self.suspend("screen_curtain")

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
		if self._session.mode == ReadingMode.READER:
			if self._session.readerMode != ReaderMode.AUTOMATIC:
				return
		elif self._session.mode != ReadingMode.IN_PLACE:
			return
		availability = self._speechAvailability()
		self._session.speechAvailable = availability.available
		self._session.speechReason = availability.reason
		if not availability.available:
			self._cancelSpeechOwned()
			if self._session.mode == ReadingMode.READER:
				self._enterReaderManual("speech_unavailable", availability)
			else:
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
			if self._sourcePositionInvalid():
				self._announce(_("The reading position is no longer available. Start reading again."))
				self.stop("source_invalid", return_to_source=False)
				return False
			if self._presenter is None or self._presenterReleased:
				if self._curtainActiveCheck():
					self._suspendForCurtain()
					return False
				try:
					self._createPresenter(ReadingMode.TICKER)
				except Exception as error:
					reason = self._staticFailureReason(error, "presenter_error")
					self._announce(self._tickerFailureMessage(reason))
					return False
				if self._curtainActiveCheck():
					self._suspendForCurtain()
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
				if self._curtainActiveCheck():
					self._suspendForCurtain()
					return False
				showStrip = getattr(self._presenter, "show_strip", None)
				if callable(showStrip):
					try:
						showStrip()
					except Exception:
						if self._logger is not None:
							self._logger.debugWarning(
								"Visual Tools: resume failed",
								exc_info=True,
							)
				if self._curtainActiveCheck():
					self._suspendForCurtain()
					return False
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
		if self._session.mode == ReadingMode.READER:
			return self._resumeReader(state)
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
		if self._sourcePositionInvalid():
			self._announce(_("The reading position is no longer available. Start reading again."))
			self.stop("source_invalid", return_to_source=False)
			return False
		if self._presenter is None or self._presenterReleased:
			if self._curtainActiveCheck():
				self._suspendForCurtain()
				return False
			try:
				self._createPresenter(ReadingMode.IN_PLACE)
			except Exception:
				self._announce(_("Reading could not resume."))
				return False
			if self._curtainActiveCheck():
				self._suspendForCurtain()
				return False
			if not self._showChunk(self._chunk, self._wordIndex):
				self._releasePresenter()
				self._announce(_("The reading position could not be mapped."))
				return False
		if self._curtainActiveCheck():
			self._suspendForCurtain()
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
		self._cancelPendingOperation()
		if self._sessionOwnsSpeechMode():
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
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
		self._cancelPendingOperation()
		if self._sessionOwnsSpeechMode():
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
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
		self._cancelPendingOperation()
		if self._sessionOwnsSpeechMode():
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
		self._utteranceActive = False
		self._stopSpeechTimer()
		self._releasePresenter()
		self._session.state = ReadingState.PAUSED
		self._session.pausedReason = "config_reset"
		self._returnAllowed = False
		self._notifyState()
		return True

	def _isOwnReaderObject(self, obj):
		if obj is None:
			return False
		for presenter in (self._presenter, self._pendingPresenter):
			method = getattr(presenter, "ownsWindowObject", None) if presenter is not None else None
			if not callable(method):
				continue
			try:
				if bool(method(obj)):
					return True
			except Exception:
				continue
		return False

	def _sourcePositionInvalid(self):
		source = self._source
		if source is None:
			return True
		validator = getattr(source, "isValidFor", None)
		if callable(validator):
			try:
				return not bool(validator(self._session.generation))
			except Exception:
				return True
		try:
			sourceGeneration = int(getattr(source, "generation", 0))
		except Exception:
			return True
		if sourceGeneration != self._session.generation:
			return True
		return bool(getattr(source, "_invalidated", False))

	def _sourceChanged(self, reason, obj=None):
		if self._session.state == ReadingState.STOPPED or self._dialogOpen:
			return False
		if self._consumeExpectedSourceEvent(reason, obj):
			return False
		if self._logger is not None:
			try:
				self._logger.debug("Visual Tools: reading source event %s", reason)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: _sourceChanged failed",
						exc_info=True,
					)
		if self._source is not None:
			try:
				self._source.invalidate(reason)
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: reading source invalidation failed; treating as changed",
						exc_info=True,
					)
		self._returnAllowed = False
		if self._session.state == ReadingState.SWITCHING:
			self._cancelPendingOperation()
			if self._session.mode == ReadingMode.TICKER:
				self._pauseTickerPresentation()
			elif self._session.mode != ReadingMode.READER:
				self._hidePresenter()
			self._session.state = ReadingState.PAUSED
			self._session.pausedReason = "source_changed"
			self._session.errorId = "source_changed"
			self._announce(_("Reading paused because the source changed."))
			self._notifyState()
			return True
		if self._session.mode == ReadingMode.READER:
			# The reader window owns a materialized snapshot; keep it open so snapshot
			# reading remains usable while switch/return/Continue fail closed on the
			# invalidated source generation. Announce once per session while speech is
			# running so the user knows the live document changed underneath.
			if self._session.state == ReadingState.PLAYING and not self._readerStaleAnnounced:
				self._readerStaleAnnounced = True
				# Translators: The source document changed while Document Reader reads
				# its saved copy.
				self._announce(_("The source changed; reading continues from the saved copy."))
			return True
		if self._session.state in (ReadingState.PLAYING, ReadingState.STARTING):
			return self._pauseSession(
				"source_changed",
				cancelOwned=True,
				hide=True,
				errorId="source_changed",
				announceMessage=_("Reading paused because the source changed."),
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

	def on_foreground_change(self, obj=None):
		if self._isOwnReaderObject(obj):
			return False
		return self._sourceChanged("foreground_changed", obj)

	def on_focus_change(self, obj=None):
		if self._isOwnReaderObject(obj):
			return False
		return self._sourceChanged("focus_changed", obj)

	def on_caret_event(self, obj=None):
		if self._isOwnReaderObject(obj):
			return False
		if self._ownCaretGuard.consume():
			return False
		return self._sourceChanged("caret_changed", obj)

	def on_document_reload(self, obj=None):
		if self._isOwnReaderObject(obj):
			return False
		return self._sourceChanged("document_reload", obj)

	def on_source_invalidated(self, reason="source_invalid"):
		return self._sourceChanged(reason)

	# --- SpeechEngine listener callbacks ---------------------------------------------------

	def on_external_speech(self):
		if not self._sessionOwnsSpeechMode():
			return
		if self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		self._pauseSession("external_speech")

	def on_speech_paused(self, switch, owned=False):
		if not self._sessionOwnsSpeechMode():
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
		if not self._sessionOwnsSpeechMode():
			return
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
		self._chunkWordSync = True
		self._speechBoundaryIndexes = set()
		self._speechExpectedStart = 0
		if self._session.mode == ReadingMode.READER:
			if self._session.readerMode != ReaderMode.AUTOMATIC:
				return
			availability = self._speechAvailability()
			self._session.speechAvailable = availability.available
			self._session.speechReason = availability.reason
			self._utteranceActive = False
			self._cancelSpeechOwned()
			self._enterReaderManual("synth_changed", availability)
			return
		if self._session.mode != ReadingMode.IN_PLACE:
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
		if self._session.mode == ReadingMode.READER:
			if self._session.readerMode != ReaderMode.AUTOMATIC:
				return
			if not self._isCurrentSpeech(token):
				return
			chunk = self._chunk
			if chunk is None:
				return
			if wordIndex < 0 or wordIndex >= len(chunk.words):
				return
			self._speechBoundaryIndexes.add(wordIndex)
			self._counts["boundaries"] += 1
			if not self._chunkWordSync:
				return
			self._wordIndex = wordIndex
			self._session.wordIndex = wordIndex
			self._readerShowCurrentPosition()
			return
		if self._session.mode != ReadingMode.IN_PLACE:
			return
		if not self._isCurrentSpeech(token):
			return
		chunk = self._chunk
		if chunk is None or self._source is None:
			return
		if wordIndex < 0 or wordIndex >= len(chunk.words):
			return
		self._speechBoundaryIndexes.add(wordIndex)
		self._counts["boundaries"] += 1
		if not self._chunkWordSync:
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

	def on_speech_complete(self, token, reason):
		if self._session.mode == ReadingMode.READER:
			self._onReaderSpeechComplete(token, reason)
			return
		if self._session.mode != ReadingMode.IN_PLACE:
			return
		if token != self._activeSpeechToken or self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		chunk = self._chunk
		if chunk is None or self._source is None:
			return
		self._evaluateSpeechBoundaries(chunk, self._speechExpectedStart)
		if self._settings.sourceCaretMode == "follow" and not self._followCaretDisabled:
			self._ownCaretGuard.expect()
			try:
				ok = self._source.update_caret_at_chunk_end(chunk)
			except Exception:
				ok = False
			if not ok:
				self._followCaretDisabled = True
		if self._sourcePositionInvalid():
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

	def _onReaderSpeechComplete(self, token, reason):
		if self._session.readerMode != ReaderMode.AUTOMATIC:
			return
		if token != self._activeSpeechToken or self._session.state != ReadingState.PLAYING:
			return
		self._utteranceActive = False
		snapshot = self._snapshot
		chunk = self._chunk
		if snapshot is None or chunk is None:
			return
		self._evaluateSpeechBoundaries(chunk, self._speechExpectedStart)
		chunks = getattr(snapshot, "chunks", ())
		currentIndex = -1
		for index, candidate in enumerate(chunks):
			if candidate is chunk:
				currentIndex = index
				break
		if currentIndex < 0:
			return
		nextIndex = currentIndex + 1
		if nextIndex < len(chunks):
			nextChunk = chunks[nextIndex]
			self._chunk = nextChunk
			self._wordIndex = 0
			self._chunkIndex = nextIndex
			self._session.chunkIndex = nextIndex
			self._session.wordIndex = 0
			self._readerShowCurrentPosition()
			result = self._speakChunkWith(nextChunk, 0)
			if not result.ok:
				self._session.speechAvailable = False
				self._session.speechReason = result.reason
				self._enterReaderManual(
					"speech_unavailable",
					SpeechAvailability(False, result.reason),
				)
				return
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._session.errorId = ""
			self._notifyState()
			return
		if getattr(snapshot, "truncated", False):
			self._pauseAtSnapshotEnd()
			return
		self.stop("end", return_to_source=False)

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
		if self._session.mode == ReadingMode.READER:
			return self._navigateReader(direction, wasPlaying)
		try:
			if callable(getattr(self._speechEngine, "cancel_owned", None)):
				self._speechEngine.cancel_owned()
		except Exception:
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: could not cancel owned speech",
					exc_info=True,
				)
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

	def _navigateReader(self, direction, wasPlaying):
		snapshot = self._snapshot
		presenter = self._presenter
		if snapshot is None or presenter is None:
			return False
		targetMethod = getattr(presenter, "navigation_target", None)
		if not callable(targetMethod):
			return False
		try:
			target = targetMethod(
				direction,
				chunk=self._chunk,
				wordIndex=self._wordIndex,
			)
		except Exception:
			target = None
		if target is None:
			if direction > 0:
				if getattr(snapshot, "truncated", False):
					self._pauseAtSnapshotEnd()
				else:
					self.stop("end", return_to_source=False)
			return False
		chunkIndex, localWordIndex, offset = target
		chunks = getattr(snapshot, "chunks", ())
		if not isinstance(chunkIndex, int) or chunkIndex < 0 or chunkIndex >= len(chunks):
			return False
		targetChunk = chunks[chunkIndex]
		if not isinstance(localWordIndex, int) or localWordIndex < 0 or localWordIndex >= len(targetChunk.words):
			return False
		if self._session.readerMode == ReaderMode.MANUAL:
			setOffset = getattr(presenter, "set_manual_offset", None)
			if callable(setOffset):
				try:
					setOffset(offset, focus=False)
				except Exception:
					if self._logger is not None:
						self._logger.debugWarning(
							"Visual Tools: _navigateReader failed",
							exc_info=True,
						)
			self._chunk = targetChunk
			self._wordIndex = localWordIndex
			self._chunkIndex = chunkIndex
			self._session.chunkIndex = chunkIndex
			self._session.wordIndex = localWordIndex
			self._notifyState()
			return True
		if wasPlaying:
			self._cancelSpeechOwned()
			self._utteranceActive = False
			self._stopSpeechTimer()
		else:
			self._cancelSpeechOwned()
			self._utteranceActive = False
		self._chunk = targetChunk
		self._wordIndex = localWordIndex
		self._chunkIndex = chunkIndex
		self._session.chunkIndex = chunkIndex
		self._session.wordIndex = localWordIndex
		self._readerShowCurrentPosition()
		if wasPlaying:
			result = self._speakChunkWith(targetChunk, localWordIndex)
			if not result.ok:
				self._session.speechAvailable = False
				self._session.speechReason = result.reason
				self._enterReaderManual(
					"speech_unavailable",
					SpeechAvailability(False, result.reason),
				)
				return False
			self._session.state = ReadingState.PLAYING
			self._session.pausedReason = ""
			self._session.errorId = ""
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
			if getattr(snapshot, "truncated", False):
				self._pauseAtSnapshotEnd()
			else:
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
		if (
			self.isActive
			and self._session.mode == ReadingMode.READER
			and self._session.readerMode == ReaderMode.MANUAL
		):
			return False
		if self.isActive and self._session.mode == ReadingMode.TICKER:
			old = int(self._settings.ticker.wordsPerMinute)
			step = int(delta)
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
					if self._logger is not None:
						self._logger.debugWarning(
							"Visual Tools: change_rate failed",
							exc_info=True,
						)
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
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: update_settings failed",
						exc_info=True,
					)
		if self.isActive and self._session.mode == ReadingMode.READER:
			if self._session.readerMode == ReaderMode.AUTOMATIC and not self._settings.reader.speechEnabled:
				self._enterReaderManual("speech_disabled", SpeechAvailability(False, "disabled"))
			elif self._session.readerMode == ReaderMode.AUTOMATIC:
				self._readerShowCurrentPosition()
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
					if self._logger is not None:
						self._logger.debugWarning(
							"Visual Tools: follow_reading_position failed",
							exc_info=True,
						)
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
					if self._logger is not None:
						self._logger.debugWarning(
							"Visual Tools: set_follow_magnifier failed",
							exc_info=True,
						)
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
		if self._sourcePositionInvalid():
			self._announce(_("The reading position is no longer available."))
			return False
		self._ownCaretGuard.expect()
		try:
			wordIndex = self._returnWordIndexForStop()
			ok = self._source.return_to_position(self._chunk, word_index=wordIndex)
		except Exception:
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: returning to the reading position failed",
					exc_info=True,
				)
			ok = False
		if ok:
			self._announce(_("Returned to the reading position."))
			return True
		self._announce(_("The reading position is no longer available."))
		return False

	def _continueReaderSnapshot(self, snapshot, source):
		oldCheckpoint = self._captureCheckpoint()
		oldState = oldCheckpoint.state
		oldPausedReason = oldCheckpoint.pausedReason
		oldReaderMode = oldCheckpoint.readerMode
		oldPresenter = self._presenter
		oldReturnAllowed = oldCheckpoint.returnAllowed
		wasPlaying = oldState == ReadingState.PLAYING
		shouldPlayAutomatic = oldReaderMode == ReaderMode.AUTOMATIC and (
			wasPlaying or oldPausedReason == "snapshot_end"
		)
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		if oldReaderMode == ReaderMode.AUTOMATIC and wasPlaying:
			self._cancelSpeechOwned()
			self._utteranceActive = False
			self._stopSpeechTimer()
		newPresenter = None
		try:
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
			newSource = source.continue_after_snapshot(snapshot)
			if oldReaderMode == ReaderMode.MANUAL:
				targetMode = ReaderMode.MANUAL
				availability = SpeechAvailability(
					False,
					self._session.speechReason or "disabled",
				)
			else:
				availability = self._speechAvailability()
				targetMode = (
					ReaderMode.AUTOMATIC
					if self._settings.reader.speechEnabled and availability.available
					else ReaderMode.MANUAL
				)
			newSnapshot = newSource.load_snapshot(
				self._settings.maxSnapshotCharacters,
				includeStructure=True,
			)
			if newSnapshot is None or not getattr(newSnapshot, "chunks", ()):
				self._session.state = oldState
				self.stop("end", return_to_source=False)
				return False
			newPresenter = self._instantiatePresenter(
				ReadingMode.READER,
				source=newSource,
				snapshot=newSnapshot,
			)
			stageMethod = getattr(newPresenter, "stage", None)
			if not callable(stageMethod):
				raise RuntimeError("presenter unavailable")
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
			if stageMethod(targetMode, 0) is False:
				raise RuntimeError("presenter unavailable")
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
			commit = getattr(newPresenter, "commit", None)
			if not callable(commit) or commit(focus=True) is False:
				raise RuntimeError("presenter unavailable")
			firstChunk = newSnapshot.chunks[0]
			try:
				newGeneration = int(getattr(newSource, "generation", 0))
			except Exception:
				raise SourceError("mapping_failed")
			self._presenter = newPresenter
			self._presenterReleased = False
			self._source = newSource
			self._snapshot = newSnapshot
			self._chunk = firstChunk
			self._wordIndex = 0
			self._chunkIndex = 0
			self._session.generation = newGeneration
			self._session.wordIndex = 0
			self._session.chunkIndex = 0
			self._applySnapshotSession(newSnapshot)
			self._counts["continues"] += 1
			self._counts["snapshots"] += 1
			self._counts["chunks"] += len(newSnapshot.chunks)
			self._returnAllowed = oldReturnAllowed
			self._utteranceActive = False
			if targetMode == ReaderMode.MANUAL:
				self._session.readerMode = ReaderMode.MANUAL
				self._session.speechAvailable = False
				self._session.speechReason = availability.reason or "manual"
				self._session.state = ReadingState.PAUSED
				self._session.pausedReason = "manual"
				self._session.errorId = ""
			else:
				self._session.readerMode = ReaderMode.AUTOMATIC
				self._session.speechAvailable = availability.available
				self._session.speechReason = availability.reason
				self._session.state = ReadingState.PAUSED
				self._session.pausedReason = (
					"user" if oldPausedReason in ("snapshot_end", "") else oldPausedReason
				)
				self._session.errorId = ""
			if oldReaderMode is not None and self._presenterHasFocus(oldPresenter):
				self._expectSourceFocusRestore(source, snapshot)
			_releasePresenterSafely(oldPresenter)
			if targetMode == ReaderMode.AUTOMATIC and shouldPlayAutomatic:
				self._session.state = ReadingState.STARTING
				self._session.pausedReason = ""
				self._session.errorId = ""
				self._utteranceActive = False
				self._scheduleCurtainTimer()
				self._scheduleReaderSpeechStart()
			else:
				self._startTimers()
			self._notifyState()
			return True
		except Exception as error:
			if newPresenter is not None and self._presenter is newPresenter:
				self._presenter = oldPresenter
				self._presenterReleased = False
			_releasePresenterSafely(newPresenter)
			if isinstance(error, SourceError) and error.reason == "screen_curtain":
				self._suspendForCurtain()
				return False
			reason = self._staticFailureReason(error, "mapping_failed")
			if isinstance(error, SourceError) and error.reason in ("stale", "stale_endpoint"):
				reason = "stale_endpoint"
			message = self._failureMessage(reason, ReadingMode.READER, context="continue")
			self._restorePausedCheckpoint(oldCheckpoint, "continue_failed")
			self._session.errorId = reason
			self._counts["errors"] += 1
			self._announce(message)
			self._notifyState()
			return False

	def continue_after_snapshot(self):
		if self._session.state not in (ReadingState.PLAYING, ReadingState.PAUSED):
			self._announce(_("No further snapshot is available to continue."))
			return False
		if self._session.mode not in (ReadingMode.TICKER, ReadingMode.READER):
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
		if self._sourcePositionInvalid():
			self._announce(_("The reading position is no longer available."))
			return False
		if self._curtainActiveCheck():
			self._suspendForCurtain()
			return False
		if self._session.mode == ReadingMode.READER:
			return self._continueReaderSnapshot(snapshot, source)
		oldCheckpoint = self._captureCheckpoint()
		oldState = oldCheckpoint.state
		oldPausedReason = oldCheckpoint.pausedReason
		wasPlaying = oldState == ReadingState.PLAYING
		continuePlaying = wasPlaying or oldPausedReason == "snapshot_end"
		oldPresenter = self._presenter
		oldReturnAllowed = oldCheckpoint.returnAllowed
		self._session.state = ReadingState.SWITCHING
		self._notifyState()
		if wasPlaying:
			self._pauseTickerPresentation()
		newPresenter = None
		continueOutcome = {"done": False, "ok": False}
		operationToken = None

		def failContinue(error):
			if isinstance(error, SourceError) and error.reason == "screen_curtain":
				if operationToken is not None:
					discarded = self._discardPendingOperation(operationToken, newPresenter)
				else:
					_releasePresenterSafely(newPresenter)
					discarded = True
				if discarded:
					self._restoreOldSettingsFollow()
					self._suspendForCurtain()
					continueOutcome["done"] = True
					continueOutcome["ok"] = False
				return
			if operationToken is not None:
				if not self._discardPendingOperation(operationToken, newPresenter):
					return
			else:
				_releasePresenterSafely(newPresenter)
			if isinstance(error, BaseException):
				reason = self._staticFailureReason(error, "mapping_failed")
				if isinstance(error, SourceError) and error.reason in ("stale", "stale_endpoint"):
					reason = "stale_endpoint"
			else:
				reason = self._staticFailureReason(
					_ReasonProxy(str(error or "visual_unavailable")),
					"visual_unavailable",
				)
			message = self._failureMessage(reason, ReadingMode.TICKER, context="continue")
			self._restorePausedCheckpoint(oldCheckpoint, "continue_failed")
			self._session.errorId = reason
			self._counts["errors"] += 1
			self._restoreOldSettingsFollow()
			self._announce(message)
			self._notifyState()
			continueOutcome["done"] = True
			continueOutcome["ok"] = False

		try:
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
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
			firstChunk = newSnapshot.chunks[0]

			def applyContinue(pendingToken=None):
				if self._curtainActiveCheck():
					raise SourceError("screen_curtain")
				if pendingToken is not None and not self._operationIsCurrent(
					pendingToken,
					newPresenter,
					oldPresenter,
				):
					return False
				oldSource = self._source
				oldSnapshot = self._snapshot
				oldChunk = self._chunk
				oldWordIndex = self._wordIndex
				oldChunkIndex = self._chunkIndex
				oldSession = (
					self._session.mode,
					self._session.state,
					self._session.generation,
					self._session.readerMode,
					self._session.pausedReason,
					self._session.errorId,
					self._session.wordIndex,
					self._session.chunkIndex,
					self._session.snapshotTruncated,
					self._session.snapshotCharacters,
					self._session.speechAvailable,
					self._session.speechReason,
				)
				oldUtteranceActive = self._utteranceActive
				oldReturnAllowedValue = self._returnAllowed
				try:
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
					self._session.state = ReadingState.PLAYING if continuePlaying else ReadingState.PAUSED
					self._session.pausedReason = "" if continuePlaying else (oldPausedReason or "user")
					self._session.errorId = ""
					self._returnAllowed = oldReturnAllowed
					if pendingToken is not None:
						activate = getattr(newPresenter, "activate_after_show", None)
						if callable(activate) and activate() is False:
							raise RuntimeError("presenter unavailable")
					if pendingToken is not None and not self._completePendingOperation(
						pendingToken,
						newPresenter,
					):
						raise RuntimeError("presenter unavailable")
				except Exception:
					self._presenter = oldPresenter
					self._presenterReleased = False
					self._source = oldSource
					self._snapshot = oldSnapshot
					self._chunk = oldChunk
					self._wordIndex = oldWordIndex
					self._chunkIndex = oldChunkIndex
					(
						self._session.mode,
						self._session.state,
						self._session.generation,
						self._session.readerMode,
						self._session.pausedReason,
						self._session.errorId,
						self._session.wordIndex,
						self._session.chunkIndex,
						self._session.snapshotTruncated,
						self._session.snapshotCharacters,
						self._session.speechAvailable,
						self._session.speechReason,
					) = oldSession
					self._utteranceActive = oldUtteranceActive
					self._returnAllowed = oldReturnAllowedValue
					raise
				self._counts["continues"] += 1
				self._counts["snapshots"] += 1
				self._counts["chunks"] += len(newSnapshot.chunks)
				_releasePresenterSafely(oldPresenter)
				reapplyFollow = getattr(newPresenter, "set_follow_magnifier", None)
				if callable(reapplyFollow):
					try:
						reapplyFollow(self._followMagnifier)
					except Exception:
						if self._logger is not None:
							self._logger.debugWarning(
								"Visual Tools: applyContinue failed",
								exc_info=True,
							)
				self._startTimers()
				self._notifyState()
				return True

			stageAsync = getattr(newPresenter, "stage_async", None)
			commitAsync = getattr(newPresenter, "commit_async", None)
			if callable(stageAsync) and callable(commitAsync):
				def afterContinueCommit(error):
					if not self._operationIsCurrent(operationToken, newPresenter, oldPresenter):
						return
					if error is not None:
						failContinue(error)
						return
					try:
						if not applyContinue(operationToken):
							return
					except Exception as asyncError:
						failContinue(asyncError)
						return
					continueOutcome["done"] = True
					continueOutcome["ok"] = True

				def afterContinueStage(error):
					if not self._operationIsCurrent(operationToken, newPresenter, oldPresenter):
						return
					if error is not None:
						failContinue(error)
						return
					if self._curtainActiveCheck():
						failContinue(SourceError("screen_curtain"))
						return
					try:
						result = commitAsync(
							afterContinueCommit,
							playing=continuePlaying,
							visible=True,
						)
					except Exception as asyncError:
						failContinue(asyncError)
						return
					if result is False:
						failContinue("visual_unavailable")

				operationToken = self._beginPendingOperation(newPresenter, failContinue)
				if self._curtainActiveCheck():
					failContinue(SourceError("screen_curtain"))
					return False
				try:
					scheduled = stageAsync(afterContinueStage, 0)
				except Exception as asyncError:
					failContinue(asyncError)
					return False
				if scheduled is False:
					failContinue("visual_unavailable")
					return False
				if continueOutcome["done"]:
					return continueOutcome["ok"]
				return True
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
			stageMethod = getattr(newPresenter, "stage", None)
			if not callable(stageMethod) or stageMethod(0) is False:
				raise RuntimeError("presenter unavailable")
			if self._curtainActiveCheck():
				raise SourceError("screen_curtain")
			commit = getattr(newPresenter, "commit", None)
			if not callable(commit):
				raise RuntimeError("presenter unavailable")
			if commit(playing=continuePlaying, visible=True) is False:
				raise RuntimeError("presenter unavailable")
			applyContinue()
			return True
		except Exception as error:
			failContinue(error)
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
		snapshot = self._snapshot
		if snapshot is not None and getattr(snapshot, "truncated", False):
			self._pauseAtSnapshotEnd()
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
		if self._sessionOwnsSpeechMode():
			try:
				if callable(getattr(self._speechEngine, "cancel_owned", None)):
					self._speechEngine.cancel_owned()
			except Exception:
				if self._logger is not None:
					self._logger.debugWarning(
						"Visual Tools: could not cancel owned speech",
						exc_info=True,
					)
		try:
			if callable(getattr(self._speechEngine, "unregister", None)):
				self._speechEngine.unregister()
		except Exception:
			if self._logger is not None:
				self._logger.debugWarning(
					"Visual Tools: shutdown failed",
					exc_info=True,
				)
		self._clearSession("", countError=False)
		self._notifyState()

	def shutdown_for_removal(self):
		self.shutdown()
		return True

	def on_plugin_terminate(self):
		self.shutdown()
