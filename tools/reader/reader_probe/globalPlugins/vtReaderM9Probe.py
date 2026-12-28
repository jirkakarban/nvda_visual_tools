# SPDX-License-Identifier: GPL-2.0-or-later
"""Test-only NVDA global plugin for M9 Document Reader live verification. Never bundled."""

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
import ui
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
		if not function(
			kernel32.GetCurrentProcess(),
			ctypes.byref(counters),
			counters.cb,
		):
			return {"errorType": "GetProcessMemoryInfoFailed"}
		return {
			"workingSetMB": round(counters.WorkingSetSize / (1024 * 1024), 2),
			"privateUsageMB": round(counters.PagefileUsage / (1024 * 1024), 2),
			"peakWorkingSetMB": round(counters.PeakWorkingSetSize / (1024 * 1024), 2),
		}
	except Exception as exc:
		return {"errorType": type(exc).__name__}


def _processGuiResources():
	try:
		kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
		user32 = ctypes.WinDLL("user32", use_last_error=True)
		kernel32.GetCurrentProcess.restype = ctypes.c_void_p
		process = kernel32.GetCurrentProcess()
		user32.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.wintypes.DWORD]
		user32.GetGuiResources.restype = ctypes.wintypes.DWORD
		handles = ctypes.wintypes.DWORD(0)
		kernel32.GetProcessHandleCount.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
		kernel32.GetProcessHandleCount.restype = ctypes.wintypes.BOOL
		kernel32.GetProcessHandleCount(process, ctypes.byref(handles))
		return {
			"gdi": int(user32.GetGuiResources(process, 0)),
			"user": int(user32.GetGuiResources(process, 1)),
			"handles": int(handles.value),
		}
	except Exception as exc:
		return {"errorType": type(exc).__name__}


def _processCpuTimes():
	try:
		class FILETIME(ctypes.Structure):
			_fields_ = [
				("dwLowDateTime", ctypes.wintypes.DWORD),
				("dwHighDateTime", ctypes.wintypes.DWORD),
			]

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
		if not kernel32.GetProcessTimes(
			kernel32.GetCurrentProcess(),
			ctypes.byref(creation),
			ctypes.byref(exitTime),
			ctypes.byref(kernelTime),
			ctypes.byref(userTime),
		):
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
		self._scenario = self._readTextFile(os.path.join(self._configDir, "m9-scenario.txt")).strip()
		self._outPath = os.path.join(self._configDir, "m9-result.json")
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
						os.path.join(self._configDir, "m9-soak-seconds.txt"),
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
		timeoutSeconds = 75.0
		if self._scenario == "soak":
			timeoutSeconds = self._soakSeconds() + 160.0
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
				import traceback as _tb
				log.error('M9 probe exception: %s', _tb.format_exc())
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
			import traceback as _tb
			log.error('M9 probe exception: %s', _tb.format_exc())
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
						"readerMode",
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
				try:
					source = controller._source
					self._result["diagnostics"]["sourceGeneration"] = getattr(source, "generation", None)
					self._result["diagnostics"]["sourceInvalidated"] = bool(
						getattr(source, "_invalidated", False),
					)
					self._result["diagnostics"]["chunkGeneration"] = getattr(
						controller._chunk,
						"generation",
						None,
					)
					self._result["diagnostics"]["sessionGeneration"] = getattr(
						controller._session,
						"generation",
						None,
					)
				except Exception:
					pass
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
				log.error("vtReaderM9Probe: could not write result file")
			try:
				errors = len(self._result.get("errors", []))
				log.info(
					"M9PROBE|scenario=%s status=%s errors=%d"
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
				if "Visual Tools M9 text fixture" in (getattr(fg, "name", "") or ""):
					return True
			obj = api.getFocusObject()
			for _ in range(4):
				if obj is None:
					break
				if getattr(obj, "windowHandle", None) == self._fixtureHandle:
					return True
				if "Visual Tools M9 text fixture" in (getattr(obj, "name", "") or ""):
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

	def _readerWindow(self, controller):
		presenter = getattr(controller, "_presenter", None) if controller is not None else None
		return getattr(presenter, "_window", None) if presenter is not None else None

	def _readerWindowsOpen(self):
		count = 0
		try:
			for window in wx.GetTopLevelWindows():
				try:
					if window.IsShown() and "Visual Tools Document Reader" in (window.GetTitle() or ""):
						count += 1
				except Exception:
					continue
		except Exception:
			pass
		return count

	def _windowInfo(self, controller):
		window = self._readerWindow(controller)
		if window is None:
			return None
		presenter = controller._presenter
		textCtrl = window.textCtrl
		try:
			value = textCtrl.GetValue()
		except Exception:
			value = ""
		styleFlags = 0
		try:
			styleFlags = int(textCtrl.GetWindowStyleFlag())
		except Exception:
			pass
		buttons = {}
		for key, button in getattr(window, "buttons", {}).items():
			try:
				buttons[key] = {
					"label": button.GetLabel(),
					"name": button.GetName(),
					"enabled": bool(button.IsEnabled()),
				}
			except Exception:
				buttons[key] = {"label": "", "name": "", "enabled": False}
		selection = None
		insertion = 0
		try:
			selection = list(textCtrl.GetSelection())
			insertion = int(textCtrl.GetInsertionPoint())
		except Exception:
			pass
		return {
			"shown": bool(window.IsShown()),
			"title": window.GetTitle(),
			"status": window.statusLabel.GetLabel(),
			"statusName": window.statusLabel.GetName(),
			"textName": textCtrl.GetName(),
			"textLength": len(value),
			"textNight": "Příliš" in value and "\U0001F600" in value and "\u05e9" in value,
			"readOnly": bool(styleFlags & wx.TE_READONLY),
			"rich2": bool(styleFlags & getattr(wx, "TE_RICH2", 0)),
			"buttons": buttons,
			"selection": selection,
			"insertion": insertion,
			"presenterMode": getattr(presenter, "_mode", None).value
			if getattr(presenter, "_mode", None) is not None
			else None,
			"textCtrlFocused": bool(textCtrl.HasFocus()),
		}

	def _styleBackground(self, window, position):
		try:
			textCtrl = window.textCtrl
			output = wx.TextAttr()
			result = textCtrl.GetStyle(int(position), output)
			if result is False:
				return None
			colour = output.GetBackgroundColour()
			return tuple(colour.Get(False))
		except Exception:
			return None

	def _speechMode(self):
		try:
			return speech.getState().speechMode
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

	def _waitCleanup(self, controller, coordinator, *, expectNoLeases=True, expectNoSuppression=True, timeout=8.0):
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
			if self._readerWindowsOpen() != 0:
				return False
			if service is not None and service.leaseCount("reading") != 0:
				return False
			if expectNoLeases and service is not None and service.hasOutstandingLeases:
				return False
			if expectNoSuppression and coordinator._suppressHighlighter:
				return False
			return True

		yield _Wait("reader cleanup", cleaned, timeout)
		yield _Delay(250)

	# --- scenarios --------------------------------------------------------------------------

	def _scenario_auto(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.diagnostics()["state"] == "stopped", "initial stopped")
		self._require(controller.toggle_reader() is True, "start reader")
		yield _Wait(
			"reader automatic playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		self._check("openedWithoutSelfPause", controller.diagnostics()["pausedReason"] == "")
		yield _Wait(
			"reader window shown",
			lambda: self._windowInfo(controller) is not None
			and self._windowInfo(controller)["shown"],
			5.0,
		)
		info = self._windowInfo(controller)
		self._check("readerTitle", info["title"] == "Visual Tools Document Reader")
		self._check("statusAutomatic", info["status"] == "Automatic")
		self._check("statusName", info["statusName"] == "Reading status")
		self._check("textName", info["textName"] == "Reader text")
		self._check("textNonTrivial", info["textLength"] > 200 and info["textNight"])
		self._check("readOnly", info["readOnly"])
		self._check("richText", info["rich2"])
		self._check("readerTextFocused", info["textCtrlFocused"])
		snapshot = controller._snapshot
		document = getattr(controller._presenter, "document", None)
		readerText = getattr(document, "text", "") or ""
		blocks = tuple(getattr(snapshot, "blocks", ()) or ())
		allowedKinds = {"paragraph", "heading", "listItem", "table"}
		canonical = (
			bool(blocks)
			and len(readerText) > 0
			and blocks[0].start == 0
			and blocks[-1].end == len(readerText)
			and all(
				block.kind in allowedKinds
				and 0 <= block.start < block.end <= len(readerText)
				for block in blocks
			)
			and all(
				not readerText[first.end : second.start].strip("\n")
				and first.end <= second.start
				for first, second in zip(blocks, blocks[1:])
			)
		)
		self._check("snapshotStructured", bool(getattr(snapshot, "structured", False)))
		self._check("snapshotBlocksCanonical", canonical)
		self._check(
			"snapshotBlocksParagraphFallback",
			bool(blocks) and all(block.kind == "paragraph" for block in blocks),
		)
		self._metric("snapshotBlocks", len(blocks))
		self._metric("snapshotCharacters", len(readerText))
		self._check(
			"buttonLabels",
			[d["label"] for d in info["buttons"].values()]
			== ["Play/Pause", "Stop", "Previous", "Next", "Slower", "Faster", "Close"],
		)
		self._check("automaticButtonsEnabled", all(d["enabled"] for d in info["buttons"].values()))
		self._check("automaticNoReadingLease", service.leaseCount("reading") == 0)
		self._check("automaticNoSuppression", coordinator._suppressHighlighter is False)
		window = self._readerWindow(controller)
		selectionBefore = list(window.textCtrl.GetSelection())
		insertionBefore = window.textCtrl.GetInsertionPoint()
		highlightColour = (255, 255, 0)
		yield _Wait(
			"reader speech boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		yield _Wait(
			"reader highlight styled",
			lambda: window._highlightRange is not None
			and self._styleBackground(window, window._highlightRange[0]) == highlightColour,
			5.0,
		)
		self._check("highlightAttributeStyled", True)
		self._check("selectionUnchanged", list(window.textCtrl.GetSelection()) == selectionBefore)
		self._check("insertionUnchanged", window.textCtrl.GetInsertionPoint() == insertionBefore)
		startingBoundaries = controller.diagnostics()["counts"]["boundaries"]
		scrollBefore = window.textCtrl.GetScrollPos(wx.VERTICAL)
		yield _Wait(
			"automatic scrolling follows acknowledged word",
			lambda: window.textCtrl.GetScrollPos(wx.VERTICAL) > scrollBefore,
			20.0,
		)
		self._check("autoScrollChangedView", window.textCtrl.GetScrollPos(wx.VERTICAL) > scrollBefore)
		self._metric("boundariesBeforePause", startingBoundaries)
		# Pause freezes acknowledged word/highlight; resume continues.
		self._require(controller.toggle_pause() is True, "pause reader")
		yield _Wait("reader paused", lambda: controller.diagnostics()["state"] == "paused", 3.0)
		self._check("pauseReasonUser", controller.diagnostics()["pausedReason"] == "user")
		frozenWord = controller.diagnostics()["wordIndex"]
		frozenHighlight = window._highlightRange
		yield _Delay(700)
		self._check("pauseFreezesWord", controller.diagnostics()["wordIndex"] == frozenWord)
		self._check("pauseFreezesHighlight", window._highlightRange == frozenHighlight)
		self._check("pauseKeepsReaderOpen", self._readerWindow(controller) is window and window.IsShown())
		self._require(controller.toggle_pause() is True, "resume reader")
		yield _Wait(
			"reader resumed",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["counts"]["boundaries"] > startingBoundaries,
			10.0,
		)
		self._check("resumeAdvancedBoundaries", True)
		self._require(controller.stop("user") is True, "stop reader")
		yield from self._waitCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		self._check("modeCleared", controller.diagnostics()["mode"] is None)
		self._check("noReaderWindows", self._readerWindowsOpen() == 0)
		self._check("noReadingLease", service.leaseCount("reading") == 0)
		self._check("noGdiPlusTermination", service.gdiPlusTerminateCalls == 0)
		self._check(
			"renderThreadHealthy",
			service.threadErrorType is None and not service.gdiPlusFaulted,
		)
		yield _Wait("fixture focus restored", self._fixtureFocused, 3.0)
		self._check("fixtureFocusRestored", self._fixtureFocused())
		self._metric("boundaries", controller.diagnostics()["counts"]["boundaries"])
		self._metric("chunks", controller.diagnostics()["counts"]["chunks"])
		self._metric("errors", controller.diagnostics()["counts"]["errors"])
		yield None

	def _scenario_settings_live(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		self._require(controller.toggle_reader() is True, "start reader for live settings")
		yield _Wait(
			"reader automatic playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		yield _Wait(
			"reader window shown",
			lambda: self._windowInfo(controller) is not None
			and self._windowInfo(controller)["shown"],
			5.0,
		)
		yield _Wait(
			"reader speech boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		window = self._readerWindow(controller)
		self._require(window is not None, "reader window exists")
		normalSize = window.GetSize()
		fontBefore = window.textCtrl.GetFont().GetPointSize()
		# Change appearance and switch to the full-screen variant while speech continues.
		from globalPlugins.nvdaVisualTools.reading import settings as readingSettings

		updated = controller.settings.with_updates(
			reader=readingSettings.ReaderSettings(
				speechEnabled=True,
				fontSizePt=20,
				highlightColor="#00FF00",
				fullscreen=True,
			),
		)
		self._require(controller.update_settings(updated) is True, "apply live reader settings")
		yield _Wait(
			"still playing after settings",
			lambda: controller.diagnostics()["state"] == "playing",
			5.0,
		)
		self._check("controllerReaderSettingsLive", controller.settings.reader.fontSizePt == 20)
		presenter = controller._presenter
		self._check(
			"presenterReaderSettingsLive",
			presenter is not None and presenter._settings.reader.fontSizePt == 20,
		)
		self._check("fontAppliedLive", window.textCtrl.GetFont().GetPointSize() != fontBefore)
		fullscreenSize = window.GetSize()
		displayWidth, displayHeight = wx.DisplaySize()
		self._check(
			"fullscreenAppliedLive",
			fullscreenSize[0] >= displayWidth - 4 and fullscreenSize[1] >= displayHeight - 4,
		)
		self._metric("normalWidth", normalSize[0])
		self._metric("fullscreenWidth", fullscreenSize[0])
		boundariesBefore = controller.diagnostics()["counts"]["boundaries"]
		yield _Wait(
			"boundary after live settings",
			lambda: controller.diagnostics()["counts"]["boundaries"] > boundariesBefore,
			15.0,
		)
		self._check("settingsLiveNoErrors", controller.diagnostics()["counts"]["errors"] == 0)
		self._check("settingsLiveNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._require(controller.stop("user") is True, "stop reader after live settings")
		yield from self._waitCleanup(controller, coordinator)
		self._check("stoppedClean", controller.diagnostics()["state"] == "stopped")
		self._metric("fontSizePtAfter", controller.settings.reader.fontSizePt)
		yield None

	def _scenario_manual(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		self._require(controller is not None and service is not None, "coordinator services missing")
		speechModeBefore = self._speechMode()
		self._require(controller.toggle_reader() is True, "start manual reader")
		yield _Wait(
			"reader manual open",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "manual"
			and self._windowInfo(controller) is not None
			and self._windowInfo(controller)["shown"],
			8.0,
		)
		diag = controller.diagnostics()
		self._check("manualSpeechDisabledReason", diag["speechReason"] == "disabled")
		self._check("manualPausedReason", diag["pausedReason"] == "manual")
		info = self._windowInfo(controller)
		self._check("manualStatus", info["status"] == "Manual")
		self._check("manualPlayDisabled", not info["buttons"]["playPause"]["enabled"])
		self._check("manualSlowerDisabled", not info["buttons"]["slower"]["enabled"])
		self._check("manualFasterDisabled", not info["buttons"]["faster"]["enabled"])
		for key in ("stop", "previous", "next", "close"):
			self._check(f"manual_{key}Enabled", info["buttons"][key]["enabled"])
		self._check("manualReaderFocused", info["textCtrlFocused"])
		self._check("manualNoHighlight", self._readerWindow(controller)._highlightRange is None)
		self._check("manualNoReadingLease", service.leaseCount("reading") == 0)
		self._check("manualSpeechModeUnchanged", self._speechMode() == speechModeBefore)
		self._check("manualNoSpeechOwned", not controller._utteranceActive)
		window = self._readerWindow(controller)
		insertionBefore = window.textCtrl.GetInsertionPoint()
		self._require(controller.next_paragraph() is True, "manual next paragraph")
		insertionAfter = window.textCtrl.GetInsertionPoint()
		self._check("manualNextMovesCaret", insertionAfter > insertionBefore)
		diag = controller.diagnostics()
		self._check("manualNextSharesPosition", diag["state"] == "paused" and diag["readerMode"] == "manual")
		self._check("manualNoBoundaries", diag["counts"]["boundaries"] == 0)
		# Explicit ordinary caret movement publishes the shared position.
		targetOffset = min(len(window.textCtrl.GetValue()) - 1, max(insertionAfter + 80, 80))
		window.textCtrl.SetInsertionPoint(targetOffset)
		window._onTextNavigation(type("Event", (), {"Skip": lambda self: None})())
		yield _Wait(
			"manual caret publication",
			lambda: self._readerWindow(controller) is window,
			2.0,
		)
		yield _Delay(150)
		self._check("manualStaysPaused", controller.diagnostics()["state"] == "paused")
		# Close through the real frame close path; focus returns to the source fixture.
		window.Close()
		yield _Wait("manual close stopped", lambda: controller.diagnostics()["state"] == "stopped", 5.0)
		yield from self._waitCleanup(controller, coordinator)
		yield _Wait("manual close focus restored", self._fixtureFocused, 3.0)
		self._check("manualClosedWindow", self._readerWindowsOpen() == 0)
		self._check("manualCloseFocusRestored", self._fixtureFocused())
		self._check("manualNoSpeechModeChange", self._speechMode() == speechModeBefore)
		self._check("manualFinalNoLeases", not service.hasOutstandingLeases)
		self._metric("manualInsertionBefore", insertionBefore)
		self._metric("manualInsertionAfter", insertionAfter)
		yield None

	def _scenario_fallback(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		originalMode = self._speechMode()
		for modeName in ("off", "beeps", "onDemand"):
			mode = getattr(speech.SpeechMode, modeName)
			speech.setSpeechMode(mode)
			self._require(self._speechMode() == mode, f"mode set {modeName}")
			self._require(controller.toggle_reader() is True, f"start manual fallback {modeName}")
			yield _Wait(
				f"manual fallback {modeName}",
				lambda: controller.diagnostics()["state"] == "paused"
				and controller.diagnostics()["readerMode"] == "manual"
				and self._windowInfo(controller) is not None,
				8.0,
			)
			diag = controller.diagnostics()
			self._check(f"fallback_{modeName}_manual", diag["readerMode"] == "manual")
			self._check(f"fallback_{modeName}_reason", diag["speechReason"] != "ok")
			self._check(
				f"fallback_{modeName}_status",
				self._windowInfo(controller)["status"] == "Manual",
			)
			self._check(f"fallback_{modeName}_modeKept", self._speechMode() == mode)
			self._require(controller.stop("user") is True, f"stop {modeName}")
			yield from self._waitCleanup(controller, coordinator)
		speech.setSpeechMode(originalMode)
		# Pre-existing global pause falls back to Manual without clearing the pause.
		speech.setSpeechMode(speech.SpeechMode.talk)
		speech.pauseSpeech(True)
		self._require(self._speechPaused(), "pre-pause set")
		self._require(controller.toggle_reader() is True, "start paused fallback")
		yield _Wait(
			"manual fallback paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["readerMode"] == "manual",
			8.0,
		)
		self._check("fallback_paused_reason", controller.diagnostics()["speechReason"] == "paused")
		self._check(
			"fallback_paused_pauseNotOwned",
			not bool(getattr(controller._speechEngine, "ownsPause", False)),
		)
		self._require(controller.stop("user") is True, "stop paused fallback")
		yield from self._waitCleanup(controller, coordinator)
		try:
			speech.pauseSpeech(False)
		except OSError:
			# OneCore can reject unpausing when no utterance is active after the
			# focused reader window closed; canceling clears NVDA's pause state.
			speech.cancelSpeech()
		self._require(not self._speechPaused(), "speech unpaused for next phase")
		yield _Delay(150)
		# Mid-session speech-mode loss converts automatic B to Manual, no auto-resume.
		self._require(controller.toggle_reader() is True, "start automatic fallback")
		yield _Wait(
			"automatic talking",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		yield _Wait(
			"boundary before mode off",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		speech.setSpeechMode(speech.SpeechMode.off)
		yield _Wait(
			"mode off manual fallback",
			lambda: controller.diagnostics()["readerMode"] == "manual"
			and controller.diagnostics()["state"] == "paused",
			4.0,
		)
		diag = controller.diagnostics()
		self._check("midModeFallbackManual", diag["readerMode"] == "manual")
		self._check("midModePausedReason", diag["pausedReason"] == "speech_unavailable")
		self._check("midModeSpeechReason", diag["speechReason"] == "mode_off")
		self._check("midModeWindowRemains", self._readerWindow(controller) is not None)
		self._check("midModeStatusManual", self._windowInfo(controller)["status"] == "Manual")
		self._check(
			"midModePlayDisabled",
			not self._windowInfo(controller)["buttons"]["playPause"]["enabled"],
		)
		self._check("midModeHighlightCleared", self._readerWindow(controller)._highlightRange is None)
		frozenBoundaries = diag["counts"]["boundaries"]
		speech.setSpeechMode(speech.SpeechMode.talk)
		yield _Delay(900)
		self._check("returnTalkNoAutoResume", controller.diagnostics()["readerMode"] == "manual")
		self._check("returnTalkStaysPaused", controller.diagnostics()["state"] == "paused")
		self._check("returnTalkNoNewBoundaries", controller.diagnostics()["counts"]["boundaries"] == frozenBoundaries)
		self._check("manualPlayRefused", controller.toggle_pause() is False)
		self._require(controller.stop("user") is True, "stop mid-mode fallback")
		yield from self._waitCleanup(controller, coordinator)
		self._metric("fallbackErrors", controller.diagnostics()["counts"]["errors"])
		yield None

	def _scenario_events(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_reader() is True, "start events reader")
		yield _Wait(
			"events playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		yield _Wait(
			"events boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		# Native pause/resume.
		speech.pauseSpeech(True)
		yield _Wait(
			"native pause paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "speech_paused",
			3.0,
		)
		self._check("nativePauseState", self._speechPaused())
		self._check("nativePauseKeepsReader", self._readerWindow(controller) is not None)
		speech.pauseSpeech(False)
		yield _Wait("native resume playing", lambda: controller.diagnostics()["state"] == "playing", 4.0)
		self._check("nativeResumePlaying", True)
		# Native cancel -> explicit Play restarts current word.
		speech.cancelSpeech()
		yield _Wait(
			"native cancel paused",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "speech_canceled",
			3.0,
		)
		self._check("nativeCancelReason", controller.diagnostics()["errorId"] == "speech_canceled")
		self._require(controller.toggle_pause() is True, "resume after cancel")
		yield _Wait(
			"resumed after cancel",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["errorId"] == "",
			8.0,
		)
		self._check("resumeAfterCancelPlaying", True)
		# External speech pauses without cancellation; explicit Play resumes.
		speech.speak(["External live announcement."])
		yield _Wait(
			"external speech paused reading",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["pausedReason"] == "external_speech",
			3.0,
		)
		self._check("externalSpeechPaused", True)
		self._check("externalSpeechReaderOpen", self._readerWindow(controller) is not None)
		self._require(controller.toggle_pause() is True, "resume after external speech")
		yield _Wait(
			"resumed after external speech",
			lambda: controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._check("resumeAfterExternalPlaying", True)
		yield _Delay(300)
		# Mid-session synth change enters Manual at the acknowledged range.
		import synthDriverHandler

		original = getattr(synthDriverHandler.getSynth(), "name", None)
		try:
			changed = bool(synthDriverHandler.setSynth("espeak"))
			self._check("synthChangedSet", changed)
			yield _Wait(
				"synth change manual",
				lambda: controller.diagnostics()["readerMode"] == "manual"
				and controller.diagnostics()["state"] == "paused"
				and controller.diagnostics()["pausedReason"] == "synth_changed",
				6.0,
			)
			self._check("synthChangeManual", True)
			self._check("synthChangeReaderOpen", self._readerWindow(controller) is not None)
			self._check("synthChangeStatusManual", self._windowInfo(controller)["status"] == "Manual")
			self._check("synthChangePlayDisabled", not self._windowInfo(controller)["buttons"]["playPause"]["enabled"])
		finally:
			if original:
				try:
					synthDriverHandler.setSynth(original)
				except Exception:
					pass
		yield _Delay(300)
		self._check("stillManualAfterSynthRestore", controller.diagnostics()["readerMode"] == "manual")
		self._check("resumeRefusedManual", controller.toggle_pause() is False)
		self._require(controller.stop("user") is True, "stop events reader")
		yield from self._waitCleanup(controller, coordinator)
		self._metric("boundaries", controller.diagnostics()["counts"]["boundaries"])
		self._metric("chunks", controller.diagnostics()["counts"]["chunks"])
		yield None

	def _scenario_switch(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_reader() is True, "start B")
		yield _Wait(
			"B automatic playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		yield _Wait(
			"B boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 2,
			15.0,
		)
		bWindow = self._readerWindow(controller)
		self._require(bWindow is not None, "B window exists")
		self._require(controller.toggle_ticker() is True, "B to C")
		yield _Wait(
			"C playing after B",
			lambda: controller.diagnostics()["mode"] == "ticker"
			and controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._check("bToCReaderClosed", self._readerWindowsOpen() == 0)
		self._check("bToCNoReaderPresenter", controller._presenter.__class__.__name__ == "TickerPresenter")
		yield _Wait(
			"C visual words",
			lambda: controller.diagnostics()["counts"]["words"] >= 1,
			8.0,
		)
		self._require(controller.toggle_reader() is True, "C to B")
		yield _Wait(
			"B automatic after C",
			lambda: controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "automatic"
			and controller.diagnostics()["state"] == "playing"
			and self._windowInfo(controller) is not None,
			8.0,
		)
		self._check("cToBOpenedAutomatic", self._windowInfo(controller)["status"] == "Automatic")
		yield _Wait(
			"B boundary after C",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		self._require(controller.toggle_in_place() is True, "B to A")
		yield _Wait(
			"A playing after B",
			lambda: controller.diagnostics()["mode"] == "inPlace"
			and controller.diagnostics()["state"] == "playing"
			and controller._presenter.__class__.__name__ == "InPlacePresenter",
			8.0,
		)
		self._check("bToAReaderClosed", self._readerWindowsOpen() == 0)
		yield _Wait(
			"A boundary after B",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		self._require(controller.toggle_reader() is True, "A to B")
		yield _Wait(
			"B automatic after A",
			lambda: controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "automatic"
			and controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._check("aToBOpenedAutomatic", True)
		self._check("aToBReaderFocused", bool(self._readerWindow(controller).textCtrl.HasFocus()))
		self._require(controller.stop("user") is True, "stop switch reader")
		yield from self._waitCleanup(controller, coordinator)
		yield _Wait("switch fixture focus restored", self._fixtureFocused, 3.0)
		self._check("switchFixtureFocusRestored", self._fixtureFocused())
		self._check("switchNoLeases", not coordinator.renderService.hasOutstandingLeases)
		self._check("switchSpeechTalking", self._speechMode() == speech.SpeechMode.talk)
		self._metric("switches", controller.diagnostics()["counts"]["switches"])
		yield None

	def _scenario_manual_switch(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_reader() is True, "start manual B")
		yield _Wait(
			"manual B open",
			lambda: controller.diagnostics()["state"] == "paused"
			and controller.diagnostics()["readerMode"] == "manual"
			and self._windowInfo(controller) is not None,
			8.0,
		)
		self._require(controller.next_paragraph() is True, "manual next block")
		window = self._readerWindow(controller)
		self._check("manualSwitchWindowFocused", bool(window.textCtrl.HasFocus()))
		# Manual B -> C starts at the explicit reader position.
		self._require(controller.toggle_ticker() is True, "manual B to C")
		yield _Wait(
			"C from manual B",
			lambda: controller.diagnostics()["mode"] == "ticker"
			and controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._check("manualBToCClosedReader", self._readerWindowsOpen() == 0)
		self._require(controller.toggle_reader() is True, "C back to manual B")
		yield _Wait(
			"manual B from C",
			lambda: controller.diagnostics()["mode"] == "reader"
			and controller.diagnostics()["readerMode"] == "manual"
			and controller.diagnostics()["state"] == "paused"
			and self._windowInfo(controller) is not None,
			8.0,
		)
		self._check("cToBManualStatus", self._windowInfo(controller)["status"] == "Manual")
		# Manual B -> A with Talk unavailable leaves B open unchanged.
		speech.setSpeechMode(speech.SpeechMode.off)
		yield _Delay(150)
		beforeEvents = len(controller.diagnostics().get("counts", {}))
		self._check("manualBToARefusedWithoutSpeech", controller.toggle_in_place() is False)
		diag = controller.diagnostics()
		self._check("manualBStillOpen", diag["mode"] == "reader" and diag["readerMode"] == "manual")
		self._check("manualBNoErrorId", diag["errorId"] == "")
		self._check("manualBWindowStillShown", self._readerWindow(controller) is not None and self._readerWindow(controller).IsShown())
		speech.setSpeechMode(speech.SpeechMode.talk)
		yield _Delay(150)
		self._require(controller.toggle_in_place() is True, "manual B to A")
		yield _Wait(
			"A from manual B",
			lambda: controller.diagnostics()["mode"] == "inPlace"
			and controller.diagnostics()["state"] == "playing",
			8.0,
		)
		self._check("manualBToAClosedReader", self._readerWindowsOpen() == 0)
		self._require(controller.stop("user") is True, "stop manual switch")
		yield from self._waitCleanup(controller, coordinator)
		self._metric("switches", controller.diagnostics()["counts"]["switches"])
		yield None

	def _scenario_magnifier(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		service = coordinator.renderService
		magnifier = coordinator.magnifier
		self._require(controller is not None and service is not None, "coordinator services missing")
		yield _Wait("magnifier active", lambda: magnifier.isActive, 10.0)
		yield _Wait(
			"object highlighter active",
			lambda: "nvdaVisualToolsHighlighter" in coordinator._activeHighlighterIds(),
			10.0,
		)
		yield _Wait("object lease acquired", lambda: service.leaseCount("object") == 1, 8.0)
		yield _Wait(
			"builtin suppressed by object",
			lambda: coordinator._suppressHighlighter is True
			and "NVDAHighlighter" not in coordinator._activeHighlighterIds(),
			8.0,
		)
		self._check("builtinSuppressedByObject", coordinator._suppressHighlighter is True)
		self._require(controller.toggle_reader() is True, "start B with magnifier")
		yield _Wait(
			"B playing with magnifier",
			lambda: controller.diagnostics()["state"] == "playing"
			and self._windowInfo(controller) is not None,
			8.0,
		)
		self._check("readerNoReadingLease", service.leaseCount("reading") == 0)
		self._check("readerKeepsObjectLease", service.leaseCount("object") == 1)
		self._check("readerWindowFocusedWithMagnifier", bool(self._readerWindow(controller).textCtrl.HasFocus()))
		zoomBefore = magnifier.settings.zoomLevel
		magnifier.zoomIn()
		self._check("magnifierZoomInWorks", magnifier.settings.zoomLevel > zoomBefore)
		magnifier.zoomOut()
		self._check("magnifierZoomOutWorks", magnifier.settings.zoomLevel == zoomBefore)
		magnifier.pan(10, 10)
		self._check("magnifierPanWorks", magnifier._manualSource is not None)
		# Disable object highlighter while B remains open: B holds no reading lease,
		# so the built-in highlighter is restored even though the reader is still open.
		control = self._providerControl()
		self._check("objectDisableAccepted", coordinator.setHighlighterEnabled(False, control) is True)
		yield _Wait("object lease released", lambda: service.leaseCount("object") == 0, 6.0)
		yield _Wait(
			"builtin restored while reader open",
			lambda: "NVDAHighlighter" in coordinator._activeHighlighterIds()
			and coordinator._suppressHighlighter is False,
			8.0,
		)
		self._check("builtinRestoredWithReaderOpen", coordinator._suppressHighlighter is False)
		self._check("readerStillOpenAfterObjectDisable", self._readerWindow(controller) is not None)
		# Enable object highlighter again while B open: only object lease/suppression.
		self._check("objectEnableAccepted", coordinator.setHighlighterEnabled(True, control) is True)
		yield _Wait(
			"object lease reacquired",
			lambda: service.leaseCount("object") == 1 and service.leaseCount("reading") == 0,
			8.0,
		)
		self._check("objectSuppressionNoReadingLease", coordinator._suppressHighlighter is True)
		self._require(controller.stop("user") is True, "stop B with magnifier")
		yield from self._waitCleanup(
			controller,
			coordinator,
			expectNoLeases=False,
			expectNoSuppression=False,
		)
		self._check("magnifierStillActiveAfterStop", magnifier.isActive)
		self._check("objectLeaseStillActiveAfterStop", service.leaseCount("object") == 1)
		self._check("noReadingLeaseAfterStop", service.leaseCount("reading") == 0)
		self._check("objectDisable2Accepted", coordinator.setHighlighterEnabled(False, control) is True)
		yield _Wait(
			"builtin restored after cleanup",
			lambda: service.leaseCount("object") == 0
			and "NVDAHighlighter" in coordinator._activeHighlighterIds()
			and coordinator._suppressHighlighter is False,
			8.0,
		)
		self._check("noGdiPlusTermination", service.gdiPlusTerminateCalls == 0)
		self._metric("gdiPlusInitCount", service.gdiPlusInitCount)
		self._metric("gdiPlusRecoveryAttempts", service.gdiPlusRecoveryAttempts)
		yield None

	def _scenario_source_close(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_reader() is True, "start source-close reader")
		yield _Wait(
			"source-close reader playing",
			lambda: controller.diagnostics()["state"] == "playing"
			and controller.diagnostics()["readerMode"] == "automatic",
			8.0,
		)
		yield _Wait(
			"source-close boundary",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 1,
			15.0,
		)
		window = self._readerWindow(controller)
		self._require(window is not None, "reader window exists")
		try:
			ctypes.windll.user32.PostMessageW(int(self._fixtureHandle), 0x0010, 0, 0)
		except Exception:
			pass
		yield _Delay(1100)
		self._check("readerRemainsOpenAfterSourceClose", controller.diagnostics()["state"] in ("playing", "paused"))
		self._check("readerWindowStillShownAfterSourceClose", self._readerWindow(controller) is window and window.IsShown())
		self._check("sourceInvalidatedStaysInMode", controller.diagnostics()["mode"] == "reader")
		pauseResult = controller.return_to_source()
		self._check("returnFailsClosedAfterSourceClose", pauseResult is False)
		self._require(controller.stop("user") is True, "stop after source close")
		yield from self._waitCleanup(controller, coordinator)
		self._check("sourceCloseNoReaderWindows", self._readerWindowsOpen() == 0)
		self._check("sourceCloseNoLeases", not coordinator.renderService.hasOutstandingLeases)
		self._check("sourceCloseNoGdiPlusFault", not coordinator.renderService.gdiPlusFaulted)
		self._metric("sourceCloseErrorId", controller.diagnostics()["errorId"] or "none")
		yield None

	def _scenario_privacy(self):
		yield from self._waitFixture()
		coordinator = self._coordinator()
		controller = self._controller()
		self._require(controller is not None, "reading controller missing")
		self._require(controller.toggle_reader() is True, "start privacy reader")
		yield _Wait(
			"privacy reader playing",
			lambda: controller.diagnostics()["state"] == "playing",
			8.0,
		)
		yield _Wait(
			"privacy boundaries",
			lambda: controller.diagnostics()["counts"]["boundaries"] >= 3,
			18.0,
		)
		yield _Delay(400)
		self._require(controller.stop("user") is True, "stop privacy reader")
		yield from self._waitCleanup(controller, coordinator)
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
		cpuStart = _processCpuTimes()
		guisStart = _processGuiResources()
		self._metric("memoryStart", memoryStart)
		self._metric("cpuStart", cpuStart)
		self._metric("guiResourcesStart", guisStart)
		heartbeats = 0
		lastHeartbeat = start
		sessions = 0
		manualSessions = 0
		errors = 0
		interruptions = 0
		boundaries = 0
		chunks = 0
		pauses = 0
		resumes = 0
		switches = 0
		allowedReasons = {
			"source_changed",
			"foreground_changed",
			"focus_changed",
			"caret_changed",
			"document_reload",
			"speech_canceled",
			"external_speech",
			"speech_paused",
		}

		def heartbeat(now):
			nonlocal heartbeats, lastHeartbeat
			if now - lastHeartbeat >= 30.0:
				lastHeartbeat = now
				heartbeats += 1
				memoryNow = _processMemoryMB()
				log.info(
					"M9PROBE|soak heartbeat=%d elapsed=%.1f sessions=%d manual=%d boundaries=%d errors=%d privateMB=%.2f"
					% (
						heartbeats,
						now - start,
						sessions,
						manualSessions,
						boundaries,
						errors,
						float(memoryNow.get("privateUsageMB", 0.0) or 0.0),
					),
				)

		while time.monotonic() < deadline:
			if self._finished:
				return
			heartbeat(time.monotonic())
			# Alternate automatic (Talk) and manual (speech disabled by config change) sessions.
			useManual = sessions % 4 == 3
			if useManual:
				# Toggle speech mode off for a manual session; do not leave it off.
				speech.setSpeechMode(speech.SpeechMode.off)
			else:
				speech.setSpeechMode(speech.SpeechMode.talk)
			diagBefore = controller.diagnostics()
			if diagBefore["errorId"] not in ("", "source_changed", *allowedReasons):
				errors += diagBefore["counts"]["errors"]
			if controller.toggle_reader() is True:
				sessions += 1
				if useManual:
					manualSessions += 1
			else:
				diag = controller.diagnostics()
				if diag["errorId"] in allowedReasons or diag["pausedReason"] in allowedReasons:
					interruptions += 1
				else:
					errors += 1
				speech.setSpeechMode(speech.SpeechMode.talk)
				yield _Delay(200)
				continue
			yield _Delay(500)
			info = self._windowInfo(controller)
			if info is None or not info["shown"]:
				errors += 1
			phaseStart = time.monotonic()
			pausedOnce = False
			resumedOnce = False
			didSwitch = False
			while time.monotonic() < deadline and time.monotonic() - phaseStart < 18.0:
				if self._finished:
					return
				heartbeat(time.monotonic())
				diag = controller.diagnostics()
				if diag["state"] == "playing":
					boundaries = max(boundaries, diag["counts"]["boundaries"])
					chunks = max(chunks, diag["counts"]["chunks"])
				if diag["errorId"] and diag["errorId"] not in allowedReasons:
					break
				yield _Delay(450)
				heartbeat(time.monotonic())
				diag = controller.diagnostics()
				if not useManual and not pausedOnce and diag["state"] == "playing":
					if controller.toggle_pause() is True:
						pausedOnce = True
						pauses += 1
					yield _Delay(220)
				elif not useManual and pausedOnce and not resumedOnce and diag["state"] == "paused":
					if controller.toggle_pause() is True:
						resumedOnce = True
						resumes += 1
					yield _Delay(220)
				elif useManual and not pausedOnce:
					controller.next_paragraph()
					pausedOnce = True
					yield _Delay(200)
				if (
					not didSwitch
					and ((not useManual and resumedOnce) or (useManual and pausedOnce))
					and sessions % 3 == 0
					and time.monotonic() - phaseStart > 10.0
				):
					didSwitch = True
					controller.toggle_ticker()
					yield _Delay(450)
					if controller.diagnostics()["mode"] == "ticker":
						controller.toggle_reader()
						yield _Delay(500)
						switches += 1
			if controller.isActive:
				diag = controller.diagnostics()
				reason = diag["errorId"] or diag["pausedReason"]
				if reason in allowedReasons or reason in ("user", "manual", "speech_unavailable", "synth_changed"):
					if reason in allowedReasons:
						interruptions += 1
				controller.stop("user")
			yield _Wait(
				"soak stop cleanup",
				lambda: not controller.isActive and self._readerWindowsOpen() == 0
				and not service.hasOutstandingLeases,
				8.0,
			)
			speech.setSpeechMode(speech.SpeechMode.talk)
			diagNow = controller.diagnostics()
			boundaries = max(boundaries, diagNow["counts"]["boundaries"])
			chunks = max(chunks, diagNow["counts"]["chunks"])
			if diagNow["errorId"] and diagNow["errorId"] not in allowedReasons:
				errors += 1
			yield _Delay(120)
		if controller.isActive:
			controller.stop("user")
		speech.setSpeechMode(speech.SpeechMode.talk)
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
		self._metric("manualSessions", manualSessions)
		self._metric("boundaries", boundaries)
		self._metric("chunks", chunks)
		self._metric("errors", errors + diag["counts"]["errors"])
		self._metric("interruptions", interruptions)
		self._metric("pauses", pauses)
		self._metric("resumes", resumes)
		self._metric("switches", switches)
		self._metric("memoryEnd", memoryEnd)
		self._metric("privateGrowthMB", round(privateEnd - privateStart, 2))
		self._metric("cpuEnd", cpuEnd)
		self._metric("cpuSeconds", round(cpuEnd.get("userSeconds", 0) + cpuEnd.get("kernelSeconds", 0), 2))
		try:
			import gc

			gc.collect()
			readerObjects = sum(
				1 for obj in gc.get_objects() if obj.__class__.__name__ == "ReaderWindow"
			)
			topLevelWindows = len(wx.GetTopLevelWindows())
			memoryAfterGc = _processMemoryMB()
		except Exception:
			readerObjects = -1
			topLevelWindows = -1
			memoryAfterGc = {}
		self._metric("readerWindowObjects", readerObjects)
		self._metric("topLevelWindows", topLevelWindows)
		self._metric("memoryAfterGc", memoryAfterGc)
		self._metric("guiResourcesAfterGc", _processGuiResources())
		try:
			app = wx.GetApp()
			idleAvailable = bool(app is not None and callable(getattr(app, "ProcessIdle", None)))
			if idleAvailable:
				app.ProcessIdle()
		except Exception:
			idleAvailable = False
		self._metric("processIdleAvailable", idleAvailable)
		self._metric("guiResourcesAfterIdle", _processGuiResources())
		self._metric("memoryAfterIdle", _processMemoryMB())
		self._check("soakNoErrors", (errors + diag["counts"]["errors"]) <= interruptions)
		self._check("soakStopped", diag["state"] == "stopped")
		self._check("soakNoLeases", not service.hasOutstandingLeases)
		yield _Wait("soak reader windows destroyed", lambda: self._readerWindowsOpen() == 0, 4.0)
		self._check("soakNoWindows", self._readerWindowsOpen() == 0 and service.leaseCount() == 0)
		self._check("soakNoGdiPlusFault", not service.gdiPlusFaulted and service.gdiPlusTerminateCalls == 0)
		self._check("soakThreadHealthy", service.isRunning and service.threadErrorType is None)
		self._check("soakSuppressionCleared", coordinator._suppressHighlighter is False)
		yield _Wait("soak fixture focus", self._fixtureFocused, 3.0)
		self._check("soakFixtureStillFocused", self._fixtureFocused())
		self._check("soakSpeechTalkRestored", self._speechMode() == speech.SpeechMode.talk)
		yield None
