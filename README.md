# Visual Tools add-on (development)

NVDA add-on providing a public-API full-screen magnifier, per-object outline highlighting, and
post-v1 assistive reading (Read from Here, Ticker, and Document Reader). The M6 compatibility spike
is recorded in `docs/M6_READING_REPORT.md`; M7 shared reading core + Read from Here implementation
status is in `docs/M7_READING_REPORT.md` (verified on NVDA 2026.3.2, including live scenarios and
30-minute soak); M8 Ticker implementation and verification are in `docs/M8_TICKER_REPORT.md`; M9
Document Reader implementation and verification are in `docs/M9_READER_REPORT.md`.
Combined M10 automated hardening, audits, packaging evidence, and remaining manual/release items
are in `docs/M10_RELEASE_REPORT.md`. Design and approvals are in `docs/DESIGN.md`; execution
evidence is in `docs/M0_REPORT.md` and `docs/SECURITY_AUDIT.md`.

> **Disclaimer:** Visual Tools is an independent add-on and is not affiliated with or endorsed by
> NV Access. The patent/IP notes in `docs/` are research notes, not legal advice.

## Status

| Milestone | State |
|---|---|
| M0 compatibility spike | **done** (NVDA 2026.3.1; `docs/M0_REPORT.md`) |
| M1 magnifier core | **done** (zoom, filters, tracking, pan, overview, routing, cs/en) |
| M2 hardening | **done** (config fuzzing, CPU 30 ms, curtain, audit #1; 30-min soak) |
| M3 highlighter | **done** (provider, rules, click-through overlay, failure recovery) |
| M4 coordinator/UI | **done** (panels, rule editor, installTasks, profile guards) |
| M5 release | **release candidate** (docs, catalog, bundle, audit #2; manual matrix/Store pending) |
| M6 reading compatibility spike | **done** (NVDA 2026.3.2; `docs/M6_READING_REPORT.md`) |
| M7 shared reading core + A (Read from Here) | **done** (automated checks + full v1 live regression 23/23 + 12 M7 live scenarios + 30-minute soak; `docs/M7_READING_REPORT.md`) |
| M8 C (Ticker) | **done** (bounded snapshot/Continue, elapsed visual clock, native measurement/render strip, A/C switching, magnifier fixed strip, settings/help/localization, live scenarios + 30-minute visual soak; `docs/M8_TICKER_REPORT.md`) |
| M9 B (Document Reader) | **done** (structured snapshot, accessible reflowed reader, optional synchronized speech, static Manual mode, A↔B/C↔B switching, settings/help/localization, live scenarios + 30-minute speech/window soak; `docs/M9_READER_REPORT.md`) |
| M10 combined release | **automated hardening/audits complete; manual matrix and Store release pending** (`docs/M10_RELEASE_REPORT.md`) |

See `CHANGELOG.md` for notable changes.

## Layout

Standard NVDA add-on layout (NV Access `AddonTemplate` convention): everything that ships in the
`.nvda-addon` bundle lives under `addon/`; the repository root holds only build and development
files.

### `addon/` — bundle content (shipped)

- `addon/manifest.ini` - add-on metadata (required).
- `addon/globalPlugins/nvdaVisualTools/` - global plugin, coordinator, settings panels, public-API
  magnifier (`magnifier/`), shared lazy renderer (`renderService.py`), highlighter window
  (`highlightWindow.py`), rule engine (`objectTypes.py`), reading core with Read from Here,
  Ticker, and Document Reader presenters (`reading/` + `readingSettingsPanel.py`), shared
  config/helpers, `nvdaCompat.py` isolated imports.
- `addon/visionEnhancementProviders/` - the highlighter provider (M3 core; panel/rule editor M4).
- `addon/installTasks.py` - restores built-in features on uninstall.
- `addon/appModules/` - app modules (not used yet).
- `addon/locale/` - translations: `addon/locale/cs/LC_MESSAGES/nvda.po` (Czech catalog),
  `addon/locale/cs/manifest.ini` (Czech add-on summary/description). English is the source language.
- `addon/doc/en/readme.html`, `addon/doc/cs/readme.html` - user documentation (NVDA picks the
  language automatically; a root-level readme.html would not be found).

### Repository root — build and development files (not shipped)

- `tests/` - pure-logic unit tests (`python -m unittest discover -s tests`).
- `tools/build.ps1` - clean release bundle builder.
- `tools/update-translations.ps1` - refresh `addon/locale/nvda.pot` and merge the Czech catalog.
- `tools/logaudit/run.ps1` - log-privacy audit: runs the add-on at verbose logging over a text
  fixture, exercises Read from Here, Ticker, and Document Reader with unique markers, and fails if
  application content appears in the log or config.
- `tools/m0/`, `tools/m1/`, `tools/m3/`, `tools/m6/` - milestone scenario runners (dev tooling;
  not bundled). `tools/m0/` is **historical**: its `M0PROBE` hooks were spike scaffolding that no
  longer exists in the add-on; the executed evidence is recorded in `docs/M0_REPORT.md`.
  Current harness: `tools/m3/run.ps1`, `tools/m6/run.ps1` (M6 compatibility/gesture probes),
  `tools/reading/run.ps1` (M7 Read from Here live scenarios and A soak using the isolated
  `vtReadingM7Probe` add-on and WinForms text fixture), `tools/ticker/run.ps1` (M8 Ticker live
  scenarios, Continue/source-close/curtain/magnifier/leases/privacy checks, and visual soak using
  the isolated `vtTickerM8Probe` add-on and fixture), and `tools/reader/run.ps1` (M9 Document
  Reader live scenarios, structured snapshot/controls checks, fallback/events/switching/magnifier/
  source-close/privacy checks, and speech/window soak using the isolated `vtReaderM9Probe` add-on
  and fixture).
- `docs/` - design, implementation, research, and milestone reports:
  `DESIGN.md` (design document and implementation guardrails), `SECURITY_AUDIT.md`,
  `IMPLEMENTATION_PLAN.md`, `M1_NOTES.md`, `NVDA_HIGHLIGHTING.md`, `M0_REPORT.md`,
  `M5_REPORT.md` (release candidate report and manual matrix status),
  `M6_READING_REPORT.md` (reading compatibility spike evidence and design updates),
  `M7_READING_REPORT.md` (shared reading core + Read from Here implementation and verification),
  `M8_TICKER_REPORT.md` (Ticker implementation, live verification and visual soak report),
  `M9_READER_REPORT.md` (Document Reader implementation, live verification and speech/window soak
  report), `M10_RELEASE_REPORT.md` (combined M10 automated verification, privacy/locale audits,
  packaging and remaining manual/store gate),
  `ASSISTIVE_READING_MODE_RESEARCH.md` (commercial reading-mode and patent research),
  `ASSISTIVE_READING_MODES_DESIGN.md` (post-v1 A/C/B integration design; implementation M6–M10 in
  `IMPLEMENTATION_PLAN.md`),
  `UPSTREAM.md` (upstream provenance and private-import tracking, decision D1).

## Prerequisites (installed)

- Python 3.13.17, Git 2.56.1, 7-Zip 26.06, VS Code 1.149.1.
- GNU gettext 1.0 (`msgfmt`, `xgettext`, `msgmerge`); NVDA also bundles `msgfmt.exe` in
  `miscDeps\tools`.
- NVDA 2026.3.3 installed for automated release checks. The manifest uses the three-part API
  format: `minimumNVDAVersion = 2026.1.0` and `lastTestedNVDAVersion = 2026.2.0` (the newest
  value in `nvdaAPIVersions.json`; keep this field within the published API-version list until
  the Add-on Store publishes a newer one), while the manual integration pass covered NVDA 2026.1,
  2026.2, and 2026.3.2 and the M10 automated pass used 2026.3.3.

## Build

Use the clean build script (compiles the Czech catalog and excludes tests/tools/`.po`/`.pot`/`.pyc`):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0
```

The version defaults to `addon/manifest.ini`; `-Version` is optional but must match the manifest.
The output is `nvdaVisualTools-<version>.nvda-addon` in the repo root. Everything outside `addon/`
is automatically excluded except `COPYING.txt`, which is included when present.

CI uploads the built bundle as a workflow artifact on every run (including pull requests). After
each merge to `master`, it also refreshes the rolling
[`snapshot` prerelease](https://github.com/jirkakarban/nvda_visual_tools/releases/tag/snapshot) with
`nvdaVisualTools-snapshot.nvda-addon`; the commit SHA and workflow run are recorded in the release
notes. Use tagged releases for official builds.

## Automated verification

Fast unit/static/release checks (no NVDA required; includes a temporary bundle build and content
check):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive
```

Full regression suite with the installed NVDA (live scripts start NVDA with isolated temporary
configs and stop any currently running NVDA process; save your work first):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1
```

Use a portable or different NVDA version by passing its executable, and add the optional soak test
(30 minutes by default, or pass `-SoakSeconds` seconds):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -NvdaExe "D:\NVDA\nvda.exe"
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -IncludeSoak
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -IncludeSoak -SoakSeconds 300
```

The live suite covers the log-privacy audit, magnifier scenarios (`tools/m1`), highlighter
scenarios with screenshot color checks, built-in suppression, rule/context/follow behavior and
click-through (`tools/m3`), restart persistence and stale-snapshot repair, the isolated uninstall
restore check, Windows Magnifier conflict refusal, and live construction of the settings panels and
rule dialog in English and Czech (`tools/verify/panel-probe.ps1`). Additional milestone harnesses
are `tools/reading/run.ps1` for Read from Here (A), `tools/ticker/run.ps1` for Ticker (C), and
`tools/reader/run.ps1` for Document Reader (B). Per-step logs are saved under a
timestamped directory in `%TEMP%\opencode\vt-verify-run-*`; the command exits non-zero if any step
fails. Physical multi-monitor/DPI rendering, secure-desktop/UAC behavior, real Add-on Manager GUI
install/uninstall, and native Czech proofreading still require the manual matrix in
`docs/M5_REPORT.md` and `docs/M10_RELEASE_REPORT.md`.

## Localization

English is the source language; Czech (`cs`) is required for all user-visible text (DESIGN.md §9.2).

- UI strings: `addonHandler.initTranslation()` + `addon/locale/cs/LC_MESSAGES/nvda.po` → `.mo`.
- Add-on manager summary/description: `addon/locale/cs/manifest.ini`.
- Help: `addon/doc/cs/readme.html` (English fallback `addon/doc/en/readme.html`).
- Update catalogs: `powershell -NoProfile -ExecutionPolicy Bypass -File tools\update-translations.ps1`, then resolve any fuzzy entries.
- Use NVDA's interface language set to Czech (requires NVDA restart after changing language).
- Live settings-panel/rule-dialog construction in English and Czech is checked by
  `tools\verify\panel-probe.ps1` (included in the full verification run).

## License

Copyright (C) 2026 Jiri Karban.

GPL-2.0-or-later; see `COPYING.txt`. The license file is included in the built bundle.
Third-party notices are in `THIRD_PARTY_NOTICES.md`; the development-only
`.opencode/skills/nvda-addon-specialist/` folder includes MIT-licensed material and is not
shipped in the add-on bundle.

## Security

Please report suspected vulnerabilities privately as described in `SECURITY.md`; do not open a
public issue for them.

Binding security rules live in docs/DESIGN.md §17 (guardrail 7). Summary: no `eval`/`exec`/`pickle` on
config data (JSON + schema validation only), no subprocess/network/telemetry/self-update code, no
Windows hooks or input synthesis, click-through outline overlays, secure-desktop pause, system DLLs
only, no screen content ever stored or sent. A forbidden-construct audit runs at M2, at M5 before
add-on store submission, at M10 (reading release audit #4), and at every NVDA release (see
docs/UPSTREAM.md).

Log privacy: the add-on logs only feature states, settings values, booleans, coordinates,
rectangles, context names, and static error identifiers — never object names, window titles,
document text, clipboard, speech, or file paths. Verified by `tools/logaudit/run.ps1` across
Read from Here, Ticker, and Document Reader; see `docs/SECURITY_AUDIT.md` audits #3 and #4.

Patent/IP: new features must avoid patented UX signatures and algorithms (RSVP/ORP, colour-gradient
line guidance, generated accessibility frames, media speech-mark pipelines, OCR, eye tracking).
Design guardrail in `docs/DESIGN.md` §17.5; risk scan and safe/avoid lists in
`docs/ASSISTIVE_READING_MODE_RESEARCH.md` §9 (not legal advice).

## Contributing

Contributions are accepted under GPL-2.0-or-later; by submitting a contribution you confirm that
you have the right to license it under those terms. No CLA is required. See `CONTRIBUTING.md` for
build/test commands, coding and localization rules, and third-party/AI attribution expectations.
Participation is covered by `CODE_OF_CONDUCT.md`.

## Test

Automated checks (no NVDA needed):

```powershell
python -m unittest discover -s tests -v
```

The release tests cover manifest/license metadata and API-version format, catalog headers/plural
forms/source-string coverage, documentation structure, gesture uniqueness, and the forbidden-construct
scan. GitHub Actions runs the same checks and builds the bundle on Windows.

The 2026-12-14 integration pass used Windows 11 25H2 build 26200 at 125% scaling (single
1920×1080 display) with portable NVDA 2026.1, 2026.2, and 2026.3.2. It covered highlighter,
magnifier, and combined startup/termination; built-in coexistence; Czech speech and panels;
Screen Curtain hide/stop/restore; Notepad++ edit, Calculator UIA, Edge and Firefox browse mode,
and Firefox MathCAT math navigation; portable default `userConfig`; live settings-panel
construction in English and Czech; and Add-on Store removal with config cleanup and built-in
restore. The 2026-12-27 M10 automated pass re-ran the installed NVDA 2026.3.3 release suite and
the isolated A/C/B live harnesses; details and remaining manual-only rows (150/200% DPI, physical
dual monitor/negative coordinates, secure desktop/UAC, Office/Java/OCR content, real Input
Gestures GUI, real Add-on Manager uninstall, Store submission, and native Czech proofreading) are
in `docs/M10_RELEASE_REPORT.md`.

For manual testing, install the built `.nvda-addon` (or copy the contents of `addon/` to
`%APPDATA%\nvda\addons\nvdaVisualTools`) and restart NVDA.

M0 spike runner (throwaway, historical): `powershell -File tools\m0\run.ps1 -Scenario imports -Fresh`.
Its `M0PROBE` hooks were part of the M0 scaffold and no longer exist in the add-on; the executed
evidence is in `docs/M0_REPORT.md`. Use `tools\m3\run.ps1` for current scenarios.
