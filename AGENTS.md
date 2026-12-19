# NVDA Add-on Development Rules

## Environment & Packaging
- Target NVDA's embedded Python runtime (do not suggest `pip`, `poetry`, `uv`, or external PyPI dependencies unless explicitly vendored in `addon/lib/`).
- Use NVDA's built-in modules: `wx`, `comtypes`, `ctypes`, `winUser`, `UIAHandler`, `api`, `ui`, `speech`, `braille`, `scriptHandler`, and `logHandler`.
- Build and package using `powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0` (this repository uses the bundle builder, not scons).

## Coding & Threading Conventions
- **Thread safety:** Never call `wx` GUI methods or COM/UIA queries from background worker threads; marshal back to the main thread via `wx.CallAfter`.
- **Logging:** Always use `from logHandler import log` (`log.debug`, `log.error`, `log.exception`) instead of `print()`.
- **Localization:** Wrap every user-facing string in `_("...")` and ensure `addonHandler.initTranslation()` is called at module top level.
- **Gestures:** Use `@scriptHandler.script(description=_("..."), gesture="kb:...")` rather than legacy `__gestures` dictionaries.
- **Error Handling:** Avoid bare `except:` blocks; catch specific exceptions and log unexpected failures with `log.exception()`.
