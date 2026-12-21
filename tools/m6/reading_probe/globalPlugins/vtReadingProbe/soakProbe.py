# SPDX-License-Identifier: GPL-2.0-or-later
"""Short/long M6-T7 soak probe using the throwaway render service. Never bundled."""

import os
import time

import winGDI
import wx
from logHandler import log

from . import _processMemoryMB
from .renderProbe import RenderSnapshot, _RenderService


class SoakProbe:
	def __init__(self, doneCallback):
		self._done = doneCallback
		self._finished = False
		self._start = time.monotonic()
		self._service = _RenderService(None, offscreen=True)
		self._timers = []
		self._attempts = 0
		self._sequence = 0
		self._heartbeats = []
		self._lastHeartbeat = self._start
		self._durationSeconds = self._readDuration()
		self._result = {
			"scenario": "soak",
			"soakSeconds": self._durationSeconds,
			"heartbeats": 0,
			"heartbeatLines": [],
		}
		try:
			import versionInfo

			self._result["environment"] = {
				"nvdaVersion": getattr(versionInfo, "version", None),
			}
		except Exception:
			self._result["environment"] = {}

	def _readDuration(self):
		path = os.path.join(
			os.path.abspath(
				os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."),
			),
			"m6-soak-seconds.txt",
		)
		try:
			with open(path, encoding="utf-8") as stream:
				return max(1, int(stream.read().strip()))
		except (OSError, ValueError):
			return 600

	def start(self):
		self._result["memoryStart"] = _processMemoryMB()
		self._service.startThread()
		self._later(100, self._awaitReady)

	def cancel(self):
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		if self._service is not None:
			self._service.stopAndJoin(timeout=1.0)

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
			self._result["errorType"] = type(exc).__name__
			self._finish()

	def _awaitReady(self):
		if self._finished:
			return
		if self._service.threadErrorType is not None:
			self._result["threadErrorType"] = self._service.threadErrorType
			self._finish()
			return
		if not self._service.ready:
			self._attempts += 1
			if self._attempts < 100:
				self._later(100, self._awaitReady)
			else:
				self._result["errorType"] = "SoakRenderWindowNotReady"
				self._finish()
			return
		self._result["readyMs"] = round((time.monotonic() - self._start) * 1000, 1)
		self._later(100, self._tick)

	def _tick(self):
		if self._finished:
			return
		self._sequence += 1
		snapshot = RenderSnapshot(
			sequence=self._sequence,
			rects=((40, 40, 100, 50),),
			textRun="Soak %d" % self._sequence,
			style=("solid", 2, 0xFFFF0000),
		)
		self._service.submit(snapshot)
		self._service.requestRedraw()
		now = time.monotonic()
		elapsed = now - self._start
		if now - self._lastHeartbeat >= 30.0:
			self._lastHeartbeat = now
			line = {
				"elapsedSeconds": round(elapsed, 1),
				"heartbeat": len(self._heartbeats) + 1,
				"paintSuccessCount": self._service.paintSuccessCount,
				"paintFailureCount": self._service.paintFailureCount,
				"snapshotsSubmitted": self._sequence,
			}
			self._heartbeats.append(line)
			log.info(
				"M6PROBE|soak heartbeat=%d elapsed=%.0f paints=%d failures=%d"
				% (
					line["heartbeat"],
					elapsed,
					line["paintSuccessCount"],
					line["paintFailureCount"],
				),
			)
		if elapsed >= self._durationSeconds:
			self._finish()
			return
		self._later(1000, self._tick)

	def _finish(self):
		if self._finished:
			return
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		service = self._service
		threadStopped = service.stopAndJoin(timeout=2.0)
		self._result["memoryEnd"] = _processMemoryMB()
		self._result.update(
			{
				"elapsedSeconds": round(time.monotonic() - self._start, 1),
				"heartbeats": len(self._heartbeats),
				"heartbeatLines": self._heartbeats,
				"snapshotsSubmitted": self._sequence,
				"paintSuccessCount": service.paintSuccessCount,
				"paintFailureCount": service.paintFailureCount,
				"lastPaintErrorType": service.lastPaintErrorType,
				"threadErrorType": service.threadErrorType,
				"threadStopped": threadStopped,
				"windowDestroyed": service.windowDestroyed,
				"allPaintsOnRenderThread": bool(service.paintThreadIds)
				and all(threadId == service.threadId for threadId in service.paintThreadIds),
				"paintedSequenceCount": len(service.paintedSequences),
				"gdiPlusTokenActiveAfterStop": bool(getattr(winGDI, "gdipToken", None)),
			},
		)
		self._result["ok"] = (
			service.threadErrorType is None
			and service.lastPaintErrorType is None
			and service.paintFailureCount == 0
			and threadStopped
		)
		self._done(self._result)
