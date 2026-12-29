# SPDX-License-Identifier: GPL-2.0-or-later
"""Validates the drift-probe JSON report and log against the expected in-view tracking."""

import argparse
import json
import re
import sys
from pathlib import Path


def viewContains(rect, point):
	if rect is None or point is None:
		return False
	left, top, width, height = rect
	return left <= point[0] < left + width and top <= point[1] < top + height


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--result", required=True)
	parser.add_argument("--log", required=True)
	args = parser.parse_args()
	failures = []
	resultPath = Path(args.result)
	if not resultPath.is_file():
		print("FAIL: drift probe result file missing")
		return 1
	try:
		data = json.loads(resultPath.read_text(encoding="utf-8"))
	except Exception as error:
		print(f"FAIL: could not parse drift probe result: {error}")
		return 1

	if not data.get("ok"):
		for error in data.get("errors") or ["probe reported ok=False"]:
			failures.append(f"probe error: {str(error).splitlines()[0][:200]}")

	# --- phase 1: wheel scroll of a focused list -------------------------------------------
	wheel = data.get("wheel") or {}
	transformBefore = wheel.get("transformBefore")
	transformAfter = wheel.get("transformAfter")
	if not transformBefore or not transformAfter:
		failures.append("wheel phase missing transform data")
	else:
		if transformAfter != transformBefore:
			failures.append(
				"wheel scroll moved the magnified view while the item stayed inside it",
			)
		viewRect = transformBefore[1:]
		pointsBefore = wheel.get("pointsBefore") or {}
		pointsAfter = wheel.get("pointsAfter") or {}
		trackerAfter = wheel.get("trackerAfter") or {}
		moved = []
		for source in ("focus", "review", "navigator"):
			before = pointsBefore.get(source)
			after = pointsAfter.get(source)
			if before is None or after is None:
				continue
			if before != after:
				moved.append((source, before, after))
		if not moved:
			failures.append(
				"wheel scroll did not move any tracked position; drift scenario not reproduced",
			)
		for source, before, after in moved:
			if not viewContains(viewRect, after):
				failures.append(
					f"wheel-scrolled {source} position left the magnified view "
					f"({before} -> {after}, view {viewRect}); probe fixture needs adjusting",
				)
			trackerLast = (trackerAfter or {}).get(source)
			if trackerLast is None or [int(v) for v in trackerLast] != [int(v) for v in after]:
				failures.append(
					f"tracker did not pick up the scrolled {source} position "
					f"(tracker last {trackerLast}, item at {after})",
				)

	# --- phase 2: poll-only review drift inside the view ------------------------------------
	inView = data.get("injectInView") or {}
	if not inView:
		failures.append("in-view injection phase missing")
	else:
		if inView.get("transformAfter") != inView.get("transformBefore"):
			failures.append("in-view review drift moved the magnified view")
		trackerReview = (inView.get("trackerAfter") or {}).get("review")
		point = inView.get("point")
		if (
			trackerReview is None
			or point is None
			or [int(v) for v in trackerReview] != [int(v) for v in point]
		):
			failures.append(
				f"in-view review drift was not absorbed by the tracker "
				f"(tracker last {trackerReview}, injected {point})",
			)
		if inView.get("driftFollowPending"):
			failures.append("in-view review drift requested a drift follow")

	# --- phase 3: poll-only review drift out of the view ------------------------------------
	outView = data.get("injectOutOfView") or {}
	if not outView:
		failures.append("out-of-view injection phase missing")
	else:
		expected = outView.get("expectedMinimalPan")
		after = outView.get("transformAfter")
		manual = outView.get("manualSource")
		if not expected or not after:
			failures.append("out-of-view phase missing transform data")
		else:
			if after == outView.get("transformBefore"):
				failures.append("out-of-view review drift did not move the magnified view")
			if [int(v) for v in after[1:]] != [int(v) for v in expected]:
				failures.append(
					f"out-of-view drift did not apply the minimal pan: got {after[1:]}, "
					f"expected {expected}",
				)
			if manual is None or [int(v) for v in manual] != [int(v) for v in expected]:
				failures.append(f"out-of-view drift manual source {manual} != minimal pan {expected}")

	# --- log evidence of the new code paths in a live run -----------------------------------
	logPath = Path(args.log)
	if logPath.is_file():
		logText = logPath.read_text(encoding="utf-8", errors="replace")
		if not re.search(r"absorbed \w+ scroll drift inside the view", logText):
			failures.append("log has no absorbed-scroll-drift line (absorption path not live)")
		if not re.search(r"\w+ drift left the magnified view", logText):
			failures.append("log has no drift-left-the-view line (minimal-pan path not live)")
	else:
		failures.append("log file missing")

	if failures:
		for failure in failures:
			print(f"FAIL: {failure}")
		print("Magnifier drift probe FAILED")
		return 1
	print("Magnifier drift probe PASS")
	return 0


if __name__ == "__main__":
	sys.exit(main())
