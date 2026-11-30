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
| M5 release | next |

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
- `tools/m0/` - throwaway M0 spike runner (not bundled).
- `tools/m1/` - M1 magnifier runner (dev tooling; not bundled).
- `tools/m3/` - M3 highlighter runner + screenshot probe (dev tooling; not bundled).
- `UPSTREAM.md` - upstream provenance and private-import tracking (decision D1).

## Prerequisites (installed)

- Python 3.13.17, Git 2.56.1, 7-Zip 26.06, VS Code 1.148, SCons 4.11.1.
- gettext: NVDA bundles only `msgfmt.exe` (`miscDeps\tools`); install full gettext for
  `xgettext`/`msgmerge` catalog maintenance.
- NVDA 2026.3.1 for testing.

## Build

Compile the Czech catalog first (NVDA bundles msgfmt; xgettext/msgmerge for catalog maintenance
must be installed separately — see DESIGN.md §9.2):

```powershell
& "C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe" locale\cs\LC_MESSAGES\nvda.po -o locale\cs\LC_MESSAGES\nvda.mo
```

Then package (include `doc`, not a root readme.html):

```powershell
python -m zipfile -c nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins visionEnhancementProviders installTasks.py locale doc
```

Or with 7-Zip (UTF-8 names): `7z a -tzip -mcu=on nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins visionEnhancementProviders installTasks.py locale doc`

Do not include `DESIGN.md`, `NVDA_HIGHLIGHTING.md`, or `M0_REPORT.md` in the add-on bundle.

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
