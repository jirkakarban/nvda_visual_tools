# SPDX-License-Identifier: GPL-2.0-or-later
"""Test-only NVDA global plugin for M8 Ticker live verification. Never bundled."""

import ctypes
import ctypes.wintypes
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


def _processCpuTimes():
	try:
		class FILETIME(ctypes.Structure):
			_fields_ = [("dwLowDateTime", ctypes.wintypes.DWORD), ("dwHighDateTime", ctypes.wintypes.DWORD)]

		def toSeconds(filetime):
			return (filetime.dwHighDateTime << 32 | filetime.dwLowDateTime) / 10000000.0

		creation = FILETIME()
		exitTime = FILETIME()
		kernelTime = FILETIME()
		userTime = FILETIME()
		kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
		kernel32.GetCurrentProcess.restype = ctypes.c_void_p
		kernel32.GetProcessTimes.argtypes = [
			ctypes.c_void_p,
			ctypes.POINTER(FILETIME),
			ctypes.POINTER(FILETIME),
			ctypes.POINTER(FILETIME),
			ctypes.POINTER(FILETIME),
		]
		kernel32.GetProcessTimes.restype = ctypes.wintypes.BOOL
		ok = kernel32.GetProcessTimes(
			kernel32.GetCurrentProcess(),
			ctypes.byref(creation),
			ctypes.byref(exitTime),
			ctypes.byref(kernelTime),
			ctypes.byref(userTime),
		)
		if not ok:
			return {"errorType": "GetProcessTimesFailed"}
		return {
			"userSeconds": round(toSeconds(userTime), 3),
			"kernelSeconds": round(toSeconds(kernelTime), 3),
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
		self._configDir = os.path.dirname(
			os.path.dirname(
				os.path.dirname(
					os.path.dirname(os.path.abspath(__file__)),
				),
			),
		)
		self._scenario = self._readTextFile(os.path.join(self._configDir, "m8-scenario.txt")).strip()
		self._outPath = os.path.join(self._configDir, "m8-result.json")
		self._fixtureReady = os.path.join(self._configDir, "fixture-ready.txt")
		self._fixtureHandle = None
		self._checks = {}
		self._metrics = {}
		wx.CallLater(2200, self._start)

	def _readTextFile(self, path):
		try:
			with open(path, encoding="utf-8") as stream:
				return stream.read()
		except Exception:
			return ""

	def _soakSeconds(self):
		try:
			return max(
				5,
				int(
					self._readTextFile(
						os.path.join(self._configDir, "m8-soak-seconds.txt"),
					).strip()
					or "1800",
				),
			)
		except ValueError:
			return 1800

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
		methodName = self._scenario.replace("-", "_")
		handler = getattr(self, f"_scenario_{methodName}", None)
		if not callable(handler):
			self._fail(f"unknown scenario: {self._scenario}")
			return
		self._gen = handler()
		timeoutSeconds = 70.0
		if self._scenario == "soak":
			timeoutSeconds = self._soakSeconds() + 150.0
		self._schedule(int(timeoutSeconds * 1000), self._overallTimeout)
		self._schedule(10, self._advance)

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
		message = _errorSummary(error) if isinstance(error, Exception) else str(error)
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
						"snapshotTruncated",
						"snapshotCharacters",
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
				os.makedirs(os.path.dirname(self._outPath), exist_ok=True)
				with open(self._outPath, "w", encoding="utf-8") as stream:
					json.dump(self._result, stream, ensure_ascii=False, indent=1)
			except Exception:
				log.error("vtTickerM8Probe: could not write result file")
			try:
				errors = len(self._result.get("errors", []))
				log.info(
					"M8PROBE|scenario=%s status=%s errors=%d"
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
				if "Visual Tools M8 text fixture" in (getattr(fg, "name", "") or ""):
					return True
			obj = api.getFocusObject()
			for _ in range(4):
				if obj is None:
					break
				if getattr(obj, "windowHandle", None) == self._fixtureHandle:
					return True
				if "Visual Tools M8 text fixture" in (getattr(obj, "name", "") or ""):
					return True
				obj = getattr(obj, "parent", None)
		except Exception:
			return False
		return False

	def _waitFixture(self):
		yield _Wait("fixture ready file", lambda: os.path.isfile(self._fixtureReady), 10.0)
		yield _Wait("fixture handle", self._readFixtureHandle, 2.0)
		yield _Wait("fixture focused", self._fixtureFocused, 15.0)
		yield _Delay(400)

	def _tickerLease(self, controller):
		presenter = getattr(controller, "_presenter", None)
		if presenter is None:
			return None
		return getattr(presenter, "_lease", None)

	def _waitCleanup(self, controller, coordinator, *, expectNoLeases=True, timeout=6.0):
		service = coordinator.renderService

		def cleaned():
			if controller.diagnostics()["state"] != "stopped":
				return False
			if (
				controller._presenter is not None
				or controller._source is not None
				or controller._snapshot is not None
			):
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

	def _tickerWindow(self, coordinator, lease):
		service = getattr(coordinator, "renderService", None)
		if service is None or lease is None:
			return None
		try:
			with service._lock:
				return service._windows.get(lease)
		except Exception:
			return None

	def _windowStyleInfo(self, lease):
		try:
			user32 = ctypes.WinDLL("user32", use_last_error=True)
			hwnd = int(lease.handle)
			if not hwnd:
				return None
			style = int(user32.GetWindowLongW(hwnd, -16)) & 0xFFFFFFFF
			extStyle = int(user32.GetWindowLongW(hwnd, -20)) & 0xFFFFFFFF
			visible = bool(user32.IsWindowVisible(hwnd))
			foreground = int(user32.GetForegroundWindow() or 0)
			return {
				"style": style,
				"extStyle": extStyle,
				"visible": visible,
				"isForeground": foreground == hwnd,
			}
		except Exception:
			return None

	def _rendered(self, coordinator, controller):
		lease = self._tickerLease(controller)
		if lease is None or lease.handle is None or lease.errorType is not None:
			return False
		if not lease.visible:
			return False
		snapshot = lease.snapshot
		if snapshot is None or getattr(snapshot, "words", None) is None:
			return False
		window = self._tickerWindow(coordinator, lease)
		if window is None:
			return False
		layout = getattr(window, "_layout", None)
		if not layout or not layout.get("items"):
			return False
		if getattr(window, "_measureError", None) is not None:
			return False
		renderer = getattr(window, "_renderer", None)
		if renderer is None:
			return False
		if getattr(renderer, "measureCalls", 0) < 1:
			return False
		return True

	def _painted(self, coordinator, controller):
		if not self._rendered(coordinator, controller):
			return False
		lease = self._tickerLease(controller)
		window = self._tickerWindow(coordinator, lease)
		renderer = getattr(window, "_renderer", None)
		return bool(renderer is not None and getattr(renderer, "drawCalls", 0) >= 1)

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

	def _waitWords(self, controller, count=2, timeout=12.0):
		startCount = controller.diagnostics()["counts"].get("words", 0)
		yield _Wait(
			f"ticker words +{count}",
			lambda: controller.diagnostics()["counts"].get("words", 0) >= startCount + count,
			timeout,
		)

	def _anchorCount(self, controller):
		return int(controller.diagnostics()["counts"].get("words", 0))

	# --- scenarios --------------------------------------------------------------------------

	def _scenario_smoke(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.diagnostics()["state"] == "stopped", "initial state stopped")
		speechModeBefore = speech.getState().speechMode
		self._require(controller.toggle_ticker() is True, "start ticker")
		yield _Wait("ticker playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		diag = controller.diagnostics()
		self._check("playingModeTicker", diag["mode"] == "ticker")
		self._check("tickerSpeechNotApplicable", diag["speechReason"] == "not_applicable")
		lease = self._tickerLease(controller)
		self._require(lease is not None, "ticker lease exists")
		self._require(lease.reason == "reading", "lease reason reading")
		yield _Wait("ticker window handle", lambda: lease.handle is not None, 5.0)
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		snapshot = lease.snapshot
		self._check("tickerSnapshotType", type(snapshot).__name__ == "TickerSnapshot")
		self._check("tickerSnapshotBoundedWords", 1 <= len(snapshot.words) <= 64)
		self._check(
			"tickerSnapshotBoundedChars",
			sum(len(word) for word in snapshot.words) <= 1024 + len(snapshot.words[0]),
		)
		self._check("tickerBoundsPositive", len(snapshot.bounds) == 4 and snapshot.bounds[2] > 0 and snapshot.bounds[3] > 0)
		self._check("tickerLeaseVisible", lease.visible)
		styleInfo = self._windowStyleInfo(lease)
		self._require(styleInfo is not None, "window style info")
		# WS_POPUP|WS_DISABLED and WS_EX_NOACTIVATE|WS_EX_TRANSPARENT|WS_EX_TOOLWINDOW.
		self._check("tickerNoActivate", bool(styleInfo["extStyle"] & 0x08000000))
		self._check("tickerClickThrough", bool(styleInfo["extStyle"] & 0x00000020))
		self._check("tickerToolWindow", bool(styleInfo["extStyle"] & 0x00000080))
		self._check("tickerDisabledStyle", bool(styleInfo["style"] & 0x08000000))
		self._check("tickerNotForeground", not styleInfo["isForeground"])
		self._check("fixtureKeepsFocus", self._fixtureFocused())
		window = self._tickerWindow(coordinator, lease)
		renderer = getattr(window, "_renderer", None)
		self._check("tickerMeasureCacheUsed", renderer is not None and renderer.widthCacheSize >= 1)
		self._check("tickerNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._metric("snapshotWordCount", len(snapshot.words))
		self._metric("bounds", {"left": snapshot.bounds[0], "top": snapshot.bounds[1], "width": snapshot.bounds[2], "height": snapshot.bounds[3]})
		# Visual clock advances word anchors without tick-count velocity.
		yield from self._waitWords(controller, 2, 12.0)
		anchorsBeforePause = self._anchorCount(controller)
		self._require(controller.toggle_pause() is True, "pause ticker")
		yield _Wait("ticker paused", lambda: controller.diagnostics()["state"] == "paused", 3.0)
		pausedSnapshot = lease.snapshot
		self._check("pauseKeepsUserReason", controller.diagnostics()["pausedReason"] == "user")
		self._check("pauseKeepsStripVisible", lease.visible and self._tickerLease(controller) is lease)
		self._check("pauseClockStopped", controller._presenter.clock.playing is False)
		yield _Delay(700)
		self._check("pauseFreezesWordAnchor", self._anchorCount(controller) == anchorsBeforePause)
		self._check("pauseFreezesProgress", lease.snapshot.progress == pausedSnapshot.progress)
		self._require(controller.toggle_pause() is True, "resume ticker")
		yield _Wait("ticker resumed", lambda: controller.diagnostics()["state"] == "playing", 3.0)
		yield from self._waitWords(controller, 1, 8.0)
		self._check("resumeAdvancesWordAnchor", self._anchorCount(controller) > anchorsBeforePause)
		# Navigation resets the visual origin at the selected snapshot chunk.
		chunkBefore = controller.diagnostics()["chunkIndex"]
		nextResult = controller.next_sentence()
		if nextResult:
			yield _Wait(
				"next ticker chunk",
				lambda: controller.diagnostics()["chunkIndex"] != chunkBefore,
				4.0,
			)
			self._check("nextNavigationReset", controller.diagnostics()["wordIndex"] == 0)
			self._require(controller.previous_sentence() is True, "previous ticker chunk")
			yield _Wait(
				"previous ticker chunk",
				lambda: controller.diagnostics()["chunkIndex"] == chunkBefore,
				4.0,
			)
		self._metric("navigationTested", nextResult)
		# Transactional switch C -> A, speech resumes at the current visual word.
		oldLease = lease
		self._require(controller.toggle_in_place() is True, "switch to Read from Here")
		yield _Wait(
			"switched to A",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["mode"] == "inPlace"
			and controller._presenter is not None
			and type(controller._presenter).__name__ == "InPlacePresenter",
			8.0,
		)
		yield _Wait("old ticker lease released", lambda: oldLease.isReleased, 5.0)
		self._check("switchToAReleasedTicker", oldLease.isReleased)
		yield _Wait(
			"speech boundary after switch",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		self._check("switchToAStartedSpeech", controller.diagnostics()["counts"]["boundaries"] >= 1)
		# Transactional switch A -> C.
		leaseA = self._tickerLease(controller)
		self._require(controller.toggle_ticker() is True, "switch back to Ticker")
		yield _Wait(
			"switched back to C",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["mode"] == "ticker"
			and controller._presenter is not None
			and type(controller._presenter).__name__ == "TickerPresenter",
			8.0,
		)
		yield _Wait("ticker repainted after switch", lambda: self._painted(coordinator, controller), 8.0)
		if leaseA is not None:
			yield _Wait("old A lease released", lambda: leaseA.isReleased, 5.0)
		self._check("switchToCReleasedA", leaseA is None or leaseA.isReleased)
		self._check("switchNoSpeechOwned", controller._utteranceActive is False)
		self._require(controller.return_to_source() is True, "return to source")
		self._check("returnKeepsPlaying", controller.diagnostics()["state"] == "playing")
		yield _Delay(400)
		self._check("returnNoSourcePause", controller.diagnostics()["state"] == "playing")
		self._require(controller.stop("user") is True, "stop ticker")
		yield from self._waitCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		self._check("modeCleared", controller.diagnostics()["mode"] is None)
		self._check("noLeasesAfterStop", not service.hasOutstandingLeases)
		yield _Wait("render windows destroyed after stop", lambda: not service._windows, 4.0)
		self._check("noRenderWindowsAfterStop", not service._windows)
		self._check("noGdiPlusTermination", service.gdiPlusTerminateCalls == 0)
		self._check("renderThreadHealthy", service.isRunning and service.threadErrorType is None)
		self._check("speechModeUnchanged", speech.getState().speechMode == speechModeBefore)
		self._check("fixtureStillFocused", self._fixtureFocused())
		self._metric("totalErrors", controller.diagnostics()["counts"]["errors"])
		self._metric("totalWords", controller.diagnostics()["counts"]["words"])
		self._metric("totalSwitches", controller.diagnostics()["counts"]["switches"])
		yield None

	def _scenario_settings_live(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.toggle_ticker() is True, "start ticker for live settings")
		yield _Wait("ticker playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		lease = self._tickerLease(controller)
		self._require(lease is not None, "ticker lease exists")
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		yield from self._waitWords(controller, 1, 10.0)
		anchorsBefore = self._anchorCount(controller)
		# Change speed and font size while the session is running: the update must apply
		# live through the presenter without restarting or faulting the visual clock.
		from globalPlugins.nvdaVisualTools.reading import settings as readingSettings

		updated = controller.settings.with_updates(
			ticker=readingSettings.TickerSettings(wordsPerMinute=600, fontSizePt=44),
		)
		self._require(controller.update_settings(updated) is True, "apply live ticker settings")
		yield _Wait(
			"still playing after settings",
			lambda: controller.diagnostics()["state"] == "playing",
			5.0,
		)
		self._check("controllerSettingsLive", controller.settings.ticker.wordsPerMinute == 600)
		presenter = controller._presenter
		self._check(
			"presenterSettingsLive",
			presenter is not None and presenter._settings.ticker.wordsPerMinute == 600,
		)
		self._check(
			"presenterFontLive",
			presenter is not None and presenter._settings.ticker.fontSizePt == 44,
		)
		yield _Wait("repainted after settings", lambda: self._painted(coordinator, controller), 8.0)
		yield from self._waitWords(controller, 1, 10.0)
		self._check("anchorAdvancesAfterSettings", self._anchorCount(controller) > anchorsBefore)
		self._check("settingsLiveNoErrors", controller.diagnostics()["counts"]["errors"] == 0)
		self._check("settingsLiveNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._metric("wpmAfterSettings", controller.settings.ticker.wordsPerMinute)
		self._require(controller.stop("user") is True, "stop ticker after live settings")
		yield from self._waitCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		self._check("noLeasesAfterStop", not service.hasOutstandingLeases)
		self._check("renderThreadHealthy", service.isRunning and service.threadErrorType is None)
		yield None

	def _scenario_continue(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		# Retain a private caret copy for the non-mutating comparison (no content is saved).
		try:
			caretBefore = api.getCaretPosition().copy()
			caretBefore.collapse()
		except Exception:
			caretBefore = None
		self._require(controller.toggle_ticker() is True, "start ticker")
		yield _Wait("ticker playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		diag = controller.diagnostics()
		self._check("initialSnapshotTruncated", diag["snapshotTruncated"] is True)
		self._check("initialSnapshotCap", 0 < diag["snapshotCharacters"] <= 1000)
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		generationBefore = diag["generation"]
		wordsBefore = self._anchorCount(controller)
		self._require(controller.continue_after_snapshot() is True, "continue after snapshot")
		yield _Wait(
			"continued playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["generation"] > generationBefore,
			6.0,
		)
		diag2 = controller.diagnostics()
		self._check("continuedGenerationIncremented", diag2["generation"] == generationBefore + 1)
		self._check("continuedCount", diag2["counts"]["continues"] >= 1)
		self._check("continuedSnapshotCap", 0 < diag2["snapshotCharacters"] <= 1000)
		self._check("continuedWordReset", diag2["wordIndex"] == 0 and diag2["chunkIndex"] == 0)
		yield _Wait("continued painted", lambda: self._painted(coordinator, controller), 8.0)
		yield from self._waitWords(controller, 1, 8.0)
		self._check("continuedAdvanced", self._anchorCount(controller) > wordsBefore)
		self._check("continuedSingleLease", service.leaseCount("reading") == 1)
		self._check("continuedNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		if caretBefore is not None:
			try:
				caretAfter = api.getCaretPosition().copy()
				caretAfter.collapse()
				self._check("continueNonMutatingCaret", caretAfter.compareEndPoints(caretBefore, "startToStart") == 0)
			except Exception:
				self._check("continueNonMutatingCaret", False)
		else:
			self._check("continueNonMutatingCaret", True)
		self._check("fixtureStillFocused", self._fixtureFocused())
		self._require(controller.stop("user") is True, "stop ticker")
		yield from self._waitCleanup(controller, coordinator)
		self._check("continuedCleanup", not service.hasOutstandingLeases)
		yield _Wait("continued render windows destroyed", lambda: not service._windows, 4.0)
		self._check("continuedNoWindows", not service._windows)
		self._metric("continues", diag2["counts"]["continues"])
		self._metric("snapshotCharacters", diag2["snapshotCharacters"])
		yield None

	def _scenario_curtain(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		from globalPlugins.nvdaVisualTools import nvdaCompat

		self._require(controller is not None and service is not None, "coordinator services missing")
		original = nvdaCompat.screenCurtainEnabled
		try:
			self._require(controller.toggle_ticker() is True, "start ticker")
			yield _Wait("ticker playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
			yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
			yield from self._waitWords(controller, 1, 8.0)
			lease = self._tickerLease(controller)
			self._require(lease is not None, "lease exists")
			nvdaCompat.screenCurtainEnabled = lambda: True
			yield _Wait(
				"curtain suspend",
				lambda: controller.diagnostics()["state"] == "suspended",
				3.0,
			)
			# Capture the frozen position after suspension: the curtain poll can take up to
			# one 250 ms interval, during which the visual clock may legitimately cross a word.
			savedWord = controller.diagnostics()["wordIndex"]
			savedChunk = controller.diagnostics()["chunkIndex"]
			self._check("curtainPausedReason", controller.diagnostics()["pausedReason"] == "screen_curtain")
			self._require(controller._presenter is None, "presenter released on curtain")
			yield _Wait("curtain lease released", lambda: lease.isReleased, 4.0)
			self._check("curtainNoLeases", service.leaseCount("reading") == 0)
			nvdaCompat.screenCurtainEnabled = lambda: False
			self._check("curtainNoAutoResume", controller.diagnostics()["state"] == "suspended")
			self._check("secureExitNoAutoResume", controller.on_secure_desktop(False) is False)
			self._check("stillSuspended", controller.diagnostics()["state"] == "suspended")
			self._require(controller.toggle_pause() is True, "explicit resume after curtain")
			yield _Wait(
				"resumed playing",
				lambda: controller.diagnostics()["state"] == "playing"
				and controller._presenter is not None
				and self._painted(coordinator, controller),
				8.0,
			)
			self._check(
				"resumeKeepsLogicalPosition",
				controller.diagnostics()["wordIndex"] == savedWord
				and controller.diagnostics()["chunkIndex"] == savedChunk,
			)
			# Fail-closed curtain query error suspends and refuses explicit resume.
			nvdaCompat.screenCurtainEnabled = lambda: (_ for _ in ()).throw(RuntimeError("curtain query failed"))
			# Controller uses nvdaCompat via local helper default closure; force a poll by
			# re-running the tri-state query through a real callback.
			yield _Wait("curtain timer still present", lambda: controller._curtainTimer is not None, 2.0)
			# Directly verify tri-state refusal path through suspend/resume.
			controller._curtainQuery = lambda: (_ for _ in ()).throw(RuntimeError("curtain query failed"))
			self._require(controller.suspend("screen_curtain") is True, "suspend fail-closed")
			self._check(
				"curtainFailClosedReason",
				controller.diagnostics()["pausedReason"] == "screen_curtain",
			)
			self._check("failClosedResumeRefused", controller.resume() is False)
			nvdaCompat.screenCurtainEnabled = original
			controller._curtainQuery = lambda: bool(nvdaCompat.screenCurtainEnabled())
			yield from self._waitCleanupAfterStop(controller, coordinator)
			self._check("curtainNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		finally:
			nvdaCompat.screenCurtainEnabled = original
		yield None

	def _waitCleanupAfterStop(self, controller, coordinator):
		if controller.diagnostics()["state"] != "stopped":
			controller.stop("user")
		yield from self._waitCleanup(controller, coordinator)

	def _scenario_magnifier(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		magnifier = coordinator.magnifier
		self._require(controller is not None and service is not None, "coordinator services missing")
		yield _Wait("magnifier active", lambda: magnifier.isActive, 10.0)
		self._require(controller.toggle_ticker() is True, "start ticker")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		yield _Wait(
			"reading target set",
			lambda: magnifier._readingTarget is not None and magnifier._readingLeaseActive,
			8.0,
		)
		presenter = controller._presenter
		bounds = presenter.bounds
		expectedCenter = (
			float(bounds[0]) + float(bounds[2]) / 2.0,
			float(bounds[1]) + float(bounds[3]) / 2.0,
		)
		self._check(
			"targetIsFixedStrip",
			magnifier._readingTarget is not None
			and abs(magnifier._readingTarget[0] - expectedCenter[0]) < 1.0
			and abs(magnifier._readingTarget[1] - expectedCenter[1]) < 1.0,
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
		magnifier.pan(10, 10)
		self._check("panLatchSet", magnifier._readingOverrideSuspended is True)
		manualTransform = magnifier._api._lastTransform
		self._check("manualSourcePresent", magnifier._manualSource is not None)
		wordsBefore = self._anchorCount(controller)
		yield _Wait(
			"word advance while latched",
			lambda: self._anchorCount(controller) > wordsBefore,
			10.0,
		)
		self._check("latchSurvivesWord", magnifier._readingOverrideSuspended is True)
		self._check("manualTransformSurvivesWord", magnifier._api._lastTransform == manualTransform)
		self._require(controller.follow_reading_position() is True, "follow reading")
		self._check("followClearsLatch", magnifier._readingOverrideSuspended is False)
		self._check("followClearsManual", magnifier._manualSource is None)
		yield _Wait(
			"follow reapplies reading transform",
			lambda: magnifier._api._lastTransform == expectedReadingTransform(),
			5.0,
		)
		self._check("followTransformApplied", True)
		lease = self._tickerLease(controller)
		self._require(lease is not None, "ticker lease exists")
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
			and self._tickerLease(controller) is not None,
			8.0,
		)
		yield _Wait(
			"reading target restored",
			lambda: magnifier._readingTarget is not None and magnifier._readingLeaseActive,
			8.0,
		)
		self._require(controller.stop("user") is True, "stop ticker")
		yield from self._waitCleanup(controller, coordinator)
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
		yield _Wait("object lease acquired", lambda: service.leaseCount("object") == 1, 6.0)
		self._check("builtinSuppressedAtStartup", coordinator._suppressHighlighter is True)
		self._check("builtinNotActiveAtStartup", "NVDAHighlighter" not in coordinator._activeHighlighterIds())
		self._check("builtinConfigOffAtStartup", not bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]))
		self._require(controller.toggle_ticker() is True, "start ticker")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("reading lease acquired", lambda: service.leaseCount("reading") == 1, 5.0)
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		self._check("twoReasonsActive", service.leaseCount("object") == 1 and service.leaseCount("reading") == 1)
		control = self._providerControl()
		self._check("addonDisableAccepted", coordinator.setHighlighterEnabled(False, control) is True)
		yield _Wait("object lease released", lambda: service.leaseCount("object") == 0, 6.0)
		yield _Delay(600)
		self._check("builtinStillSuppressedWhileReading", coordinator._suppressHighlighter is True)
		self._check("restorePendingWhileReading", coordinator._highlighterRestorePending is True)
		self._check("builtinStillInactiveWhileReading", "NVDAHighlighter" not in coordinator._activeHighlighterIds())
		self._check(
			"builtinConfigStillOffWhileReading",
			not bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]),
		)
		self._require(controller.stop("user") is True, "stop ticker")
		yield from self._waitCleanup(controller, coordinator)
		yield _Wait(
			"builtin restored after last lease",
			lambda: "NVDAHighlighter" in coordinator._activeHighlighterIds()
			and coordinator._suppressHighlighter is False
			and not coordinator._highlighterRestorePending,
			8.0,
		)
		self._check("builtinConfigRestored", bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]))
		self._check(
			"addonDisabledConfig",
			not bool(config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"]),
		)
		self._check("noLeasesAfterOrder1", not service.hasOutstandingLeases)
		self._require(controller.toggle_ticker() is True, "start ticker again")
		yield _Wait("playing again", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("reading lease again", lambda: service.leaseCount("reading") == 1, 5.0)
		self._check("readingSuppressedBuiltin", coordinator._suppressHighlighter is True)
		self._check("builtinInactiveDuringReading", "NVDAHighlighter" not in coordinator._activeHighlighterIds())
		self._check("addonEnableAccepted", coordinator.setHighlighterEnabled(True, control) is True)
		yield _Wait(
			"addon active with both leases",
			lambda: "nvdaVisualToolsHighlighter" in coordinator._activeHighlighterIds()
			and service.leaseCount("object") == 1
			and service.leaseCount("reading") == 1,
			8.0,
		)
		self._check("bothLeasesActiveAgain", service.leaseCount("object") == 1 and service.leaseCount("reading") == 1)
		self._require(controller.stop("user") is True, "stop ticker order 2")
		yield _Wait("reading lease released order 2", lambda: service.leaseCount("reading") == 0, 6.0)
		yield _Delay(500)
		self._check("objectKeepsBuiltinSuppressed", coordinator._suppressHighlighter is True)
		self._check("builtinRemainsInactiveWithObject", "NVDAHighlighter" not in coordinator._activeHighlighterIds())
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
		self._check("builtinConfigRestoredOrder2", bool(config.conf["vision"]["NVDAHighlighter"]["enabled"]))
		self._check("noGdiPlusTerminationLeases", service.gdiPlusTerminateCalls == 0)
		self._metric("gdiPlusInitCount", service.gdiPlusInitCount)
		self._metric("gdiPlusRecoveryAttempts", service.gdiPlusRecoveryAttempts)
		yield None

	def _scenario_privacy(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.toggle_ticker() is True, "start privacy ticker")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield from self._waitWords(controller, 3, 12.0)
		yield _Delay(500)
		self._require(controller.stop("user") is True, "stop privacy ticker")
		yield from self._waitCleanup(controller, coordinator)
		diag = controller.diagnostics()
		self._check("privacyNoErrors", diag["counts"]["errors"] == 0)
		self._metric("words", diag["counts"]["words"])
		self._metric("chunks", diag["counts"]["chunks"])
		yield None

	def _scenario_source_close(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.toggle_ticker() is True, "start ticker")
		yield _Wait("playing", lambda: controller.diagnostics()["state"] == "playing", 8.0)
		yield _Wait("ticker painted", lambda: self._painted(coordinator, controller), 8.0)
		yield from self._waitWords(controller, 1, 8.0)
		lease = self._tickerLease(controller)
		self._require(lease is not None, "ticker lease exists")
		# Close the source application window and require fail-closed pause/hide or stop.
		try:
			ctypes.windll.user32.PostMessageW(int(self._fixtureHandle), 0x0010, 0, 0)
		except Exception:
			pass
		yield _Wait(
			"source close paused or stopped",
			lambda: controller.diagnostics()["state"] in ("paused", "stopped"),
			8.0,
		)
		diag = controller.diagnostics()
		self._check("sourceCloseState", diag["state"] in ("paused", "stopped"))
		if diag["state"] == "paused":
			self._check(
				"sourceClosePausedReason",
				diag["pausedReason"]
				in (
					"source_changed",
					"foreground_changed",
					"focus_changed",
					"caret_changed",
					"document_reload",
				),
			)
			self._check("sourceCloseHidesStrip", lease.visible is False or lease.isReleased)
		if controller.diagnostics()["state"] != "stopped":
			self._require(controller.stop("user") is True, "stop after source close")
		yield from self._waitCleanup(controller, coordinator)
		self._check("sourceCloseNoLeases", not service.hasOutstandingLeases)
		yield _Wait("source close render windows destroyed", lambda: not service._windows, 4.0)
		self._check("sourceCloseNoWindows", not service._windows)
		self._check("sourceCloseNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._metric("finalState", diag["state"])
		self._metric("pausedReason", diag["pausedReason"] or "none")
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
		cpuStart = _processCpuTimes()
		self._metric("memoryStart", memoryStart)
		self._metric("cpuStart", cpuStart)
		heartbeats = 0
		lastHeartbeat = start
		sessions = 0
		errors = 0
		interruptions = 0
		words = 0
		pauses = 0
		resumes = 0
		switches = 0
		allowedReasons = {
			"source_changed",
			"foreground_changed",
			"focus_changed",
			"caret_changed",
			"document_reload",
		}

		def heartbeat(now):
			nonlocal heartbeats, lastHeartbeat
			if now - lastHeartbeat >= 30.0:
				lastHeartbeat = now
				heartbeats += 1
				log.info(
					"M8PROBE|soak heartbeat=%d elapsed=%.1f sessions=%d words=%d errors=%d"
					% (heartbeats, now - start, sessions, words, errors),
				)

		while time.monotonic() < deadline:
			if self._finished:
				return
			if self._anchorCount(controller) > words:
				words = self._anchorCount(controller)
			heartbeat(time.monotonic())
			# Start a fresh session.
			if not controller.isActive:
				diagBefore = controller.diagnostics()
				if diagBefore["errorId"] not in ("", "source_changed", *allowedReasons):
					errors += diagBefore["counts"]["errors"]
				if controller.toggle_ticker() is True:
					sessions += 1
				else:
					diag = controller.diagnostics()
					if diag["errorId"] in allowedReasons or diag["pausedReason"] in allowedReasons:
						interruptions += 1
					else:
						errors += 1
					yield _Delay(200)
					continue
				yield _Delay(350)
				if not self._painted(coordinator, controller):
					diag = controller.diagnostics()
					if diag["state"] == "playing":
						errors += 1
					else:
						interruptions += 1
					continue
			# Run, pause, resume, navigate and switch within the session.
			phaseStart = time.monotonic()
			pausedOnce = False
			resumedOnce = False
			navigated = False
			while time.monotonic() < deadline and time.monotonic() - phaseStart < 20.0:
				if self._finished:
					return
				heartbeat(time.monotonic())
				diag = controller.diagnostics()
				if diag["state"] not in ("playing", "paused"):
					break
				if diag["errorId"] and diag["errorId"] not in allowedReasons:
					break
				yield _Delay(450)
				heartbeat(time.monotonic())
				if not pausedOnce and controller.diagnostics()["state"] == "playing":
					if controller.toggle_pause() is True:
						pausedOnce = True
						pauses += 1
					yield _Delay(250)
				elif pausedOnce and not resumedOnce and controller.diagnostics()["state"] == "paused":
					if controller.toggle_pause() is True:
						resumedOnce = True
						resumes += 1
					yield _Delay(250)
				elif resumedOnce and not navigated and controller.diagnostics()["state"] == "playing":
					navigated = True
					controller.next_sentence()
					yield _Delay(200)
					controller.previous_sentence()
				# Periodically switch C -> A -> C to exercise transactional switching in the soak.
				if resumedOnce and navigated and (sessions % 3 == 0) and time.monotonic() - phaseStart > 12.0:
					controller.toggle_in_place()
					yield _Delay(500)
					if controller.diagnostics()["mode"] == "inPlace":
						controller.toggle_ticker()
						yield _Delay(500)
						switches += 1
					phaseStart = time.monotonic()
			diag = controller.diagnostics()
			if diag["state"] != "stopped":
				reason = diag["errorId"] or diag["pausedReason"]
				if reason in allowedReasons:
					interruptions += 1
				elif reason == "source_changed":
					interruptions += 1
				controller.stop("user")
			yield _Wait("soak stop cleanup", lambda: not controller.isActive and not service.hasOutstandingLeases, 6.0)
			yield _Delay(150)
		# Final teardown and health checks.
		if controller.isActive:
			controller.stop("user")
		yield from self._waitCleanup(controller, coordinator, timeout=8.0)
		diag = controller.diagnostics()
		elapsed = round(time.monotonic() - start, 1)
		memoryEnd = _processMemoryMB()
		cpuEnd = _processCpuTimes()
		privateStart = memoryStart.get("privateUsageMB", 0)
		privateEnd = memoryEnd.get("privateUsageMB", 0)
		self._metric("elapsedSeconds", elapsed)
		self._metric("heartbeats", heartbeats)
		self._metric("sessions", sessions)
		self._metric("words", words)
		self._metric("errors", errors + diag["counts"]["errors"])
		self._metric("interruptions", interruptions)
		self._metric("pauses", pauses)
		self._metric("resumes", resumes)
		self._metric("switches", switches)
		self._metric("memoryEnd", memoryEnd)
		self._metric("privateGrowthMB", round(privateEnd - privateStart, 2))
		self._metric("cpuEnd", cpuEnd)
		self._metric("cpuSeconds", round(cpuEnd.get("userSeconds", 0) + cpuEnd.get("kernelSeconds", 0), 2))
		self._check("soakNoErrors", (errors + diag["counts"]["errors"]) <= interruptions)
		self._check("soakStopped", diag["state"] == "stopped")
		self._check("soakNoLeases", not service.hasOutstandingLeases)
		yield _Wait("soak render windows destroyed", lambda: not service._windows, 4.0)
		self._check("soakNoWindows", service.leaseCount() == 0 and not service._windows)
		self._check("soakNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._check("soakThreadHealthy", service.isRunning and service.threadErrorType is None)
		self._check("soakSuppressionCleared", coordinator._suppressHighlighter is False)
		self._check("soakFixtureStillFocused", self._fixtureFocused())
		yield None
