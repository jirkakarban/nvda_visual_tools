# Contributing to Visual Tools

Thank you for helping improve Visual Tools. Bug reports, documentation fixes, localizations,
accessibility feedback, and focused code contributions are welcome.

## License of contributions

The project is licensed under **GPL-2.0-or-later** (see `COPYING.txt`). By submitting a
contribution (for example, a pull request or patch), you confirm that you have the right to license
it under those terms. No separate CLA is required.

- Do not add third-party code, data, or assets unless their license is compatible with
  GPL-2.0-or-later and you preserve the required copyright and license notices.
- Disclose third-party or AI-assisted material in the pull request and record notices in
  `THIRD_PARTY_NOTICES.md` (and an adjacent `LICENSE` where appropriate).
- The `.opencode/skills/nvda-addon-specialist/` files are development-only tooling adapted from
  an MIT-licensed project; see `THIRD_PARTY_NOTICES.md`. They are not shipped in the add-on bundle.

## Development environment

- Windows 10 or 11 x64, Python 3.13, Git, and PowerShell.
- NVDA 2026.3.3 for live checks (portable or another installed version can be selected with
  `-NvdaExe`).
- GNU gettext (`msgfmt.exe`); the build and live probe also look for the copy bundled with NVDA in
  `miscDeps\tools`.
- No third-party Python packages are required for the add-on or its tests. Do not add external
  PyPI dependencies unless they are GPL-compatible and vendored under `addon/lib/` with permission.

## Build and test

Run from the repository root. PowerShell's execution policy must allow the script command, for
example:

```powershell
python -m unittest discover -s tests -v
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive
```

Full live checks use an isolated temporary NVDA configuration but stop any currently running NVDA
process; save your work first:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -NvdaExe "D:\NVDA\nvda.exe"
```

Build the release bundle:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0
```

The `.github/workflows/ci.yml` workflow runs the unit/static checks and builds the bundle on
Windows. Every workflow run uploads the built bundle as an Actions artifact (30-day retention;
download requires a GitHub account). After each merge to `master` (or a manual `workflow_dispatch`
run on `master`), CI also updates the rolling `snapshot` GitHub prerelease with
`nvdaVisualTools-snapshot.nvda-addon`. Snapshot builds use the manifest version and are not
official tagged releases. Do not commit generated artifacts such as `*.nvda-addon`, `*.mo`,
`__pycache__/`, logs, or temporary test output.

## Code and review expectations

- Follow `AGENTS.md` and the design/security guardrails in `docs/DESIGN.md` and
  `docs/SECURITY_AUDIT.md`.
- Use public NVDA and Windows APIs only. Do not import or copy `_magnifier` or other private NVDA
  modules, add Windows hooks, synthesize input, or add network/telemetry/auto-update behavior.
- Never block NVDA's main thread. Marshal `wx` GUI work to the main thread with `wx.CallAfter` and
  keep COM/UIA work on permitted threads.
- Treat configuration as untrusted input: validate and fail soft; no `eval`, `exec`, `pickle`, or
  dynamic imports. Malformed values must not crash or overwrite user settings.
- Keep click-through overlay windows non-focusable, and preserve pause/suspend behavior on the
  secure desktop and Screen Curtain.
- Never log application content, object names, window titles, document text, clipboard data,
  speech output, or source exception messages. Use static identifiers and structured values.
- Wrap user-visible strings with `_()`/`pgettext()`/`ngettext()` and update both English and Czech
  (`addon/locale/cs/LC_MESSAGES/nvda.po`, UTF-8 without BOM). Update both help pages in
  `addon/doc/en/readme.html` and `addon/doc/cs/readme.html` when behavior changes.
- Add or update tests for behavior changes and run the relevant static, unit, and live checks
  before opening a pull request. Keep existing tests passing without weakening them.
- Ensure the add-on remains compatible with the manifest's supported NVDA API range and update
  compatibility evidence/docs when targeting a newer NVDA release.

## Pull requests and reports

- Keep commits and pull requests focused; explain the problem, the change, and how you tested it.
- Include the commands you ran and any platform/NVDA environment details relevant to the change.
- Do not open public issues for security vulnerabilities; follow `SECURITY.md`.
- Be patient with review: this is a small project built around careful public-API behavior and a
  manual environment matrix documented in `docs/M5_REPORT.md`.

## Code of conduct

Participation is covered by `CODE_OF_CONDUCT.md`. Be respectful, keep reports free of private or
sensitive information, and help keep the project welcoming to users and contributors with
disabilities.
