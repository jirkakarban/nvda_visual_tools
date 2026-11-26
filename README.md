# NVDA Visual Tools Add-on (empty scaffold)

Empty starter project for an NVDA screen reader add-on.

## Layout

- `manifest.ini` - add-on metadata (required).
- `globalPlugins/` - global plugins (add `.py` modules here).
- `appModules/` - app modules (add `.py` modules here).
- `locale/` - translations (optional).
- `readme.html` - user documentation.

## Prerequisites (installed)

- Python 3.13.17, Git 2.56.1, 7-Zip 26.06, VS Code 1.148, SCons 4.11.1, gettext (NVDA bundles msgfmt).
- NVDA 2026.3.1 for testing.

## Build

```powershell
python -m zipfile -c nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins appModules locale readme.html
```

Or with 7-Zip (UTF-8 names): `7z a -tzip -mcu=on nvdaVisualTools-0.1.0.nvda-addon manifest.ini globalPlugins appModules locale readme.html`

## Test

Copy this folder to `%APPDATA%\nvda\addons\nvdaVisualTools` and restart NVDA.
