# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate JSON emitted by tools/verify/panel_probe against the expected UI structure/strings."""

import argparse
import ast
import json
import re
import sys
from pathlib import Path


def parse_po(path):
	entries = {}
	text = Path(path).read_text(encoding="utf-8")
	for block in re.split(r"\n\s*\n", text):
		ctx = None
		msgid = None
		msgstr = None
		key = None
		parts = []

		def flush():
			nonlocal ctx, msgid, msgstr, key, parts
			if key is None:
				return
			value = "".join(ast.literal_eval(part) for part in parts)
			if key == "ctx":
				ctx = value
			elif key == "msgid":
				msgid = value
			elif key == "msgstr":
				msgstr = value
			key = None
			parts = []

		for raw in block.splitlines():
			line = raw.strip()
			if not line or line.startswith("#"):
				continue
			if line.startswith("msgctxt "):
				flush()
				key = "ctx"
				parts = [line[len("msgctxt ") :]]
			elif line.startswith("msgid "):
				flush()
				key = "msgid"
				parts = [line[len("msgid ") :]]
			elif line.startswith("msgstr "):
				flush()
				key = "msgstr"
				parts = [line[len("msgstr ") :]]
			elif line.startswith('"'):
				parts.append(line)
		flush()
		if msgid:
			entries[(ctx, msgid)] = msgstr or ""
	return entries


def translate(po, msgid, context=None):
	value = po.get((context, msgid))
	if value is None:
		value = po.get((None, msgid))
	if value is None:
		raise KeyError(f"msgid not found in catalog: {msgid!r} context={context!r}")
	return value


def normalize(text):
	# wx StaticText.Wrap() inserts newlines between words; collapse all whitespace.
	return re.sub(r"\s+", " ", (text or "").replace("&", "")).strip()


MAGNIFIER_DIALOG_MESSAGE = (
	"NVDA's built-in magnifier is active. Enabling the Visual Tools magnifier will turn off "
	"the built-in magnifier for this session. It will be restored when you disable the "
	"Visual Tools magnifier or exit NVDA.\n\n"
	"Do you want to continue?"
)
HIGHLIGHTER_DIALOG_MESSAGE = (
	"NVDA's built-in Visual Highlight is active. Enabling the Visual Tools highlighter will "
	"turn off the built-in Visual Highlight for this session. It will be restored when you "
	"disable the Visual Tools highlighter or exit NVDA.\n\n"
	"Do you want to continue?"
)


def require_text(texts, expected, where, failures):
	normalized = [normalize(text) for text in texts]
	want = normalize(expected)
	if not any(want in item for item in normalized):
		failures.append(f"{where}: missing UI text {expected!r}")
	if any("\ufffd" in item for item in texts):
		failures.append(f"{where}: replacement character found (broken encoding)")


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--result", required=True)
	parser.add_argument("--lang", choices=("en", "cs"), required=True)
	parser.add_argument("--po", required=True)
	args = parser.parse_args()
	po = parse_po(args.po)
	failures = []
	resultPath = Path(args.result)
	if not resultPath.is_file():
		print("FAIL: panel probe result file missing")
		return 1
	try:
		data = json.loads(resultPath.read_text(encoding="utf-8"))
	except Exception as error:
		print(f"FAIL: invalid panel probe JSON: {error}")
		return 1
	if not data.get("ok"):
		for error in data.get("errors", []):
			print("FAIL: probe error:\n" + error)
		if not data.get("errors"):
			print("FAIL: probe reported ok=false")
		return 1

	def expected(msgid, context=None):
		if args.lang == "en":
			return msgid
		return translate(po, msgid, context)

	if not data.get("coordinatorAvailable"):
		failures.append("coordinator was not available in the live NVDA session")

	visual = data.get("visualToolsPanel") or {}
	if visual.get("class") != "VisualToolsSettingsPanel":
		failures.append(f"wrong Visual Tools panel class: {visual.get('class')!r}")
	if normalize(visual.get("title")) != normalize(expected("Visual Tools")):
		failures.append(f"unexpected Visual Tools panel title: {visual.get('title')!r}")
	for name, present in (visual.get("hasControls") or {}).items():
		if not present:
			failures.append(f"Visual Tools panel missing control: {name}")
	visualTexts = visual.get("texts") or []
	if normalize(visual.get("description")) != normalize(
		expected("Magnifier, reading, and outline highlighting settings for the Visual Tools add-on"),
	):
		failures.append(f"unexpected Visual Tools panel description: {visual.get('description')!r}")
	sectionOrder = [normalize(label) for label in (visual.get("sectionOrder") or [])]
	wantOutline = normalize(expected("Outline Highlighting"))
	wantReading = normalize(expected("Reading"))
	if wantOutline not in sectionOrder or wantReading not in sectionOrder:
		failures.append(
			f"Visual Tools panel section labels missing or unexpected: {visual.get('sectionOrder')!r}",
		)
	elif sectionOrder.index(wantOutline) > sectionOrder.index(wantReading):
		failures.append(
			"Outline Highlighting section must come before Reading: "
			f"{visual.get('sectionOrder')!r}",
		)
	translations = data.get("translations") or {}
	for msgid in (
		"Outline Highlighting",
		"Highlighted targets",
		"Highlight &system focus",
		"Highlight &navigator object",
		"Highlight &browse mode cursor",
		"Highlight &review cursor",
		"Built-in magnifier is active",
		"Built-in Visual Highlight is active",
		MAGNIFIER_DIALOG_MESSAGE,
		HIGHLIGHTER_DIALOG_MESSAGE,
	):
		got = translations.get(msgid)
		want = msgid if args.lang == "en" else translate(po, msgid)
		if normalize(got) != normalize(want):
			failures.append(
				f"runtime translation mismatch for {msgid[:48]!r}: got {got!r}, expected {want!r}",
			)
	for msgid, context in (
		("&Enable Visual Tools magnifier", None),
		("Magnifier", None),
		("Tracking", None),
		("Advanced", None),
		("Restore built-in magnifier and highlight", None),
		("Reading", None),
		("Follow the reading position with the magnifier", None),
		("Source caret mode", None),
		("Return to the reading position when stopping", None),
		("Maximum snapshot characters", None),
		("Reading speech rate (percent)", None),
		("Read from Here", None),
		("Reading highlight granularity", None),
		("Reading highlight color (#RRGGBB)", None),
		("Reading highlight width (px)", None),
		("Ticker", None),
		("Ticker position", None),
		("Ticker monitor", None),
		("Full-screen Ticker (centered line on a solid background)", None),
		("Ticker speed (words per minute)", None),
		("Ticker update interval (ms)", None),
		("Ticker font", None),
		("Ticker font size (pt)", None),
		("Ticker foreground color (#RRGGBB)", None),
		("Ticker background color (#RRGGBB)", None),
		("Document Reader", None),
		("Read Document Reader aloud when speech is available", None),
		("Auto-scroll Document Reader during automatic reading", None),
		("Full-screen Document Reader", None),
		("Document Reader font", None),
		("Document Reader font size (pt)", None),
		("Document Reader foreground color (#RRGGBB)", None),
		("Document Reader background color (#RRGGBB)", None),
		("Document Reader highlight color (#RRGGBB)", None),
		("Reading diagnostics", None),
		("Diagnostics", None),
		("Zoom level (percent)", None),
		("Color filter", None),
		("Follow mouse", None),
		("Follow system focus and caret", None),
		("Follow review cursor", None),
		("Follow navigator object", None),
		("Prefer the caret over the focus rectangle", None),
		("Tracking mode", None),
		("Update interval (ms)", None),
		("Overview idle time (ms)", None),
		("Announce tracking failures", None),
		("Only the full-screen magnifier view is available in Visual Tools.", None),
		("Outline Highlighting", None),
		("&Enable outline highlighting", None),
		("Highlighted targets", None),
		("Highlight &system focus", None),
		("Highlight &navigator object", None),
		("Highlight &browse mode cursor", None),
		("Highlight &review cursor", None),
		("Default outline", None),
		("Behavior", None),
		("Rules", None),
		("Color (#RRGGBB)", None),
		("Width (px)", None),
		("Style", "outline style"),
		("Margin (px)", "outline style"),
		("Hide extra caret outline in editable fields", None),
		("Selected color", None),
		("Choose…", None),
	):
		require_text(visualTexts, expected(msgid, context), "Visual Tools panel", failures)
	diagTemplate = expected("Active: {active}\nLast error: {error}\nConflict check: {conflict}")
	expectedDiag = diagTemplate.format(
		active=expected("no"),
		error=expected("none"),
		conflict=expected("None"),
	)
	if normalize(visual.get("diagnosticsLabel")) != normalize(expectedDiag):
		failures.append(
			f"unexpected diagnostics label: {visual.get('diagnosticsLabel')!r} (expected {expectedDiag!r})",
		)
	if normalize(visual.get("diagnosticsName")) != normalize(expected("Diagnostics")):
		failures.append(f"diagnostics accessible name mismatch: {visual.get('diagnosticsName')!r}")
	if visual.get("zoomRange") != [100, 5000]:
		failures.append(f"unexpected zoom range: {visual.get('zoomRange')!r}")
	if visual.get("zoomValue") != 200:
		failures.append(f"unexpected default zoom value: {visual.get('zoomValue')!r}")
	for key, count in (("filterChoices", 3), ("modeChoices", 2)):
		choices = visual.get(key) or []
		if len(choices) != count or any(not str(c).strip() for c in choices):
			failures.append(f"unexpected {key}: {choices!r}")
	readingSection = visual.get("readingSection") or {}
	if not readingSection.get("present"):
		failures.append("Visual Tools panel is missing the embedded Reading section")
	for name, present in (readingSection.get("controls") or {}).items():
		if not present:
			failures.append(f"Reading section missing control: {name}")
	expectedGranularity = [
		expected("Word", "reading highlight granularity"),
		expected("Sentence", "reading highlight granularity"),
		expected("None", "reading highlight granularity"),
	]
	if readingSection.get("granularityChoices") != expectedGranularity:
		failures.append(
			f"unexpected reading granularity choices: {readingSection.get('granularityChoices')!r}",
		)
	expectedCaretModes = [
		expected("Virtual reading", "reading source caret mode"),
		expected("Follow source caret", "reading source caret mode"),
	]
	if readingSection.get("caretModeChoices") != expectedCaretModes:
		failures.append(f"unexpected reading caret mode choices: {readingSection.get('caretModeChoices')!r}")
	expectedTickerPositions = [
		expected("Top", "ticker position"),
		expected("Bottom", "ticker position"),
		expected("Center", "ticker position"),
	]
	if readingSection.get("tickerPositionChoices") != expectedTickerPositions:
		failures.append(
			f"unexpected ticker position choices: {readingSection.get('tickerPositionChoices')!r}",
		)
	expectedTickerMonitors = [
		expected("Source monitor", "ticker monitor"),
		expected("Primary monitor", "ticker monitor"),
	]
	if readingSection.get("tickerMonitorChoices") != expectedTickerMonitors:
		failures.append(
			f"unexpected ticker monitor choices: {readingSection.get('tickerMonitorChoices')!r}",
		)
	if readingSection.get("tickerFontCount", 0) < 1:
		failures.append("ticker font choices are empty")
	if not str(readingSection.get("tickerFontChoice") or "").strip():
		failures.append("ticker font has no selected value")
	if readingSection.get("tickerWpmRange") != [20, 1000]:
		failures.append(f"unexpected ticker WPM range: {readingSection.get('tickerWpmRange')!r}")
	if readingSection.get("tickerIntervalRange") != [20, 60]:
		failures.append(f"unexpected ticker interval range: {readingSection.get('tickerIntervalRange')!r}")
	if readingSection.get("tickerFontSizeRange") != [8, 200]:
		failures.append(
			f"unexpected ticker font size range: {readingSection.get('tickerFontSizeRange')!r}",
		)
	if readingSection.get("readerFontCount", 0) < 1:
		failures.append("reader font choices are empty")
	if not str(readingSection.get("readerFontChoice") or "").strip():
		failures.append("reader font has no selected value")
	if readingSection.get("readerFontSizeRange") != [8, 200]:
		failures.append(
			f"unexpected reader font size range: {readingSection.get('readerFontSizeRange')!r}",
		)
	if readingSection.get("rateRange") != [50, 200]:
		failures.append(f"unexpected reading rate range: {readingSection.get('rateRange')!r}")
	if readingSection.get("maxSnapshotRange") != [1000, 500000]:
		failures.append(
			f"unexpected reading snapshot range: {readingSection.get('maxSnapshotRange')!r}",
		)
	if readingSection.get("highlightWidthRange") != [1, 20]:
		failures.append(
			f"unexpected reading highlight width range: {readingSection.get('highlightWidthRange')!r}",
		)
	if normalize(readingSection.get("diagnosticsName")) != normalize(
		expected("Reading diagnostics"),
	):
		failures.append(
			f"reading diagnostics accessible name mismatch: {readingSection.get('diagnosticsName')!r}",
		)
	readingDiag = readingSection.get("diagnosticsLabel") or ""
	readingDiagTemplate = expected(
		"State: {state}\nMode: {mode}\nSpeech: {speech}\nLast error: {error}",
	)
	expectedReadingDiag = readingDiagTemplate.format(
		state=expected("Stopped"),
		mode=expected("None"),
		speech=expected("None", "reading diagnostic speech"),
		error=expected("None", "reading diagnostic error"),
	)
	if normalize(readingDiag) != normalize(expectedReadingDiag):
		failures.append(
			f"unexpected reading diagnostics label: {readingDiag!r} (expected {expectedReadingDiag!r})",
		)
	if "\ufffd" in readingDiag:
		failures.append("reading diagnostics contain replacement characters")

	highlighterSection = visual.get("highlighterSection") or {}
	if not highlighterSection.get("present"):
		failures.append("Visual Tools panel is missing the embedded highlighter section")
	else:
		if highlighterSection.get("class") != "HighlighterSettingsSection":
			failures.append(
				f"wrong highlighter section class: {highlighterSection.get('class')!r}",
			)
		if highlighterSection.get("providerControlClass") != "_VisionHandlerProviderControl":
			failures.append(
				"embedded highlighter section does not use the vision handler control: "
				f"{highlighterSection.get('providerControlClass')!r}",
			)
		if normalize(highlighterSection.get("boxLabel")) != normalize(
			expected("Outline Highlighting"),
		):
			failures.append(
				f"unexpected highlighter section label: {highlighterSection.get('boxLabel')!r}",
			)
		for name, present in (highlighterSection.get("controls") or {}).items():
			if not present:
				failures.append(f"highlighter section missing control: {name}")
		targetStates = highlighterSection.get("targetStates") or {}
		for name in (
			"highlightFocusCheck",
			"highlightNavigatorCheck",
			"highlightBrowseModeCheck",
			"highlightReviewCheck",
		):
			if targetStates.get(name) is not True:
				failures.append(
					f"highlighter target {name} should default to enabled: {targetStates!r}",
				)
		if normalize(highlighterSection.get("ruleListName")) != normalize(
			expected("Outline rules"),
		):
			failures.append(
				f"rule list accessible name mismatch: {highlighterSection.get('ruleListName')!r}",
			)
		if highlighterSection.get("rulesLoadFailed"):
			failures.append("highlighter rule list failed to load in clean config")
		buttons = [normalize(label) for label in (highlighterSection.get("buttonLabels") or [])]
		expectedButtons = [
			normalize(expected("&Add")),
			normalize(expected("&Edit")),
			normalize(expected("&Remove")),
		]
		if buttons != expectedButtons:
			failures.append(
				f"unexpected rule button labels: {buttons!r}, expected {expectedButtons!r}",
			)
		if highlighterSection.get("colorValue") != "#FF0000":
			failures.append(
				f"unexpected default color field value: {highlighterSection.get('colorValue')!r}",
			)
		if highlighterSection.get("widthRange") != [1, 20]:
			failures.append(
				f"unexpected width range: {highlighterSection.get('widthRange')!r}",
			)
		if len(highlighterSection.get("styleChoices") or []) != 5:
			failures.append(
				f"unexpected style choices: {highlighterSection.get('styleChoices')!r}",
			)

	stub = data.get("highlighterStubPanel") or {}
	if stub.get("class") != "HighlighterSettingsPanel":
		failures.append(f"wrong highlighter stub class: {stub.get('class')!r}")
	if normalize(stub.get("title")) != normalize(expected("Visual Tools Highlight")):
		failures.append(f"unexpected highlighter stub title: {stub.get('title')!r}")
	if normalize(stub.get("description")) != normalize(
		expected("Outline highlighting settings have moved"),
	):
		failures.append(f"unexpected highlighter stub description: {stub.get('description')!r}")
	for name, present in (stub.get("editableControls") or {}).items():
		if present:
			failures.append(f"highlighter stub unexpectedly exposes editable control: {name}")
	require_text(
		stub.get("texts") or [],
		expected("Outline highlighting is now configured under Settings → Visual Tools."),
		"highlighter stub",
		failures,
	)

	dialog = data.get("ruleDialog") or {}
	if normalize(dialog.get("title")) != normalize(expected("Outline rule")):
		failures.append(f"unexpected rule dialog title: {dialog.get('title')!r}")
	dialogTexts = dialog.get("texts") or []
	for msgid, context in (
		("Target", None),
		("Role", None),
		("Application", None),
		("Window class", None),
		("Color (#RRGGBB)", None),
		("Width (px)", None),
		("Style", "outline style"),
		("Margin (px)", "outline style"),
		("Priority", None),
		("Enabled", "outline rule"),
		("Selected color", None),
	):
		require_text(dialogTexts, expected(msgid, context), "rule dialog", failures)
	defaults = dialog.get("defaults") or {}
	if defaults.get("color") != "#FF0000":
		failures.append(f"unexpected rule dialog default color: {defaults.get('color')!r}")
	if defaults.get("priority") != 50:
		failures.append(f"unexpected rule dialog default priority: {defaults.get('priority')!r}")
	if not defaults.get("enabled"):
		failures.append("rule dialog Enabled checkbox should default to checked")
	if len(defaults.get("targetChoices") or []) != 6:
		failures.append(f"unexpected target choices: {defaults.get('targetChoices')!r}")
	if len(defaults.get("styleChoices") or []) != 5:
		failures.append(f"unexpected dialog style choices: {defaults.get('styleChoices')!r}")

	for failure in failures:
		print("FAIL: " + failure)
	if failures:
		return 1
	print(f"Panel probe ({args.lang}) PASS")
	return 0


if __name__ == "__main__":
	sys.exit(main())
