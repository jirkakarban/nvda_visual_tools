# SPDX-License-Identifier: GPL-2.0-or-later
"""Asynchronous M6-T3 speech compatibility probes. Never bundled with the add-on."""

import threading
import time

import speech
import speech.commands as speechCommands
import speech.extensions as speechExtensions
import synthDriverHandler
import wx

from logHandler import log


def _isMainThread():
	return threading.current_thread() is threading.main_thread()


def _errorType(exc):
	return type(exc).__name__


def _stateSummary(api=None):
	result = {}
	try:
		state = speech.getState()
		mode = getattr(state, "speechMode", None)
		result["speechMode"] = getattr(mode, "name", str(mode))
		result["speechModeValue"] = int(mode) if mode is not None else None
		result["isPaused"] = bool(getattr(state, "isPaused", False))
		result["beenCanceled"] = bool(getattr(state, "beenCanceled", True))
	except Exception as exc:
		result["stateErrorType"] = _errorType(exc)
	try:
		result["isSpeaking"] = bool(speech.isSpeaking())
	except Exception as exc:
		result["isSpeakingErrorType"] = _errorType(exc)
	return result


class SpeechProbe:
	def __init__(self, scenario, doneCallback):
		self.scenario = scenario
		self._done = doneCallback
		self._start = time.monotonic()
		self._finished = False
		self._recording = True
		self._events = []
		self._eventCounts = {}
		self._callbacks = []
		self._timers = []
		self._handlers = []
		self._expectExternal = False
		self._readingOwned = False
		self._externalPreSpeechSeen = False
		self._results = {}
		self._checks = {}
		self.result = {
			"scenario": scenario,
			"environment": {},
			"checks": self._checks,
		}
		try:
			import versionInfo

			self.result["environment"]["nvdaVersion"] = getattr(versionInfo, "version", None)
		except Exception:
			pass

	def start(self):
		self._registerEvents()
		synth = synthDriverHandler.getSynth()
		self.result["synth"] = self._synthSummary(synth)
		self._idleChecks = 0
		try:
			speech.cancelSpeech()
		except Exception:
			pass
		self._later(200, self._beginAfterIdle)

	def _beginAfterIdle(self):
		if self._finished:
			return
		try:
			speaking = speech.isSpeaking()
		except Exception:
			speaking = False
		if speaking and self._idleChecks < 10:
			self._idleChecks += 1
			self._later(100, self._beginAfterIdle)
			return
		self._events = []
		self._eventCounts = {}
		self._callbacks = []
		self.result["waitedForIdleMs"] = self._elapsedMs()
		self.result["initialState"] = _stateSummary()
		if self.scenario == "speech-modes":
			self._startModes()
		elif self.scenario == "speech-pause":
			self._startPause()
		elif self.scenario == "speech-cancel":
			self._startCancel()
		elif self.scenario == "speech-external":
			self._startExternal()
		elif self.scenario == "speech-rate":
			self._startRate()
		elif self.scenario == "speech-synth-change":
			self._startSynthChange()
		elif self.scenario == "speech-input":
			self._startInput()
		else:
			self._startBasic()

	def cancel(self):
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		self._unregisterEvents()

	def _elapsedMs(self):
		return round((time.monotonic() - self._start) * 1000, 1)

	def _later(self, milliseconds, callback):
		timer = wx.CallLater(milliseconds, self._timed, callback)
		self._timers.append(timer)
		return timer

	def _timed(self, callback):
		if self._finished:
			return
		try:
			callback()
		except Exception as exc:
			self.result["errorType"] = _errorType(exc)
			self._finish()

	def _registerEvents(self):
		targets = (
			(speechExtensions.pre_speech, self._onPreSpeech),
			(speechExtensions.pre_speechQueued, self._onPreSpeechQueued),
			(speechExtensions.pre_speechCanceled, self._onPreSpeechCanceled),
			(speechExtensions.speechCanceled, self._onSpeechCanceled),
			(speechExtensions.post_speechPaused, self._onPostSpeechPaused),
			(synthDriverHandler.synthIndexReached, self._onSynthIndexReached),
			(synthDriverHandler.synthDoneSpeaking, self._onSynthDoneSpeaking),
			(synthDriverHandler.synthChanged, self._onSynthChanged),
		)
		for action, handler in targets:
			try:
				action.register(handler)
				self._handlers.append((action, handler))
			except Exception as exc:
				self.result.setdefault("handlerRegisterErrors", {})[
					getattr(action, "__name__", type(action).__name__)
				] = _errorType(exc)

	def _unregisterEvents(self):
		for action, handler in self._handlers:
			try:
				action.unregister(handler)
			except Exception:
				pass
		self._handlers = []

	def _recordEvent(self, name, **extra):
		if not self._recording:
			return
		entry = {
			"name": name,
			"mainThread": _isMainThread(),
			"elapsedMs": self._elapsedMs(),
		}
		entry.update(extra)
		if len(self._events) < 300:
			self._events.append(entry)
		self._eventCounts[name] = self._eventCounts.get(name, 0) + 1

	def _sequenceSummary(self, speechSequence):
		items = list(speechSequence or [])
		return {
			"textItemCount": sum(1 for item in items if isinstance(item, str)),
			"commandTypeNames": sorted(
				{type(item).__name__ for item in items if not isinstance(item, str)},
			),
		}

	def _onPreSpeech(self, speechSequence=None, symbolLevel=None, priority=None):
		external = bool(self._expectExternal)
		extra = self._sequenceSummary(speechSequence)
		extra["external"] = external
		self._recordEvent("pre_speech", **extra)
		if external:
			self._expectExternal = False
			self._externalPreSpeechSeen = True
			if self._readingOwned:
				self._readingOwned = False
				self._recordEvent("yieldInPreSpeech")
				try:
					speech.cancelSpeech()
					self._recordEvent("yieldCancelReturned")
				except Exception as exc:
					self._recordEvent("yieldCancelError", errorType=_errorType(exc))

	def _onPreSpeechQueued(self, speechSequence=None, priority=None):
		extra = self._sequenceSummary(speechSequence)
		extra["priorityType"] = type(priority).__name__
		self._recordEvent("pre_speechQueued", **extra)

	def _onPreSpeechCanceled(self):
		self._recordEvent("pre_speechCanceled")

	def _onSpeechCanceled(self):
		self._recordEvent("speechCanceled")

	def _onPostSpeechPaused(self, switch=None):
		self._recordEvent("post_speechPaused", switch=bool(switch))

	def _onSynthIndexReached(self, synth=None, index=None):
		self._recordEvent(
			"synthIndexReached",
			synthCurrent=synth == synthDriverHandler.getSynth(),
			index=index if isinstance(index, int) else None,
		)

	def _onSynthDoneSpeaking(self, synth=None):
		self._recordEvent(
			"synthDoneSpeaking",
			synthCurrent=synth == synthDriverHandler.getSynth(),
		)

	def _onSynthChanged(self, synth=None, audioOutputDevice=None, isFallback=False):
		self._recordEvent(
			"synthChanged",
			synthName=getattr(synth, "name", None),
			isFallback=bool(isFallback),
		)

	def _makeCallback(self, label):
		def callback():
			entry = {
				"label": label,
				"mainThread": _isMainThread(),
				"elapsedMs": self._elapsedMs(),
			}
			if entry["mainThread"]:
				entry["state"] = _stateSummary()
			self._callbacks.append(entry)
			self._onCallback(label)

		return callback

	def _synthSummary(self, synth):
		if synth is None:
			return {"available": False}
		result = {
			"available": True,
			"name": getattr(synth, "name", None),
			"className": type(synth).__name__,
			"hasSpeak": callable(getattr(synth, "speak", None)),
			"hasCancel": callable(getattr(synth, "cancel", None)),
			"hasPause": callable(getattr(synth, "pause", None)),
		}
		try:
			commands = getattr(synth, "supportedCommands", ()) or ()
			result["supportedCommands"] = sorted(
				{getattr(command, "__name__", type(command).__name__) for command in commands},
			)
		except Exception as exc:
			result["supportedCommandsErrorType"] = _errorType(exc)
		try:
			notifications = getattr(synth, "supportedNotifications", ()) or ()
			result["supportsIndexReached"] = synthDriverHandler.synthIndexReached in notifications
			result["supportsDoneSpeaking"] = synthDriverHandler.synthDoneSpeaking in notifications
		except Exception as exc:
			result["supportedNotificationsErrorType"] = _errorType(exc)
		return result

	def _eventSummary(self):
		return {
			"counts": dict(self._eventCounts),
			"events": list(self._events),
		}

	def _finish(self):
		if self._finished:
			return
		self._finished = True
		self._recording = False
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		self.result["callbacks"] = list(self._callbacks)
		summary = self._eventSummary()
		self.result["events"] = summary["events"]
		self.result["eventCounts"] = summary["counts"]
		self.result["finalStateBeforeCleanup"] = _stateSummary()
		self._unregisterEvents()
		try:
			speech.cancelSpeech()
		except Exception:
			pass
		self.result["ok"] = True
		self._done(self.result)

	# --- basic per-synth scenario -----------------------------------------------------------

	def _startBasic(self):
		synth = synthDriverHandler.getSynth()
		synthName = getattr(synth, "name", None)
		mid = self._makeCallback("mid")
		end = self._makeCallback("end")
		sequence = [
			"Visual Tools reading probe sentence one.",
			speechCommands.CallbackCommand(mid, "vtReadingMid"),
			"Second synthetic probe sentence for completion.",
			speechCommands.CallbackCommand(end, "vtReadingEnd"),
		]
		try:
			speech.speak(sequence)
			self._results["speakReturned"] = True
		except Exception as exc:
			self._results["speakReturned"] = False
			self._results["speakErrorType"] = _errorType(exc)
		self.resultsAfterSpeak = _stateSummary()
		self.result["stateAfterSpeak"] = self.resultsAfterSpeak
		if synthName == "silence":
			self._later(1200, self._finishBasic)
		else:
			self._later(6500, self._finishBasic)

	def _finishBasic(self):
		if self._finished:
			return
		labels = [callback["label"] for callback in self._callbacks]
		self._checks.update(
			{
				"callbackLabels": labels,
				"expectedCallbacksObserved": "mid" in labels and "end" in labels,
				"allCallbacksMainThread": all(callback["mainThread"] for callback in self._callbacks) if self._callbacks else False,
				"preSpeechObserved": self._eventCounts.get("pre_speech", 0) > 0,
				"preSpeechQueuedObserved": self._eventCounts.get("pre_speechQueued", 0) > 0,
				"speechCanceledCount": self._eventCounts.get("speechCanceled", 0),
				"postSpeechPausedCount": self._eventCounts.get("post_speechPaused", 0),
				"synthIndexReachedCount": self._eventCounts.get("synthIndexReached", 0),
				"synthDoneSpeakingCount": self._eventCounts.get("synthDoneSpeaking", 0),
				"synthDoneSpeakingMainThread": [
					event["mainThread"]
					for event in self._events
					if event["name"] == "synthDoneSpeaking"
				],
			},
		)
		self._finish()

	# --- speech modes scenario -------------------------------------------------------------

	def _startModes(self):
		self._modeResults = {}
		self._modeQueue = ["talk", "beeps", "off", "onDemand"]
		self.result["modes"] = self._modeResults
		self._runNextMode()

	def _runNextMode(self):
		if not self._modeQueue:
			try:
				speech.setSpeechMode(speech.SpeechMode.talk)
			except Exception:
				pass
			self._checks["finalSpeechMode"] = _stateSummary().get("speechMode")
			self._finish()
			return
		modeName = self._modeQueue.pop(0)
		mode = getattr(speech.SpeechMode, modeName)
		beforeEvents = dict(self._eventCounts)
		entry = {}
		self._modeResults[modeName] = entry
		try:
			speech.setSpeechMode(mode)
			entry["stateAfterSetMode"] = _stateSummary()
		except Exception as exc:
			entry["errorType"] = _errorType(exc)
			self._later(50, self._runNextMode)
			return
		marker = "mode-" + modeName
		callback = self._makeCallback(marker)
		try:
			speech.speak(
				[
					"Short mode probe.",
					speechCommands.CallbackCommand(callback, "vtModeProbe"),
				],
			)
			entry["speakReturned"] = True
		except Exception as exc:
			entry["speakReturned"] = False
			entry["speakErrorType"] = _errorType(exc)
		self._modeEntry = entry
		self._modeMarker = marker
		self._modeBeforeEvents = beforeEvents
		waitMs = 2200 if modeName == "talk" else 500
		self._later(waitMs, self._finishMode)

	def _finishMode(self):
		entry = self._modeEntry
		marker = self._modeMarker
		entry["callbackObserved"] = any(callback["label"] == marker for callback in self._callbacks)
		entry["stateAfterWait"] = _stateSummary()
		entry["eventDelta"] = {
			key: self._eventCounts.get(key, 0) - self._modeBeforeEvents.get(key, 0)
			for key in set(self._eventCounts) | set(self._modeBeforeEvents)
			if self._eventCounts.get(key, 0) - self._modeBeforeEvents.get(key, 0)
		}
		if entry["callbackObserved"]:
			self._later(350, self._runNextMode)
		else:
			self._later(50, self._runNextMode)

	# --- pause scenario --------------------------------------------------------------------

	def _startPause(self):
		self.result["stateBeforePause"] = _stateSummary()
		try:
			speech.pauseSpeech(True)
			self.result["pauseReturned"] = True
		except Exception as exc:
			self.result["pauseReturned"] = False
			self.result["pauseErrorType"] = _errorType(exc)
		self.result["stateAfterPause"] = _stateSummary()
		self._later(150, self._speakWhilePaused)

	def _speakWhilePaused(self):
		callback = self._makeCallback("paused-speak")
		try:
			speech.speak(
				[
					"Short paused probe.",
					speechCommands.CallbackCommand(callback, "vtPausedProbe"),
				],
			)
			self.result["speakWhilePausedReturned"] = True
		except Exception as exc:
			self.result["speakWhilePausedReturned"] = False
			self.result["speakWhilePausedErrorType"] = _errorType(exc)
		self.result["stateAfterSpeakWhilePaused"] = _stateSummary()
		self._later(1400, self._finishPause)

	def _finishPause(self):
		labels = [callback["label"] for callback in self._callbacks]
		self._checks.update(
			{
				"pausedBeforeSpeak": self.result.get("stateAfterPause", {}).get("isPaused") is True,
				"postPausedEventCount": self._eventCounts.get("post_speechPaused", 0),
				"speakClearedPause": self.result.get("stateAfterSpeakWhilePaused", {}).get("isPaused") is False,
				"callbackObservedAfterSpeakWhilePaused": "paused-speak" in labels,
				"callbackLabels": labels,
			},
		)
		if self.result.get("finalStateBeforeCleanup") is None:
			self.result["finalStateBeforeCleanup"] = _stateSummary()
		self._finish()

	# --- cancel scenario -------------------------------------------------------------------

	def _startCancel(self):
		callbackOne = self._makeCallback("cancel-mid")
		callbackTwo = self._makeCallback("cancel-end")
		sequence = [
			"Visual Tools cancellation probe sentence one with several words.",
			speechCommands.CallbackCommand(callbackOne, "vtCancelMid"),
			"Visual Tools cancellation probe sentence two with several more words.",
			speechCommands.CallbackCommand(callbackTwo, "vtCancelEnd"),
		]
		speech.speak(sequence)
		self.result["stateAfterSpeak"] = _stateSummary()
		self._later(50, self._doCancel)

	def _doCancel(self):
		self.result["stateBeforeCancel"] = _stateSummary()
		self.result["cancelElapsedMs"] = self._elapsedMs()
		try:
			speech.cancelSpeech()
			self.result["cancelReturned"] = True
		except Exception as exc:
			self.result["cancelReturned"] = False
			self.result["cancelErrorType"] = _errorType(exc)
		self.result["stateAfterCancel"] = _stateSummary()
		self._later(1200, self._finishCancel)

	def _finishCancel(self):
		cancelMs = self.result.get("cancelElapsedMs", 0)
		afterCancel = [
			callback for callback in self._callbacks if callback["elapsedMs"] > cancelMs
		]
		self._checks.update(
			{
				"speechCanceledCount": self._eventCounts.get("speechCanceled", 0),
				"preSpeechCanceledCount": self._eventCounts.get("pre_speechCanceled", 0),
				"callbacksAfterCancel": len(afterCancel),
				"callbackLabels": [callback["label"] for callback in self._callbacks],
				"stateAfterCancel": self.result.get("stateAfterCancel", {}),
			},
		)
		self._finish()

	# --- external speech handoff scenario --------------------------------------------------

	def _startExternal(self):
		readingCallback = self._makeCallback("reading-mid")
		self._readingOwned = True
		speech.speak(
			[
				"Visual Tools external handoff reading probe sentence one with enough words.",
				speechCommands.CallbackCommand(readingCallback, "vtReadingMid"),
				"Visual Tools external handoff reading probe sentence two with enough words.",
			],
		)
		self.result["stateAfterReadingSpeak"] = _stateSummary()
		self._later(80, self._speakExternal)

	def _speakExternal(self):
		self._expectExternal = True
		self.result["externalRequestedMs"] = self._elapsedMs()
		externalCallback = self._makeCallback("external-end")
		try:
			speech.speak(
				[
					"External probe announcement.",
					speechCommands.CallbackCommand(externalCallback, "vtExternalEnd"),
				],
			)
			self.result["externalSpeakReturned"] = True
		except Exception as exc:
			self.result["externalSpeakReturned"] = False
			self.result["externalSpeakErrorType"] = _errorType(exc)
		self.result["stateAfterExternalSpeak"] = _stateSummary()
		self._later(2500, self._finishExternal)

	def _finishExternal(self):
		events = self._events
		externalIndex = next(
			(index for index, event in enumerate(events) if event.get("external") is True),
			None,
		)
		cancelIndex = None
		if externalIndex is not None:
			cancelIndex = next(
				(
					index
					for index, event in enumerate(events)
					if index > externalIndex
					and event["name"] in ("pre_speechCanceled", "speechCanceled")
				),
				None,
			)
		queuedIndex = None
		if cancelIndex is not None:
			queuedIndex = next(
				(
					index
					for index, event in enumerate(events)
					if index > cancelIndex and event["name"] == "pre_speechQueued"
				),
				None,
			)
		externalCallbacks = [
			callback for callback in self._callbacks if callback["label"] == "external-end"
		]
		readingCallbacks = [
			callback for callback in self._callbacks if callback["label"] == "reading-mid"
		]
		self._checks.update(
			{
				"externalPreSpeechSeen": self._externalPreSpeechSeen,
				"yieldInPreSpeech": any(event["name"] == "yieldInPreSpeech" for event in events),
				"externalCancelBeforeQueued": (
					externalIndex is not None
					and cancelIndex is not None
					and queuedIndex is not None
					and externalIndex < cancelIndex < queuedIndex
				),
				"speechCanceledCount": self._eventCounts.get("speechCanceled", 0),
				"externalCallbackObserved": bool(externalCallbacks),
				"externalCallbackMainThread": (
					all(callback["mainThread"] for callback in externalCallbacks)
					if externalCallbacks
					else False
				),
				"readingCallbackObserved": bool(readingCallbacks),
				"callbackLabels": [callback["label"] for callback in self._callbacks],
			},
		)
		self._finish()

	# --- rate scenario ---------------------------------------------------------------------

	def _startRate(self):
		synth = synthDriverHandler.getSynth()
		self.result["rateBefore"] = getattr(synth, "rate", None)
		callback = self._makeCallback("rate-end")
		try:
			speech.speak(
				[
					speechCommands.RateCommand(offset=0, multiplier=1.5),
					"Rate probe sentence.",
					speechCommands.CallbackCommand(callback, "vtRateEnd"),
				],
			)
			self.result["rateSpeakReturned"] = True
		except Exception as exc:
			self.result["rateSpeakReturned"] = False
			self.result["rateErrorType"] = _errorType(exc)
		self._later(2200, self._finishRate)

	def _onCallback(self, label):
		if label == "rate-end" and self.scenario == "speech-rate":
			self._later(200, self._finishRate)
			return
		if label == "external-end" and self.scenario == "speech-external":
			self._later(250, self._finishExternal)
			return
		if label == "paused-speak" and self.scenario == "speech-pause":
			self._later(100, self._finishPause)
			return
		if self.scenario in (
			"speech-espeak",
			"speech-oneCore",
			"speech-sapi5",
			"speech-silence",
		):
			labels = {callback["label"] for callback in self._callbacks}
			if "mid" in labels and "end" in labels:
				self._later(350, self._finishBasic)

	def _finishRate(self):
		if self._finished:
			return
		synth = synthDriverHandler.getSynth()
		self.result["rateAfter"] = getattr(synth, "rate", None)
		self._checks.update(
			{
				"rateUnchanged": self.result.get("rateBefore") == self.result.get("rateAfter"),
				"callbackLabels": [callback["label"] for callback in self._callbacks],
				"callbackObserved": any(callback["label"] == "rate-end" for callback in self._callbacks),
				"callbackMainThread": all(callback["mainThread"] for callback in self._callbacks),
			},
		)
		self._finish()

	# --- synth change scenario -------------------------------------------------------------

	def _startSynthChange(self):
		self.result["synthBefore"] = getattr(synthDriverHandler.getSynth(), "name", None)
		callback = self._makeCallback("old-synth-mid")
		try:
			speech.speak(
				[
					"Synth change probe sentence one with several words.",
					speechCommands.CallbackCommand(callback, "vtOldSynth"),
					"Synth change probe sentence two with several words.",
				],
			)
			self.result["speakReturned"] = True
		except Exception as exc:
			self.result["speakReturned"] = False
			self.result["speakErrorType"] = _errorType(exc)
		self._later(80, self._changeSynth)

	def _changeSynth(self):
		self.result["changeRequestedMs"] = self._elapsedMs()
		try:
			self.result["setSynthReturned"] = bool(synthDriverHandler.setSynth("oneCore"))
		except Exception as exc:
			self.result["setSynthReturned"] = False
			self.result["setSynthErrorType"] = _errorType(exc)
		self.result["synthAfter"] = getattr(synthDriverHandler.getSynth(), "name", None)
		self.result["stateAfterSynthChange"] = _stateSummary()
		self._later(1200, self._finishSynthChange)

	def _finishSynthChange(self):
		self._checks.update(
			{
				"synthChangedCount": self._eventCounts.get("synthChanged", 0),
				"synthChangedEvents": [
					event for event in self._events if event["name"] == "synthChanged"
				],
				"synthBefore": self.result.get("synthBefore"),
				"synthAfter": self.result.get("synthAfter"),
				"setSynthReturned": self.result.get("setSynthReturned"),
				"callbacks": self._callbacks,
			},
		)
		original = self.result.get("synthBefore")
		if original and original != "oneCore":
			try:
				synthDriverHandler.setSynth(original)
			except Exception:
				pass
		self._finish()

	# --- input gesture scenario ------------------------------------------------------------

	def _startInput(self):
		callback = self._makeCallback("input-mid")
		speech.speak(
			[
				"Visual Tools input gesture probe sentence one with several words.",
				speechCommands.CallbackCommand(callback, "vtInputMid"),
				"Visual Tools input gesture probe sentence two with several words.",
			],
		)
		self.result["stateAfterSpeak"] = _stateSummary()
		self._later(100, self._inputShiftPause)

	def _executeKeyGesture(self, keyName):
		import inputCore
		import keyboardHandler

		gesture = keyboardHandler.KeyboardInputGesture.fromName(keyName)
		effect = getattr(gesture, "speechEffectWhenExecuted", None)
		try:
			inputCore.manager.executeGesture(gesture)
			executed = True
			errorType = None
		except Exception as exc:
			executed = False
			errorType = _errorType(exc)
		return {
			"effect": effect,
			"executed": executed,
			"errorType": errorType,
			"dispatched": executed
			or (errorType == "NoInputGestureAction" and effect in ("pause", "resume", "cancel")),
		}

	def _inputShiftPause(self):
		self.result["shiftPauseGesture"] = self._executeKeyGesture("shift")
		self._later(250, self._afterShiftPause)

	def _afterShiftPause(self):
		self.result["stateAfterShiftPause"] = _stateSummary()
		self.result["shiftResumeGesture"] = self._executeKeyGesture("shift")
		self._later(250, self._afterShiftResume)

	def _afterShiftResume(self):
		self.result["stateAfterShiftResume"] = _stateSummary()
		self.result["controlGesture"] = self._executeKeyGesture("control")
		self._later(350, self._finishInput)

	def _finishInput(self):
		self.result["stateAfterControl"] = _stateSummary()
		self._later(250, self._completeInputChecks)

	def _completeInputChecks(self):
		if self._finished:
			return
		self._checks.update(
			{
				"shiftPause": self.result.get("shiftPauseGesture", {}),
				"shiftPauseState": self.result.get("stateAfterShiftPause", {}),
				"shiftResume": self.result.get("shiftResumeGesture", {}),
				"shiftResumeState": self.result.get("stateAfterShiftResume", {}),
				"control": self.result.get("controlGesture", {}),
				"controlState": self.result.get("stateAfterControl", {}),
				"speechCanceledCount": self._eventCounts.get("speechCanceled", 0),
				"postSpeechPausedEvents": [
					event for event in self._events if event["name"] == "post_speechPaused"
				],
			},
		)
		self._finish()
