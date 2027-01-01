# SPDX-License-Identifier: GPL-2.0-or-later
# Test-only NVDA global plugin: verifies browse mode highlighting on a real web page
# (local HTML fixture opened in Edge/Firefox) for tools/verify/browse-probe.ps1. Never bundled.
#
# The probe waits until the fixture page is foreground and NVDA has an active, ready browse
# mode tree interceptor, then moves to the first and second heading through the same quick
# navigation path the "h" key uses (treeInterceptor.script_nextHeading) and records what
# NVDA's built-in contexts and the add-on provider report after each move.

import ctypes
import json
import os
import sys
import time

import wx

import api
import globalPluginHandler
import review
from logHandler import log

PAGE_TITLE_MARKER = "VT browse probe page"


def _errorType():
	"""Return only the exception type name: probe reports never contain source messages."""
	error = sys.exc_info()[1]
	return type(error).__name__ if error is not None else "Exception"


def _rectDict(rect):
	if rect is None:
		return None
	try:
		return {
			"left": int(rect.left),
			"top": int(rect.top),
			"right": int(rect.right),
			"bottom": int(rect.bottom),
		}
	except Exception:
		return None


def _objInfo(obj):
	if obj is None:
		return None
	data = {}
	try:
		data["class"] = type(obj).__name__
	except Exception:
		pass
	try:
		role = getattr(obj, "role", None)
		data["role"] = getattr(role, "name", None) or str(role)
	except Exception:
		data["role"] = None
	try:
		name = getattr(obj, "name", "")
		data["name"] = str(name)[:80] if name is not None else ""
	except Exception:
		data["name"] = None
	try:
		location = getattr(obj, "location", None)
		data["location"] = _rectDict(location.toLTRB()) if location is not None else None
	except Exception:
		data["location"] = None
	return data


def _textInfoInfo(info):
	if info is None:
		return None
	data = {}
	try:
		data["class"] = type(info).__name__
	except Exception:
		pass
	try:
		data["isCollapsed"] = bool(info.isCollapsed)
	except Exception:
		data["isCollapsed"] = None
	try:
		data["text"] = str(info.text or "")[:80]
	except Exception:
		data["text"] = None
	try:
		data["boundingRects"] = [_rectDict(rect) for rect in (info.boundingRects or [])]
	except Exception:
		data["boundingRects"] = []
	try:
		point = info.pointAtStart
		data["pointAtStart"] = [int(point.x), int(point.y)]
	except Exception:
		data["pointAtStart"] = None
	try:
		data["objClass"] = type(info.obj).__name__
	except Exception:
		data["objClass"] = None
	try:
		data["objAtStart"] = _objInfo(info.NVDAObjectAtStart)
	except Exception:
		data["objAtStart"] = None
	return data


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._done = False
		self._started = time.monotonic()
		self._ti = None
		cfgDir = self._cfgDir()
		params = {}
		try:
			with open(
				os.path.join(cfgDir, "browse-probe-params.json"),
				encoding="utf-8-sig",
			) as stream:
				params = json.load(stream)
		except Exception:
			params = {}
		self._pauseMarker = str(params.get("pauseMarker") or "")
		self._result = {
			"ok": False,
			"errors": [],
			"mode": str(params.get("mode") or ""),
		}
		wx.CallLater(1500, self._waitReady)

	# --- helpers ---------------------------------------------------------------------------

	@staticmethod
	def _cfgDir():
		# Probe file: <config>\addons\vtBrowseProbe\globalPlugins\vtBrowseProbe.py
		addonsDir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
		return os.path.dirname(addonsDir)

	def _finish(self):
		self._done = True
		outPath = os.environ.get("VT_BROWSE_PROBE_OUT", "")
		if not outPath:
			outPath = os.path.join(self._cfgDir(), "browse-probe.json")
		try:
			with open(outPath, "w", encoding="utf-8") as stream:
				json.dump(self._result, stream, ensure_ascii=False, indent=1)
		except Exception:
			log.error("vtBrowseProbe: could not write result file", exc_info=True)

	def _fail(self, message):
		self._result["errors"].append(message)
		self._finish()

	@staticmethod
	def _user32():
		return ctypes.windll.user32

	def _findBrowserWindows(self):
		user32 = self._user32()
		found = []
		procType = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

		def callback(hwnd, lparam):
			try:
				if not user32.IsWindowVisible(hwnd):
					return True
				length = user32.GetWindowTextLengthW(hwnd)
				if length <= 0:
					return True
				buffer = ctypes.create_unicode_buffer(length + 1)
				user32.GetWindowTextW(hwnd, buffer, length + 1)
				if PAGE_TITLE_MARKER in buffer.value:
					found.append(hwnd)
			except Exception:
				pass
			return True

		user32.EnumWindows(procType(callback), 0)
		return found

	def _activateBrowserWindow(self):
		user32 = self._user32()
		windows = self._findBrowserWindows()
		for hwnd in windows:
			try:
				user32.ShowWindow(hwnd, 9)
				user32.SetForegroundWindow(hwnd)
				user32.BringWindowToTop(hwnd)
			except Exception:
				pass
		return bool(windows)

	def _foregroundTitle(self):
		try:
			user32 = self._user32()
			hwnd = user32.GetForegroundWindow()
			length = user32.GetWindowTextLengthW(hwnd)
			buffer = ctypes.create_unicode_buffer(length + 1)
			user32.GetWindowTextW(hwnd, buffer, length + 1)
			return buffer.value
		except Exception:
			return ""

	# --- state machine ----------------------------------------------------------------------

	def _waitReady(self):
		if self._done:
			return
		try:
			if "VT browse probe page" not in self._foregroundTitle():
				self._activateBrowserWindow()
			title = self._foregroundTitle()
			if PAGE_TITLE_MARKER not in title:
				if time.monotonic() - self._started > 45.0:
					# Never include window titles in the report (privacy rule).
					self._fail("probe page never became the foreground window")
				else:
					wx.CallLater(400, self._waitReady)
				return
			focus = api.getFocusObject()
			ti = getattr(focus, "treeInterceptor", None)
			ready = (
				ti is not None
				and bool(getattr(ti, "isReady", False))
				and not bool(getattr(ti, "passThrough", False))
			)
			if not ready:
				if time.monotonic() - self._started > 45.0:
					# Report only static structural identifiers, never object names (privacy rule).
					self._fail(
						"browse mode not ready after timeout: focus=%s role=%s treeInterceptor=%s isReady=%s passThrough=%s"
						% (
							type(focus).__name__,
							getattr(getattr(focus, "role", None), "name", None) or getattr(focus, "role", None),
							type(ti).__name__ if ti is not None else None,
							getattr(ti, "isReady", None),
							getattr(ti, "passThrough", None),
						),
					)
				else:
					wx.CallLater(400, self._waitReady)
				return
			self._ti = ti
			self._result["ready"] = {
				"focusClass": type(focus).__name__,
				"treeInterceptorClass": type(ti).__name__,
				"isReady": bool(ti.isReady),
				"passThrough": bool(ti.passThrough),
				"script_nextHeading": callable(getattr(ti, "script_nextHeading", None)),
			}
		except Exception:
			self._fail("waitReady: " + _errorType())
			return
		self._result["initial"] = self._snapshot()
		wx.CallLater(300, lambda: self._pressHeading("heading1"))

	def _pressHeading(self, label):
		if self._done:
			return
		try:
			ti = self._ti
			script = getattr(ti, "script_nextHeading", None)
			if callable(script):
				script(None)
			else:
				ti._quickNavScript(None, "heading", "next", "no next heading", None)
		except Exception:
			self._fail(label + ": " + _errorType())
			return
		wx.CallLater(1500, lambda: self._afterHeading(label))

	def _afterHeading(self, label):
		if self._done:
			return
		try:
			self._result[label] = self._snapshot()
		except Exception:
			self._fail(label + ": " + _errorType())
			return
		if label == "heading1":
			if self._pauseMarker:
				self._pauseForScreenshot()
			else:
				wx.CallLater(300, lambda: self._pressHeading("heading2"))
		else:
			self._result["ok"] = not self._result["errors"]
			self._finish()

	def _pauseForScreenshot(self):
		# Optional pause after the first heading so the caller can capture a screenshot of the
		# live outlines; the caller creates the marker file to continue.
		marker = self._pauseMarker
		try:
			with open(marker + ".ready", "w", encoding="utf-8") as stream:
				stream.write("ready")
		except Exception:
			log.debugWarning("vtBrowseProbe: could not write pause ready marker", exc_info=True)
		deadline = time.monotonic() + 15.0

		def waitGo():
			if self._done:
				return
			if os.path.exists(marker) or time.monotonic() > deadline:
				for path in (marker + ".ready", marker):
					try:
						if os.path.exists(path):
							os.remove(path)
					except Exception:
						pass
				wx.CallLater(100, lambda: self._pressHeading("heading2"))
				return
			wx.CallLater(150, waitGo)

		waitGo()

	# --- snapshot ---------------------------------------------------------------------------

	def _snapshot(self):
		from vision import util as visionUtil
		from vision.constants import Context

		ti = self._ti
		snap = {}
		try:
			snap["selection"] = _textInfoInfo(ti.selection)
		except Exception:
			snap["selection"] = None
		try:
			snap["caretObject"] = _objInfo(api.getCaretObject())
		except Exception:
			snap["caretObject"] = None
		try:
			snap["reviewPosition"] = _textInfoInfo(api.getReviewPosition())
		except Exception:
			snap["reviewPosition"] = None
		try:
			snap["navigatorObject"] = _objInfo(api.getNavigatorObject())
		except Exception:
			snap["navigatorObject"] = None
		try:
			snap["focusObject"] = _objInfo(api.getFocusObject())
		except Exception:
			snap["focusObject"] = None
		try:
			snap["reviewMode"] = review.getCurrentMode()
		except Exception:
			snap["reviewMode"] = None

		contextRects = {}
		for name, context in (
			("BROWSEMODE", Context.BROWSEMODE),
			("NAVIGATOR", Context.NAVIGATOR),
			("REVIEW", Context.REVIEW),
			("FOCUS", Context.FOCUS),
			("CARET", Context.CARET),
		):
			try:
				rect = visionUtil.getContextRect(context)
				contextRects[name] = {"rect": _rectDict(rect)}
			except Exception as error:
				contextRects[name] = {"rect": None, "error": type(error).__name__}
		try:
			caretObj = api.getCaretObject()
			rect = visionUtil.getContextRect(Context.BROWSEMODE, obj=caretObj)
			contextRects["BROWSEMODE_WITH_CARET_OBJ"] = {
				"rect": _rectDict(rect),
				"caretObjClass": type(caretObj).__name__,
			}
		except Exception as error:
			contextRects["BROWSEMODE_WITH_CARET_OBJ"] = {
				"rect": None,
				"error": type(error).__name__,
			}
		snap["contextRects"] = contextRects

		try:
			from vision import handler as visionHandler

			active = []
			for info in visionHandler.getActiveProviderInfos():
				active.append(getattr(info, "providerId", str(info)))
			snap["activeProviders"] = active

			def providerState(providerId):
				try:
					info = visionHandler.getProviderInfo(providerId)
				except Exception as error:
					return {"available": False, "error": type(error).__name__}
				instance = visionHandler.getProviderInstance(info)
				if instance is None:
					return {"active": False}
				return {"active": True, "instanceClass": type(instance).__name__, "instance": instance}

			addon = providerState("nvdaVisualToolsHighlighter")
			instance = addon.pop("instance", None)
			if instance is not None:
				items = {}
				visibleRects = getattr(instance, "_visibleRects", {}) or {}
				for context, item in list(getattr(instance, "_items", {}).items()):
					name = getattr(context, "name", str(context))
					try:
						rect, style, kind = item
						items[name] = {
							"kind": kind,
							"rect": _rectDict(rect),
							"visible": _rectDict(visibleRects.get(context)),
							"style": {
								"color": str(getattr(style, "color", "")),
								"width": getattr(style, "width", None),
								"lineStyle": str(getattr(style, "style", "")),
								"margin": getattr(style, "margin", None),
							},
						}
					except Exception as error:
						items[name] = {"error": type(error).__name__}
				addon["items"] = items
				try:
					window = getattr(instance, "_window", None)
					addon["windowPresent"] = window is not None
				except Exception:
					pass
			snap["addonProvider"] = addon

			builtin = providerState("NVDAHighlighter")
			builtinInstance = builtin.pop("instance", None)
			if builtinInstance is not None:
				rectMap = {}
				for context, rect in list(getattr(builtinInstance, "contextToRectMap", {}).items()):
					rectMap[getattr(context, "name", str(context))] = _rectDict(rect)
				builtin["contextToRectMap"] = rectMap
				try:
					builtin["enabledContexts"] = [
						getattr(context, "name", str(context))
						for context in getattr(builtinInstance, "enabledContexts", ())
					]
				except Exception:
					builtin["enabledContexts"] = None
				try:
					rawStyles = getattr(builtinInstance, "_ContextStyles", None)
					builtin["contextStylesAvailable"] = rawStyles is not None
					styles = {}
					for context, style in (rawStyles or {}).items():
						color = getattr(style, "color", None)
						colorText = str(color)
						try:
							colorText = "#%02X%02X%02X" % (
								int(color.r),
								int(color.g),
								int(color.b),
							)
						except Exception:
							pass
						styles[getattr(context, "name", str(context))] = {
							"color": colorText,
							"width": getattr(style, "width", None),
							"lineStyle": str(getattr(style, "style", "")),
							"margin": getattr(style, "margin", None),
						}
					builtin["contextStyles"] = styles
				except Exception as error:
					builtin["contextStylesAvailable"] = False
					builtin["contextStylesError"] = type(error).__name__
					builtin["contextStyles"] = None
				try:
					# What the built-in highlight window actually draws on its next repaint.
					window = getattr(builtinInstance, "_window", None)
					painted = getattr(window, "_prevContextRects", None)
					builtin["paintedRectsAvailable"] = painted is not None
					if painted is not None:
						builtin["paintedRects"] = {
							getattr(context, "name", str(context)): _rectDict(rect)
							for context, rect in list(painted.items())
						}
				except Exception as error:
					builtin["paintedRectsAvailable"] = False
					builtin["paintedRectsError"] = type(error).__name__
			snap["builtinProvider"] = builtin
		except Exception:
			snap["providerError"] = _errorType()
		return snap
