# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate M9 Document Reader probe JSON results and privacy-safe log markers."""

import argparse
import json
import re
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

	if args.scenario == "auto":
		_boolChecks(
			data,
			(
				"openedWithoutSelfPause",
				"readerTitle",
				"statusAutomatic",
				"statusName",
				"textName",
				"textNonTrivial",
				"readOnly",
				"richText",
				"readerTextFocused",
				"snapshotStructured",
				"snapshotBlocksCanonical",
				"snapshotBlocksParagraphFallback",
				"buttonLabels",
				"automaticButtonsEnabled",
				"automaticNoReadingLease",
				"automaticNoSuppression",
				"highlightAttributeStyled",
				"selectionUnchanged",
				"insertionUnchanged",
				"autoScrollChangedView",
				"pauseReasonUser",
				"pauseFreezesWord",
				"pauseFreezesHighlight",
				"pauseKeepsReaderOpen",
				"resumeAdvancedBoundaries",
				"stoppedClean",
				"modeCleared",
				"noReaderWindows",
				"noReadingLease",
				"noGdiPlusTermination",
				"renderThreadHealthy",
				"fixtureFocusRestored",
			),
			failures,
		)
		if metrics.get("errors") != 0:
			failures.append(f"unexpected reader errors: {metrics.get('errors')!r}")
		if metrics.get("boundaries", 0) < 2:
			failures.append(f"reader produced too few boundaries: {metrics.get('boundaries')!r}")
	elif args.scenario == "manual":
		_boolChecks(
			data,
			(
				"manualSpeechDisabledReason",
				"manualPausedReason",
				"manualStatus",
				"manualPlayDisabled",
				"manualSlowerDisabled",
				"manualFasterDisabled",
				"manual_stopEnabled",
				"manual_previousEnabled",
				"manual_nextEnabled",
				"manual_closeEnabled",
				"manualReaderFocused",
				"manualNoHighlight",
				"manualNoReadingLease",
				"manualSpeechModeUnchanged",
				"manualNoSpeechOwned",
				"manualNextMovesCaret",
				"manualNextSharesPosition",
				"manualNoBoundaries",
				"manualStaysPaused",
				"manualClosedWindow",
				"manualCloseFocusRestored",
				"manualNoSpeechModeChange",
				"manualFinalNoLeases",
			),
			failures,
		)
	elif args.scenario == "fallback":
		names = []
		for modeName in ("off", "beeps", "onDemand"):
			names.extend(
				(
					f"fallback_{modeName}_manual",
					f"fallback_{modeName}_reason",
					f"fallback_{modeName}_status",
					f"fallback_{modeName}_modeKept",
				),
			)
		names.extend(
			(
				"fallback_paused_reason",
				"fallback_paused_pauseNotOwned",
				"midModeFallbackManual",
				"midModePausedReason",
				"midModeSpeechReason",
				"midModeWindowRemains",
				"midModeStatusManual",
				"midModePlayDisabled",
				"midModeHighlightCleared",
				"returnTalkNoAutoResume",
				"returnTalkStaysPaused",
				"returnTalkNoNewBoundaries",
				"manualPlayRefused",
			),
		)
		_boolChecks(data, names, failures)
	elif args.scenario == "events":
		_boolChecks(
			data,
			(
				"nativePauseState",
				"nativePauseKeepsReader",
				"nativeResumePlaying",
				"nativeCancelReason",
				"resumeAfterCancelPlaying",
				"externalSpeechPaused",
				"externalSpeechReaderOpen",
				"resumeAfterExternalPlaying",
				"synthChangedSet",
				"synthChangeManual",
				"synthChangeReaderOpen",
				"synthChangeStatusManual",
				"synthChangePlayDisabled",
				"stillManualAfterSynthRestore",
				"resumeRefusedManual",
			),
			failures,
		)
	elif args.scenario == "switch":
		_boolChecks(
			data,
			(
				"bToCReaderClosed",
				"bToCNoReaderPresenter",
				"cToBOpenedAutomatic",
				"bToAReaderClosed",
				"aToBOpenedAutomatic",
				"aToBReaderFocused",
				"switchFixtureFocusRestored",
				"switchNoLeases",
				"switchSpeechTalking",
			),
			failures,
		)
		if metrics.get("switches", 0) < 2:
			failures.append(f"too few reader switches: {metrics.get('switches')!r}")
	elif args.scenario == "manual-switch":
		_boolChecks(
			data,
			(
				"manualSwitchWindowFocused",
				"manualBToCClosedReader",
				"cToBManualStatus",
				"manualBToARefusedWithoutSpeech",
				"manualBStillOpen",
				"manualBNoErrorId",
				"manualBWindowStillShown",
				"manualBToAClosedReader",
			),
			failures,
		)
		if metrics.get("switches", 0) < 2:
			failures.append(f"too few manual switches: {metrics.get('switches')!r}")
	elif args.scenario == "magnifier":
		_boolChecks(
			data,
			(
				"builtinSuppressedByObject",
				"readerNoReadingLease",
				"readerKeepsObjectLease",
				"readerWindowFocusedWithMagnifier",
				"magnifierZoomInWorks",
				"magnifierZoomOutWorks",
				"magnifierPanWorks",
				"objectDisableAccepted",
				"builtinRestoredWithReaderOpen",
				"readerStillOpenAfterObjectDisable",
				"objectEnableAccepted",
				"objectSuppressionNoReadingLease",
				"magnifierStillActiveAfterStop",
				"objectLeaseStillActiveAfterStop",
				"noReadingLeaseAfterStop",
				"objectDisable2Accepted",
				"noGdiPlusTermination",
			),
			failures,
		)
	elif args.scenario == "settings-live":
		_boolChecks(
			data,
			(
				"controllerReaderSettingsLive",
				"presenterReaderSettingsLive",
				"fontAppliedLive",
				"fullscreenAppliedLive",
				"settingsLiveNoErrors",
				"settingsLiveNoGdiPlusFault",
				"stoppedClean",
			),
			failures,
		)
		if metrics.get("fontSizePtAfter") != 20:
			failures.append(f"reader font size was not applied live: {metrics.get('fontSizePtAfter')!r}")
		if metrics.get("fullscreenWidth", 0) <= metrics.get("normalWidth", 0):
			failures.append(
				f"full-screen variant did not enlarge the window: {metrics.get('normalWidth')!r} -> {metrics.get('fullscreenWidth')!r}",
			)
	elif args.scenario == "source-close":
		_boolChecks(
			data,
			(
				"readerRemainsOpenAfterSourceClose",
				"readerWindowStillShownAfterSourceClose",
				"sourceInvalidatedStaysInMode",
				"returnFailsClosedAfterSourceClose",
				"sourceCloseNoReaderWindows",
				"sourceCloseNoLeases",
				"sourceCloseNoGdiPlusFault",
			),
			failures,
		)
	elif args.scenario == "privacy":
		_boolChecks(data, ("privacyNoErrors",), failures)
		if metrics.get("boundaries", 0) < 2:
			failures.append("privacy reader produced too few boundaries")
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
					if re.search(r"Visual Tools|nvdaVisualTools|vtReaderM9Probe", line)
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
				"soakFixtureStillFocused",
				"soakSpeechTalkRestored",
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
			failures.append("soak started no reader sessions")
		if metrics.get("boundaries", 0) < 100:
			failures.append(f"soak produced too few boundaries: {metrics.get('boundaries')!r}")
		interruptions = metrics.get("interruptions", 0) or 0
		if metrics.get("errors", 0) > interruptions:
			failures.append(
				f"soak unexpected errors: {metrics.get('errors')!r} > interruptions {interruptions!r}",
			)
		growth = metrics.get("privateGrowthMB")
		if isinstance(growth, (int, float)) and growth > 50.0:
			failures.append(f"soak private memory growth too high: {growth} MB")
		if "cpuSeconds" not in metrics or metrics.get("cpuSeconds") <= 0:
			failures.append("soak missing CPU baseline metrics")
		logPath = Path(args.log)
		if logPath.is_file():
			logText = logPath.read_text(encoding="utf-8", errors="replace")
			heartbeatLines = len(re.findall(r"M9PROBE\|soak heartbeat=\d+", logText))
			if heartbeatLines < max(1, expectedHeartbeats):
				failures.append(f"too few soak heartbeat log lines: {heartbeatLines}")
		else:
			failures.append("soak log file missing")

	logPath = Path(args.log)
	if not logPath.is_file():
		failures.append("log file missing")
	else:
		logText = logPath.read_text(encoding="utf-8", errors="replace")
		if f"M9PROBE|scenario={args.scenario} status=failed" in logText:
			failures.append("probe logged failure status")
		elif f"M9PROBE|scenario={args.scenario} status=complete" not in logText:
			failures.append("probe completion marker missing for scenario")

	for failure in failures:
		print("FAIL: " + failure)
	if failures:
		return 1
	print(f"M9 probe ({args.scenario}) PASS")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
