# SPDX-License-Identifier: GPL-2.0-or-later
"""Validates the browse-mode highlighting probe report (add-on vs built-in Visual Highlight).

In browse mode NVDA's Visual Highlight shows two rectangles when quick navigation moves to
a heading: the NAVIGATOR context covers the whole element (the heading object at the virtual
caret), while the BROWSEMODE context is the virtual caret character (usually the first
character). The add-on highlighter must draw both; the built-in baseline documents the same
NAVIGATOR (whole heading) + BROWSEMODE (character) geometry.
"""

import argparse
import json
import re
import sys
from pathlib import Path

TOLERANCE = 3


def rectsNear(first, second, tolerance=TOLERANCE):
	if first is None or second is None:
		return False
	return (
		abs(first["left"] - second["left"]) <= tolerance
		and abs(first["top"] - second["top"]) <= tolerance
		and abs(first["right"] - second["right"]) <= tolerance
		and abs(first["bottom"] - second["bottom"]) <= tolerance
	)


def contains(outer, inner, tolerance=TOLERANCE):
	if outer is None or inner is None:
		return False
	return (
		inner["left"] >= outer["left"] - tolerance
		and inner["top"] >= outer["top"] - tolerance
		and inner["right"] <= outer["right"] + tolerance
		and inner["bottom"] <= outer["bottom"] + tolerance
	)


def width(rect):
	return rect["right"] - rect["left"]


def height(rect):
	return rect["bottom"] - rect["top"]


def area(rect):
	return max(0, width(rect)) * max(0, height(rect))


def fail(failures, message):
	failures.append(message)


def checkSnapshot(failures, mode, label, snap):
	if not isinstance(snap, dict):
		fail(failures, f"{label}: snapshot missing")
		return
	contextRects = snap.get("contextRects") or {}
	browseRect = (contextRects.get("BROWSEMODE") or {}).get("rect")
	navRect = (contextRects.get("NAVIGATOR") or {}).get("rect")
	focusRect = (contextRects.get("FOCUS") or {}).get("rect")
	navigator = snap.get("navigatorObject") or {}
	navigatorLocation = navigator.get("location")
	if not browseRect or not navRect:
		fail(failures, f"{label}: BROWSEMODE or NAVIGATOR context rectangle missing ({contextRects})")
		return
	# NVDA's own context computation: navigator object is the element at the virtual caret.
	if not rectsNear(navRect, navigatorLocation):
		fail(
			failures,
			f"{label}: NAVIGATOR rect {navRect} does not match the navigator object location "
			f"{navigatorLocation}",
		)
	if not contains(navRect, browseRect):
		fail(failures, f"{label}: browse-mode caret rect {browseRect} not inside heading rect {navRect}")
	navWidth = width(navRect)
	browseWidth = width(browseRect)
	if navWidth < browseWidth * 4 or navWidth - browseWidth < 50:
		fail(
			failures,
			f"{label}: NAVIGATOR rect {navRect} is not the whole heading (browse caret {browseRect})",
		)
	if focusRect and not contains(focusRect, navRect):
		fail(failures, f"{label}: heading rect {navRect} not inside the focus/document rect {focusRect}")

	# Compare what the active provider actually draws.
	activeProviders = snap.get("activeProviders") or []
	if mode == "builtin":
		if "NVDAHighlighter" not in activeProviders or "nvdaVisualToolsHighlighter" in activeProviders:
			fail(failures, f"{label}: unexpected active providers for builtin baseline: {activeProviders}")
		provider = snap.get("builtinProvider") or {}
		if not provider.get("active"):
			fail(failures, f"{label}: built-in Visual Highlight provider is not active")
			return
		rectMap = provider.get("contextToRectMap") or {}
		providerNav = rectMap.get("NAVIGATOR")
		providerBrowse = rectMap.get("BROWSEMODE")
		providerName = "built-in"
		enabled = provider.get("enabledContexts") or []
		for required in ("FOCUS", "NAVIGATOR", "BROWSEMODE"):
			if required not in enabled:
				fail(failures, f"{label}: built-in context {required} not enabled: {enabled}")
		# The built-in window draws every context returned by _getDrawRects: the whole-heading
		# NAVIGATOR outline and the caret BROWSEMODE outline are painted at the same time.
		painted = provider.get("paintedRects") or {}
		if provider.get("paintedRectsAvailable") is False:
			fail(
				failures,
				f"{label}: built-in highlighter internals changed: painted rectangles unavailable "
				f"(_window._prevContextRects: {provider.get('paintedRectsError') or 'missing'})",
			)
		else:
			if not rectsNear(painted.get("NAVIGATOR"), navRect):
				fail(
					failures,
					f"{label}: built-in window did not paint the whole-heading NAVIGATOR outline "
					f"(painted={painted})",
				)
			if not rectsNear(painted.get("BROWSEMODE"), browseRect):
				fail(
					failures,
					f"{label}: built-in window did not paint the caret BROWSEMODE outline "
					f"(painted={painted})",
				)
			if rectsNear(painted.get("NAVIGATOR"), painted.get("BROWSEMODE")):
				fail(failures, f"{label}: built-in NAVIGATOR and BROWSEMODE use the same rectangle: {painted}")
		styles = provider.get("contextStyles") or {}
		if provider.get("contextStylesAvailable") is False:
			fail(
				failures,
				f"{label}: built-in highlighter internals changed: context styles unavailable "
				f"(_ContextStyles: {provider.get('contextStylesError') or 'missing'})",
			)
		else:
			navColor = (styles.get("NAVIGATOR") or {}).get("color")
			browseColor = (styles.get("BROWSEMODE") or {}).get("color")
			if not navColor or not browseColor or navColor == browseColor:
				fail(
					failures,
					f"{label}: built-in NAVIGATOR/BROWSEMODE styles missing or not distinct: {styles}",
				)
	else:
		if "nvdaVisualToolsHighlighter" not in activeProviders or "NVDAHighlighter" in activeProviders:
			fail(failures, f"{label}: unexpected active providers for add-on mode: {activeProviders}")
		provider = snap.get("addonProvider") or {}
		if not provider.get("active"):
			fail(failures, f"{label}: add-on highlighter provider is not active")
			return
		items = provider.get("items") or {}
		navItem = items.get("NAVIGATOR") or {}
		browseItem = items.get("BROWSEMODE") or {}
		if navItem.get("kind") != "navigator":
			fail(failures, f"{label}: add-on NAVIGATOR item missing or wrong kind: {navItem}")
		if browseItem.get("kind") != "browse":
			fail(failures, f"{label}: add-on BROWSEMODE item missing or wrong kind: {browseItem}")
		providerNav = navItem.get("visible") or navItem.get("rect")
		providerBrowse = browseItem.get("visible") or browseItem.get("rect")
		providerName = "add-on"
	if not rectsNear(providerNav, navRect):
		fail(
			failures,
			f"{label}: {providerName} navigator outline {providerNav} != whole heading rect {navRect}",
		)
	if not rectsNear(providerBrowse, browseRect):
		fail(
			failures,
			f"{label}: {providerName} browse outline {providerBrowse} != caret rect {browseRect}",
		)


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--result", required=True)
	parser.add_argument("--mode", choices=("addon", "builtin"), required=True)
	parser.add_argument("--log", required=True)
	args = parser.parse_args()
	failures = []
	resultPath = Path(args.result)
	if not resultPath.is_file():
		print("FAIL: browse probe result file missing")
		return 1
	try:
		data = json.loads(resultPath.read_text(encoding="utf-8"))
	except Exception as error:
		print(f"FAIL: could not parse browse probe result: {error}")
		return 1

	if not data.get("ok"):
		for error in data.get("errors") or ["probe reported ok=False"]:
			failures.append("probe error: " + str(error).splitlines()[0][:240])
	ready = data.get("ready") or {}
	if ready.get("passThrough"):
		fail(failures, "browse mode was in pass-through (focus mode)")
	if not ready.get("isReady"):
		fail(failures, f"browse mode tree interceptor was not ready: {ready}")

	heading1 = data.get("heading1")
	heading2 = data.get("heading2")
	checkSnapshot(failures, args.mode, "heading1", heading1)
	checkSnapshot(failures, args.mode, "heading2", heading2)

	if isinstance(heading1, dict) and isinstance(heading2, dict):
		nav1 = ((heading1.get("contextRects") or {}).get("NAVIGATOR") or {}).get("rect")
		nav2 = ((heading2.get("contextRects") or {}).get("NAVIGATOR") or {}).get("rect")
		if nav1 and nav2:
			if abs(nav2["top"] - nav1["top"]) < 30:
				fail(failures, f"second heading did not move to a distinct line: {nav1} -> {nav2}")
			if rectsNear(nav1, nav2):
				fail(failures, f"navigator heading rect unchanged after second H: {nav1}")
		if nav1 and heading1.get("navigatorObject", {}).get("name"):
			firstName = heading1["navigatorObject"]["name"]
			secondName = (heading2.get("navigatorObject") or {}).get("name")
			if firstName == secondName:
				fail(failures, f"navigator object did not change to the second heading: {firstName!r}")

	if args.mode == "addon":
		for label, snap in (("heading1", heading1), ("heading2", heading2)):
			if not isinstance(snap, dict):
				continue
			if (snap.get("builtinProvider") or {}).get("active"):
				fail(failures, f"{label}: built-in highlighter is still active alongside the add-on")
		logPath = Path(args.log)
		if not logPath.is_file():
			fail(failures, "log file missing")
		else:
			logText = logPath.read_text(encoding="utf-8", errors="replace")
			drawLines = re.findall(r"Visual Tools highlight contexts=([^\n]+)", logText)
			wanted = [
				line
				for line in drawLines
				if "NAVIGATOR" in line and "BROWSEMODE" in line
			]
			if not wanted:
				fail(failures, "log has no draw line with both NAVIGATOR and BROWSEMODE contexts")
			elif not re.search(r"\('navigator',[^)]*\).*\('browse',", wanted[-1]):
				fail(failures, f"log draw line lacks navigator+browse rects: {wanted[-1][:160]}")
	elif args.mode == "builtin":
		for label, snap in (("heading1", heading1), ("heading2", heading2)):
			if isinstance(snap, dict) and (snap.get("addonProvider") or {}).get("active"):
				fail(failures, f"{label}: add-on highlighter active in builtin baseline mode")

	if failures:
		for failure in failures:
			print(f"FAIL: {failure}")
		print(f"Browse probe ({args.mode}) FAILED")
		return 1
	print(f"Browse probe ({args.mode}) PASS")
	return 0


if __name__ == "__main__":
	sys.exit(main())
