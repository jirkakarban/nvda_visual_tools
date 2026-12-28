# SPDX-License-Identifier: GPL-2.0-or-later
"""Test-only NVDA global plugin for M7 Read from Here live verification. Never bundled."""

import ctypes
import ctypes.wintypes
import importlib
import json
import os
import time
import traceback

import api
import config
import controlTypes
import globalPluginHandler
import speech
import textInfos
import wx
from logHandler import log


def _errorSummary(exc):
	try:
		if isinstance(exc, AssertionError):
			return "AssertionError: " + str(exc)
		tb = traceback.extract_tb(exc.__traceback__)
		if tb:
			last = tb[-1]
			return f"{type(exc).__name__} at {os.path.basename(last.filename)}:{last.lineno}"
		return type(exc).__name__
	except Exception:
		return "unknown_error"


def _processMemoryMB():
	try:
		class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
			_fields_ = [
				("cb", ctypes.wintypes.DWORD),
				("PageFaultCount", ctypes.wintypes.DWORD),
				("PeakWorkingSetSize", ctypes.c_size_t),
				("WorkingSetSize", ctypes.c_size_t),
				("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
				("QuotaPagedPoolUsage", ctypes.c_size_t),
				("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
				("QuotaNonPagedPoolUsage", ctypes.c_size_t),
				("PagefileUsage", ctypes.c_size_t),
				("PeakPagefileUsage", ctypes.c_size_t),
			]

		counters = PROCESS_MEMORY_COUNTERS()
		counters.cb = ctypes.sizeof(counters)
		kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
		function = getattr(kernel32, "K32GetProcessMemoryInfo", None)
		if function is None:
			psapi = ctypes.WinDLL("psapi", use_last_error=True)
			function = psapi.GetProcessMemoryInfo
		function.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.wintypes.DWORD]
		function.restype = ctypes.wintypes.BOOL
		kernel32.GetCurrentProcess.restype = ctypes.c_void_p
		ok = function(
			kernel32.GetCurrentProcess(),
			ctypes.byref(counters),
			counters.cb,
		)
		if not ok:
			return {"errorType": "GetProcessMemoryInfoFailed"}
		return {
			"workingSetMB": round(counters.WorkingSetSize / (1024 * 1024), 2),
			"privateUsageMB": round(counters.PagefileUsage / (1024 * 1024), 2),
			"peakWorkingSetMB": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
		}
	except Exception as exc:
		return {"errorType": type(exc).__name__}


class _Wait:
	def __init__(self, name, predicate, timeout=5.0, interval=0.05):
		self.name = name
		self.predicate = predicate
		self.timeout = float(timeout)
		self.interval = int(max(10, interval * 1000))


class _Delay:
	def __init__(self, milliseconds):
		self.milliseconds = int(milliseconds)


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._finished = False
		self._timers = []
		self._gen = None
		self._result = {}
		# The probe is staged at <config>/addons/vtReadingM7Probe/globalPlugins/vtReadingM7Probe.py.
		self._configDir = os.path.dirname(
			os.path.dirname(
				os.path.dirname(
					os.path.dirname(os.path.abspath(__file__)),
				),
			),
		)
		self._scenario = self._readTextFile(os.path.join(self._configDir, "m7-scenario.txt")).strip()
		self._outPath = os.path.join(self._configDir, "m7-result.json")
		self._fixtureReady = os.path.join(self._configDir, "fixture-ready.txt")
		self._fixtureHandle = None
		self._dialogSeen = False
		self._checks = {}
		self._metrics = {}
		wx.CallLater(2200, self._start)

	def _readTextFile(self, path):
		try:
			with open(path, encoding="utf-8") as stream:
				return stream.read()
		except Exception:
			return ""

	def _start(self):
		if self._finished:
			return
		self._result = {
			"scenario": self._scenario,
			"ok": False,
			"errors": [],
			"checks": self._checks,
			"metrics": self._metrics,
		}
		try:
			import versionInfo

			self._result["environment"] = {
				"nvdaVersion": getattr(versionInfo, "version", None),
			}
		except Exception:
			self._result["environment"] = {}
		methodName = {
			"espeak": "synth_smoke",
			"sapi5": "synth_smoke",
		}.get(self._scenario, self._scenario.replace("-", "_"))
		handler = getattr(self, f"_scenario_{methodName}", None)
		if not callable(handler):
			self._fail(f"unknown scenario: {self._scenario}")
			return
		self._gen = handler()
		timeoutSeconds = 60.0
		if self._scenario == "soak":
			timeoutSeconds = self._soakSeconds() + 120.0
		self._schedule(int(timeoutSeconds * 1000), self._overallTimeout)
		self._schedule(10, self._advance)

	def _soakSeconds(self):
		try:
			return max(
				5,
				int(
					self._readTextFile(
						os.path.join(self._configDir, "m7-soak-seconds.txt"),
					).strip()
					or "1800",
				),
			)
		except ValueError:
			return 1800

	def _overallTimeout(self):
		if not self._finished:
			self._fail("overall scenario timeout")

	def _schedule(self, milliseconds, callback):
		if self._finished:
			return None

		def wrapped():
			if self._finished:
				return
			try:
				callback()
			except Exception as exc:
				self._fail(exc)

		try:
			timer = wx.CallLater(max(0, int(milliseconds)), wrapped)
		except Exception:
			return None
		self._timers.append(timer)
		return timer

	def _stopTimers(self):
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		self._timers = []

	def _advance(self):
		if self._finished:
			return
		if self._gen is None:
			self._finish()
			return
		try:
			item = next(self._gen)
		except StopIteration:
			self._gen = None
			self._finish()
			return
		except Exception as exc:
			self._fail(exc)
			return
		if item is None:
			self._schedule(10, self._advance)
		elif isinstance(item, _Delay):
			self._schedule(item.milliseconds, self._advance)
		elif isinstance(item, _Wait):
			self._waitItem(item)
		else:
			self._fail("internal invalid generator item")

	def _waitItem(self, item):
		deadline = time.monotonic() + item.timeout

		def poll():
			if self._finished:
				return
			try:
				ok = bool(item.predicate())
			except Exception:
				ok = False
			if ok:
				self._schedule(1, self._advance)
				return
			if time.monotonic() >= deadline:
				self._fail(f"timeout waiting for: {item.name}")
				return
			self._schedule(item.interval, poll)

		self._schedule(item.interval, poll)

	def _fail(self, error):
		if self._finished:
			return
		if isinstance(error, Exception):
			message = _errorSummary(error)
		else:
			message = str(error)
		self._result.setdefault("errors", []).append(message)
		try:
			controller = self._controller()
			if controller is not None:
				diag = controller.diagnostics()
				self._result["diagnostics"] = {
					key: diag.get(key)
					for key in (
						"state",
						"mode",
						"speechAvailable",
						"speechReason",
						"pausedReason",
						"errorId",
						"wordIndex",
						"chunkIndex",
						"counts",
					)
				}
		except Exception:
			pass
		if self._gen is not None:
			try:
				self._gen.close()
			except Exception:
				pass
			self._gen = None
		self._finish(ok=False)

	def _finish(self, ok=None):
		if self._finished:
			return
		self._finished = True
		self._stopTimers()
		if self._result:
			if ok is None:
				ok = not self._result.get("errors")
			self._result["ok"] = bool(ok and not self._result.get("errors"))
			self._result["checks"] = self._checks
			self._result["metrics"] = self._metrics
			try:
				if self._outPath:
					os.makedirs(os.path.dirname(self._outPath), exist_ok=True)
					with open(self._outPath, "w", encoding="utf-8") as stream:
						json.dump(self._result, stream, ensure_ascii=False, indent=1)
			except Exception:
				log.error("vtReadingM7Probe: could not write result file")
			try:
				errors = len(self._result.get("errors", []))
				log.info(
					"M7PROBE|scenario=%s status=%s errors=%d"
					% (self._scenario, "complete" if self._result["ok"] else "failed", errors),
				)
			except Exception:
				pass

	# --- shared helpers ---------------------------------------------------------------------

	def _require(self, condition, name):
		if not condition:
			raise AssertionError(name)

	def _check(self, name, condition):
		self._checks[name] = bool(condition)
		if not condition:
			raise AssertionError(name)

	def _metric(self, name, value):
		if isinstance(value, (bool, int, float)) or value is None:
			self._metrics[name] = value
		elif isinstance(value, dict):
			self._metrics[name] = {
				key: val
				for key, val in value.items()
				if isinstance(val, (bool, int, float)) or val is None
			}

	def _coordinator(self):
		from globalPlugins.nvdaVisualTools import shared

		return shared.getCoordinator()

	def _controller(self):
		coordinator = self._coordinator()
		return getattr(coordinator, "reading", None)

	def _readFixtureHandle(self):
		try:
			with open(self._fixtureReady, encoding="utf-8") as stream:
				parts = stream.read().strip().split(",")
			if len(parts) >= 2:
				self._fixtureHandle = int(parts[1])
				return True
		except Exception:
			pass
		return False

	def _fixtureFocused(self):
		try:
			fg = api.getForegroundObject()
			if fg is not None:
				if getattr(fg, "windowHandle", None) == self._fixtureHandle:
					return True
				if "Visual Tools M7 text fixture" in (getattr(fg, "name", "") or ""):
					return True
			obj = api.getFocusObject()
			for _ in range(4):
				if obj is None:
					break
				if getattr(obj, "windowHandle", None) == self._fixtureHandle:
					return True
				if "Visual Tools M7 text fixture" in (getattr(obj, "name", "") or ""):
					return True
				obj = getattr(obj, "parent", None)
		except Exception:
			return False
		return False

	def _waitFixture(self):
		yield _Wait("fixture ready file", lambda: os.path.isfile(self._fixtureReady), 10.0)
		yield _Wait("fixture handle", self._readFixtureHandle, 2.0)
		yield _Wait("fixture focused", self._fixtureFocused, 12.0)
		yield _Delay(350)

	def _readingLease(self, controller):
		presenter = getattr(controller, "_presenter", None)
		if presenter is None:
			return None
		return getattr(presenter, "_lease", None)

	def _waitReadingCleanup(self, controller, coordinator, *, expectNoLeases=True, timeout=6.0):
		service = coordinator.renderService

		def cleaned():
			if controller.diagnostics()["state"] != "stopped":
				return False
			if controller._presenter is not None or controller._source is not None:
				return False
			if service is not None and service.leaseCount("reading") != 0:
				return False
			if expectNoLeases and service is not None and service.hasOutstandingLeases:
				return False
			if coordinator._suppressHighlighter:
				return False
			return True

		yield _Wait("reading cleanup", cleaned, timeout)
		yield _Delay(200)

	def _startDialogCloser(self):
		self._dialogSeen = False
		attempts = [0]

		def closeDialog():
			if self._finished:
				return
			try:
				for window in wx.GetTopLevelWindows():
					try:
						if not window.IsShown():
							continue
						title = window.GetTitle() or ""
						if "Visual Tools Reading" not in title:
							continue
						self._dialogSeen = True
						try:
							window.EndModal(wx.ID_OK)
						except Exception:
							try:
								window.Close()
							except Exception:
								pass
						return
					except Exception:
						continue
			except Exception:
				pass
			attempts[0] += 1
			if attempts[0] < 80:
				self._schedule(100, closeDialog)

		self._schedule(100, closeDialog)

	def _speechMode(self):
		try:
			state = speech.getState()
			return state.speechMode
		except Exception:
			return None

	def _speechPaused(self):
		try:
			return bool(getattr(speech.getState(), "isPaused", False))
		except Exception:
			return False

	def _providerControl(self):
		import vision

		info = vision.handler.getProviderInfo("nvdaVisualToolsHighlighter")

		class _Control:
			def getProviderInstance(inner):
				return vision.handler.getProviderInstance(info)

			def startProvider(inner):
				try:
					vision.handler.initializeProvider(info)
					return True
				except Exception:
					return False

			def terminateProvider(inner):
				try:
					vision.handler.terminateProvider(info, saveSettings=False)
					return True
				except Exception:
					return False

		return _Control()

	# --- scenarios --------------------------------------------------------------------------

	def _scenario_debugmap(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		self._require(coordinator is not None, "coordinator missing")
		source = coordinator._createReadingSource()
		self._metric("sourceKind", getattr(source, "kind", "?"))
		chunk = source.next_chunk()
		self._require(chunk is not None, "chunk exists")
		self._metric("chunkTextLength", len(chunk.text))
		self._metric("chunkWordCount", len(chunk.words))
		self._metric("chunkRangeCollapsed", bool(chunk.rangeInfo.isCollapsed))
		segment = chunk.rangeInfo
		try:
			s0 = segment.moveToCodepointOffset(0)
			self._metric("startCollapsed", bool(s0.isCollapsed))
			self._metric("startTextLength", len(s0.text))
		except Exception as exc:
			self._metric("startError", type(exc).__name__)
		try:
			e5 = segment.moveToCodepointOffset(5)
			self._metric("end5TextLength", len(e5.text))
			self._metric("end5TextMatches", e5.text == chunk.text[:5])
		except Exception as exc:
			self._metric("end5Error", type(exc).__name__)
		try:
			span = chunk.words[0]
			self._metric("word0Start", span.start)
			self._metric("word0End", span.end)
			result = source.resolve_word(chunk, 0)
			self._metric("resolveWord0Ok", result is not None)
			if result is not None:
				self._metric("resolveWord0Length", len(result.text))
		except Exception as exc:
			self._metric("resolveWord0Error", type(exc).__name__)
		try:
			controller = self._controller()
			from globalPlugins.nvdaVisualTools.reading.inPlace import InPlacePresenter

			presenter = InPlacePresenter(controller, coordinator.renderService, coordinator.magnifier)
			presenter.prepare(settings=controller.settings, source=source)
			rangeInfo = source.resolve_word(chunk, 0)
			showResult = presenter.show(
				chunk=chunk,
				wordIndex=0,
				rangeInfo=rangeInfo,
				settings=controller.settings,
				followMagnifier=True,
			)
			self._metric("presenterShowResultTrue", showResult is True)
			self._metric("presenterShowResultFalse", showResult is False)
			presenter.release()
		except Exception as exc:
			self._result["debugError"] = _errorSummary(exc)
		yield _Delay(300)
		yield None

	def _scenario_smoke(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(coordinator is not None, "coordinator missing")
		self._require(controller is not None, "reading controller missing")
		self._require(controller.diagnostics()["state"] == "stopped", "initial state stopped")
		self._check("speechTalk", self._speechMode() == speech.SpeechMode.talk)
		self._require(controller.toggle_in_place() is True, "start reading")
		yield _Wait("state playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"first boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		service = coordinator.renderService
		lease = self._readingLease(controller)
		self._require(lease is not None, "reading lease exists")
		yield _Wait("reading window created", lambda: lease.handle is not None, 5.0)
		self._require(lease.reason == "reading", "lease reason reading")
		self._require(not lease.isReleased, "lease active")
		self._require(lease.visible, "lease visible")
		snapshot = lease.snapshot
		self._require(snapshot is not None and len(snapshot.rects) >= 1, "outline snapshot rects")
		self._check("renderThreadRunning", service is not None and service.isRunning)
		self._require(service.threadErrorType is None, "render thread error free")
		self._require(service.leaseCount("reading") == 1, "single reading lease")
		from globalPlugins.nvdaVisualTools import nvdaCompat

		self._require(nvdaCompat.gdiPlusTokenActive(), "gdiplus token active")
		diag = controller.diagnostics()
		self._check("playingModeInPlace", diag["mode"] == "inPlace")
		self._check("noErrorsSoFar", diag["counts"]["errors"] == 0)
		self._metric("chunks", diag["counts"]["chunks"])
		self._metric("boundaries", diag["counts"]["boundaries"])
		self._metric("outlineRects", len(snapshot.rects))

		# Pause freezes the highlight and speech; resume continues.
		self._require(controller.toggle_pause() is True, "pause")
		self._check("pausedState", controller.diagnostics()["state"] == "paused")
		self._check("pausedReasonUser", controller.diagnostics()["pausedReason"] == "user")
		self._check("nativePauseState", self._speechPaused())
		pausedSequence = lease.snapshot.sequence
		yield _Delay(300)
		self._check("pausedStaysPaused", controller.diagnostics()["state"] == "paused")
		self._check("snapshotFrozen", lease.snapshot.sequence == pausedSequence)
		self._require(controller.toggle_pause() is True, "resume")
		yield _Wait("resumed playing", lambda: controller.diagnostics()["state"] == "playing", 6.0)
		self._require(not self._speechPaused(), "speech unpaused")
		previousBoundaries = controller.diagnostics()["counts"]["boundaries"]
		yield _Wait(
			"post-resume boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] > previousBoundaries,
			10.0,
		)

		# Navigation, rate, follow, source return.
		previousChunks = controller.diagnostics()["counts"]["chunks"]
		self._require(controller.next_sentence() is True, "next sentence")
		yield _Wait(
			"next sentence playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["counts"]["chunks"] > previousChunks,
			6.0,
		)
		self._check("nextSentenceNoError", controller.diagnostics()["errorId"] == "")
		previousChunks = controller.diagnostics()["counts"]["chunks"]
		self._require(controller.previous_sentence() is True, "previous sentence")
		yield _Wait(
			"previous sentence playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["counts"]["chunks"] > previousChunks,
			6.0,
		)
		self._check("previousSentenceNoError", controller.diagnostics()["errorId"] == "")
		self._require(controller.change_rate(10) is True, "rate up")
		self._check("rateIncreased", controller.settings.speechRatePercent == 110)
		self._require(controller.change_rate(-10) is True, "rate down")
		self._check("rateRestored", controller.settings.speechRatePercent == 100)
		self._require(controller.follow_reading_position() is True, "follow position")
		magnifier = coordinator.magnifier
		self._check("magnifierReadingTarget", magnifier._readingTarget is not None)
		self._check("magnifierReadingLeaseActive", magnifier._readingLeaseActive)
		self._require(controller.return_to_source() is True, "return to source")
		yield _Delay(450)
		self._check("returnKeepsPlaying", controller.diagnostics()["state"] == "playing")

		self._require(controller.stop("user") is True, "stop reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		self._check("modeCleared", controller.diagnostics()["mode"] is None)
		self._require(controller._presenter is None, "presenter released")
		self._require(controller._source is None, "source released")
		self._check("leaseReleased", lease.isReleased)
		self._check("noOutstandingLeases", not service.hasOutstandingLeases)
		self._check("noGdiPlusTermination", service.gdiPlusTerminateCalls == 0)
		self._require(nvdaCompat.gdiPlusTokenActive(), "gdiplus token active after stop")
		self._metric("totalChunks", controller.diagnostics()["counts"]["chunks"])
		self._metric("totalBoundaries", controller.diagnostics()["counts"]["boundaries"])
		self._metric("totalStarts", controller.diagnostics()["counts"]["starts"])
		self._metric("totalErrors", controller.diagnostics()["counts"]["errors"])
		yield None

	def _scenario_finish(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		try:
			focus = api.getFocusObject()
			selection = focus.makeTextInfo(textInfos.POSITION_SELECTION)
			initialSelectionLength = len(selection.text)
		except Exception:
			initialSelectionLength = -1
		self._require(initialSelectionLength > 0, "fixture selection non-empty")
		self._require(controller.toggle_in_place() is True, "start selection reading")
		self._require(controller._source is not None, "source exists")
		self._check("selectionSource", getattr(controller._source, "kind", "") == "selection")
		yield _Wait(
			"selection reading finished",
			lambda: controller.diagnostics()["state"] == "stopped",
			20.0,
		)
		diag = controller.diagnostics()
		self._check("finishedWithoutError", diag["errorId"] == "")
		self._check("finishedChunks", diag["counts"]["chunks"] >= 1)
		self._check("finishedBoundaries", diag["counts"]["boundaries"] >= 1)
		self._check("finishedNoErrors", diag["counts"]["errors"] == 0)
		yield from self._waitReadingCleanup(controller, coordinator)
		self._require(controller._source is None, "source released after finish")
		try:
			focus = api.getFocusObject()
			selectionAfter = focus.makeTextInfo(textInfos.POSITION_SELECTION)
			afterLength = len(selectionAfter.text)
		except Exception:
			afterLength = -1
		self._check("selectionPreserved", afterLength == initialSelectionLength)
		self._metric("chunks", diag["counts"]["chunks"])
		self._metric("boundaries", diag["counts"]["boundaries"])
		self._metric("selectionLength", initialSelectionLength)
		yield None

	def _scenario_follow_caret(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.settings.sourceCaretMode == "follow", "follow mode configured")
		self._require(controller.toggle_in_place() is True, "start follow reading")
		yield _Wait("follow playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"follow advanced chunks",
			lambda: controller.diagnostics()["counts"]["chunks"] >= 2,
			18.0,
		)
		yield _Delay(400)
		diag = controller.diagnostics()
		self._check("followStillPlaying", diag["state"] == "playing")
		self._check("followNoErrors", diag["counts"]["errors"] == 0 and diag["errorId"] == "")
		self._check("followNoSuspend", diag["counts"]["suspends"] == 0)
		self._metric("followCaretDisabled", 1 if controller._followCaretDisabled else 0)
		self._require(controller.stop("user") is True, "stop follow reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		yield _Wait(
			"render quiet",
			lambda: not coordinator.renderService.hasOutstandingLeases,
			5.0,
		)
		yield None

	def _scenario_protected(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(self._speechMode() == speech.SpeechMode.talk, "speech talk")
		result = controller.toggle_in_place()
		self._check("protectedRefused", result is False)
		diag = controller.diagnostics()
		self._check("protectedStopped", diag["state"] == "stopped")
		self._check("protectedReason", diag["errorId"] == "protected")
		self._check("protectedNoPresenter", controller._presenter is None and controller._source is None)
		self._check("protectedNoLease", coordinator.renderService.leaseCount("reading") == 0)
		self._check("protectedSpeechUntouched", self._speechMode() == speech.SpeechMode.talk)
		# Cancel the generic status announcement before finishing.
		try:
			speech.cancelSpeech()
		except Exception:
			pass
		yield _Delay(200)
		self._metric("errors", diag["counts"]["errors"])
		yield None

	def _scenario_speech_unavailable(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.diagnostics()["state"] == "stopped", "initial stopped")
		for modeName in ("off", "beeps", "onDemand"):
			mode = getattr(speech.SpeechMode, modeName)
			speech.setSpeechMode(mode)
			self._require(self._speechMode() == mode, f"mode set {modeName}")
			self._startDialogCloser()
			result = controller.toggle_in_place()
			self._check(f"refused_{modeName}", result is False)
			self._check(f"dialog_{modeName}", self._dialogSeen)
			diag = controller.diagnostics()
			self._check(f"stopped_{modeName}", diag["state"] == "stopped")
			self._check(f"reason_{modeName}", diag["errorId"] == "speech_unavailable")
			self._check(f"modeKept_{modeName}", self._speechMode() == mode)
			self._check(f"noSource_{modeName}", controller._source is None and controller._presenter is None)
			self._check(
				f"noLease_{modeName}",
				coordinator.renderService.leaseCount("reading") == 0,
			)
			yield _Delay(150)
		# Pre-existing pause must be refused via the dialog and restored after dismissal.
		talk = speech.SpeechMode.talk
		speech.setSpeechMode(talk)
		speech.pauseSpeech(True)
		engine = getattr(controller, "_speechEngine", None)
		epochBefore = int(getattr(engine, "_externalSpeechEpoch", -1)) if engine is not None else -1
		self._metric("externalEpochBeforePausedDialog", epochBefore)
		self._check("prePaused", self._speechPaused())
		self._startDialogCloser()
		result = controller.toggle_in_place()
		self._check("refused_paused", result is False)
		self._check("dialog_paused", self._dialogSeen)
		diag = controller.diagnostics()
		self._check("stopped_paused", diag["state"] == "stopped")
		self._check("reason_paused", diag["errorId"] == "speech_unavailable")
		stateAfter = speech.getState()
		self._metric("pausedAfterDialog", bool(getattr(stateAfter, "isPaused", False)))
		self._metric("beenCanceledAfterDialog", bool(getattr(stateAfter, "beenCanceled", False)))
		self._metric(
			"externalEpochAfterDialog",
			int(getattr(engine, "_externalSpeechEpoch", -1)) if engine is not None else -1,
		)
		self._metric(
			"modalDepthAfterDialog",
			int(getattr(engine, "_modalDialogDepth", -1)) if engine is not None else -1,
		)
		self._metric("speechSpeakingAfterDialog", bool(speech.isSpeaking()))
		self._check("pauseRestored", self._speechPaused())
		self._check("modeTalkKept", self._speechMode() == talk)
		speech.pauseSpeech(False)
		self._check("pauseCleared", not self._speechPaused())
		self._require(controller._presenter is None and controller._source is None, "no source/presenter")
		self._metric("errors", diag["counts"]["errors"])
		yield None

	def _scenario_curtain(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		from globalPlugins.nvdaVisualTools import nvdaCompat

		self._require(controller is not None, "reading controller missing")
		original = nvdaCompat.screenCurtainEnabled
		try:
			self._require(controller.toggle_in_place() is True, "start reading")
			yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
			yield _Wait(
				"first boundary",
				lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
				15.0,
			)
			lease = self._readingLease(controller)
			self._require(lease is not None, "reading lease exists")
			nvdaCompat.screenCurtainEnabled = lambda: True
			yield _Wait(
				"curtain suspend",
				lambda: controller.diagnostics()["state"] == "suspended",
				3.0,
			)
			diag = controller.diagnostics()
			self._check("curtainPausedReason", diag["pausedReason"] == "screen_curtain")
			self._require(controller._presenter is None, "presenter released on curtain")
			yield _Wait("curtain lease released", lambda: lease.isReleased, 4.0)
			yield _Wait(
				"curtain render quiet",
				lambda: not coordinator.renderService.hasOutstandingLeases
				and not coordinator._suppressHighlighter,
				4.0,
			)
			# Explicit resume after curtain clears; no automatic resume happened.
			nvdaCompat.screenCurtainEnabled = original
			yield _Delay(300)
			self._check("noAutoResume", controller.diagnostics()["state"] == "suspended")
			self._require(controller.toggle_pause() is True, "explicit resume after curtain")
			yield _Wait(
				"resumed playing",
				lambda: controller.diagnostics()["state"] == "playing"
				and self._readingLease(controller) is not None,
				8.0,
			)
			# Curtain query exceptions fail closed.
			nvdaCompat.screenCurtainEnabled = lambda: (_ for _ in ()).throw(
				RuntimeError("curtain query failed"),
			)
			yield _Wait(
				"curtain fail-closed suspend",
				lambda: controller.diagnostics()["state"] == "suspended",
				3.0,
			)
			self._check(
				"curtainFailClosedReason",
				controller.diagnostics()["pausedReason"] == "screen_curtain",
			)
			nvdaCompat.screenCurtainEnabled = original
			self._require(controller.stop("user") is True, "stop suspended reading")
			yield from self._waitReadingCleanup(controller, coordinator)
			self._metric("suspends", controller.diagnostics()["counts"]["suspends"])
		finally:
			nvdaCompat.screenCurtainEnabled = original
		yield None

	def _scenario_magnifier(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		magnifier = coordinator.magnifier
		yield _Wait("magnifier active", lambda: magnifier.isActive, 10.0)
		self._require(controller.toggle_in_place() is True, "start reading")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"reading target set",
			lambda: magnifier._readingTarget is not None and magnifier._readingLeaseActive,
			8.0,
		)
		from globalPlugins.nvdaVisualTools.magnifier import geometry

		def expectedReadingTransform():
			target = magnifier._readingTarget
			width, height = magnifier._readingDisplaySize()
			left, top, srcWidth, srcHeight = geometry.centerSourceRect(
				target[0],
				target[1],
				width,
				height,
				magnifier.settings.zoomLevel,
			)
			return (
				round(max(1.0, magnifier.settings.zoomLevel / 100.0), 3),
				int(left),
				int(top),
				int(srcWidth),
				int(srcHeight),
			)

		yield _Wait(
			"reading transform applied",
			lambda: magnifier._api._lastTransform == expectedReadingTransform(),
			5.0,
		)
		self._check("readingTransformApplied", True)
		# Manual pan latches the view across later spoken words.
		magnifier.pan(10, 10)
		self._check("panLatchSet", magnifier._readingOverrideSuspended is True)
		manualTransform = magnifier._api._lastTransform
		self._check("manualSourcePresent", magnifier._manualSource is not None)
		previousBoundaries = controller.diagnostics()["counts"]["boundaries"]
		yield _Wait(
			"spoken word while latched",
			lambda: controller.diagnostics()["counts"]["boundaries"] > previousBoundaries,
			12.0,
		)
		self._check("latchSurvivesWord", magnifier._readingOverrideSuspended is True)
		self._check("manualTransformSurvivesWord", magnifier._api._lastTransform == manualTransform)
		# Explicit follow clears the latch immediately.
		self._require(controller.follow_reading_position() is True, "follow reading")
		self._check("followClearsLatch", magnifier._readingOverrideSuspended is False)
		self._check("followClearsManual", magnifier._manualSource is None)
		yield _Wait(
			"follow reapplies reading transform",
			lambda: magnifier._api._lastTransform == expectedReadingTransform(),
			5.0,
		)
		self._check("followTransformApplied", True)
		# Secure desktop suspend/exit ordering: reading stays suspended and requires explicit resume.
		lease = self._readingLease(controller)
		self._require(lease is not None, "reading lease exists")
		coordinator._onSecureDesktop(True)
		self._check("secureSuspendsReading", controller.diagnostics()["state"] == "suspended")
		self._require(controller._presenter is None, "presenter released on secure desktop")
		yield _Wait("secure lease released", lambda: lease.isReleased, 4.0)
		self._check("securePausesMagnifier", bool(magnifier._paused))
		coordinator._onSecureDesktop(False)
		self._check("secureNoAutoResume", controller.diagnostics()["state"] == "suspended")
		self._check("secureClearsTarget", magnifier._readingTarget is None)
		self._check("secureResumesMagnifier", not bool(magnifier._paused))
		self._require(controller.toggle_pause() is True, "explicit resume after secure desktop")
		yield _Wait(
			"resumed after secure",
			lambda: controller.diagnostics()["state"] == "playing"
			and self._readingLease(controller) is not None,
			8.0,
		)
		yield _Wait(
			"reading target restored",
			lambda: magnifier._readingTarget is not None and magnifier._readingLeaseActive,
			8.0,
		)
		self._require(controller.stop("user") is True, "stop reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		self._check("magnifierStillActive", magnifier.isActive)
		yield None

	def _scenario_leases(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		yield _Wait(
			"addon highlighter active",
			lambda: "nvdaVisualToolsHighlighter" in coordinator._activeHighlighterIds(),
			10.0,
		)
		yield _Wait(
			"object lease acquired",
			lambda: service.leaseCount("object") == 1,
			6.0,
		)
		self._check("builtinSuppressedAtStartup", coordinator._suppressHighlighter is True)
		self._check(
			"builtinNotActiveAtStartup",
			"NVDAHighlighter" not in coordinator._activeHighlighterIds(),
		)
		self._check(
			"builtinConfigOffAtStartup",
			not bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]),
		)

		# Order 1: provider stopped while reading stays active.
		self._require(controller.toggle_in_place() is True, "start reading")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("reading lease acquired", lambda: service.leaseCount("reading") == 1, 5.0)
		self._check("twoReasonsActive", service.leaseCount("object") == 1 and service.leaseCount("reading") == 1)
		control = self._providerControl()
		self._check("addonDisableAccepted", coordinator.setHighlighterEnabled(False, control) is True)
		yield _Wait("object lease released", lambda: service.leaseCount("object") == 0, 6.0)
		yield _Delay(600)
		self._check("builtinStillSuppressedWhileReading", coordinator._suppressHighlighter is True)
		self._check("restorePendingWhileReading", coordinator._highlighterRestorePending is True)
		self._check(
			"builtinStillInactiveWhileReading",
			"NVDAHighlighter" not in coordinator._activeHighlighterIds(),
		)
		self._check(
			"builtinConfigStillOffWhileReading",
			not bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]),
		)
		self._require(controller.stop("user") is True, "stop reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		yield _Wait(
			"builtin restored after last lease",
			lambda: "NVDAHighlighter" in coordinator._activeHighlighterIds()
			and coordinator._suppressHighlighter is False
			and not coordinator._highlighterRestorePending,
			8.0,
		)
		self._check(
			"builtinConfigRestored",
			bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]),
		)
		self._check(
			"addonDisabledConfig",
			not bool(config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"]),
		)
		self._check("noLeasesAfterOrder1", not service.hasOutstandingLeases)

		# Order 2: reading started while built-in active, then add-on provider enabled,
		# then reading stops while object remains.
		self._require(controller.toggle_in_place() is True, "start reading again")
		yield _Wait("playing again", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("reading lease again", lambda: service.leaseCount("reading") == 1, 5.0)
		self._check("readingSuppressedBuiltin", coordinator._suppressHighlighter is True)
		self._check(
			"builtinInactiveDuringReading",
			"NVDAHighlighter" not in coordinator._activeHighlighterIds(),
		)
		self._check("addonEnableAccepted", coordinator.setHighlighterEnabled(True, control) is True)
		yield _Wait(
			"addon active with both leases",
			lambda: "nvdaVisualToolsHighlighter" in coordinator._activeHighlighterIds()
			and service.leaseCount("object") == 1
			and service.leaseCount("reading") == 1,
			8.0,
		)
		self._check("bothLeasesActiveAgain", service.leaseCount("object") == 1 and service.leaseCount("reading") == 1)
		self._require(controller.stop("user") is True, "stop reading order 2")
		yield _Wait("reading lease released order 2", lambda: service.leaseCount("reading") == 0, 6.0)
		yield _Delay(500)
		self._check("objectKeepsBuiltinSuppressed", coordinator._suppressHighlighter is True)
		self._check(
			"builtinRemainsInactiveWithObject",
			"NVDAHighlighter" not in coordinator._activeHighlighterIds(),
		)
		self._check("addonStillActive", "nvdaVisualToolsHighlighter" in coordinator._activeHighlighterIds())
		self._check("addonDisable2Accepted", coordinator.setHighlighterEnabled(False, control) is True)
		yield _Wait(
			"builtin restored order 2",
			lambda: "NVDAHighlighter" in coordinator._activeHighlighterIds()
			and service.leaseCount("object") == 0
			and not service.hasOutstandingLeases
			and coordinator._suppressHighlighter is False,
			8.0,
		)
		self._check(
			"builtinConfigRestoredOrder2",
			bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]),
		)
		self._check("noGdiPlusTerminationLeases", service.gdiPlusTerminateCalls == 0)
		self._metric("gdiPlusInitCount", service.gdiPlusInitCount)
		self._metric("gdiPlusRecoveryAttempts", service.gdiPlusRecoveryAttempts)
		yield None

	def _scenario_synth_smoke(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		import synthDriverHandler

		synthName = getattr(synthDriverHandler.getSynth(), "name", "")
		self._metric(
			"synthMatches",
			1 if (
				(self._scenario == "espeak" and synthName.lower() == "espeak")
				or (self._scenario == "sapi5" and synthName.lower() == "sapi5")
			) else 0,
		)
		self._require(controller.toggle_in_place() is True, "start synth reading")
		yield _Wait("synth playing", lambda: controller.diagnostics()["state"] == "playing", 10.0)
		yield _Wait(
			"synth advanced to next chunk",
			lambda: controller.diagnostics()["counts"]["chunks"] >= 2,
			35.0,
		)
		yield _Delay(300)
		diag = controller.diagnostics()
		self._check("synthStillPlaying", diag["state"] == "playing")
		self._check("synthNoErrors", diag["counts"]["errors"] == 0 and diag["errorId"] == "")
		self._metric("chunks", diag["counts"]["chunks"])
		self._metric("boundaries", diag["counts"]["boundaries"])
		self._require(controller.stop("user") is True, "stop synth reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		yield None

	def _scenario_synth_switch(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		import synthDriverHandler

		self._metric(
			"synthBeforeMatches",
			1 if str(getattr(synthDriverHandler.getSynth(), "name", "")).lower() == "onecore" else 0,
		)
		self._require(controller.toggle_in_place() is True, "start reading before synth switch")
		yield _Wait("playing before switch", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"boundary before switch",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		boundariesBefore = controller.diagnostics()["counts"]["boundaries"]
		# Switching the synthesizer mid-utterance must pause owned speech fail-safely
		# instead of leaving stale callbacks from the old driver driving the session.
		self._require(bool(synthDriverHandler.setSynth("espeak")), "switch synthesizer to espeak")
		yield _Wait(
			"paused after synth switch",
			lambda: controller.diagnostics()["state"] == "paused",
			10.0,
		)
		diag = controller.diagnostics()
		self._check("pausedReasonSynthChanged", diag["pausedReason"] == "synth_changed")
		self._check("noErrorAfterSynthSwitch", diag["counts"]["errors"] == 0 and diag["errorId"] == "")
		self._metric(
			"synthAfterMatches",
			1 if str(getattr(synthDriverHandler.getSynth(), "name", "")).lower() == "espeak" else 0,
		)
		self._metric("boundariesBeforeSwitch", boundariesBefore)
		# Explicit resume continues reading on the new synthesizer.
		self._require(controller.resume() is True, "resume after synth switch")
		yield _Wait("playing after resume", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"boundary after resume on new synth",
			lambda: controller.diagnostics()["counts"]["boundaries"] > boundariesBefore,
			20.0,
		)
		self._check("resumedNoErrors", controller.diagnostics()["counts"]["errors"] == 0)
		self._require(controller.stop("user") is True, "stop after synth switch")
		yield from self._waitReadingCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		yield None

	def _scenario_removal(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.toggle_in_place() is True, "start reading before removal")
		yield _Wait("playing before removal", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"boundary before removal",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		lease = self._readingLease(controller)
		self._require(lease is not None, "reading lease exists")
		# Simulate an Add-on Manager removal while a reading session owns speech, a
		# render lease, and suppression of the built-in highlighter.
		self._require(coordinator.shutdownForRemoval() is True, "removal shutdown")
		self._check("readingStoppedByRemoval", controller.diagnostics()["state"] == "stopped")
		self._check("speechOwnershipReleased", not controller._utteranceActive)
		self._check("presenterReleasedByRemoval", controller._presenter is None)
		yield _Wait("lease released by removal", lambda: lease.isReleased, 5.0)
		self._check("noLeasesAfterRemoval", not service.hasOutstandingLeases)
		yield _Wait("render windows destroyed", lambda: not service._windows, 4.0)
		self._check("noRenderWindowsAfterRemoval", not service._windows)
		self._check("noGdiPlusTerminationOnRemoval", service.gdiPlusTerminateCalls == 0)
		# The suppression snapshot stays persisted so a real uninstall (installTasks, run by
		# the Add-on Manager machinery and covered by the uninstall-check harness and unit
		# tests) can restore the built-ins; in-memory suppression is cleared for removal.
		self._check("removalClearedSuppression", coordinator._suppressHighlighter is False)
		self._check("removalShutDownFlag", bool(getattr(coordinator, "_removalShutDown", False)))
		try:
			from globalPlugins.nvdaVisualTools import shared as vtShared

			snapshotValue = vtShared.readValue(
				("nvdaVisualTools", "coordinator", "builtInHighlighterSnapshot"),
				None,
			)
		except Exception as exc:
			self._require(False, f"snapshot read failed: {_errorSummary(exc)}")
		self._check("snapshotPersistedForUninstall", snapshotValue is True)
		self._check(
			"removalNoLogErrors",
			controller.diagnostics()["counts"]["errors"] == 0,
		)
		yield _Delay(500)
		yield None

	def _scenario_speech_events(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_in_place() is True, "start events reading")
		yield _Wait("events playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"events boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		# Native Shift pause/resume effects delivered through public speech notifications.
		speech.pauseSpeech(True)
		yield _Wait(
			"native pause paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "speech_paused",
			3.0,
		)
		self._check("nativePauseState", self._speechPaused())
		speech.pauseSpeech(False)
		yield _Wait(
			"native unpause resumed",
			lambda: controller.diagnostics()["state"] == "playing",
			4.0,
		)
		self._check("nativeResumePlaying", True)
		# Native Control cancel -> explicit reading resume restarts current word.
		speech.cancelSpeech()
		yield _Wait(
			"native cancel paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "speech_canceled",
			3.0,
		)
		self._check("nativeCancelErrorId", controller.diagnostics()["errorId"] == "speech_canceled")
		self._require(controller.toggle_pause() is True, "resume after native cancel")
		yield _Wait(
			"resumed after native cancel",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["errorId"] == "",
			8.0,
		)
		# External speech yields reading utterance and pauses without cancelling external speech.
		speech.speak(["External live announcement."])
		yield _Wait(
			"external speech paused reading",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "external_speech",
			3.0,
		)
		engine = controller._speechEngine
		self._check("externalYieldedOwnership", not bool(getattr(engine, "ownsUtterance", True)))
		self._require(controller.toggle_pause() is True, "resume after external speech")
		yield _Wait(
			"resumed after external speech",
			lambda: controller.diagnostics()["state"] == "playing",
			8.0,
		)
		yield _Delay(400)
		# Mid-session mode change: polled recheck cancels owned speech and pauses.
		speech.setSpeechMode(speech.SpeechMode.off)
		yield _Wait(
			"mode off paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["errorId"] == "speech_unavailable",
			3.0,
		)
		self._check(
			"modeOffReason",
			controller.diagnostics()["speechReason"] == "mode_off",
		)
		speech.setSpeechMode(speech.SpeechMode.talk)
		self._require(controller.toggle_pause() is True, "resume after mode off")
		yield _Wait(
			"resumed after mode off",
			lambda: controller.diagnostics()["state"] == "playing",
			8.0,
		)
		# Mid-session synth change: synthChanged pauses; explicit resume after restore.
		import synthDriverHandler

		original = getattr(synthDriverHandler.getSynth(), "name", None)
		try:
			changed = bool(synthDriverHandler.setSynth("espeak"))
			self._check("synthChangedSet", changed)
			yield _Wait(
				"synth change paused",
				lambda: controller.diagnostics()["state"] == "paused"
				and controller.diagnostics()["pausedReason"] == "synth_changed",
				5.0,
			)
		finally:
			if original:
				try:
					synthDriverHandler.setSynth(original)
				except Exception:
					pass
		yield _Delay(250)
		self._require(controller.toggle_pause() is True, "resume after synth change")
		yield _Wait(
			"resumed after synth change",
			lambda: controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._require(controller.stop("user") is True, "stop events reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		diag = controller.diagnostics()
		self._metric("chunks", diag["counts"]["chunks"])
		self._metric("boundaries", diag["counts"]["boundaries"])
		yield None

	def _scenario_privacy(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_in_place() is True, "start privacy reading")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait(
			"privacy boundaries",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 2,
			15.0,
		)
		yield _Delay(800)
		self._require(controller.stop("user") is True, "stop privacy reading")
		yield from self._waitReadingCleanup(controller, coordinator)
		yield _Delay(400)
		diag = controller.diagnostics()
		self._check("privacyNoErrors", diag["counts"]["errors"] == 0)
		self._metric("boundaries", diag["counts"]["boundaries"])
		self._metric("chunks", diag["counts"]["chunks"])
		yield None

	def _scenario_soak(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		duration = self._soakSeconds()
		start = time.monotonic()
		deadline = start + duration
		memoryStart = _processMemoryMB()
		self._metric("memoryStart", memoryStart)
		heartbeats = 0
		lastHeartbeat = start
		sessions = 0
		interruptions = 0
		allowedInterruptions = {
			"speech_canceled",
			"external_speech",
			"speech_paused",
			"source_changed",
			"foreground_changed",
			"focus_changed",
			"caret_changed",
			"document_reload",
			"synth_changed",
		}
		maxPrivate = memoryStart.get("privateUsageMB", 0.0) if isinstance(memoryStart, dict) else 0.0
		self._require(controller.toggle_in_place() is True, "start soak reading")
		sessions += 1
		while time.monotonic() < deadline:
			yield _Delay(1000)
			now = time.monotonic()
			diag = controller.diagnostics()
			state = diag["state"]
			if state == "stopped":
				if diag["errorId"]:
					self._fail(f"soak stopped with errorId {diag['errorId']}")
					return
				yield _Delay(250)
				if controller.toggle_in_place() is True:
					sessions += 1
			elif state == "paused":
				reason = diag["pausedReason"]
				if reason not in allowedInterruptions:
					self._fail(f"soak unexpected paused state: {reason}")
					return
				# Environmental interruption (external speech/cancel/focus change) is a
				# normal reading pause; stop cleanly and restart the next session.
				interruptions += 1
				controller.stop("user", return_to_source=False)
				yield from self._waitReadingCleanup(controller, coordinator, timeout=8.0)
				yield _Delay(250)
				continue
			if service.threadErrorType is not None or service.gdiPlusFaulted:
				self._fail("soak renderer thread/gdiplus fault")
				return
			if service.gdiPlusTerminateCalls != 0:
				self._fail("soak add-on terminated gdiplus")
				return
			if service.leaseCount("object") != 0 or service.leaseCount("reading") > 1:
				self._fail("soak lease count invalid")
				return
			if len(service._windows) > 1:
				self._fail("soak too many render windows")
				return
			if now - lastHeartbeat >= 30.0:
				lastHeartbeat = now
				heartbeats += 1
				memory = _processMemoryMB()
				if isinstance(memory, dict):
					maxPrivate = max(maxPrivate, memory.get("privateUsageMB", 0.0))
				self._metric(f"heartbeat_{heartbeats}", {
					"privateUsageMB": memory.get("privateUsageMB") if isinstance(memory, dict) else None,
					"workingSetMB": memory.get("workingSetMB") if isinstance(memory, dict) else None,
				})
				log.info(
					"M7PROBE|soak heartbeat=%d elapsed=%.0f sessions=%d boundaries=%d leases=%d interruptions=%d"
					% (
						heartbeats,
						now - start,
						sessions,
						controller.diagnostics()["counts"]["boundaries"],
						service.leaseCount(),
						interruptions,
					),
				)
		if controller.isActive:
			controller.stop("user")
		yield from self._waitReadingCleanup(controller, coordinator, timeout=8.0)
		yield _Delay(500)
		diag = controller.diagnostics()
		elapsed = time.monotonic() - start
		memoryEnd = _processMemoryMB()
		self._metric("elapsedSeconds", round(elapsed, 1))
		self._metric("heartbeats", heartbeats)
		self._metric("sessions", sessions)
		self._metric("boundaries", diag["counts"]["boundaries"])
		self._metric("chunks", diag["counts"]["chunks"])
		self._metric("starts", diag["counts"]["starts"])
		self._metric("errors", diag["counts"]["errors"])
		self._metric("interruptions", interruptions)
		self._metric("memoryEnd", memoryEnd)
		self._metric(
			"privateGrowthMB",
			round(
				(memoryEnd.get("privateUsageMB", 0.0) if isinstance(memoryEnd, dict) else 0.0)
				- (memoryStart.get("privateUsageMB", 0.0) if isinstance(memoryStart, dict) else 0.0),
				2,
			),
		)
		self._metric(
			"maxPrivateUsageMB",
			round(maxPrivate, 2),
		)
		self._check("soakNoErrors", diag["counts"]["errors"] <= interruptions)
		self._check("soakStopped", diag["state"] == "stopped")
		self._check("soakNoLeases", not service.hasOutstandingLeases)
		self._check("soakNoWindows", len(service._windows) == 0)
		self._check("soakNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._check("soakThreadHealthy", service.isRunning and service.threadErrorType is None)
		self._check("soakSuppressionCleared", coordinator._suppressHighlighter is False)
		yield None
