# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate M6 probe JSON results and privacy-safe log markers."""

import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED_MODULES = (
	"api",
	"textInfos",
	"speech",
	"speech.commands",
	"speech.extensions",
	"synthDriverHandler",
	"config",
	"wx",
)

REQUIRED_SYMBOLS = {
	"api": (
		"getFocusObject",
		"getForegroundObject",
		"getCaretPosition",
		"getReviewPosition",
	),
	"textInfos": (
		"TextInfo",
		"POSITION_SELECTION",
		"POSITION_CARET",
		"POSITION_ALL",
		"UNIT_CHARACTER",
		"UNIT_WORD",
		"UNIT_SENTENCE",
		"UNIT_LINE",
		"UNIT_PARAGRAPH",
	),
	"speech": (
		"speak",
		"cancelSpeech",
		"pauseSpeech",
		"getState",
		"SpeechMode",
		"Spri",
	),
	"speech.commands": (
		"CallbackCommand",
		"RateCommand",
	),
	"speech.extensions": (
		"pre_speech",
		"pre_speechCanceled",
		"speechCanceled",
		"post_speechPaused",
	),
	"synthDriverHandler": (
		"getSynth",
		"synthChanged",
		"synthDoneSpeaking",
	),
	"config": (
		"conf",
		"post_configProfileSwitch",
		"pre_configReset",
		"post_configReset",
	),
	"wx": (),
}

REQUIRED_TEXTINFO_MEMBERS = (
	"moveToCodepointOffset",
	"copy",
	"collapse",
	"expand",
	"move",
	"compareEndPoints",
	"updateCaret",
	"getTextWithFields",
)

REQUIRED_WX_CLASSES = ("Frame", "Dialog", "TextCtrl", "Button", "StaticText", "BoxSizer")


def _checkImports(result, failures):
	if result.get("scenario") != "imports":
		failures.append("result scenario is not imports")
	if result.get("ok") is not True:
		failures.append("probe reported ok=false")
	modules = result.get("modules", {})
	for name in REQUIRED_MODULES:
		info = modules.get(name, {})
		if not info.get("ok"):
			failures.append(f"module unavailable: {name} ({info.get('errorType', 'unknown')})")
	symbols = result.get("symbols", {})
	for moduleName, targets in REQUIRED_SYMBOLS.items():
		entry = symbols.get(moduleName, {})
		for target in targets:
			info = entry.get(target, {})
			if not info.get("present"):
				failures.append(f"symbol unavailable: {moduleName}.{target}")
	textInfo = symbols.get("textInfos.TextInfo", {})
	for name in REQUIRED_TEXTINFO_MEMBERS:
		if not textInfo.get(name, {}).get("present"):
			failures.append(f"TextInfo member unavailable: {name}")
	events = result.get("events", {})
	for key in (
		"config.post_configProfileSwitch",
		"config.pre_configReset",
		"config.post_configReset",
		"speech.extensions.pre_speech",
		"speech.extensions.speechCanceled",
		"speech.extensions.post_speechPaused",
		"synthDriverHandler.synthChanged",
		"synthDriverHandler.synthDoneSpeaking",
	):
		info = events.get(key, {})
		if not info.get("present"):
			failures.append(f"event unavailable: {key}")
		elif not info.get("register") or not info.get("unregister"):
			failures.append(f"event register/unregister failed: {key}")
	profile = result.get("profile", {})
	if profile.get("hasPreProfileSwitchHook") is not False:
		failures.append("unexpected public pre-profile-switch hook")
	if profile.get("errorType"):
		failures.append(f"profile identity probe failed: {profile['errorType']}")
	else:
		if profile.get("activatedCount") != 2:
			failures.append("profile activation did not expose two active profiles")
		if profile.get("baseSameObjectAfterActivate") is not True:
			failures.append("base profile identity changed during activation")
		if profile.get("activatedIsBase") is not False:
			failures.append("manual profile activation did not push a distinct profile")
		if profile.get("baseSameObjectAfterReturn") is not True:
			failures.append("base profile identity changed after returning")
	if profile.get("hasNameAttribute") is not True:
		failures.append("active profile lacks the public name attribute")
	hooks = result.get("handlerOrder", {}).get("post_configProfileSwitch") or []
	coordinatorIndex = next(
		(index for index, label in enumerate(hooks) if label.endswith("coordinator.Coordinator._onProfileSwitch")),
		None,
	)
	visionIndex = next(
		(index for index, label in enumerate(hooks) if label.endswith("visionHandler.VisionHandler.handleConfigProfileSwitch")),
		None,
	)
	if coordinatorIndex is None:
		failures.append("coordinator profile-switch handler not registered")
	if visionIndex is None:
		failures.append("vision profile-switch handler not registered")
	if coordinatorIndex is not None and visionIndex is not None and coordinatorIndex >= visionIndex:
		failures.append("coordinator profile-switch handler is not before the vision handler")
	wxInfo = result.get("wx", {})
	for name in REQUIRED_WX_CLASSES:
		if not wxInfo.get("classes", {}).get(name):
			failures.append(f"wx class unavailable: {name}")
	native = result.get("native", {})
	for dll, names in (
		("user32", ("DrawTextW", "DrawTextExW")),
		("gdi32", ("GetTextExtentPoint32W", "CreateFontW")),
		("gdiplus", ("GdipMeasureString", "GdipDrawString", "GdipCreateFont")),
	):
		for name in names:
			value = native.get(dll, {}).get(name)
			if value is not True:
				failures.append(f"native function unavailable: {dll}.{name} ({value!r})")


def _checkText(result, failures):
	if result.get("scenario") != "text":
		failures.append("result scenario is not text")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	if result.get("refused"):
		failures.append("text fixture was unexpectedly treated as protected")
	focus = result.get("focus", {})
	if focus.get("isProtected") is not False:
		failures.append("text edit focus isProtected is not false")
	if focus.get("hasMakeTextInfo") is not True:
		failures.append("focus object lacks makeTextInfo")
	selection = result.get("selection", {})
	if selection.get("isCollapsed") is not False:
		failures.append("fixture selection was not non-collapsed")
	if not selection.get("textLength"):
		failures.append("selection textLength missing/zero")
	allInfo = result.get("all", {})
	if allInfo.get("isCollapsed") is not False:
		failures.append("POSITION_ALL range is collapsed")
	stats = result.get("textStats", {})
	if stats.get("length", 0) < 100:
		failures.append("text fixture content length too small")
	for name in ("hasSurrogatePair", "hasCombining", "hasRtl"):
		if stats.get(name) is not True:
			failures.append(f"text fixture missing Unicode feature: {name}")
	if stats.get("bulletCount", 0) < 2:
		failures.append("text fixture missing bullet lines")
	if stats.get("nonAsciiCount", 0) <= 0:
		failures.append("text fixture missing non-ASCII text")
	expand = result.get("expandUnits", {})
	for unit in ("UNIT_WORD", "UNIT_LINE", "UNIT_SENTENCE", "UNIT_PARAGRAPH"):
		entry = expand.get(unit, {})
		if not entry.get("ok"):
			failures.append(f"expand failed for {unit}: {entry.get('errorType', 'unknown')}")
	rects = result.get("boundingRects", {})
	if not rects.get("ok"):
		failures.append(f"boundingRects failed: {rects.get('errorType', 'unknown')}")
	elif rects.get("count", 0) < 2:
		failures.append("boundingRects did not return multiple line rectangles")
	fields = result.get("textFields", {})
	if not fields.get("ok"):
		failures.append(f"getTextWithFields failed: {fields.get('errorType', 'unknown')}")
	bookmark = result.get("bookmark", {})
	if not bookmark.get("ok"):
		failures.append(f"bookmark reconstruction failed: {bookmark.get('reconstructErrorType', bookmark.get('errorType', 'unknown'))}")
	elif bookmark.get("reconstructedLength") != bookmark.get("originalLength"):
		failures.append("bookmark reconstruction changed text length")
	mapping = result.get("codepointMapping", {})
	segmentLength = mapping.get("segmentLength", 0)
	if mapping.get("testedOffsets") != segmentLength + 1:
		failures.append("moveToCodepointOffset did not cover every offset")
	if mapping.get("mismatches") != 0:
		failures.append("moveToCodepointOffset returned mismatched positions")
	if mapping.get("errorTypes"):
		failures.append(f"moveToCodepointOffset raised errors: {mapping['errorTypes']}")
	outOfRange = mapping.get("outOfRange", {})
	for label in ("negative", "pastEnd"):
		entry = outOfRange.get(label)
		if not isinstance(entry, dict) or "raised" not in entry:
			failures.append(f"moveToCodepointOffset {label} out-of-range result missing: {entry!r}")
	if mapping.get("requiresBoundsCheck") is not True and mapping.get("requiresBoundsCheck") is not False:
		failures.append("moveToCodepointOffset bounds-check finding missing")
	character = mapping.get("unitCharacter", {})
	if character.get("tested", 0) <= 0:
		failures.append("UNIT_CHARACTER movement not tested")
	caret = result.get("caretBehavior", {})
	if caret.get("virtualChangedApplicationCaret") is not False:
		failures.append("private TextInfo move changed the application caret")
	if caret.get("updateCaretMovedApplicationCaret") is not True:
		failures.append("updateCaret did not move the application caret")
	if caret.get("restoredSelection") is not True:
		failures.append("original selection was not restored")
	if caret.get("restoredMatches", {}).get("collapsed") is not False:
		failures.append("restored selection did not remain non-collapsed")
	retained = result.get("retainedEndpoint", {})
	if (
		retained.get("endpointAtEndStaysAtEnd") is not True
		or retained.get("continuedPrefixWorks") is not True
	):
		failures.append("retained endpoint continuation probe failed")
	chunks = result.get("chunks", {})
	if not chunks.get("ok"):
		failures.append(f"getTextInChunks failed: {chunks.get('errorType', 'unknown')}")


def _checkPassword(result, failures):
	if not str(result.get("scenario", "")).startswith("password"):
		failures.append("result scenario is not a password scenario")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	focus = result.get("focus", {})
	windowProbe = result.get("windowPasswordProbe", {})
	protectedByNvda = bool(
		focus.get("isProtected")
		or focus.get("protectedState")
		or focus.get("roleIsPasswordEdit")
		or focus.get("esPasswordStyle")
	)
	protectedByWindowProbe = windowProbe.get("hasPasswordChar") is True
	if not (protectedByNvda or protectedByWindowProbe):
		failures.append("no public password/protected capability was detected")
	if result.get("refused") is not True:
		failures.append("password source was not refused")
	if result.get("extracted") is not False:
		failures.append("password probe reported extraction")
	for forbiddenKey in ("selection", "all", "textStats", "boundingRects", "textFields", "bookmark"):
		if forbiddenKey in result:
			failures.append(f"password probe accessed text operation: {forbiddenKey}")


BASIC_SPEECH_SYNTHS = {
	"speech-espeak": "espeak",
	"speech-oneCore": "oneCore",
	"speech-sapi5": "sapi5",
	"speech-silence": "silence",
}


def _checkSpeech(result, scenario, failures):
	if result.get("scenario") != scenario:
		failures.append("result scenario does not match requested speech scenario")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	checks = result.get("checks", {})
	if scenario in BASIC_SPEECH_SYNTHS:
		expected = BASIC_SPEECH_SYNTHS[scenario]
		synth = result.get("synth", {})
		if synth.get("name") != expected:
			failures.append(f"synth mismatch: expected {expected}, got {synth.get('name')}")
		if expected == "silence":
			if result.get("callbacks"):
				failures.append("silence synth unexpectedly invoked CallbackCommand")
			if checks.get("synthDoneSpeakingCount", 0) != 0:
				failures.append("silence synth unexpectedly emitted synthDoneSpeaking")
		else:
			if checks.get("expectedCallbacksObserved") is not True:
				failures.append(f"expected CallbackCommands not observed: {checks.get('callbackLabels')!r}")
			if checks.get("allCallbacksMainThread") is not True:
				failures.append("CallbackCommand did not run on the main thread")
			if checks.get("preSpeechObserved") is not True:
				failures.append("pre_speech was not observed")
			if checks.get("preSpeechQueuedObserved") is not True:
				failures.append("pre_speechQueued was not observed")
			if checks.get("synthDoneSpeakingCount", 0) < 1:
				failures.append("synthDoneSpeaking was not observed")
	elif scenario == "speech-modes":
		modes = result.get("modes", {})
		for modeName in ("talk", "beeps", "off", "onDemand"):
			entry = modes.get(modeName)
			if not isinstance(entry, dict):
				failures.append(f"mode result missing: {modeName}")
				continue
			if entry.get("stateAfterSetMode", {}).get("speechMode") != modeName:
				failures.append(f"speech mode did not switch to {modeName}")
		if modes.get("talk", {}).get("callbackObserved") is not True:
			failures.append("Talk mode did not invoke the callback")
		for modeName in ("beeps", "off", "onDemand"):
			if modes.get(modeName, {}).get("callbackObserved") is not False:
				failures.append(f"{modeName} mode unexpectedly invoked the callback")
		if checks.get("finalSpeechMode") != "talk":
			failures.append("speech mode was not restored to Talk")
	elif scenario == "speech-pause":
		if result.get("stateAfterPause", {}).get("isPaused") is not True:
			failures.append("pauseSpeech(True) did not set isPaused")
		if checks.get("pausedBeforeSpeak") is not True:
			failures.append("paused state was not observed before speak")
		if checks.get("postPausedEventCount", 0) < 1:
			failures.append("post_speechPaused was not observed")
		if checks.get("speakClearedPause") is not True:
			failures.append("speak while paused did not clear isPaused")
		if checks.get("callbackObservedAfterSpeakWhilePaused") is not True:
			failures.append("speak while paused did not produce its callback")
	elif scenario == "speech-cancel":
		if checks.get("speechCanceledCount", 0) < 1:
			failures.append("speechCanceled was not observed")
		if checks.get("preSpeechCanceledCount", 0) < 1:
			failures.append("pre_speechCanceled was not observed")
		if checks.get("callbacksAfterCancel", -1) != 0:
			failures.append("callbacks fired after cancelSpeech")
		stateAfterCancel = checks.get("stateAfterCancel", {})
		if stateAfterCancel.get("isSpeaking") is not False:
			failures.append("speech.isSpeaking() remained true after cancel")
	elif scenario == "speech-external":
		for name in (
			"externalPreSpeechSeen",
			"yieldInPreSpeech",
			"externalCancelBeforeQueued",
			"externalCallbackObserved",
			"externalCallbackMainThread",
		):
			if checks.get(name) is not True:
				failures.append(f"external handoff check failed: {name}")
		if checks.get("readingCallbackObserved") is not False:
			failures.append("cancelled reading callback fired during external handoff")
		if checks.get("speechCanceledCount", 0) < 1:
			failures.append("reading cancellation was not observed in speechCanceled")
	elif scenario == "speech-rate":
		if result.get("rateSpeakReturned") is not True:
			failures.append("RateCommand speech did not start")
		if checks.get("rateUnchanged") is not True:
			failures.append("RateCommand changed the synth's configured rate")
		if checks.get("callbackObserved") is not True:
			failures.append("RateCommand callback was not observed")
		if checks.get("callbackMainThread") is not True:
			failures.append("RateCommand callback was not on the main thread")
	elif scenario == "speech-synth-change":
		if result.get("setSynthReturned") is not True:
			failures.append("setSynth returned false")
		if checks.get("synthChangedCount", 0) < 1:
			failures.append("synthChanged was not observed")
		if checks.get("synthAfter") != "oneCore":
			failures.append("synthAfter was not oneCore")
		events = checks.get("synthChangedEvents", [])
		if not events or not all(event.get("mainThread") for event in events):
			failures.append("synthChanged handler did not run on the main thread")
	elif scenario == "speech-input":
		expectedEffects = {"shiftPause": "pause", "shiftResume": "resume", "control": "cancel"}
		for key, expectedEffect in expectedEffects.items():
			entry = checks.get(key, {})
			if entry.get("dispatched") is not True:
				failures.append(f"native gesture dispatch failed: {key} ({entry.get('errorType', 'unknown')})")
			if entry.get("effect") != expectedEffect:
				failures.append(f"native gesture effect mismatch for {key}: {entry.get('effect')!r}")
		if checks.get("shiftPauseState", {}).get("isPaused") is not True:
			failures.append("native Shift did not pause speech")
		if checks.get("shiftResumeState", {}).get("isPaused") is not False:
			failures.append("native Shift did not resume speech")
		if checks.get("speechCanceledCount", 0) < 1:
			failures.append("native Control did not cancel speech")
	else:
		failures.append(f"unknown speech scenario: {scenario}")


def _checkRender(result, failures):
	if result.get("scenario") != "render":
		failures.append("result scenario is not render")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', result.get('render', {}).get('threadErrorType', 'unknown'))})")
	render = result.get("render", {})
	if render.get("windowCreated") is not True:
		failures.append("render window was not created")
	if render.get("windowLayered") is not True:
		failures.append("render window did not become layered/transparent")
	if render.get("windowThreadIsRenderThread") is not True:
		failures.append("render window was not created on the render thread")
	if render.get("allPaintsOnRenderThread") is not True:
		failures.append("paint occurred outside the render thread")
	if render.get("windowDestroyed") is not True:
		failures.append("render window was not destroyed")
	if render.get("usedSynchronousCrossThreadRedraw") is not False:
		failures.append("synchronous cross-thread redraw was used")
	if render.get("usedTextInfoInPaint") is not False:
		failures.append("TextInfo was used in paint")
	if render.get("latestSnapshotType") != "RenderSnapshot":
		failures.append("render snapshot type unexpected")
	if render.get("snapshotIsTuple") is not True or render.get("snapshotContainsOnlyPrimitives") is not True:
		failures.append("render snapshot was not an immutable primitive snapshot")
	if service_gdi_terminate := render.get("serviceGdiPlusTerminateCalls"):
		failures.append(f"add-on-style service called gdiPlusTerminate {service_gdi_terminate} times")
	if render.get("faultDetected") is not True:
		failures.append("GDI+ independent termination was not detected")
	if render.get("recoveryAttempts") != 1:
		failures.append(f"expected one capped GDI+ recovery attempt, got {render.get('recoveryAttempts')}")
	if render.get("recovered") is not True:
		failures.append("GDI+ recovery did not succeed")
	if render.get("paintSuccessAfterFault", 0) < 1:
		failures.append("no successful paint after GDI+ fault")
	if render.get("threadStopped") is not True:
		failures.append("render thread did not stop")
	if render.get("threadErrorType"):
		failures.append(f"render thread error: {render['threadErrorType']}")
	if 1 not in render.get("paintedSequences", []) or 4 not in render.get("paintedSequences", []):
		failures.append(f"expected snapshot updates not painted: {render.get('paintedSequences')}")
	measurements = result.get("measurements", {})
	if measurements.get("setupOk") is not True:
		failures.append("GDI text measurement setup failed")
	for label in ("czech", "emoji", "combining", "rtl", "longWord"):
		entry = measurements.get(label, {})
		if entry.get("ok") is not True:
			failures.append(f"native measurement failed: {label} ({entry.get('errorType', 'unknown')})")
			continue
		if entry.get("width", 0) <= 0 or entry.get("height", 0) <= 0:
			failures.append(f"native measurement returned empty dimensions: {label}")
		if label == "emoji" and entry.get("utf16Length") != entry.get("pythonLength", 0) + 1:
			failures.append("surrogate pair UTF-16 length accounting failed")
	if measurements.get("empty", {}).get("width") != 0:
		failures.append("empty-string measurement was not zero width")
	gdiText = result.get("gdiTextRender", {})
	if gdiText.get("ok") is not True:
		failures.append("native visible-run text rendering failed")
	if gdiText.get("threadIsRenderThread") is not True:
		failures.append("native text rendering was not on the render thread")


def _checkWx(result, failures):
	if result.get("scenario") != "wx":
		failures.append("result scenario is not wx")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', result.get('buildErrorType', 'unknown'))})")
	controls = result.get("controls", {})
	for name in (
		"richTextControlAvailable",
		"readOnlyStyle",
		"textRoundTripNormalized",
		"hasCzech",
		"hasEmoji",
		"hasRtl",
	):
		if controls.get(name) is not True:
			failures.append(f"reader control check failed: {name}")
	if controls.get("statusLabel") != "Manual":
		failures.append("Manual status label missing")
	for label in ("Play/Pause", "Stop", "Previous", "Next", "Slower", "Faster", "Close"):
		if label not in controls.get("buttonLabels", []):
			failures.append(f"reader control missing label: {label}")
	if not all(controls.get("buttonAccessibleNames", [])):
		failures.append("reader control has empty accessible name")
	if controls.get("isEditableAfter") is not False:
		failures.append("read-only reader text remained editable")
	if controls.get("frameIsTopLevel") is not True:
		failures.append("reader frame is not a normal top-level frame")
	if controls.get("frameStayOnTop") is not False:
		failures.append("reader frame is topmost")
	if controls.get("frameHasCaption") is not True:
		failures.append("reader frame lacks a caption")
	if controls.get("frameResizable") is not True:
		failures.append("reader frame is not resizable")
	styling = result.get("styling", {})
	for name in ("setStyleOk", "getStyleOk", "selectionUnchanged", "insertionUnchanged"):
		if styling.get(name) is not True:
			failures.append(f"non-selection styling check failed: {name}")
	if styling.get("multiWordStyleCount", 0) <= 0:
		failures.append("multi-word styling did not run")
	if styling.get("selectionAfterMultiWord") != styling.get("selectionBefore"):
		failures.append("multi-word styling changed the selection")
	if styling.get("insertionAfterMultiWord") != styling.get("insertionBefore"):
		failures.append("multi-word styling changed the insertion point")
	geometry = result.get("geometry", {})
	if not (
		("getTextExtentPosition" in geometry and "getTextExtentPositionErrorType" not in geometry)
		or ("getTextExtentString" in geometry and "getTextExtentStringErrorType" not in geometry)
	):
		failures.append("wx text extent query unavailable")
	if geometry.get("xyToPositionRoundTrip") is not True:
		failures.append("PositionToXY/XYToPosition geometry round trip failed")
	if geometry.get("autoScrollChangedView") is not True:
		failures.append("ShowPosition did not auto-scroll the reader text")
	if geometry.get("insertionPointSetOk") is not True:
		failures.append("read-only reader insertion point could not be moved")
	manual = result.get("manualMode", {})
	for name in ("playEnabled", "slowerEnabled", "fasterEnabled", "highlightEnabled"):
		if manual.get(name) is not False:
			failures.append(f"Manual mode did not disable control: {name}")
	for name in ("stopEnabled", "previousEnabled", "nextEnabled", "closeEnabled"):
		if manual.get(name) is not True:
			failures.append(f"Manual mode unexpectedly disabled control: {name}")
	if manual.get("manualNavigationWorks") is not True:
		failures.append("Manual reader navigation did not move the insertion point")
	focus = result.get("focus", {})
	if focus.get("readerTextFocused") is not True:
		failures.append("reader text control did not receive focus")
	if focus.get("wxFindFocusIsSource") is not True and focus.get("sourceFocusedAfterClose") is not True:
		failures.append("focus was not returned to the source frame after close")
	speech = result.get("speech", {})
	if speech.get("automaticAvailable") is not True:
		failures.append("Talk-mode automatic speech was not reported available")
	magnifier = result.get("magnifier", {})
	if magnifier.get("coordinatorAvailable") is not True:
		failures.append("add-on coordinator unavailable during wx probe")
	if magnifier.get("activeAfterStart") is not True:
		failures.append(f"magnifier did not start while reader window was open ({magnifier.get('startErrorType', 'unknown')})")
	if magnifier.get("activeAfterStop") is not False:
		failures.append("magnifier did not stop after wx probe")


GESTURE_CHORDS = (
	"NVDA+control+shift+r",
	"NVDA+control+shift+t",
	"NVDA+control+shift+d",
	"NVDA+control+shift+space",
	"NVDA+control+shift+x",
)


def _checkGestures(result, failures):
	if result.get("scenario") != "gestures":
		failures.append("result scenario is not gestures")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	interfaces = result.get("interfaces", {})
	for name in (
		"getAllGestureMappings",
		"userGestureMapAdd",
		"userGestureMapRemove",
		"findScript",
	):
		if interfaces.get(name) is not True:
			failures.append(f"gesture interface unavailable: {name}")
	chords = result.get("chords", {})
	for chord in GESTURE_CHORDS:
		entry = chords.get(chord)
		if not isinstance(entry, dict):
			failures.append(f"gesture chord result missing: {chord}")
			continue
		if entry.get("gestureErrorType"):
			failures.append(f"could not construct gesture {chord}: {entry['gestureErrorType']}")
		if not entry.get("identifiers"):
			failures.append(f"gesture identifiers missing for {chord}")
		candidates = entry.get("candidates", {})
		for candidate, owners in candidates.items():
			if owners:
				failures.append(f"gesture collision for {chord} on {candidate}: {owners}")
		if entry.get("findScriptFound") is not False:
			failures.append(
				f"gesture {chord} resolved to an existing script: "
				f"{entry.get('findScriptLocation')}.{entry.get('findScriptName')}",
			)
	scripts = result.get("visualToolsScripts", [])
	if not any(script.get("scriptName") == "toggleMagnifier" for script in scripts):
		failures.append("Visual Tools scripts are not discoverable in the gesture mapping")


def _normalizeGesture(identifier):
	prefix, main = identifier.lower().split(":", 1)
	parts = sorted(main.split("+"))
	return f"{prefix}:{'+'.join(parts)}"


def _checkGestureBinding(result, failures):
	if result.get("scenario") != "gestures-binding":
		failures.append("result scenario is not gestures-binding")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	listed = result.get("listed", {})
	expectedScripts = {
		"m6Read": "kb:NVDA+control+shift+r",
		"m6Ticker": "kb:NVDA+control+shift+t",
		"m6Reader": "kb:NVDA+control+shift+d",
		"m6Pause": "kb:NVDA+control+shift+space",
		"m6Stop": "kb:NVDA+control+shift+x",
	}
	for scriptName, gesture in expectedScripts.items():
		entry = listed.get(scriptName)
		if not isinstance(entry, dict):
			failures.append(f"probe script not listed in Input Gestures mappings: {scriptName}")
			continue
		if entry.get("category") != "Visual Tools M6 gesture probe":
			failures.append(f"probe script category wrong for {scriptName}")
		if not entry.get("displayName"):
			failures.append(f"probe script lacks description for {scriptName}")
		normalizedListed = {_normalizeGesture(item) for item in entry.get("gestures", [])}
		if _normalizeGesture(gesture) not in normalizedListed:
			failures.append(f"probe script missing gesture {gesture}: {entry.get('gestures')}")
	runtime = result.get("runtime", {})
	for scriptName in expectedScripts:
		entry = runtime.get(scriptName, {})
		if entry.get("resolved") is not True:
			failures.append(f"runtime gesture did not resolve to probe script: {scriptName}")
		if entry.get("firedDelta") != 1:
			failures.append(f"runtime gesture did not fire exactly once: {scriptName} ({entry.get('firedDelta')})")
	remap = result.get("remap", {})
	for name in ("added", "removed", "defaultUnboundAfterRemove", "defaultRestored"):
		if remap.get(name) is not True:
			failures.append(f"gesture remap check failed: {name}")
	alt = remap.get("altDispatch", {})
	if alt.get("resolved") is not True or alt.get("firedDelta") != 1:
		failures.append("remapped alternate gesture did not dispatch")
	inputHelp = result.get("inputHelp", {})
	if inputHelp.get("enabled") is not True:
		failures.append("Input Help mode could not be enabled")
	if inputHelp.get("scriptFiredDelta") != 0:
		failures.append("probe script fired while Input Help was active")
	if inputHelp.get("disabledAgain") is not True:
		failures.append("Input Help mode could not be disabled")
	layouts = result.get("layouts", {})
	for layout in ("desktop", "laptop"):
		entry = layouts.get(layout, {})
		if entry.get("resolved") is not True or entry.get("firedDelta") != 1:
			failures.append(f"gesture dispatch failed for {layout} NVDA layout")


def _checkMeasure(result, failures):
	if result.get("scenario") != "measure":
		failures.append("result scenario is not measure")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', 'unknown')})")
	full = result.get("fullExtraction", {})
	if full.get("ok") is not True:
		failures.append(f"full extraction failed: {full.get('errorType', 'unknown')}")
	elif full.get("length", 0) < 250000:
		failures.append(f"measure fixture too small: {full.get('length')}")
	if not isinstance(full.get("elapsedMs"), (int, float)):
		failures.append("full extraction timing missing")
	for name in ("memoryBefore", "memoryAfter"):
		entry = full.get(name, {})
		if "workingSetMB" not in entry or "privateUsageMB" not in entry:
			failures.append(f"memory measurement missing: {name} ({entry.get('errorType', 'unknown')})")
	cap = result.get("capValidation", {})
	if cap.get("overCap") is not True:
		failures.append("measure fixture did not exceed the proposed snapshot cap")
	if cap.get("cappedLength") != 250000:
		failures.append("capped snapshot length is not 250000")
	chunks = result.get("lineChunks", {})
	if chunks.get("ok") is not True:
		failures.append(f"bounded line chunk extraction failed: {chunks.get('errorType', 'unknown')}")
	elif chunks.get("count", 0) < 100:
		failures.append("bounded line chunk extraction returned too few chunks")
	mapping = result.get("midpointMapping", {})
	if mapping.get("ok") is not True:
		failures.append(f"large-range midpoint mapping failed: {mapping.get('errorType', mapping.get('remainderLength'))}")
	deadline = result.get("cooperativeDeadline", {})
	if deadline.get("ok") is not True:
		failures.append(f"cooperative deadline probe failed: {deadline.get('errorType', 'unknown')}")
	elif deadline.get("iterations", 0) <= 0:
		failures.append("cooperative deadline probe performed no iterations")
	for label in ("negative", "pastEnd", "huge"):
		entry = result.get("invalidRanges", {}).get(label)
		if not isinstance(entry, dict) or "raised" not in entry or "accepted" not in entry:
			failures.append(f"invalid range probe missing: {label}")
	if "errorType" in result.get("memoryAfterRelease", {}):
		failures.append("memory-after-release measurement failed")


def _checkSoak(result, failures):
	if result.get("scenario") != "soak":
		failures.append("result scenario is not soak")
	if result.get("ok") is not True:
		failures.append(f"probe reported ok=false ({result.get('errorType', result.get('threadErrorType', 'unknown'))})")
	duration = result.get("soakSeconds", 0)
	if result.get("elapsedSeconds", 0) < duration - 2:
		failures.append("soak ended early")
	if result.get("paintFailureCount", 1) != 0:
		failures.append(f"soak paint failures: {result.get('paintFailureCount')}")
	if result.get("threadErrorType"):
		failures.append(f"soak render thread error: {result.get('threadErrorType')}")
	if result.get("threadStopped") is not True:
		failures.append("soak render thread did not stop")
	if result.get("windowDestroyed") is not True:
		failures.append("soak render window was not destroyed")
	if result.get("heartbeats", 0) < max(0, int(duration // 30) - 1):
		failures.append("soak heartbeats missing")
	for name in ("memoryStart", "memoryEnd"):
		entry = result.get(name, {})
		if "workingSetMB" not in entry or "privateUsageMB" not in entry:
			failures.append(f"soak memory measurement missing: {name}")
	if not result.get("heartbeatLines") and result.get("heartbeats", 0) > 0:
		failures.append("soak heartbeat lines missing")


def _checkLog(logPath, scenario, failures):
	if not logPath.exists():
		failures.append(f"log file missing: {logPath}")
		return
	text = logPath.read_text(encoding="utf-8", errors="replace")
	if f"M6PROBE|scenario={scenario} ok=True" not in text:
		failures.append("M6PROBE completion marker missing")
	if "synthetic-password-value" in text or "synthetic-password-native" in text:
		failures.append("password fixture content appeared in the log")
	entryPattern = re.compile(r"^(DEBUGWARNING|WARNING|ERROR|CRITICAL) - (.*)$", re.MULTILINE)
	for match in entryPattern.finditer(text):
		header = match.group(2)
		if "vtReadingProbe" in header or "nvdaVisualTools" in header or "Visual Tools" in header:
			failures.append(f"add-on log problem: {match.group(1)} {header[:160]}")


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--scenario", required=True)
	parser.add_argument("--result", required=True, type=Path)
	parser.add_argument("--log", required=True, type=Path)
	args = parser.parse_args()
	failures = []
	if not args.result.is_file():
		failures.append(f"result file missing: {args.result}")
		result = {}
	else:
		try:
			result = json.loads(args.result.read_text(encoding="utf-8"))
		except (OSError, ValueError) as exc:
			failures.append(f"result JSON unreadable: {type(exc).__name__}")
			result = {}
	if args.scenario == "imports":
		_checkImports(result, failures)
	elif args.scenario == "text":
		_checkText(result, failures)
	elif args.scenario.startswith("password"):
		_checkPassword(result, failures)
	elif args.scenario.startswith("speech-"):
		_checkSpeech(result, args.scenario, failures)
	elif args.scenario == "render":
		_checkRender(result, failures)
	elif args.scenario == "wx":
		_checkWx(result, failures)
	elif args.scenario == "gestures":
		_checkGestures(result, failures)
	elif args.scenario == "gestures-binding":
		_checkGestureBinding(result, failures)
	elif args.scenario == "measure":
		_checkMeasure(result, failures)
	elif args.scenario == "soak":
		_checkSoak(result, failures)
	else:
		failures.append(f"unknown scenario: {args.scenario}")
	_checkLog(args.log, args.scenario, failures)
	if failures:
		for failure in failures:
			print(f"FAIL: {failure}")
		return 1
	env = result.get("environment", {})
	print(
		"M6 probe check PASS "
		f"(scenario={args.scenario}, NVDA={env.get('nvdaVersion')}, Python={env.get('python')})",
	)
	return 0


if __name__ == "__main__":
	sys.exit(main())
