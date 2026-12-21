# SPDX-License-Identifier: GPL-2.0-or-later
"""Test-only M6 gesture runtime probe add-on. Never bundled with the add-on."""

import json
import os
import time

import globalPluginHandler
import wx
from logHandler import log
from scriptHandler import script

CATEGORY = "Visual Tools M6 gesture probe"
CHORDS = (
	("r", "NVDA+control+shift+r", "m6Read"),
	("t", "NVDA+control+shift+t", "m6Ticker"),
	("d", "NVDA+control+shift+d", "m6Reader"),
	("space", "NVDA+control+shift+space", "m6Pause"),
	("x", "NVDA+control+shift+x", "m6Stop"),
)


def _configDir():
	return os.path.abspath(
		os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."),
	)


def _errorType(exc):
	return type(exc).__name__


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = CATEGORY

	def __init__(self):
		super().__init__()
		self._terminated = False
		self._fired = {key: 0 for key, _chord, _script in CHORDS}
		self._timers = []
		self._result = {
			"scenario": "gestures-binding",
			"listed": {},
			"runtime": {},
			"remap": {},
			"inputHelp": {},
			"layouts": {},
		}
		started = time.monotonic()
		self._started = started
		self._timer = wx.CallLater(2600, self._run)

	def terminate(self):
		self._terminated = True
		try:
			self._timer.Stop()
		except Exception:
			pass
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		super().terminate()

	def _later(self, milliseconds, callback):
		timer = wx.CallLater(milliseconds, self._timed, callback)
		self._timers.append(timer)
		return timer

	def _timed(self, callback):
		if self._terminated:
			return
		try:
			callback()
		except Exception as exc:
			self._result["errorType"] = _errorType(exc)
			self._finish()

	def _markFired(self, key):
		self._fired[key] = self._fired.get(key, 0) + 1

	@script(description="M6 gesture probe: Read from Here", category=CATEGORY, gesture="kb:NVDA+control+shift+r")
	def script_m6Read(self, gesture):
		self._markFired("r")

	@script(description="M6 gesture probe: Ticker", category=CATEGORY, gesture="kb:NVDA+control+shift+t")
	def script_m6Ticker(self, gesture):
		self._markFired("t")

	@script(description="M6 gesture probe: Document Reader", category=CATEGORY, gesture="kb:NVDA+control+shift+d")
	def script_m6Reader(self, gesture):
		self._markFired("d")

	@script(description="M6 gesture probe: Pause", category=CATEGORY, gesture="kb:NVDA+control+shift+space")
	def script_m6Pause(self, gesture):
		self._markFired("space")

	@script(description="M6 gesture probe: Stop", category=CATEGORY, gesture="kb:NVDA+control+shift+x")
	def script_m6Stop(self, gesture):
		self._markFired("x")

	def _run(self):
		if self._terminated:
			return
		import inputCore

		try:
			import versionInfo

			self._result["environment"] = {
				"nvdaVersion": getattr(versionInfo, "version", None),
			}
		except Exception:
			self._result["environment"] = {}
		mappings = inputCore.manager.getAllGestureMappings()
		listed = {}
		for categoryName, commands in mappings.items():
			for displayName, info in commands.items():
				moduleName = getattr(info, "moduleName", "")
				if "vtGestureProbe" not in (moduleName or ""):
					continue
				listed[getattr(info, "scriptName", "")] = {
					"category": categoryName,
					"displayName": displayName,
					"moduleName": moduleName,
					"className": getattr(info, "className", None),
					"gestures": list(getattr(info, "gestures", ()) or ()),
				}
		self._result["listed"] = listed
		self._queue = list(CHORDS)
		self._dispatchResults = {}
		self._result["runtime"] = self._dispatchResults
		self._nextDispatch()

	def _nextDispatch(self):
		import inputCore
		import keyboardHandler
		import scriptHandler

		if not self._queue:
			self._testRemap()
			return
		key, chord, scriptName = self._queue.pop(0)
		entry = {"chord": chord}
		try:
			gesture = keyboardHandler.KeyboardInputGesture.fromName(chord)
			entry["identifiers"] = list(gesture.identifiers)
			entry["normalizedIdentifiers"] = list(gesture.normalizedIdentifiers)
			entry["displayName"] = gesture.displayName
			resolved = scriptHandler.findScript(gesture)
			entry["resolved"] = resolved is not None
			if resolved is not None:
				entry["resolvedScriptName"] = scriptHandler.getScriptName(resolved)
				entry["resolvedLocation"] = scriptHandler.getScriptLocation(resolved)
			before = self._fired.get(key, 0)
			self._current = (key, scriptName, entry, before)
			inputCore.manager.executeGesture(gesture)
			self._later(180, self._afterDispatch)
		except Exception as exc:
			entry["errorType"] = _errorType(exc)
			self._dispatchResults[scriptName] = entry
			self._later(50, self._nextDispatch)

	def _afterDispatch(self):
		key, scriptName, entry, before = self._current
		entry["firedDelta"] = self._fired.get(key, 0) - before
		self._dispatchResults[scriptName] = entry
		self._later(50, self._nextDispatch)

	def _testRemap(self):
		import inputCore
		import keyboardHandler
		import scriptHandler

		moduleName = __name__
		className = "GlobalPlugin"
		altChord = "kb:NVDA+alt+shift+r"
		remap = {}
		self._result["remap"] = remap
		try:
			inputCore.manager.userGestureMap.add(
				altChord,
				moduleName,
				className,
				"m6Read",
				replace=True,
			)
			remap["added"] = True
			gesture = keyboardHandler.KeyboardInputGesture.fromName("NVDA+alt+shift+r")
			entry = {"chord": "NVDA+alt+shift+r"}
			entry["identifiers"] = list(gesture.identifiers)
			resolved = scriptHandler.findScript(gesture)
			entry["resolved"] = resolved is not None
			if resolved is not None:
				entry["resolvedScriptName"] = scriptHandler.getScriptName(resolved)
			before = self._fired["r"]
			inputCore.manager.executeGesture(gesture)
			self._remapBefore = before
			self._remapEntry = entry
			self._later(180, self._afterRemap)
		except Exception as exc:
			remap["errorType"] = _errorType(exc)
			self._result["remap"] = remap
			self._later(50, self._testInputHelp)

	def _afterRemap(self):
		import inputCore

		remap = self._result.setdefault("remap", {})
		entry = self._remapEntry
		entry["firedDelta"] = self._fired["r"] - self._remapBefore
		remap["altDispatch"] = entry
		try:
			inputCore.manager.userGestureMap.remove(
				"kb:NVDA+alt+shift+r",
				__name__,
				"GlobalPlugin",
				"m6Read",
			)
			remap["removed"] = True
		except Exception as exc:
			remap["removeErrorType"] = _errorType(exc)
		try:
			self.removeGestureBinding("kb:NVDA+control+shift+r")
			remap["defaultUnboundAfterRemove"] = True
		except Exception as exc:
			remap["removeDefaultErrorType"] = _errorType(exc)
		try:
			self.bindGesture("kb:NVDA+control+shift+r", "m6Read")
			remap["defaultRestored"] = True
		except Exception as exc:
			remap["restoreDefaultErrorType"] = _errorType(exc)
		self._result["remap"] = remap
		self._later(50, self._testInputHelp)

	def _testInputHelp(self):
		import inputCore
		import keyboardHandler

		self._result["inputHelp"] = {}
		try:
			inputCore.manager.isInputHelpActive = True
			gesture = keyboardHandler.KeyboardInputGesture.fromName("NVDA+control+shift+t")
			before = self._fired["t"]
			inputCore.manager.executeGesture(gesture)
			self._inputHelpBefore = before
			self._later(160, self._afterInputHelp)
		except Exception as exc:
			self._result["inputHelp"] = {"errorType": _errorType(exc)}
			self._later(50, self._testLayouts)

	def _afterInputHelp(self):
		import inputCore

		try:
			inputCore.manager.isInputHelpActive = False
		except Exception:
			pass
		self._result["inputHelp"] = {
			"enabled": True,
			"scriptFiredDelta": self._fired["t"] - self._inputHelpBefore,
			"disabledAgain": not bool(inputCore.manager.isInputHelpActive),
		}
		self._later(50, self._testLayouts)

	def _testLayouts(self):
		self._result["layouts"] = {}
		self._layoutQueue = ["desktop", "laptop"]
		self._runLayoutStep()

	def _runLayoutStep(self):
		import config
		import inputCore
		import keyboardHandler
		import scriptHandler

		if not self._layoutQueue:
			self._later(50, self._finish)
			return
		layout = self._layoutQueue.pop(0)
		entry = {"layout": layout}
		try:
			oldLayout = config.conf["keyboard"]["keyboardLayout"]
			config.conf["keyboard"]["keyboardLayout"] = layout
			try:
				gesture = keyboardHandler.KeyboardInputGesture.fromName("NVDA+control+shift+d")
				entry["identifiers"] = list(gesture.identifiers)
				entry["normalizedIdentifiers"] = list(gesture.normalizedIdentifiers)
				resolved = scriptHandler.findScript(gesture)
				entry["resolved"] = resolved is not None
				if resolved is not None:
					entry["resolvedScriptName"] = scriptHandler.getScriptName(resolved)
				before = self._fired["d"]
				self._layoutCurrent = (entry, before)
				inputCore.manager.executeGesture(gesture)
			finally:
				config.conf["keyboard"]["keyboardLayout"] = oldLayout
			self._later(150, self._afterLayoutStep)
		except Exception as exc:
			entry["errorType"] = _errorType(exc)
			self._result["layouts"][layout] = entry
			self._later(30, self._runLayoutStep)

	def _afterLayoutStep(self):
		entry, before = self._layoutCurrent
		entry["firedDelta"] = self._fired["d"] - before
		self._result["layouts"][entry["layout"]] = entry
		self._later(50, self._runLayoutStep)

	def _finish(self):
		if self._terminated:
			return
		self._result["ok"] = "errorType" not in self._result
		path = os.path.join(_configDir(), "m6-result-gestures-binding.json")
		tmpPath = path + ".tmp"
		try:
			with open(tmpPath, "w", encoding="utf-8") as stream:
				json.dump(self._result, stream, ensure_ascii=False, indent=2, sort_keys=True)
			os.replace(tmpPath, path)
			log.info(
				"M6PROBE|scenario=gestures-binding ok=%s"
				% self._result.get("ok"),
			)
		except Exception as exc:
			log.error("M6PROBE|write failed errorType=%s" % _errorType(exc))
