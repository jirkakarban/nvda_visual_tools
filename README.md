# NVDA Visual Tools Add-on (development)

NVDA add-on providing a public-API full-screen magnifier and per-object outline highlighting.
Post-v1 reading modes A/C/B are designed but not implemented. Design and approvals are in
`docs/DESIGN.md`; execution evidence is in `docs/M0_REPORT.md` and `docs/SECURITY_AUDIT.md`.

## Status

| Milestone | State |
|---|---|
| M0 compatibility spike | **done** (NVDA 2026.3.1; `docs/M0_REPORT.md`) |
| M1 magnifier core | **done** (zoom, filters, tracking, pan, overview, routing, cs/en) |
| M2 hardening | **done** (config fuzzing, CPU 30 ms, curtain, audit #1; 30-min soak) |
| M3 highlighter | **done** (provider, rules, click-through overlay, failure recovery) |
| M4 coordinator/UI | **done** (panels, rule editor, installTasks, profile guards) |
| M5 release | **in progress** (docs, catalog, bundle, audit #2; manual matrix/Store pending) |
| M6–M10 reading modes A→C→B | **designed, not started** (`docs/ASSISTIVE_READING_MODES_DESIGN.md`) |

## Layout

Standard NVDA add-on layout (NV Access `AddonTemplate` convention): everything that ships in the
`.nvda-addon` bundle lives under `addon/`; the repository root holds only build and development
files.

### `addon/` — bundle content (shipped)

- `addon/manifest.ini` - add-on metadata (required).
- `addon/globalPlugins/nvdaVisualTools/` - global plugin, coordinator, settings panels, public-API
  magnifier (`magnifier/`), highlighter renderer (`highlightWindow.py`), rule engine
  (`objectTypes.py`), shared config/helpers, `nvdaCompat.py` isolated imports.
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
- `tools/logaudit/run.ps1` - log-privacy audit: runs the add-on at verbose logging over a window
  with marker text and fails if application content appears in the log or config.
- `tools/m0/`, `tools/m1/`, `tools/m3/` - milestone scenario runners (dev tooling; not bundled).
  `tools/m0/` is **historical**: its `M0PROBE` hooks were spike scaffolding that no longer exists
  in the add-on; the executed evidence is recorded in `docs/M0_REPORT.md`. Current harness:
  `tools/m3/run.ps1`.
- `docs/` - design, implementation, research, and milestone reports:
  `DESIGN.md` (design document and implementation guardrails), `SECURITY_AUDIT.md`,
  `IMPLEMENTATION_PLAN.md`, `M1_NOTES.md`, `NVDA_HIGHLIGHTING.md`, `M0_REPORT.md`,
  `M5_REPORT.md` (release candidate report and manual matrix status),
  `ASSISTIVE_READING_MODE_RESEARCH.md` (commercial reading-mode and patent research),
  `ASSISTIVE_READING_MODES_DESIGN.md` (post-v1 A/C/B integration design; implementation M6–M10 in
  `IMPLEMENTATION_PLAN.md`),
  `UPSTREAM.md` (upstream provenance and private-import tracking, decision D1).

## Prerequisites (installed)

- Python 3.13.17, Git 2.56.1, 7-Zip 26.06, VS Code 1.148, SCons 4.11.1.
- gettext: NVDA bundles only `msgfmt.exe` (`miscDeps\tools`); install full gettext for
  `xgettext`/`msgmerge` catalog maintenance.
- NVDA 2026.3.1 for testing.

## Build

Use the clean build script (compiles the Czech catalog and excludes tests/tools/`.po`/`.pyc`):

```powershell
powershell -File tools\build.ps1 -Version 1.0.0
```

The output is `nvdaVisualTools-1.0.0.nvda-addon` in the repo root. Everything outside `addon/` is
automatically excluded — only `addon/` content, with `.po`/`.pyc`/`.gitkeep` stripped and the Czech
catalog compiled to `.mo`, enters the bundle.

## Localization

English is the source language; Czech (`cs`) is required for all user-visible text (DESIGN.md §9.2).

- UI strings: `addonHandler.initTranslation()` + `addon/locale/cs/LC_MESSAGES/nvda.po` → `.mo`.
- Add-on manager summary/description: `addon/locale/cs/manifest.ini`.
- Help: `addon/doc/cs/readme.html` (English fallback `addon/doc/en/readme.html`).
- Update catalogs: `xgettext ... -o addon/locale/nvda.pot`, then
  `msgmerge -U addon/locale/cs/LC_MESSAGES/nvda.po addon/locale/nvda.pot`.
- Test with NVDA's interface language set to Czech (requires NVDA restart after changing language).

## Security

Binding security rules live in docs/DESIGN.md §17 (guardrail 7). Summary: no `eval`/`exec`/`pickle` on
config data (JSON + schema validation only), no subprocess/network/telemetry/self-update code, no
Windows hooks or input synthesis, click-through outline overlays, secure-desktop pause, system DLLs
only, no screen content ever stored or sent. A forbidden-construct audit runs at M2, at M5 before
add-on store submission, and at every NVDA release (see docs/UPSTREAM.md).

Log privacy: the add-on logs only feature states, settings values, booleans, coordinates,
rectangles, context names, and static error identifiers — never object names, window titles,
document text, clipboard, speech, or file paths. Verified by `tools/logaudit/run.ps1`; see
`docs/SECURITY_AUDIT.md` audit #3.

Patent/IP: new features must avoid patented UX signatures and algorithms (RSVP/ORP, colour-gradient
line guidance, generated accessibility frames, media speech-mark pipelines, OCR, eye tracking).
Design guardrail in `docs/DESIGN.md` §17.5; risk scan and safe/avoid lists in
`docs/ASSISTIVE_READING_MODE_RESEARCH.md` §9 (not legal advice).

## Test

Copy the contents of `addon/` to `%APPDATA%\nvda\addons\nvdaVisualTools` and restart NVDA.

M0 spike runner (throwaway, historical): `powershell -File tools\m0\run.ps1 -Scenario imports -Fresh`.
Its `M0PROBE` hooks were part of the M0 scaffold and no longer exist in the add-on; the executed
evidence is in `docs/M0_REPORT.md`. Use `tools\m3\run.ps1` for current scenarios.
