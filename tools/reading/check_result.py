# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate M7 Read from Here probe JSON results and privacy-safe log markers."""

import argparse
import json
import re
import sys
from pathlib import Path


def _boolChecks(result, names, failures):
	for name in names:
		if result.get("checks", {}).get(name) is not True:
			failures.append(f"missing or false check: {name}")


def main():
	parser = argparse.ArgumentParser()
	parser.add_argument("--scenario", required=True)
	parser.add_argument("--result", required=True)
	parser.add_argument("--log", required=True)
	parser.add_argument("--config", required=True)
	parser.add_argument("--soak-seconds", type=int, default=1800)
	parser.add_argument("--marker", default="")
	args = parser.parse_args()
	failures = []
	resultPath = Path(args.result)
	if not resultPath.is_file():
		print("FAIL: result file missing")
		return 1
	try:
		rawResult = resultPath.read_text(encoding="utf-8")
		data = json.loads(rawResult)
	except Exception as error:
		print(f"FAIL: invalid result JSON: {type(error).__name__}")
		return 1
	if data.get("scenario") != args.scenario:
		failures.append(f"scenario mismatch: {data.get('scenario')!r}")
	if data.get("ok") is not True:
		failures.append("probe reported ok=false")
	for error in data.get("errors", []):
		failures.append(f"probe error: {error}")
	checks = data.get("checks", {})
	metrics = data.get("metrics", {})
	if args.scenario == "smoke":
		_boolChecks(
			data,
			(
				"speechTalk",
				"renderThreadRunning",
				"playingModeInPlace",
				"noErrorsSoFar",
				"pausedState",
				"pausedReasonUser",
				"nativePauseState",
				"pausedStaysPaused",
				"snapshotFrozen",
				"nextSentenceNoError",
				"previousSentenceNoError",
				"rateIncreased",
				"rateRestored",
				"magnifierReadingTarget",
				"magnifierReadingLeaseActive",
				"returnKeepsPlaying",
				"stoppedClean",
				"modeCleared",
				"leaseReleased",
				"noOutstandingLeases",
				"noGdiPlusTermination",
			),
			failures,
		)
		if metrics.get("totalErrors") != 0:
			failures.append(f"unexpected errors: {metrics.get('totalErrors')!r}")
		if metrics.get("totalStarts", 0) < 1:
			failures.append("no reading starts recorded")
		if metrics.get("totalBoundaries", 0) < 2:
			failures.append("too few speech boundaries for pause/resume/navigation")
		if metrics.get("outlineRects", 0) < 1:
			failures.append("no outline rectangles recorded")
	elif args.scenario == "finish":
		_boolChecks(
			data,
			(
				"selectionSource",
				"finishedWithoutError",
				"finishedChunks",
				"finishedBoundaries",
				"finishedNoErrors",
				"selectionPreserved",
			),
			failures,
		)
		if metrics.get("chunks", 0) < 1:
			failures.append("selection reading produced no chunk")
		if metrics.get("selectionLength") != 23:
			failures.append(f"unexpected selection length: {metrics.get('selectionLength')!r}")
	elif args.scenario == "follow-caret":
		_boolChecks(
			data,
			("followStillPlaying", "followNoErrors", "followNoSuspend"),
			failures,
		)
		if metrics.get("followCaretDisabled") not in (0, 1):
			failures.append("missing follow-caret metric")
	elif args.scenario == "protected":
		_boolChecks(
			data,
			(
				"protectedRefused",
				"protectedStopped",
				"protectedReason",
				"protectedNoPresenter",
				"protectedNoLease",
				"protectedSpeechUntouched",
			),
			failures,
		)
	elif args.scenario == "speech-unavailable":
		names = []
		for modeName in ("off", "beeps", "onDemand"):
			names.extend(
				(
					f"refused_{modeName}",
					f"dialog_{modeName}",
					f"stopped_{modeName}",
					f"reason_{modeName}",
					f"modeKept_{modeName}",
					f"noSource_{modeName}",
					f"noLease_{modeName}",
				),
			)
		names.extend(
			(
				"prePaused",
				"refused_paused",
				"dialog_paused",
				"stopped_paused",
				"reason_paused",
				"pauseRestored",
				"modeTalkKept",
				"pauseCleared",
			),
		)
		_boolChecks(data, names, failures)
	elif args.scenario == "curtain":
		_boolChecks(
			data,
			(
				"curtainPausedReason",
				"noAutoResume",
				"curtainFailClosedReason",
			),
			failures,
		)
		if metrics.get("suspends", 0) < 2:
			failures.append(f"expected at least 2 suspends: {metrics.get('suspends')!r}")
	elif args.scenario == "magnifier":
		_boolChecks(
			data,
			(
				"readingTransformApplied",
				"panLatchSet",
				"manualSourcePresent",
				"latchSurvivesWord",
				"manualTransformSurvivesWord",
				"followClearsLatch",
				"followClearsManual",
				"followTransformApplied",
				"secureSuspendsReading",
				"securePausesMagnifier",
				"secureNoAutoResume",
				"secureClearsTarget",
				"secureResumesMagnifier",
				"magnifierStillActive",
			),
			failures,
		)
	elif args.scenario == "leases":
		_boolChecks(
			data,
			(
				"builtinSuppressedAtStartup",
				"builtinNotActiveAtStartup",
				"builtinConfigOffAtStartup",
				"twoReasonsActive",
				"addonDisableAccepted",
				"builtinStillSuppressedWhileReading",
				"restorePendingWhileReading",
				"builtinStillInactiveWhileReading",
				"builtinConfigStillOffWhileReading",
				"builtinConfigRestored",
				"addonDisabledConfig",
				"noLeasesAfterOrder1",
				"readingSuppressedBuiltin",
				"builtinInactiveDuringReading",
				"addonEnableAccepted",
				"bothLeasesActiveAgain",
				"objectKeepsBuiltinSuppressed",
				"builtinRemainsInactiveWithObject",
				"addonStillActive",
				"addonDisable2Accepted",
				"builtinConfigRestoredOrder2",
				"noGdiPlusTerminationLeases",
			),
			failures,
		)
	elif args.scenario == "privacy":
		_boolChecks(data, ("privacyNoErrors",), failures)
		if metrics.get("boundaries", 0) < 2:
			failures.append("privacy reading produced too few boundaries")
		if args.marker:
			if args.marker in rawResult:
				failures.append("document marker appeared in probe result JSON")
			logPath = Path(args.log)
			configPath = Path(args.config)
			if not logPath.is_file():
				failures.append("log file missing for privacy check")
			else:
				logLines = logPath.read_text(encoding="utf-8", errors="replace").splitlines()
				markerLines = [line for line in logLines if args.marker in line]
				addonMarkerLines = [
					line
					for line in markerLines
					if re.search(r"Visual Tools|nvdaVisualTools|vtReadingM7Probe", line)
				]
				coreMarkerLines = [line for line in markerLines if line not in addonMarkerLines]
				if addonMarkerLines:
					failures.append(f"document marker appeared in {len(addonMarkerLines)} add-on log line(s)")
				if not coreMarkerLines:
					failures.append("positive control missing: NVDA core did not log the spoken marker")
				markerConfigLines = []
				if configPath.is_file():
					markerConfigLines = [
						line
						for line in configPath.read_text(encoding="utf-8", errors="replace").splitlines()
						if args.marker in line
					]
				if markerConfigLines:
					failures.append("document marker appeared in add-on config")
	elif args.scenario in ("espeak", "sapi5"):
		_boolChecks(data, ("synthStillPlaying", "synthNoErrors"), failures)
		if metrics.get("synthMatches") != 1:
			failures.append(f"expected active synth did not match scenario: {metrics.get('synthMatches')!r}")
		if metrics.get("chunks", 0) < 2:
			failures.append(f"reading did not advance chunks on synth: {metrics.get('chunks')!r}")
	elif args.scenario == "synth-switch":
		_boolChecks(
			data,
			(
				"pausedReasonSynthChanged",
				"noErrorAfterSynthSwitch",
				"resumedNoErrors",
				"stoppedClean",
			),
			failures,
		)
		if metrics.get("synthAfterMatches") != 1:
			failures.append(f"synthesizer did not switch: {metrics.get('synthAfterMatches')!r}")
		if metrics.get("boundariesBeforeSwitch", 0) < 1:
			failures.append("no speech boundary before the synthesizer switch")
	elif args.scenario == "removal":
		_boolChecks(
			data,
			(
				"readingStoppedByRemoval",
				"speechOwnershipReleased",
				"presenterReleasedByRemoval",
				"noLeasesAfterRemoval",
				"noRenderWindowsAfterRemoval",
				"noGdiPlusTerminationOnRemoval",
				"removalClearedSuppression",
				"removalShutDownFlag",
				"snapshotPersistedForUninstall",
				"removalNoLogErrors",
			),
			failures,
		)
	elif args.scenario == "speech-events":
		_boolChecks(
			data,
			(
				"nativePauseState",
				"nativeResumePlaying",
				"nativeCancelErrorId",
				"externalYieldedOwnership",
				"modeOffReason",
				"synthChangedSet",
			),
			failures,
		)
	elif args.scenario == "soak":
		_boolChecks(
			data,
			(
				"soakNoErrors",
				"soakStopped",
				"soakNoLeases",
				"soakNoWindows",
				"soakNoGdiPlusFault",
				"soakThreadHealthy",
				"soakSuppressionCleared",
			),
			failures,
		)
		elapsed = metrics.get("elapsedSeconds", 0) or 0
		if elapsed < args.soak_seconds - 5:
			failures.append(f"soak ended early: {elapsed!r} < {args.soak_seconds}")
		expectedHeartbeats = int(args.soak_seconds // 30) - 2
		if metrics.get("heartbeats", 0) < max(1, expectedHeartbeats):
			failures.append(f"too few soak heartbeats: {metrics.get('heartbeats')!r}")
		if metrics.get("sessions", 0) < 1:
			failures.append("soak started no reading sessions")
		interruptions = metrics.get("interruptions", 0) or 0
		if metrics.get("errors", 0) > interruptions:
			failures.append(
				f"soak unexpected errors: {metrics.get('errors')!r} > interruptions {interruptions!r}",
			)
		if metrics.get("boundaries", 0) < 100:
			failures.append(f"soak produced too few word boundaries: {metrics.get('boundaries')!r}")
		growth = metrics.get("privateGrowthMB")
		if isinstance(growth, (int, float)) and growth > 50.0:
			failures.append(f"soak private memory growth too high: {growth} MB")
		logPath = Path(args.log)
		if logPath.is_file():
			logText = logPath.read_text(encoding="utf-8", errors="replace")
			heartbeatLines = len(re.findall(r"M7PROBE\|soak heartbeat=\d+", logText))
			if heartbeatLines < max(1, expectedHeartbeats):
				failures.append(f"too few soak heartbeat log lines: {heartbeatLines}")
		else:
			failures.append("soak log file missing")

	logPath = Path(args.log)
	if not logPath.is_file():
		failures.append("log file missing")
	else:
		logText = logPath.read_text(encoding="utf-8", errors="replace")
		if f"M7PROBE|scenario={args.scenario} status=failed" in logText:
			failures.append("probe logged failure status")
		elif f"M7PROBE|scenario={args.scenario} status=complete" not in logText:
			failures.append("probe completion marker missing for scenario")

	for failure in failures:
		print("FAIL: " + failure)
	if failures:
		return 1
	print(f"M7 probe ({args.scenario}) PASS")
	return 0


if __name__ == "__main__":
	sys.exit(main())
