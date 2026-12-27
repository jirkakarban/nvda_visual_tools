# SPDX-License-Identifier: GPL-2.0-or-later
# Test-only NVDA global plugin: drives A/C/B reading modes over a marker fixture and
# writes only static status/count booleans for tools/logaudit/run.ps1. Never bundled.

import ctypes
import json
import os
import tempfile

import addonHandler

addonHandler.initTranslation()

import api  # noqa: E402
import globalPluginHandler  # noqa: E402
from logHandler import log  # noqa: E402
import wx  # noqa: E402


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._started = False
		self._configured = False
		self._handle = None
		self._markers = []
		self._reportPath = ""
		self._startFile = ""
		self._handleFile = ""
		self._boxHandleFile = ""
		self._controlPath = os.path.join(
			tempfile.gettempdir(),
			"opencode",
			"nvda-logaudit",
			"reading-probe-control.json",
		)
		self._steps = {}
		self._errors = []
		self._queue = []
		self._index = 0
		self._timers = []
		log.info("vtLogAuditProbe: initialized")
		self._schedule(1500, self._pollStart)

	def _schedule(self, milliseconds, callback):
		def wrapped():
			try:
				callback()
			except Exception:
				self._errors.append("scheduled_callback_failed")
				log.error("vtLogAuditProbe: scheduled callback failed")

		try:
			timer = wx.CallLater(max(0, int(milliseconds)), wrapped)
		except Exception:
			self._errors.append("schedule_failed")
			log.error("vtLogAuditProbe: could not schedule callback")
			return None
		self._timers.append(timer)
		return timer

	def _readHandleFile(self, path):
		try:
			with open(path, encoding="ascii") as stream:
				return int(stream.read().strip())
		except Exception:
			return None

	def _foregroundMatches(self, handle):
		try:
			return int(ctypes.windll.user32.GetForegroundWindow()) == int(handle)
		except Exception:
			return False

	def _focusMatches(self, formHandle, boxHandle):
		try:
			current = api.getFocusObject()
			for _ in range(8):
				if current is None:
					break
				handle = int(getattr(current, "windowHandle", 0) or 0)
				if handle and handle in (int(formHandle), int(boxHandle or 0)):
					return True
				current = getattr(current, "parent", None)
		except Exception:
			return False
		return False

	def _loadControl(self):
		if self._configured:
			return True
		try:
			with open(self._controlPath, encoding="utf-8-sig") as stream:
				control = json.load(stream)
			self._handleFile = str(control.get("handleFile") or "")
			self._boxHandleFile = str(control.get("boxHandleFile") or "")
			self._startFile = str(control.get("startFile") or "")
			self._reportPath = str(control.get("reportPath") or "")
			self._markers = [str(item) for item in (control.get("markers") or []) if item]
			self._configured = True
		except Exception:
			return False
		return True

	def _pollStart(self):
		if self._started:
			return
		if not self._loadControl():
			self._schedule(200, self._pollStart)
			return
		if not self._startFile or not os.path.isfile(self._startFile):
			self._schedule(200, self._pollStart)
			return
		handle = self._readHandleFile(self._handleFile)
		boxHandle = self._readHandleFile(self._boxHandleFile) if self._boxHandleFile else None
		if (
			not handle
			or not self._foregroundMatches(handle)
			or not self._focusMatches(handle, boxHandle)
		):
			self._schedule(200, self._pollStart)
			return
		self._handle = handle
		self._started = True
		log.info("vtLogAuditProbe: fixture ready")
		self._queue = [self._stepA, self._stepC, self._stepB]
		self._index = 0
		self._runNext()

	def _controller(self):
		try:
			from globalPlugins.nvdaVisualTools import shared

			coordinator = shared.getCoordinator()
			return getattr(coordinator, "reading", None) if coordinator is not None else None
		except Exception:
			return None

	def _diag(self):
		controller = self._controller()
		if controller is None:
			return {}
		try:
			return controller.diagnostics()
		except Exception:
			return {}

	def _snapshotContainsMarkers(self, controller):
		if not self._markers:
			return True
		try:
			chunks = ()
			snapshot = getattr(controller, "_snapshot", None)
			if snapshot is not None:
				chunks = tuple(getattr(snapshot, "chunks", ()) or ())
			if not chunks:
				chunk = getattr(controller, "_chunk", None)
				if chunk is not None:
					chunks = (chunk,)
			text = "".join(getattr(chunk, "text", "") or "" for chunk in chunks)
			return all(marker in text for marker in self._markers)
		except Exception:
			return False

	def _runNext(self):
		if self._index >= len(self._queue):
			self._finish()
			return
		step = self._queue[self._index]
		self._index += 1
		log.info("vtLogAuditProbe: step %d", self._index)
		try:
			step()
		except Exception:
			self._errors.append("step_failed")
			self._runNext()

	def _poll(self, condition, callback, timeoutMs=10000):
		def check():
			try:
				if condition():
					callback(True)
					return
			except Exception:
				callback(False)
				return
			if not hasattr(check, "attempts"):
				check.attempts = 0
			check.attempts += 1
			if check.attempts * 100 >= timeoutMs:
				callback(False)
				return
			self._schedule(100, check)

		self._schedule(100, check)

	def _stopAndContinue(self, controller, name, result):
		self._steps[name] = result

		def doStop():
			try:
				controller.stop("user")
			except Exception:
				pass
			self._poll(
				lambda: self._diag().get("state") == "stopped",
				lambda _ok: self._runNext(),
				timeoutMs=5000,
			)

		doStop()

	def _stepA(self):
		controller = self._controller()
		result = {"started": False, "markersConsumed": False, "boundaries": 0}
		if controller is None:
			self._errors.append("reading controller unavailable")
			self._steps["A"] = result
			self._runNext()
			return
		result["started"] = bool(controller.toggle_in_place())

		def started(ok):
			diag = self._diag()
			result["boundaries"] = int((diag.get("counts") or {}).get("boundaries", 0) or 0)
			result["markersConsumed"] = self._snapshotContainsMarkers(controller)
			self._stopAndContinue(controller, "A", result)

		if result["started"]:
			self._poll(
				lambda: self._diag().get("state") == "playing"
				and int((self._diag().get("counts") or {}).get("boundaries", 0) or 0) >= 1,
				started,
				timeoutMs=12000,
			)
		else:
			self._steps["A"] = result
			self._runNext()

	def _stepC(self):
		controller = self._controller()
		result = {"started": False, "markersConsumed": False, "words": 0}
		if controller is None:
			self._errors.append("reading controller unavailable")
			self._steps["C"] = result
			self._runNext()
			return
		result["started"] = bool(controller.toggle_ticker())

		def started(ok):
			diag = self._diag()
			result["words"] = int((diag.get("counts") or {}).get("words", 0) or 0)
			result["markersConsumed"] = self._snapshotContainsMarkers(controller)
			self._stopAndContinue(controller, "C", result)

		if result["started"]:
			self._poll(
				lambda: self._diag().get("state") == "playing"
				and int((self._diag().get("counts") or {}).get("words", 0) or 0) >= 1,
				started,
				timeoutMs=12000,
			)
		else:
			self._steps["C"] = result
			self._runNext()

	def _stepB(self):
		controller = self._controller()
		result = {"started": False, "markersConsumed": False, "chunks": 0, "snapshots": 0}
		if controller is None:
			self._errors.append("reading controller unavailable")
			self._steps["B"] = result
			self._runNext()
			return
		result["started"] = bool(controller.toggle_reader())

		def started(ok):
			diag = self._diag()
			counts = diag.get("counts") or {}
			result["chunks"] = int(counts.get("chunks", 0) or 0)
			result["snapshots"] = int(counts.get("snapshots", 0) or 0)
			result["markersConsumed"] = self._snapshotContainsMarkers(controller)
			self._stopAndContinue(controller, "B", result)

		if result["started"]:
			self._poll(
				lambda: self._diag().get("mode") == "reader"
				and int((self._diag().get("counts") or {}).get("snapshots", 0) or 0) >= 1,
				started,
				timeoutMs=12000,
			)
		else:
			self._steps["B"] = result
			self._runNext()

	def _finish(self):
		log.info("vtLogAuditProbe: finishing")
		ok = not self._errors
		for name in ("A", "C", "B"):
			step = self._steps.get(name) or {}
			if not step.get("started") or not step.get("markersConsumed"):
				ok = False
		report = {"ok": bool(ok), "steps": self._steps, "errors": self._errors}
		if self._reportPath:
			try:
				with open(self._reportPath, "w", encoding="utf-8") as stream:
					json.dump(report, stream, ensure_ascii=False, indent=1)
			except Exception:
				pass
