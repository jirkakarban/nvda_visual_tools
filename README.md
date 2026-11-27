# NVDA Visual Tools Add-on (empty scaffold)

Empty starter project for an NVDA screen reader add-on.

## Layout

- `manifest.ini` - add-on metadata (required).
- `globalPlugins/` - global plugins (`nvdaVisualTools/` package for the plugin and magnifier).
- `visionEnhancementProviders/` - the custom highlighter provider.
- `installTasks.py` - restores built-in features on uninstall.
- `appModules/` - app modules (not used yet).
- `locale/` - translations (optional).
- `readme.html` - user documentation.
- `DESIGN.md` - design document (v0.3) and implementation guardrails.
- `NVDA_HIGHLIGHTING.md` - research notes on NVDA highlighting and magnification.
- `M0_REPORT.md` - compatibility-spike report template.
- `UPSTREAM.md` - upstream provenance and private-import tracking (decision D1).

## Prerequisites (installed)

- Python 3.13.17, Git 2.56.1, 7-Zip 26.06, VS Code 1.148, SCons 4.11.1, gettext (NVDA bundles msgfmt).
- NVDA 2026.3.1 for testing.

## Build

```powershell
python -m zipfile -c nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins visionEnhancementProviders installTasks.py locale readme.html
```

Or with 7-Zip (UTF-8 names): `7z a -tzip -mcu=on nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins visionEnhancementProviders installTasks.py locale readme.html`

Do not include `DESIGN.md`, `NVDA_HIGHLIGHTING.md`, or `M0_REPORT.md` in the add-on bundle.

## Test

Copy this folder to `%APPDATA%\nvda\addons\nvdaVisualTools` and restart NVDA.
