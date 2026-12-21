# SPDX-License-Identifier: GPL-2.0-or-later
"""Test-only M6 reading compatibility probe add-on. Never bundled with the add-on."""

import ctypes
import ctypes.wintypes
import importlib
import inspect
import json
import os
import sys
import time
import unicodedata

import controlTypes
import globalPluginHandler
import wx
from logHandler import log

_MODULE_NAMES = (
	"api",
	"textInfos",
	"speech",
	"speech.commands",
	"speech.extensions",
	"synthDriverHandler",
	"config",
	"ui",
	"core",
	"wx",
	"extensionPoints",
	"winGDI",
	"winBindings.gdi32",
	"winBindings.gdiplus",
	"winAPI.secureDesktop",
	"screenCurtain",
	"windowUtils",
	"vision",
	"vision.visionHandler",
	"vision.util",
	"inputCore",
	"globalCommands",
	"addonHandler",
	"versionInfo",
)

_SYMBOL_TARGETS = {
	"api": (
		"getFocusObject",
		"getForegroundObject",
		"getCaretPosition",
		"getReviewPosition",
		"getNavigatorObject",
		"getDesktopObject",
	),
	"textInfos": (
		"TextInfo",
		"TextInfoEndpoint",
		"POSITION_FIRST",
		"POSITION_LAST",
		"POSITION_CARET",
		"POSITION_SELECTION",
		"POSITION_ALL",
		"UNIT_CHARACTER",
		"UNIT_WORD",
		"UNIT_LINE",
		"UNIT_SENTENCE",
		"UNIT_PARAGRAPH",
		"UNIT_READINGCHUNK",
		"FormatField",
		"ControlField",
		"FieldCommand",
	),
	"speech": (
		"speak",
		"cancelSpeech",
		"pauseSpeech",
		"getState",
		"isSpeaking",
		"setSpeechMode",
		"SpeechMode",
		"Spri",
		"pre_speech",
		"speechCanceled",
		"post_speechPaused",
		"pre_speechQueued",
	),
	"speech.commands": (
		"SpeechCommand",
		"SynthCommand",
		"BaseCallbackCommand",
		"CallbackCommand",
		"RateCommand",
		"EndUtteranceCommand",
		"BreakCommand",
		"IndexCommand",
	),
	"speech.extensions": (
		"pre_speech",
		"pre_speechCanceled",
		"speechCanceled",
		"post_speechPaused",
		"pre_speechQueued",
		"filter_speechSequence",
	),
	"synthDriverHandler": (
		"getSynth",
		"getSynthList",
		"getSynthInstance",
		"setSynth",
		"synthChanged",
		"synthDoneSpeaking",
		"synthIndexReached",
		"pre_synthSpeak",
	),
	"config": (
		"conf",
		"post_configProfileSwitch",
		"pre_configReset",
		"post_configReset",
		"pre_configSave",
		"post_configSave",
	),
	"ui": (
		"message",
		"browseableMessage",
	),
	"extensionPoints": (
		"Action",
		"Filter",
		"Decider",
	),
	"winGDI": (
		"gdiPlusInitialize",
		"gdiPlusTerminate",
		"gdipToken",
		"GDIPlusGraphicsContext",
		"GDIPlusPen",
		"gdiPlusDrawRectangle",
	),
	"winBindings.gdi32": (
		"CreateCompatibleDC",
		"CreateCompatibleBitmap",
		"SelectObject",
	),
	"winBindings.gdiplus": (
		"GdiplusStartup",
		"GdiplusShutdown",
		"GdipCreateFromHDC",
		"GdipCreatePen1",
		"GdipDrawRectangle",
		"GdipDeletePen",
		"GdipDeleteGraphics",
	),
	"vision.visionHandler": (
		"VisionHandler",
		"handler",
	),
	"vision.util": (
		"getContextRect",
	),
	"screenCurtain": (
		"screenCurtain",
	),
}

_TEXTINFO_MEMBERS = (
	"moveToCodepointOffset",
	"getTextWithFields",
	"compareEndPoints",
	"expand",
	"collapse",
	"copy",
	"updateCaret",
	"move",
	"setEndPoint",
	"getTextInChunks",
)

_WX_CLASSES = (
	"Frame",
	"Dialog",
	"TextCtrl",
	"Button",
	"StaticText",
	"BoxSizer",
	"Panel",
)

_WX_TEXTCTRL_METHODS = (
	"SetValue",
	"GetValue",
	"SetDefaultStyle",
	"GetDefaultStyle",
	"SetStyle",
	"GetStyle",
	"GetTextExtent",
	"GetInsertionPoint",
	"SetInsertionPoint",
	"SetInsertionPointEnd",
	"ShowPosition",
	"ScrollLines",
	"PositionToXY",
	"XYToPosition",
	"GetSelection",
	"SetSelection",
	"SetEditable",
	"SetMaxLength",
	"SetHint",
	"AppendText",
	"GetLineLength",
	"GetNumberOfLines",
	"GetRange",
	"GetLineText",
	"GetClientSize",
	"GetSize",
	"SetFont",
	"GetFont",
)

_WX_RICHTEXT_METHODS = (
	"SetValue",
	"GetValue",
	"SetDefaultStyle",
	"GetDefaultStyle",
	"SetStyle",
	"GetStyle",
	"GetTextExtent",
	"GetInsertionPoint",
	"SetInsertionPoint",
	"ShowPosition",
	"ScrollLines",
	"PositionToXY",
	"GetSelection",
	"SetSelection",
	"SetEditable",
	"SetReadOnly",
	"BeginStyle",
	"EndStyle",
	"BeginBold",
	"EndBold",
	"SetFont",
	"GetFont",
)

_NATIVE_USER32_FUNCTIONS = (
	"DrawTextW",
	"DrawTextExW",
)

_NATIVE_GDI32_FUNCTIONS = (
	"GetTextExtentPoint32W",
	"TextOutW",
	"CreateFontW",
	"CreateFontIndirectW",
	"SelectObject",
	"DeleteObject",
	"CreateCompatibleDC",
	"CreateCompatibleBitmap",
	"DeleteDC",
	"SetBkMode",
	"SetTextColor",
	"SetBkColor",
	"GetTextMetricsW",
)

_NATIVE_GDIPLUS_FUNCTIONS = (
	"GdipCreateFromHDC",
	"GdipMeasureString",
	"GdipDrawString",
	"GdipCreateFontFamilyFromName",
	"GdipCreateFont",
	"GdipDeleteFont",
	"GdipDeleteFontFamily",
	"GdipCreateStringFormat",
	"GdipDeleteStringFormat",
	"GdipSetStringFormatAlign",
	"GdipSetStringFormatFlags",
	"GdipSetTextRenderingHint",
	"GdipGetStringFormatMeasurableCharacterRangeCount",
)

_ACTION_TARGETS = (
	("config", "post_configProfileSwitch"),
	("config", "pre_configReset"),
	("config", "post_configReset"),
	("config", "pre_configSave"),
	("config", "post_configSave"),
	("synthDriverHandler", "synthChanged"),
	("synthDriverHandler", "synthDoneSpeaking"),
	("synthDriverHandler", "synthIndexReached"),
	("speech.extensions", "pre_speech"),
	("speech.extensions", "pre_speechCanceled"),
	("speech.extensions", "speechCanceled"),
	("speech.extensions", "post_speechPaused"),
	("speech.extensions", "pre_speechQueued"),
)


def _configDir():
	return os.path.abspath(
		os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", ".."),
	)


def _errorType(exc):
	return type(exc).__name__


def _readScenario():
	path = os.path.join(_configDir(), "m6-scenario.txt")
	try:
		with open(path, encoding="utf-8") as stream:
			value = stream.read().strip()
		if value:
			return value
	except OSError:
		pass
	return "imports"


def _writeResult(scenario, result):
	path = os.path.join(_configDir(), "m6-result-%s.json" % scenario)
	tmpPath = path + ".tmp"
	with open(tmpPath, "w", encoding="utf-8") as stream:
		json.dump(result, stream, ensure_ascii=False, indent=2, sort_keys=True)
	os.replace(tmpPath, path)
	return path


def _describe(obj):
	info = {
		"present": True,
		"kind": type(obj).__name__,
	}
	if callable(obj):
		try:
			info["signature"] = str(inspect.signature(obj))
		except Exception as exc:
			info["signatureError"] = _errorType(exc)
	return info


def _resolveAttribute(root, dotted):
	obj = root
	for part in dotted.split("."):
		obj = getattr(obj, part)
	return obj


def _importModules():
	modules = {}
	results = {}
	for name in _MODULE_NAMES:
		try:
			module = importlib.import_module(name)
			modules[name] = module
			results[name] = {"ok": True}
		except Exception as exc:
			results[name] = {"ok": False, "errorType": _errorType(exc)}
	return modules, results


def _probeSymbols(modules):
	symbols = {}
	for moduleName, targets in _SYMBOL_TARGETS.items():
		module = modules.get(moduleName)
		entry = {}
		if module is None:
			symbols[moduleName] = {"moduleUnavailable": True}
			continue
		for target in targets:
			try:
				value = _resolveAttribute(module, target)
			except Exception as exc:
				entry[target] = {"present": False, "errorType": _errorType(exc)}
			else:
				entry[target] = _describe(value)
		symbols[moduleName] = entry
	textInfo = getattr(modules.get("textInfos"), "TextInfo", None)
	if textInfo is not None:
		members = {}
		for name in _TEXTINFO_MEMBERS:
			value = getattr(textInfo, name, None)
			members[name] = _describe(value) if value is not None else {"present": False}
		publicNames = sorted(name for name in dir(textInfo) if not name.startswith("_"))
		members["_publicNamesSample"] = publicNames[:80]
		symbols["textInfos.TextInfo"] = members
	return symbols


def _handlerLabels(action):
	labels = []
	try:
		for handler in action.handlers:
			owner = getattr(handler, "__self__", None)
			if owner is not None:
				label = "%s.%s" % (
					type(owner).__module__,
					type(owner).__qualname__,
				)
				methodName = getattr(handler, "__name__", "")
				if methodName:
					label = "%s.%s" % (label, methodName)
			else:
				module = getattr(handler, "__module__", "")
				qualname = getattr(handler, "__qualname__", getattr(handler, "__name__", type(handler).__name__))
				label = "%s.%s" % (module, qualname)
			labels.append(label)
	except Exception as exc:
		return {"errorType": _errorType(exc)}
	return labels


def _probeEvents(modules):
	results = {}
	for moduleName, target in _ACTION_TARGETS:
		module = modules.get(moduleName)
		action = getattr(module, target, None) if module is not None else None
		key = "%s.%s" % (moduleName, target)
		info = {"present": action is not None, "register": False, "unregister": False}
		if action is not None:
			info["handlers"] = _handlerLabels(action)
			dummy = lambda **kwargs: None
			try:
				action.register(dummy)
				info["register"] = True
			except Exception as exc:
				info["registerError"] = _errorType(exc)
			try:
				info["unregister"] = bool(action.unregister(dummy))
			except Exception as exc:
				info["unregisterError"] = _errorType(exc)
		results[key] = info
	filterObject = getattr(modules.get("speech.extensions"), "filter_speechSequence", None)
	if filterObject is not None:
		info = {"present": True, "register": False, "unregister": False}
		dummyFilter = lambda value, **kwargs: value
		try:
			filterObject.register(dummyFilter)
			info["register"] = True
		except Exception as exc:
			info["registerError"] = _errorType(exc)
		try:
			info["unregister"] = bool(filterObject.unregister(dummyFilter))
		except Exception as exc:
			info["unregisterError"] = _errorType(exc)
		results["speech.extensions.filter_speechSequence"] = info
	return results


def _probeProfile(modules):
	config = modules.get("config")
	result = {
		"hasPreProfileSwitchHook": hasattr(config, "pre_configProfileSwitch") if config is not None else None,
	}
	conf = getattr(config, "conf", None) if config is not None else None
	if conf is None:
		result["confAvailable"] = False
		return result
	result["confAvailable"] = True
	try:
		profilesBefore = list(conf.profiles)
	except Exception as exc:
		result["errorType"] = _errorType(exc)
		return result
	result["beforeCount"] = len(profilesBefore)
	result["beforeNames"] = [getattr(profile, "name", type(profile).__name__) for profile in profilesBefore]
	result["hasNameAttribute"] = all(hasattr(profile, "name") for profile in profilesBefore)
	baseProfile = profilesBefore[0] if profilesBefore else None
	result["baseIdentityStable"] = None
	profileName = "m6probe"
	created = False
	try:
		conf.createProfile(profileName)
		created = True
		switchCalls = []

		def _onSwitch(prevConf=None):
			switchCalls.append(
				{
					"prevConfPresent": prevConf is not None,
					"prevConfType": type(prevConf).__name__,
					"profileCount": len(conf.profiles),
				},
			)

		config.post_configProfileSwitch.register(_onSwitch)
		try:
			conf.manualActivateProfile(profileName)
			active = list(conf.profiles)
			result["activatedCount"] = len(active)
			result["activatedNames"] = [getattr(profile, "name", type(profile).__name__) for profile in active]
			result["baseSameObjectAfterActivate"] = (baseProfile is not None and active and active[0] is baseProfile)
			result["activatedIsBase"] = (active and baseProfile is not None and active[-1] is baseProfile)
			result["activatedName"] = getattr(active[-1], "name", None) if active else None
			result["activateCallCount"] = len(switchCalls)
			result["activateCalls"] = list(switchCalls)
			switchCalls.clear()
			conf.manualActivateProfile(None)
			after = list(conf.profiles)
			result["afterCount"] = len(after)
			result["baseSameObjectAfterReturn"] = (baseProfile is not None and after and after[0] is baseProfile)
			result["returnCallCount"] = len(switchCalls)
			result["returnCalls"] = list(switchCalls)
		finally:
			config.post_configProfileSwitch.unregister(_onSwitch)
	except Exception as exc:
		result["errorType"] = _errorType(exc)
	finally:
		try:
			if created:
				conf.deleteProfile(profileName)
		except Exception as exc:
			result["cleanupErrorType"] = _errorType(exc)
	return result


def _probeSpeechState(modules):
	speech = modules.get("speech")
	synthModule = modules.get("synthDriverHandler")
	result = {}
	if speech is not None:
		try:
			state = speech.getState()
			speechMode = getattr(state, "speechMode", None)
			result["speechState"] = {
				"speechMode": getattr(speechMode, "name", speechMode),
				"speechModeValue": int(speechMode) if speechMode is not None else None,
				"isPaused": bool(getattr(state, "isPaused", False)),
				"beenCanceled": bool(getattr(state, "beenCanceled", True)),
			}
		except Exception as exc:
			result["speechStateErrorType"] = _errorType(exc)
	if synthModule is not None:
		try:
			synth = synthModule.getSynth()
			result["synth"] = {
				"available": synth is not None,
				"className": type(synth).__name__ if synth is not None else None,
				"name": getattr(synth, "name", None) if synth is not None else None,
				"hasSpeak": callable(getattr(synth, "speak", None)) if synth is not None else False,
				"hasCancel": callable(getattr(synth, "cancel", None)) if synth is not None else False,
				"hasPause": callable(getattr(synth, "pause", None)) if synth is not None else False,
				"hasSupportedCommands": hasattr(synth, "supportedCommands") if synth is not None else False,
			}
			result["synthList"] = [list(item) for item in synthModule.getSynthList()]
		except Exception as exc:
			result["synthErrorType"] = _errorType(exc)
	return result


def _probeWx(modules):
	wxModule = modules.get("wx")
	result = {"classes": {}, "textCtrlMethods": {}, "richtext": {}}
	if wxModule is None:
		return result
	for name in _WX_CLASSES:
		cls = getattr(wxModule, name, None)
		result["classes"][name] = cls is not None
	textCtrl = getattr(wxModule, "TextCtrl", None)
	if textCtrl is not None:
		for name in _WX_TEXTCTRL_METHODS:
			result["textCtrlMethods"][name] = hasattr(textCtrl, name)
	try:
		richTextModule = importlib.import_module("wx.richtext")
	except Exception as exc:
		result["richtext"] = {"available": False, "errorType": _errorType(exc)}
	else:
		richText = getattr(richTextModule, "RichTextCtrl", None)
		result["richtext"] = {
			"available": richText is not None,
			"methods": {name: hasattr(richText, name) for name in _WX_RICHTEXT_METHODS} if richText is not None else {},
		}
	return result


def _probeNative(modules):
	result = {
		"user32": {},
		"gdi32": {},
		"gdiplus": {},
		"winGDI": {},
		"gdiPlusTokenActive": None,
	}
	for dllName, target, names in (
		("user32", "user32", _NATIVE_USER32_FUNCTIONS),
		("gdi32", "gdi32", _NATIVE_GDI32_FUNCTIONS),
		("gdiplus", "gdiplus", _NATIVE_GDIPLUS_FUNCTIONS),
	):
		try:
			dll = ctypes.WinDLL(dllName, use_last_error=True)
		except Exception as exc:
			result[target]["loadErrorType"] = _errorType(exc)
			continue
		for name in names:
			try:
				result[target][name] = hasattr(dll, name)
			except Exception as exc:
				result[target][name] = "error:%s" % _errorType(exc)
	winGdi = modules.get("winGDI")
	if winGdi is not None:
		try:
			result["winGDI"]["tokenBefore"] = bool(getattr(winGdi, "gdipToken", None))
		except Exception as exc:
			result["winGDI"]["tokenBeforeErrorType"] = _errorType(exc)
	winGdi = modules.get("winGDI")
	if winGdi is not None:
		try:
			result["gdiPlusTokenActive"] = bool(getattr(winGdi, "gdipToken", None))
		except Exception as exc:
			result["gdiPlusTokenActiveErrorType"] = _errorType(exc)
	return result


def _collectEnvironment(modules):
	result = {
		"python": sys.version.split()[0],
		"64bit": sys.maxsize > 2**32,
	}
	versionInfo = modules.get("versionInfo")
	if versionInfo is not None:
		result["nvdaVersion"] = getattr(versionInfo, "version", None)
	return result


def _runImports():
	modules, moduleResults = _importModules()
	result = {
		"scenario": "imports",
		"environment": _collectEnvironment(modules),
		"modules": moduleResults,
		"symbols": _probeSymbols(modules),
		"events": _probeEvents(modules),
		"profile": _probeProfile(modules),
		"speech": _probeSpeechState(modules),
		"wx": _probeWx(modules),
		"native": _probeNative(modules),
		"handlerOrder": {
			"post_configProfileSwitch": _handlerLabels(
				getattr(modules.get("config"), "post_configProfileSwitch", None),
			)
			if modules.get("config") is not None
			else None,
		},
	}
	result["ok"] = True
	return result


def _isProtectedFocus(focusInfo):
	return bool(
		focusInfo.get("isProtected")
		or focusInfo.get("protectedState")
		or focusInfo.get("roleIsPasswordEdit"),
	)


def _probeWindowPasswordChar(focus):
	result = {}
	try:
		hwnd = getattr(focus, "windowHandle", None)
	except Exception as exc:
		result["errorType"] = _errorType(exc)
		return result
	result["windowHandlePresent"] = bool(hwnd)
	if not hwnd:
		return result
	try:
		user32 = ctypes.WinDLL("user32", use_last_error=True)
		sendMessageTimeout = user32.SendMessageTimeoutW
		sendMessageTimeout.argtypes = [
			ctypes.c_void_p,
			ctypes.c_uint,
			ctypes.c_size_t,
			ctypes.c_ssize_t,
			ctypes.c_uint,
			ctypes.c_uint,
			ctypes.POINTER(ctypes.c_size_t),
		]
		sendMessageTimeout.restype = ctypes.c_ssize_t
		output = ctypes.c_size_t(0)
		# EM_GETPASSWORDCHAR (0x00D2), SMTO_BLOCK | SMTO_ABORTIFHUNG, 50 ms cap.
		callResult = sendMessageTimeout(
			ctypes.c_void_p(hwnd),
			0x00D2,
			0,
			0,
			0x0001 | 0x0002,
			50,
			ctypes.byref(output),
		)
		result["queryOk"] = bool(callResult)
		result["hasPasswordChar"] = bool(output.value) if callResult else None
	except Exception as exc:
		result["errorType"] = _errorType(exc)
	return result


def _focusSummary(focus):
	result = {
		"className": type(focus).__name__ if focus is not None else None,
	}
	if focus is None:
		return result
	checks = {
		"isProtected": lambda: bool(focus.isProtected),
		"windowStyle": lambda: int(getattr(focus, "windowStyle", 0) or 0),
		"esPasswordStyle": lambda: bool((int(getattr(focus, "windowStyle", 0) or 0)) & 0x20),
		"windowClassName": lambda: getattr(focus, "windowClassName", None),
		"roleName": lambda: getattr(getattr(focus, "role", None), "name", None),
		"roleIsPasswordEdit": lambda: getattr(focus, "role", None)
		== getattr(controlTypes.Role, "PASSWORDEDIT", None),
		"protectedState": lambda: bool(
			getattr(controlTypes.State, "PROTECTED", None) in focus.states,
		),
		"editableState": lambda: bool(
			getattr(controlTypes.State, "EDITABLE", None) in focus.states,
		),
		"focusedState": lambda: bool(
			getattr(controlTypes.State, "FOCUSED", None) in focus.states,
		),
		"readonlyState": lambda: bool(
			getattr(controlTypes.State, "READONLY", None) in focus.states,
		),
		"hasMakeTextInfo": lambda: callable(getattr(focus, "makeTextInfo", None)),
		"hasSelectionProperty": lambda: hasattr(focus, "selection"),
	}
	for name, getter in checks.items():
		try:
			result[name] = getter()
		except Exception as exc:
			result[name + "ErrorType"] = _errorType(exc)
	return result


def _infoSummary(info, focus=None):
	result = {"className": type(info).__name__}
	checks = {
		"isCollapsed": lambda: bool(info.isCollapsed),
		"textLength": lambda: len(info.text),
		"objIsFocus": lambda: focus is not None and info.obj is focus,
		"objEqualsFocus": lambda: focus is not None and info.obj == focus,
	}
	for name, getter in checks.items():
		try:
			result[name] = getter()
		except Exception as exc:
			result[name + "ErrorType"] = _errorType(exc)
	return result


def _textStats(text):
	return {
		"length": len(text),
		"utf16Units": len(text.encode("utf-16-le")) // 2,
		"hasSurrogatePair": any(ord(character) > 0xFFFF for character in text),
		"hasCombining": any(unicodedata.combining(character) for character in text),
		"hasRtl": any(unicodedata.bidirectional(character) in ("R", "AL") for character in text),
		"bulletCount": text.count("\u2022"),
		"tabCount": text.count("\t"),
		"carriageReturnCount": text.count("\r"),
		"lineFeedCount": text.count("\n"),
		"nonAsciiCount": sum(1 for character in text if ord(character) > 0x7F),
		"latinExtendedCount": sum(1 for character in text if 0x00C0 <= ord(character) <= 0x024F),
	}


def _probeExpandUnits(focus, textInfos):
	result = {}
	for name in (
		"UNIT_CHARACTER",
		"UNIT_WORD",
		"UNIT_LINE",
		"UNIT_SENTENCE",
		"UNIT_PARAGRAPH",
		"UNIT_READINGCHUNK",
	):
		unit = getattr(textInfos, name, None)
		entry = {}
		try:
			info = focus.makeTextInfo(textInfos.POSITION_FIRST)
			info.expand(unit)
			entry["ok"] = True
			entry["isCollapsed"] = bool(info.isCollapsed)
			entry["textLength"] = len(info.text)
		except Exception as exc:
			entry["ok"] = False
			entry["errorType"] = _errorType(exc)
		result[name] = entry
	return result


def _probeBoundingRects(info):
	result = {}
	start = time.perf_counter()
	try:
		rects = list(info.boundingRects)
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
		return result
	result["elapsedMs"] = round((time.perf_counter() - start) * 1000, 3)
	result["ok"] = True
	result["count"] = len(rects)
	result["rectTypes"] = sorted({type(rect).__name__ for rect in rects})
	if rects:
		heights = [getattr(rect, "height", None) for rect in rects]
		widths = [getattr(rect, "width", None) for rect in rects]
		result["firstRect"] = {
			"left": getattr(rects[0], "left", None),
			"top": getattr(rects[0], "top", None),
			"width": widths[0],
			"height": heights[0],
		}
		result["zeroHeightCount"] = sum(1 for height in heights if height == 0)
		result["zeroWidthCount"] = sum(1 for width in widths if width == 0)
		numericHeights = [height for height in heights if isinstance(height, (int, float))]
		if numericHeights:
			result["minHeight"] = min(numericHeights)
			result["maxHeight"] = max(numericHeights)
		result["sampleRects"] = [
			{
				"left": getattr(rect, "left", None),
				"top": getattr(rect, "top", None),
				"width": getattr(rect, "width", None),
				"height": getattr(rect, "height", None),
			}
			for rect in rects[:10]
		]
	return result


def _probeTextFields(info):
	result = {}
	try:
		fields = list(info.getTextWithFields())
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
		return result
	textInfos = importlib.import_module("textInfos")
	commands = []
	stringCount = 0
	commandObjects = 0
	for item in fields:
		if isinstance(item, str):
			stringCount += 1
		elif isinstance(item, textInfos.FieldCommand):
			commandObjects += 1
			commands.append(getattr(item, "command", None))
		else:
			commandObjects += 1
	result["ok"] = True
	result["totalItems"] = len(fields)
	result["stringItemCount"] = stringCount
	result["commandCount"] = commandObjects
	result["commandKinds"] = sorted({str(command) for command in commands})
	result["hasControlField"] = any(
		isinstance(item, textInfos.FieldCommand)
		and isinstance(getattr(item, "field", None), textInfos.ControlField)
		for item in fields
	)
	return result


def _probeBookmark(focus, info):
	result = {}
	try:
		bookmark = info.bookmark
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
		return result
	result["bookmarkType"] = type(bookmark).__name__
	try:
		reconstructed = focus.makeTextInfo(bookmark)
	except Exception as exc:
		result["ok"] = False
		result["reconstructErrorType"] = _errorType(exc)
		return result
	result["ok"] = True
	result["reconstructedLength"] = len(reconstructed.text)
	result["originalLength"] = len(info.text)
	return result


def _probeCodepointMapping(segment):
	textInfos = importlib.import_module("textInfos")
	result = {}
	segmentText = segment.text
	segmentLength = len(segmentText)
	start = time.perf_counter()
	tested = 0
	mismatches = 0
	errorTypes = {}
	for offset in range(segmentLength + 1):
		try:
			moved = segment.moveToCodepointOffset(offset)
			remainder = moved.copy()
			remainder.setEndPoint(segment, "endToEnd")
			ok = remainder.text == segmentText[offset:]
		except Exception as exc:
			errorTypes[_errorType(exc)] = errorTypes.get(_errorType(exc), 0) + 1
		else:
			tested += 1
			if not ok:
				mismatches += 1
	result["elapsedMs"] = round((time.perf_counter() - start) * 1000, 3)
	result["segmentLength"] = segmentLength
	result["testedOffsets"] = tested
	result["mismatches"] = mismatches
	result["errorTypes"] = errorTypes
	result["outOfRange"] = {}
	for label, offset in (("negative", -1), ("pastEnd", segmentLength + 1)):
		try:
			moved = segment.moveToCodepointOffset(offset)
			remainder = moved.copy()
			remainder.setEndPoint(segment, "endToEnd")
			result["outOfRange"][label] = {
				"raised": None,
				"accepted": True,
				"textLength": len(moved.text),
				"remainderLength": len(remainder.text),
			}
		except Exception as exc:
			result["outOfRange"][label] = {"raised": _errorType(exc), "accepted": False}
	result["requiresBoundsCheck"] = any(
		entry.get("accepted") for entry in result["outOfRange"].values()
	)
	# Compare UNIT_CHARACTER movement with Python codepoint positions over a bounded prefix.
	characterTested = 0
	characterMismatches = 0
	characterErrors = {}
	comparisonLimit = min(segmentLength, 80)
	for steps in range(comparisonLimit + 1):
		try:
			characterInfo = segment.copy()
			characterInfo.collapse()
			characterInfo.move(textInfos.UNIT_CHARACTER, steps)
			prefix = segment.copy()
			prefix.setEndPoint(characterInfo, "endToStart")
			prefixLength = len(prefix.text)
		except Exception as exc:
			characterErrors[_errorType(exc)] = characterErrors.get(_errorType(exc), 0) + 1
		else:
			characterTested += 1
			if prefixLength != steps:
				characterMismatches += 1
	result["unitCharacter"] = {
		"tested": characterTested,
		"mismatches": characterMismatches,
		"errorTypes": characterErrors,
	}
	return result


def _probeCaretBehavior(focus, textInfos):
	result = {}
	try:
		originalSelection = focus.makeTextInfo(textInfos.POSITION_SELECTION)
		originalCaret = focus.makeTextInfo(textInfos.POSITION_CARET)
	except Exception as exc:
		result["errorType"] = _errorType(exc)
		return result
	try:
		beforeCaret = focus.makeTextInfo(textInfos.POSITION_CARET)
		virtualCopy = focus.makeTextInfo(textInfos.POSITION_SELECTION).copy()
		virtualCopy.collapse()
		virtualMove = virtualCopy.move(textInfos.UNIT_WORD, 1)
		afterVirtualCaret = focus.makeTextInfo(textInfos.POSITION_CARET)
		result["virtualMoveCount"] = virtualMove
		result["virtualChangedApplicationCaret"] = (
			beforeCaret.compareEndPoints(afterVirtualCaret, "startToStart") != 0
		)
	except Exception as exc:
		result["virtualErrorType"] = _errorType(exc)
	try:
		followInfo = focus.makeTextInfo(textInfos.POSITION_CARET)
		followInfo.collapse()
		followMove = followInfo.move(textInfos.UNIT_WORD, 1)
		followInfo.updateCaret()
		afterUpdateCaret = focus.makeTextInfo(textInfos.POSITION_CARET)
		result["updateMoveCount"] = followMove
		result["updateCaretMovedApplicationCaret"] = (
			followInfo.compareEndPoints(afterUpdateCaret, "startToStart") == 0
		)
	except Exception as exc:
		result["updateErrorType"] = _errorType(exc)
	try:
		if originalSelection.isCollapsed:
			originalCaret.updateCaret()
			result["restoredSelection"] = False
		else:
			originalSelection.updateSelection()
			result["restoredSelection"] = True
		afterRestore = focus.makeTextInfo(textInfos.POSITION_SELECTION)
		result["restoredMatches"] = {
			"collapsed": bool(afterRestore.isCollapsed),
			"textLength": len(afterRestore.text),
		}
	except Exception as exc:
		result["restoreErrorType"] = _errorType(exc)
	return result


def _probeRetainedEndpoint(focus, textInfos, allInfo):
	result = {}
	try:
		endpointAtEnd = allInfo.copy()
		endpointAtEnd.collapse(end=True)
		atEndMove = endpointAtEnd.copy()
		result["forwardMoveAtEnd"] = atEndMove.move(textInfos.UNIT_WORD, 1)
		result["endpointAtEndStaysAtEnd"] = result["forwardMoveAtEnd"] == 0
		middle = allInfo.copy()
		middle.collapse()
		result["moveToMiddleCount"] = middle.move(textInfos.UNIT_WORD, 2)
		expanded = middle.copy()
		try:
			expanded.expand(textInfos.UNIT_WORD)
			result["expandAtEndpointLength"] = len(expanded.text)
		except Exception as exc:
			result["expandAtEndpointErrorType"] = _errorType(exc)
		continued = middle.copy()
		continued.setEndPoint(allInfo, "endToEnd")
		result["continuedLength"] = len(continued.text)
		result["continuedPrefixWorks"] = len(continued.text) > 0
	except Exception as exc:
		result["errorType"] = _errorType(exc)
	return result


def _probeChunks(info, textInfos):
	result = {}
	try:
		chunks = list(info.getTextInChunks(textInfos.UNIT_WORD))
		result["ok"] = True
		result["wordChunkCount"] = len(chunks)
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
	return result


def _probeText(scenario):
	api = importlib.import_module("api")
	textInfos = importlib.import_module("textInfos")
	versionInfo = None
	try:
		versionInfo = importlib.import_module("versionInfo")
	except Exception:
		pass
	result = {
		"scenario": scenario,
		"environment": _collectEnvironment({"versionInfo": versionInfo}),
	}
	focus = api.getFocusObject()
	focusInfo = _focusSummary(focus)
	result["focus"] = focusInfo
	if focus is None:
		result["ok"] = False
		result["errorType"] = "NoFocus"
		return result
	if scenario.startswith("password"):
		windowPasswordProbe = _probeWindowPasswordChar(focus)
		result["windowPasswordProbe"] = windowPasswordProbe
		result["refused"] = (
			_isProtectedFocus(focusInfo)
			or bool(focusInfo.get("esPasswordStyle"))
			or bool(windowPasswordProbe.get("hasPasswordChar"))
		)
		result["extracted"] = False
		try:
			result["apiIsTypingProtected"] = bool(api.isTypingProtected())
		except Exception as exc:
			result["apiIsTypingProtectedErrorType"] = _errorType(exc)
		result["ok"] = True
		return result
	if _isProtectedFocus(focusInfo):
		result["refused"] = True
		result["ok"] = False
		result["errorType"] = "UnexpectedProtectedFocus"
		return result
	try:
		selection = focus.makeTextInfo(textInfos.POSITION_SELECTION)
		allInfo = focus.makeTextInfo(textInfos.POSITION_ALL)
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
		return result
	result["selection"] = _infoSummary(selection, focus)
	result["all"] = _infoSummary(allInfo, focus)
	result["textStats"] = _textStats(allInfo.text)
	try:
		result["caretPosition"] = _infoSummary(api.getCaretPosition(), focus)
	except Exception as exc:
		result["caretPosition"] = {"errorType": _errorType(exc)}
	try:
		review = api.getReviewPosition()
		reviewInfo = _infoSummary(review, focus)
		reviewObj = getattr(review, "obj", None)
		reviewInfo["reviewObjIsForeground"] = reviewObj is api.getForegroundObject()
		related = reviewObj is focus or reviewObj == focus
		if not related and reviewObj is not None:
			try:
				parent = reviewObj
				for _ in range(8):
					parent = getattr(parent, "parent", None)
					if parent is None:
						break
					if parent is focus or parent == focus:
						related = True
						break
			except Exception:
				pass
		reviewInfo["reviewRelatedToFocus"] = related
		result["reviewPosition"] = reviewInfo
	except Exception as exc:
		result["reviewPosition"] = {"errorType": _errorType(exc)}
	result["expandUnits"] = _probeExpandUnits(focus, textInfos)
	result["boundingRects"] = _probeBoundingRects(allInfo)
	try:
		wordInfo = focus.makeTextInfo(textInfos.POSITION_FIRST)
		wordInfo.expand(textInfos.UNIT_WORD)
		result["wordBoundingRects"] = _probeBoundingRects(wordInfo)
	except Exception as exc:
		result["wordBoundingRects"] = {"ok": False, "errorType": _errorType(exc)}
	result["textFields"] = _probeTextFields(allInfo)
	result["bookmark"] = _probeBookmark(focus, allInfo)
	result["codepointMapping"] = _probeCodepointMapping(allInfo)
	result["caretBehavior"] = _probeCaretBehavior(focus, textInfos)
	result["retainedEndpoint"] = _probeRetainedEndpoint(focus, textInfos, allInfo)
	result["chunks"] = _probeChunks(allInfo, textInfos)
	result["ok"] = True
	return result


def _runGestures():
	import config
	import inputCore
	import keyboardHandler
	import scriptHandler

	chords = (
		"NVDA+control+shift+r",
		"NVDA+control+shift+t",
		"NVDA+control+shift+d",
		"NVDA+control+shift+space",
		"NVDA+control+shift+x",
	)
	normalize = inputCore.normalizeGestureIdentifier
	mappings = inputCore.manager.getAllGestureMappings()
	normalizedOwners = {}
	totalCommands = 0
	categories = len(mappings)
	visualToolsScripts = []
	for categoryName, commands in mappings.items():
		for displayName, info in commands.items():
			totalCommands += 1
			moduleName = getattr(info, "moduleName", None)
			className = getattr(info, "className", None)
			scriptName = getattr(info, "scriptName", None)
			gestures = list(getattr(info, "gestures", ()) or ())
			owner = {
				"category": categoryName,
				"displayName": displayName,
				"moduleName": moduleName,
				"className": className,
				"scriptName": scriptName,
			}
			if moduleName and "nvdaVisualTools" in moduleName:
				visualToolsScripts.append(
					{
						"category": categoryName,
						"displayName": displayName,
						"moduleName": moduleName,
						"className": className,
						"scriptName": scriptName,
						"gestures": gestures,
					},
				)
			for gesture in gestures:
				try:
					normalized = normalize(gesture)
				except Exception:
					continue
				normalizedOwners.setdefault(normalized, []).append(owner)
	chordResults = {}
	for chord in chords:
		entry = {"candidates": {}}
		for candidate in (
			"kb:" + chord,
			"kb(desktop):" + chord,
			"kb(laptop):" + chord,
		):
			normalized = normalize(candidate)
			entry["candidates"][candidate] = list(normalizedOwners.get(normalized, ()))
		try:
			gesture = keyboardHandler.KeyboardInputGesture.fromName(chord)
			entry["identifiers"] = list(gesture.identifiers)
			entry["normalizedIdentifiers"] = list(gesture.normalizedIdentifiers)
			entry["displayName"] = gesture.displayName
			try:
				script = scriptHandler.findScript(gesture)
				entry["findScriptFound"] = script is not None
				if script is not None:
					entry["findScriptName"] = scriptHandler.getScriptName(script)
					entry["findScriptLocation"] = scriptHandler.getScriptLocation(script)
			except Exception as exc:
				entry["findScriptErrorType"] = _errorType(exc)
		except Exception as exc:
			entry["gestureErrorType"] = _errorType(exc)
		try:
			display = inputCore.getDisplayTextForGestureIdentifier(normalize("kb:" + chord))
			entry["coreDisplayText"] = [str(part) for part in display]
		except Exception as exc:
			entry["coreDisplayErrorType"] = _errorType(exc)
		chordResults[chord] = entry
	userMap = inputCore.manager.userGestureMap
	localeMap = inputCore.manager.localeGestureMap
	return {
		"scenario": "gestures",
		"environment": _collectEnvironment({}),
		"keyboard": {
			"keyboardLayout": config.conf["keyboard"]["keyboardLayout"],
			"NVDAModifierKeys": config.conf["keyboard"]["NVDAModifierKeys"],
		},
		"mappingSummary": {
			"categoryCount": categories,
			"commandCount": totalCommands,
			"userGestureMapEntryCount": len(list(userMap.getScriptsForAllGestures())),
			"localeGestureMapEntryCount": len(list(localeMap.getScriptsForAllGestures())),
		},
		"visualToolsScripts": visualToolsScripts,
		"interfaces": {
			"getAllGestureMappings": callable(getattr(inputCore.manager, "getAllGestureMappings", None)),
			"userGestureMapAdd": callable(getattr(userMap, "add", None)),
			"userGestureMapRemove": callable(getattr(userMap, "remove", None)),
			"findScript": callable(getattr(scriptHandler, "findScript", None)),
		},
		"chords": chordResults,
		"ok": True,
	}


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
		return {"errorType": _errorType(exc)}


def _runMeasure():
	import gc

	import api
	import textInfos

	result = {
		"scenario": "measure",
		"environment": _collectEnvironment({}),
	}
	focus = api.getFocusObject()
	focusInfo = _focusSummary(focus)
	result["focus"] = focusInfo
	if focus is None:
		result["ok"] = False
		result["errorType"] = "NoFocus"
		return result
	if _isProtectedFocus(focusInfo):
		result["refused"] = True
		result["ok"] = False
		result["errorType"] = "ProtectedFocus"
		return result
	try:
		allInfo = focus.makeTextInfo(textInfos.POSITION_ALL)
	except Exception as exc:
		result["ok"] = False
		result["errorType"] = _errorType(exc)
		return result
	memBefore = _processMemoryMB()
	start = time.perf_counter()
	try:
		text = allInfo.text
	except Exception as exc:
		result["fullExtraction"] = {"ok": False, "errorType": _errorType(exc)}
		result["ok"] = False
		return result
	fullElapsedMs = round((time.perf_counter() - start) * 1000, 3)
	memAfter = _processMemoryMB()
	length = len(text)
	result["fullExtraction"] = {
		"ok": True,
		"length": length,
		"utf16Units": len(text.encode("utf-16-le")) // 2,
		"elapsedMs": fullElapsedMs,
		"memoryBefore": memBefore,
		"memoryAfter": memAfter,
	}
	cap = 250000
	result["capValidation"] = {
		"reportedLength": length,
		"proposedCap": cap,
		"overCap": length > cap,
		"cappedLength": min(length, cap),
	}
	# Bounded line-chunk extraction test.
	start = time.perf_counter()
	chunkCount = 0
	totalLength = 0
	maxChunkLength = 0
	try:
		chunkInfo = focus.makeTextInfo(textInfos.POSITION_ALL)
		for chunk in chunkInfo.getTextInChunks(textInfos.UNIT_LINE):
			chunkCount += 1
			chunkLength = len(chunk)
			totalLength += chunkLength
			if chunkLength > maxChunkLength:
				maxChunkLength = chunkLength
			if chunkCount >= 20000:
				break
		result["lineChunks"] = {
			"ok": True,
			"count": chunkCount,
			"totalLength": totalLength,
			"maxChunkLength": maxChunkLength,
			"elapsedMs": round((time.perf_counter() - start) * 1000, 3),
		}
	except Exception as exc:
		result["lineChunks"] = {"ok": False, "errorType": _errorType(exc)}
	# Midpoint codepoint mapping on a large range.
	start = time.perf_counter()
	try:
		moved = allInfo.moveToCodepointOffset(length // 2)
		remainder = moved.copy()
		remainder.setEndPoint(allInfo, "endToEnd")
		result["midpointMapping"] = {
			"ok": remainder.text == text[length // 2 :],
			"elapsedMs": round((time.perf_counter() - start) * 1000, 3),
			"remainderLength": len(remainder.text),
			"expectedLength": length - (length // 2),
		}
	except Exception as exc:
		result["midpointMapping"] = {"ok": False, "errorType": _errorType(exc)}
	# Cooperative deadline between small line-movement calls.
	budgetSeconds = 0.05
	start = time.perf_counter()
	deadline = start + budgetSeconds
	iterations = 0
	maxSingleCallMs = 0.0
	try:
		moving = focus.makeTextInfo(textInfos.POSITION_FIRST)
		while time.perf_counter() < deadline and iterations < 100000:
			callStart = time.perf_counter()
			moving.expand(textInfos.UNIT_LINE)
			moving.move(textInfos.UNIT_LINE, 1)
			callElapsed = (time.perf_counter() - callStart) * 1000
			if callElapsed > maxSingleCallMs:
				maxSingleCallMs = callElapsed
			iterations += 1
		elapsed = (time.perf_counter() - start) * 1000
		result["cooperativeDeadline"] = {
			"ok": True,
			"budgetMs": 50,
			"iterations": iterations,
			"elapsedMs": round(elapsed, 3),
			"overshootMs": round(max(0.0, elapsed - 50), 3),
			"maxSingleCallMs": round(maxSingleCallMs, 3),
		}
	except Exception as exc:
		result["cooperativeDeadline"] = {"ok": False, "errorType": _errorType(exc)}
	# Invalid / huge range inputs must not crash the probe.
	result["invalidRanges"] = {}
	for label, offset in (
		("negative", -1),
		("pastEnd", length + 1),
		("huge", 10**9),
	):
		entry = {}
		callStart = time.perf_counter()
		try:
			moved = allInfo.moveToCodepointOffset(offset)
			entry["raised"] = None
			entry["accepted"] = True
			entry["returnedType"] = type(moved).__name__
		except Exception as exc:
			entry["raised"] = _errorType(exc)
			entry["accepted"] = False
		entry["elapsedMs"] = round((time.perf_counter() - callStart) * 1000, 3)
		result["invalidRanges"][label] = entry
	text = None
	chunkInfo = None
	moving = None
	gc.collect()
	result["memoryAfterRelease"] = _processMemoryMB()
	result["ok"] = True
	return result


def _runScenario(scenario):
	if scenario == "imports":
		return _runImports()
	if scenario == "text" or scenario.startswith("password"):
		return _probeText(scenario)
	if scenario == "gestures":
		return _runGestures()
	if scenario == "measure":
		return _runMeasure()
	return {
		"scenario": scenario,
		"ok": False,
		"errorType": "UnknownScenario",
	}


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._terminated = False
		self._speechProbe = None
		self._renderProbe = None
		self._wxProbe = None
		self._soakProbe = None
		self._timer = wx.CallLater(2500, self._run)

	def terminate(self):
		self._terminated = True
		self._timer.Stop()
		if self._speechProbe is not None:
			try:
				self._speechProbe.cancel()
			except Exception:
				pass
		if self._renderProbe is not None:
			try:
				self._renderProbe.cancel()
			except Exception:
				pass
		if self._wxProbe is not None:
			try:
				self._wxProbe.cancel()
			except Exception:
				pass
		if self._soakProbe is not None:
			try:
				self._soakProbe.cancel()
			except Exception:
				pass
		super().terminate()

	def _run(self):
		if self._terminated:
			return
		scenario = _readScenario()
		if scenario.startswith("speech-"):
			try:
				from .speechProbe import SpeechProbe

				self._speechProbe = SpeechProbe(
					scenario,
					lambda result: self._writeFinalResult(scenario, result),
				)
				self._speechProbe.start()
			except Exception as exc:
				self._writeFinalResult(
					scenario,
					{
						"scenario": scenario,
						"ok": False,
						"errorType": _errorType(exc),
					},
				)
			return
		if scenario == "render":
			try:
				from .renderProbe import RenderProbe

				self._renderProbe = RenderProbe(
					lambda result: self._writeFinalResult(scenario, result),
				)
				self._renderProbe.start()
			except Exception as exc:
				self._writeFinalResult(
					scenario,
					{
						"scenario": scenario,
						"ok": False,
						"errorType": _errorType(exc),
					},
				)
			return
		if scenario == "wx":
			try:
				from .wxProbe import WxProbe

				self._wxProbe = WxProbe(
					lambda result: self._writeFinalResult(scenario, result),
				)
				self._wxProbe.start()
			except Exception as exc:
				self._writeFinalResult(
					scenario,
					{
						"scenario": scenario,
						"ok": False,
						"errorType": _errorType(exc),
					},
				)
			return
		if scenario == "soak":
			try:
				from .soakProbe import SoakProbe

				self._soakProbe = SoakProbe(
					lambda result: self._writeFinalResult(scenario, result),
				)
				self._soakProbe.start()
			except Exception as exc:
				self._writeFinalResult(
					scenario,
					{
						"scenario": scenario,
						"ok": False,
						"errorType": _errorType(exc),
					},
				)
			return
		try:
			result = _runScenario(scenario)
		except Exception as exc:
			result = {
				"scenario": scenario,
				"ok": False,
				"errorType": _errorType(exc),
			}
		self._writeFinalResult(scenario, result)

	def _writeFinalResult(self, scenario, result):
		if self._terminated:
			return
		try:
			_writeResult(scenario, result)
			log.info(
				"M6PROBE|scenario=%s ok=%s modules=%d"
				% (scenario, result.get("ok"), len(result.get("modules", {}))),
			)
		except Exception as exc:
			log.error("M6PROBE|write failed errorType=%s" % _errorType(exc))
