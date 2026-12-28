# SPDX-License-Identifier: GPL-2.0-or-later
"""Validate M8 Ticker probe JSON results and privacy-safe log markers."""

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

	if args.scenario == "smoke":
		names = [
			"playingModeTicker",
			"tickerSpeechNotApplicable",
			"tickerSnapshotType",
			"tickerSnapshotBoundedWords",
			"tickerSnapshotBoundedChars",
			"tickerBoundsPositive",
			"tickerLeaseVisible",
			"tickerNoActivate",
			"tickerClickThrough",
			"tickerToolWindow",
			"tickerDisabledStyle",
			"tickerNotForeground",
			"fixtureKeepsFocus",
			"tickerMeasureCacheUsed",
			"tickerNoGdiPlusFault",
			"pauseKeepsUserReason",
			"pauseKeepsStripVisible",
			"pauseClockStopped",
			"pauseFreezesWordAnchor",
			"pauseFreezesProgress",
			"resumeAdvancesWordAnchor",
			"switchToAReleasedTicker",
			"switchToAStartedSpeech",
			"switchToCReleasedA",
			"switchNoSpeechOwned",
			"returnKeepsPlaying",
			"returnNoSourcePause",
			"stoppedClean",
			"modeCleared",
			"noLeasesAfterStop",
			"noRenderWindowsAfterStop",
			"noGdiPlusTermination",
			"renderThreadHealthy",
			"speechModeUnchanged",
			"fixtureStillFocused",
		]
		if metrics.get("navigationTested"):
			names.append("nextNavigationReset")
		_boolChecks(data, names, failures)
		if metrics.get("totalErrors") != 0:
			failures.append(f"unexpected errors: {metrics.get('totalErrors')!r}")
		if metrics.get("totalWords", 0) < 2:
			failures.append(f"too few visual words: {metrics.get('totalWords')!r}")
		if metrics.get("totalSwitches", 0) < 2:
			failures.append(f"too few mode switches: {metrics.get('totalSwitches')!r}")
	elif args.scenario == "continue":
		_boolChecks(
			data,
			(
				"initialSnapshotTruncated",
				"initialSnapshotCap",
				"continuedGenerationIncremented",
				"continuedCount",
				"continuedSnapshotCap",
				"continuedWordReset",
				"continuedAdvanced",
				"continuedSingleLease",
				"continuedNoGdiPlusFault",
				"continueNonMutatingCaret",
				"fixtureStillFocused",
				"continuedCleanup",
				"continuedNoWindows",
			),
			failures,
		)
		if metrics.get("continues", 0) < 1:
			failures.append("no continue-command recorded")
	elif args.scenario == "settings-live":
		_boolChecks(
			data,
			(
				"controllerSettingsLive",
				"presenterSettingsLive",
				"presenterFontLive",
				"anchorAdvancesAfterSettings",
				"settingsLiveNoErrors",
				"settingsLiveNoGdiPlusFault",
				"stoppedClean",
				"noLeasesAfterStop",
				"renderThreadHealthy",
			),
			failures,
		)
		if metrics.get("wpmAfterSettings") != 600:
			failures.append(f"ticker speed was not applied live: {metrics.get('wpmAfterSettings')!r}")
	elif args.scenario == "curtain":
		_boolChecks(
			data,
			(
				"curtainPausedReason",
				"curtainNoLeases",
				"curtainNoAutoResume",
				"secureExitNoAutoResume",
				"stillSuspended",
				"resumeKeepsLogicalPosition",
				"curtainFailClosedReason",
				"failClosedResumeRefused",
				"curtainNoGdiPlusFault",
			),
			failures,
		)
	elif args.scenario == "magnifier":
		_boolChecks(
			data,
			(
				"targetIsFixedStrip",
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
		if metrics.get("words", 0) < 2:
			failures.append("privacy ticker produced too few visual words")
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
					if re.search(r"Visual Tools|nvdaVisualTools|vtTickerM8Probe", line)
				]
				if addonMarkerLines:
					failures.append(f"document marker appeared in {len(addonMarkerLines)} add-on log line(s)")
			markerConfigLines = []
			if configPath.is_file():
				markerConfigLines = [
					line
					for line in configPath.read_text(encoding="utf-8", errors="replace").splitlines()
					if args.marker in line
				]
			if markerConfigLines:
				failures.append("document marker appeared in add-on config")
	elif args.scenario == "source-close":
		_boolChecks(
			data,
			("sourceCloseState", "sourceCloseNoLeases", "sourceCloseNoWindows", "sourceCloseNoGdiPlusFault"),
			failures,
		)
		if metrics.get("finalState") == "paused":
			_boolChecks(data, ("sourceClosePausedReason", "sourceCloseHidesStrip"), failures)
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
			failures.append("soak started no ticker sessions")
		if metrics.get("words", 0) < 100:
			failures.append(f"soak produced too few visual words: {metrics.get('words')!r}")
		interruptions = metrics.get("interruptions", 0) or 0
		if metrics.get("errors", 0) > interruptions:
			failures.append(
				f"soak unexpected errors: {metrics.get('errors')!r} > interruptions {interruptions!r}",
			)
		growth = metrics.get("privateGrowthMB")
		if isinstance(growth, (int, float)) and growth > 50.0:
			failures.append(f"soak private memory growth too high: {growth} MB")
		if "cpuSeconds" not in metrics:
			failures.append("soak missing CPU baseline metrics")
		logPath = Path(args.log)
		if logPath.is_file():
			logText = logPath.read_text(encoding="utf-8", errors="replace")
			heartbeatLines = len(re.findall(r"M8PROBE\|soak heartbeat=\d+", logText))
			if heartbeatLines < max(1, expectedHeartbeats):
				failures.append(f"too few soak heartbeat log lines: {heartbeatLines}")
		else:
			failures.append("soak log file missing")

	logPath = Path(args.log)
	if not logPath.is_file():
		failures.append("log file missing")
	else:
		logText = logPath.read_text(encoding="utf-8", errors="replace")
		if f"M8PROBE|scenario={args.scenario} status=failed" in logText:
			failures.append("probe logged failure status")
		elif f"M8PROBE|scenario={args.scenario} status=complete" not in logText:
			failures.append("probe completion marker missing for scenario")

	for failure in failures:
		print("FAIL: " + failure)
	if failures:
		return 1
	print(f"M8 probe ({args.scenario}) PASS")
	return 0


if __name__ == "__main__":
	raise SystemExit(main())
