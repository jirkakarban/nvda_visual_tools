# SPDX-License-Identifier: GPL-2.0-or-later
"""Reading speech ownership and synchronization built on public NVDA speech APIs (M7-T3)."""

import threading

from .model import SpeechAvailability, SpeechStartResult, WordSpan

_MODE_REASONS = {
	"off": "mode_off",
	"beeps": "mode_beeps",
	"ondemand": "mode_on_demand",
	"on-demand": "mode_on_demand",
}
_AUTO_MODES = ("talk",)


def _loadSpeechModules():
	from .. import nvdaCompat

	return (
		nvdaCompat.speech,
		nvdaCompat.speechCommands,
		nvdaCompat.speechExtensions,
		nvdaCompat.synthDriverHandler,
	)


def _defaultSchedule(callback):
	import core

	core.callLater(0, callback)


def _defaultCallAfter(callback):
	import wx

	wx.CallAfter(callback)


def evaluate_speech_availability(speechModule, synthModule, ignorePause=False):
	"""Return explicit speech availability; never guess timing or mutate global speech state."""
	if speechModule is None or synthModule is None:
		return SpeechAvailability(False, "unavailable")
	try:
		state = speechModule.getState()
		mode = getattr(state, "speechMode", None)
		modeName = str(getattr(mode, "name", mode) or "").strip().lower()
		if modeName not in _AUTO_MODES:
			return SpeechAvailability(False, _MODE_REASONS.get(modeName, "unsupported"))
		if not ignorePause and bool(getattr(state, "isPaused", False)):
			return SpeechAvailability(False, "paused")
		synth = synthModule.getSynth()
		if synth is None:
			return SpeechAvailability(False, "no_synth")
		if getattr(synth, "name", None) == "silence":
			return SpeechAvailability(False, "silence")
		notifications = getattr(synth, "supportedNotifications", None)
		if notifications is None:
			return SpeechAvailability(False, "unsupported")
		done = getattr(synthModule, "synthDoneSpeaking", None)
		indexReached = getattr(synthModule, "synthIndexReached", None)
		if done is None or indexReached is None:
			return SpeechAvailability(False, "unsupported")
		if done not in notifications or indexReached not in notifications:
			return SpeechAvailability(False, "unsupported")
		# Completion is driven by the end CallbackCommand (index callback path).
		# synthDoneSpeaking is only a required notification capability here: it has no
		# public utterance identifier, and using it for completion caused a stale done
		# from the previous utterance to complete a newly started chunk on OneCore.
		return SpeechAvailability(True, "ok")
	except Exception:
		return SpeechAvailability(False, "error")


class GlobalPauseState:
	"""Token used to restore a pre-existing global pause only if it is still appropriate."""

	__slots__ = ("wasPaused", "externalEpoch")

	def __init__(self, wasPaused, externalEpoch):
		self.wasPaused = bool(wasPaused)
		self.externalEpoch = externalEpoch

	def __bool__(self):
		return self.wasPaused


class SpeechEngine:
	"""Owns at most one reading utterance and routes public speech notifications safely."""

	def __init__(
		self,
		listener=None,
		speech=None,
		commands=None,
		extensions=None,
		synthModule=None,
		schedule=None,
		callAfter=None,
		isMainThread=None,
		logger=None,
	):
		if speech is None or commands is None or extensions is None or synthModule is None:
			defaultSpeech, defaultCommands, defaultExtensions, defaultSynth = _loadSpeechModules()
			speech = speech if speech is not None else defaultSpeech
			commands = commands if commands is not None else defaultCommands
			extensions = extensions if extensions is not None else defaultExtensions
			synthModule = synthModule if synthModule is not None else defaultSynth
		self._speech = speech
		self._commands = commands
		self._extensions = extensions
		self._synthModule = synthModule
		self._schedule = schedule or _defaultSchedule
		self._callAfter = callAfter or _defaultCallAfter
		self._isMainThread = isMainThread or (
			lambda: threading.current_thread() is threading.main_thread()
		)
		self._logger = logger
		self._listener = listener
		self._registered = []
		self._expectOwnSpeech = 0
		self._expectOwnPause = 0
		self._announcementDepth = 0
		self._modalDialogDepth = 0
		self._externalSpeechEpoch = 0
		self._suppressSpeechCanceled = 0
		self._suppressPauseNotifications = 0
		self._ownsUtterance = False
		self._ownsPause = False
		self._activeToken = None
		self._activeSynth = None
		self._activeWordCount = 0
		self._lastBoundary = None

	@property
	def ownsUtterance(self):
		return self._ownsUtterance

	@property
	def ownsPause(self):
		return self._ownsPause

	@property
	def activeToken(self):
		return self._activeToken

	def set_listener(self, listener):
		self._listener = listener

	def _notify(self, methodName, *args, **kwargs):
		listener = self._listener
		if listener is None:
			return
		method = getattr(listener, methodName, None)
		if not callable(method):
			return
		try:
			method(*args, **kwargs)
		except Exception:
			if self._logger is not None:
				self._logger.debug("Visual Tools: reading speech listener failed")

	def register(self):
		if self._registered or self._extensions is None or self._synthModule is None:
			return
		targets = (
			(getattr(self._extensions, "pre_speech", None), self._onPreSpeech),
			(getattr(self._extensions, "pre_speechCanceled", None), self._onPreSpeechCanceled),
			(getattr(self._extensions, "speechCanceled", None), self._onSpeechCanceled),
			(getattr(self._extensions, "post_speechPaused", None), self._onPostSpeechPaused),
			(getattr(self._synthModule, "synthChanged", None), self._onSynthChanged),
		)
		for action, handler in targets:
			if action is None or not callable(getattr(action, "register", None)):
				continue
			try:
				action.register(handler)
				self._registered.append((action, handler))
			except Exception:
				pass

	def unregister(self):
		for action, handler in self._registered:
			try:
				action.unregister(handler)
			except Exception:
				pass
		self._registered = []

	def availability(self):
		# A pause owned by reading is expected while paused and must not make explicit
		# resume report speech as unavailable. Any other pre-existing pause refuses A.
		return evaluate_speech_availability(
			self._speech,
			self._synthModule,
			ignorePause=bool(self._ownsPause),
		)

	def runOwnAnnouncement(self, callback):
		"""Run one of the add-on's own status announcements without treating it as external speech."""
		self._announcementDepth += 1
		try:
			return callback()
		finally:
			self._announcementDepth = max(0, self._announcementDepth - 1)

	def runModalDialog(self, callback):
		"""Run a modal NVDA dialog; its own focus/speech announcements are not external speech."""
		self._modalDialogDepth += 1
		try:
			return callback()
		finally:
			self._modalDialogDepth = max(0, self._modalDialogDepth - 1)

	def captureGlobalPause(self):
		state = self._currentState()
		wasPaused = bool(state is not None and getattr(state, "isPaused", False))
		return GlobalPauseState(wasPaused, self._externalSpeechEpoch)

	def restoreGlobalPause(self, token):
		if isinstance(token, GlobalPauseState):
			wasPaused = token.wasPaused
			epoch = token.externalEpoch
		else:
			wasPaused = bool(token)
			epoch = None
		if not wasPaused:
			return False
		if epoch is not None and epoch != self._externalSpeechEpoch:
			return False
		state = self._currentState()
		if state is None or bool(getattr(state, "isPaused", False)):
			return False
		try:
			# A modal NVDA error dialog (and our own status fallback) may itself speak while
			# the pre-existing pause is temporarily cleared; those announcements are guarded
			# as dialog/own speech and do not increment the external-speech epoch. Restoring
			# the user's paused state may therefore stop that dialog announcement.
			self._speech.pauseSpeech(True)
			return True
		except Exception:
			return False

	def _currentState(self):
		try:
			return self._speech.getState()
		except Exception:
			return None

	def _buildSequence(self, token, text, words, startWordIndex, ratePercent):
		commands = self._commands
		sequence = []
		try:
			multiplier = max(0.1, min(5.0, float(ratePercent) / 100.0))
			sequence.append(commands.RateCommand(offset=0, multiplier=multiplier))
		except Exception:
			pass
		words = tuple(words or ())
		if words:
			startIndex = max(0, min(int(startWordIndex), len(words) - 1))
			if startIndex == 0:
				prefix = text[: words[0].start]
				if prefix:
					sequence.append(prefix)
			for index in range(startIndex, len(words)):
				sequence.append(
					commands.CallbackCommand(
						self._makeBoundaryCallback(token, index),
						"readingBoundary%d" % index,
					),
				)
				pieceEnd = words[index + 1].start if index + 1 < len(words) else len(text)
				piece = text[words[index].start : pieceEnd]
				if piece:
					sequence.append(piece)
		elif text:
			sequence.append(text)
		sequence.append(
			commands.CallbackCommand(self._makeCompleteCallback(token), "readingComplete"),
		)
		return sequence

	def _makeBoundaryCallback(self, token, wordIndex):
		def callback():
			self._onBoundaryCallback(token, wordIndex)

		return callback

	def _makeCompleteCallback(self, token):
		def callback():
			self._onCompleteCallback(token, "end_callback")

		return callback

	def _onBoundaryCallback(self, token, wordIndex):
		if token != self._activeToken or not self._ownsUtterance:
			return
		if not self._isMainThread():
			self._callAfter(lambda: self._onBoundaryCallback(token, wordIndex))
			return
		if self._lastBoundary is not None and self._lastBoundary[0] == token:
			if wordIndex <= self._lastBoundary[1]:
				return
		self._lastBoundary = (token, wordIndex)
		self._schedule(lambda: self._deliverBoundary(token, wordIndex))

	def _deliverBoundary(self, token, wordIndex):
		if token != self._activeToken or not self._ownsUtterance:
			return
		self._notify("on_speech_boundary", token, wordIndex)

	def _onCompleteCallback(self, token, reason):
		if token != self._activeToken:
			return
		if not self._isMainThread():
			self._callAfter(lambda: self._onCompleteCallback(token, reason))
			return
		self._schedule(lambda: self._deliverComplete(token, reason))

	def _deliverComplete(self, token, reason):
		if token != self._activeToken:
			return
		self._activeToken = None
		self._activeSynth = None
		self._activeWordCount = 0
		self._ownsUtterance = False
		self._ownsPause = False
		self._notify("on_speech_complete", token, reason)

	def speak_chunk(
		self,
		token,
		text,
		words=(),
		startWordIndex=0,
		ratePercent=100,
	):
		availability = self.availability()
		if not availability.available:
			return SpeechStartResult(False, availability.reason)
		if not isinstance(text, str) or not text:
			return SpeechStartResult(False, "empty")
		if self._activeToken is not None or self._ownsUtterance or self._ownsPause:
			self.cancel_owned()
		try:
			sequence = self._buildSequence(token, text, words, startWordIndex, ratePercent)
		except Exception:
			return SpeechStartResult(False, "error")
		self._activeToken = token
		self._activeSynth = self._synthModule.getSynth()
		self._activeWordCount = len(tuple(words or ()))
		self._lastBoundary = None
		self._ownsUtterance = True
		self._ownsPause = False
		self._expectOwnSpeech += 1
		# Deliberately replace any prior announcement (for example the expected
		# window/control focus announcement when Document Reader opens). Cancelling it
		# explicitly inside the guard prevents its speechCanceled notification (which
		# may arrive after the new utterance is queued) from being attributed to the
		# newly owned reading utterance.
		self._suppressSpeechCanceled += 1
		try:
			try:
				self._speech.cancelSpeech()
			except Exception:
				pass
			self._speech.speak(sequence)
		except Exception:
			if self._expectOwnSpeech > 0:
				self._expectOwnSpeech -= 1
			self._activeToken = None
			self._activeSynth = None
			self._activeWordCount = 0
			self._ownsUtterance = False
			self._ownsPause = False
			return SpeechStartResult(False, "error")
		finally:
			self._suppressSpeechCanceled = max(0, self._suppressSpeechCanceled - 1)
		return SpeechStartResult(True, "ok")

	def pause(self):
		if not self._ownsUtterance:
			return False, "no_utterance"
		self._expectOwnPause += 1
		try:
			self._speech.pauseSpeech(True)
		except Exception:
			if self._expectOwnPause > 0:
				self._expectOwnPause -= 1
			return False, "error"
		state = self._currentState()
		if state is not None and bool(getattr(state, "isPaused", False)):
			self._ownsPause = True
		return True, "ok"

	def resume(self):
		availability = evaluate_speech_availability(
			self._speech,
			self._synthModule,
			ignorePause=True,
		)
		if not availability.available:
			return False, availability.reason
		state = self._currentState()
		if state is not None and bool(getattr(state, "isPaused", False)):
			if not self._ownsPause:
				return False, "paused"
			self._expectOwnPause += 1
			try:
				self._speech.pauseSpeech(False)
			except Exception:
				if self._expectOwnPause > 0:
					self._expectOwnPause -= 1
				return False, "error"
			self._ownsPause = False
			state = self._currentState()
			if state is not None and bool(getattr(state, "isPaused", False)):
				return False, "paused"
		if not self._ownsUtterance:
			return False, "no_utterance"
		return True, "ok"

	def _releaseOwnedPause(self):
		"""Clear a global pause this engine owns without notifying the controller."""
		if not self._ownsPause:
			return
		self._ownsPause = False
		self._expectOwnPause += 1
		self._suppressPauseNotifications += 1
		try:
			self._speech.pauseSpeech(False)
		except Exception:
			if self._expectOwnPause > 0:
				self._expectOwnPause -= 1
		finally:
			self._suppressPauseNotifications = max(0, self._suppressPauseNotifications - 1)
			self._expectOwnPause = 0

	def cancel_owned(self):
		if not self._ownsUtterance and not self._ownsPause:
			return False
		self._activeToken = None
		self._activeSynth = None
		self._activeWordCount = 0
		self._ownsUtterance = False
		self._releaseOwnedPause()
		self._expectOwnPause = 0
		self._suppressSpeechCanceled += 1
		try:
			self._speech.cancelSpeech()
		except Exception:
			pass
		finally:
			self._suppressSpeechCanceled = max(0, self._suppressSpeechCanceled - 1)
		return True

	def _yieldOwnedForExternal(self):
		if not self._ownsUtterance:
			return False
		self._activeToken = None
		self._activeSynth = None
		self._activeWordCount = 0
		self._ownsUtterance = False
		self._releaseOwnedPause()
		self._expectOwnPause = 0
		self._suppressSpeechCanceled += 1
		try:
			self._speech.cancelSpeech()
		except Exception:
			pass
		finally:
			self._suppressSpeechCanceled = max(0, self._suppressSpeechCanceled - 1)
		return True

	# --- public notification handlers -----------------------------------------------------

	def _onPreSpeech(self, speechSequence=None, **kwargs):
		if self._modalDialogDepth > 0 or self._announcementDepth > 0:
			# Modal NVDA dialog announcements or one of our own status announcements; not external.
			return
		if self._expectOwnSpeech > 0:
			self._expectOwnSpeech -= 1
			return
		self._externalSpeechEpoch += 1
		self._yieldOwnedForExternal()
		self._notify("on_external_speech")

	def _onPreSpeechCanceled(self, **kwargs):
		return

	def _onSpeechCanceled(self, **kwargs):
		if self._suppressSpeechCanceled > 0:
			return
		if self._modalDialogDepth == 0:
			# A modal dialog's own speech may cancel the pre-existing pause as part of
			# displaying the dialog; that is not an external announcement takeover.
			self._externalSpeechEpoch += 1
		wasOwned = self._ownsUtterance or self._ownsPause
		self._activeToken = None
		self._activeSynth = None
		self._activeWordCount = 0
		self._ownsUtterance = False
		self._ownsPause = False
		self._expectOwnPause = 0
		self._notify("on_speech_canceled", wasOwned)

	def _onPostSpeechPaused(self, switch=None, **kwargs):
		switch = bool(switch)
		owned = False
		if self._expectOwnPause > 0:
			self._expectOwnPause -= 1
			owned = True
			self._ownsPause = switch
		else:
			self._ownsPause = False
		if self._suppressPauseNotifications > 0:
			self._ownsPause = False
			return
		self._notify("on_speech_paused", switch, owned)

	def _onSynthChanged(self, synth=None, audioOutputDevice=None, isFallback=False, **kwargs):
		if not self._isMainThread():
			self._callAfter(lambda: self._handleSynthChanged(synth))
			return
		self._handleSynthChanged(synth)

	def _handleSynthChanged(self, synth=None):
		if self._activeToken is not None or self._ownsUtterance or self._ownsPause:
			self._activeToken = None
			self._activeSynth = None
			self._activeWordCount = 0
			self._lastBoundary = None
			self._ownsUtterance = False
			self._ownsPause = False
			self._expectOwnPause = 0
		self._notify("on_synth_changed")
