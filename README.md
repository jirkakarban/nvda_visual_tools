# NVDA Visual Tools Add-on (development)

NVDA add-on providing a public-API full-screen magnifier (M1) and, in later milestones, per-object
outline highlighting. Design and approvals are in `DESIGN.md`; execution evidence in
`M0_REPORT.md` and `SECURITY_AUDIT.md`.

## Status

| Milestone | State |
|---|---|
| M0 compatibility spike | **done** (NVDA 2026.3.1; `M0_REPORT.md`) |
| M1 magnifier core | **done** (zoom, filters, tracking, pan, overview, routing, cs/en) |
| M2 hardening | **done** (config fuzzing, CPU 30 ms, curtain, audit #1; 30-min soak) |
| M3 highlighter | **done** (provider, rules, click-through overlay, failure recovery) |
| M4 coordinator/UI | **done** (panels, rule editor, installTasks, profile guards) |
| M5 release | **in progress** (docs, catalog, bundle, audit #2; manual matrix/Store pending) |

## Layout

- `manifest.ini` - add-on metadata (required).
- `globalPlugins/nvdaVisualTools/` - global plugin, coordinator, settings panels, public-API
  magnifier (`magnifier/`), highlighter renderer (`highlightWindow.py`), rule engine
  (`objectTypes.py`), shared config/helpers, `nvdaCompat.py` isolated imports.
- `visionEnhancementProviders/` - the highlighter provider (M3 core; panel/rule editor M4).
- `installTasks.py` - restores built-in features on uninstall.
- `appModules/` - app modules (not used yet).
- `tests/` - pure-logic unit tests (`python -m unittest discover -s tests`).
- `locale/` - translations: `locale/cs/LC_MESSAGES/nvda.po` (Czech catalog),
  `locale/cs/manifest.ini` (Czech add-on summary/description). English is the source language.
- `doc/en/readme.html`, `doc/cs/readme.html` - user documentation (NVDA picks the language
  automatically; a root-level readme.html would not be found).
- `DESIGN.md` - design document (v0.10) and implementation guardrails.
- `SECURITY_AUDIT.md` - M2 security audit and config-fuzz record.
- `IMPLEMENTATION_PLAN.md` - task-level implementation plan (M0-M5 work packages, decision gates).
- `M1_NOTES.md` - M1 research notes (tracking, transforms, OS integration).
- `NVDA_HIGHLIGHTING.md` - research notes on NVDA highlighting and magnification.
- `M0_REPORT.md` - compatibility-spike report (executed 2026-11-28/30; v0.8 findings).
- `M5_REPORT.md` - release candidate report and manual matrix status.
- `tools/m0/` - throwaway M0 spike runner (not bundled).
- `tools/m1/` - M1 magnifier runner (dev tooling; not bundled).
- `tools/m3/` - M3 highlighter runner + screenshot probe (dev tooling; not bundled).
- `tools/build.ps1` - clean release bundle builder.
- `UPSTREAM.md` - upstream provenance and private-import tracking (decision D1).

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

The output is `nvdaVisualTools-1.0.0.nvda-addon` in the repo root. Do not include `DESIGN.md`,
`IMPLEMENTATION_PLAN.md`, `M0_REPORT.md`, `SECURITY_AUDIT.md`, `tests/`, or `tools/` in the bundle.

## Localization

English is the source language; Czech (`cs`) is required for all user-visible text (DESIGN.md §9.2).

- UI strings: `addonHandler.initTranslation()` + `locale/cs/LC_MESSAGES/nvda.po` → `.mo`.
- Add-on manager summary/description: `locale/cs/manifest.ini`.
- Help: `doc/cs/readme.html` (English fallback `doc/en/readme.html`).
- Update catalogs: `xgettext ... -o locale/nvda.pot`, then `msgmerge -U locale/cs/LC_MESSAGES/nvda.po locale/nvda.pot`.
- Test with NVDA's interface language set to Czech (requires NVDA restart after changing language).

## Security

Binding security rules live in DESIGN.md §17 (guardrail 7). Summary: no `eval`/`exec`/`pickle` on
config data (JSON + schema validation only), no subprocess/network/telemetry/self-update code, no
Windows hooks or input synthesis, click-through outline overlays, secure-desktop pause, system DLLs
only, no screen content ever stored or sent. A forbidden-construct audit runs at M2, at M5 before
add-on store submission, and at every NVDA release (see UPSTREAM.md).

## Test

Copy this folder to `%APPDATA%\nvda\addons\nvdaVisualTools` and restart NVDA.

M0 spike runner (throwaway): `powershell -File tools\m0\run.ps1 -Scenario imports -Fresh`.
It uses an isolated config under `%TEMP%\opencode\nvda-m0`, writes `M0PROBE|` evidence to that
config's `nvda.log`, and quits NVDA. See `M0_REPORT.md` and `tools/m0/run.ps1` for scenarios.
