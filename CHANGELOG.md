# Changelog

All notable changes to Visual Tools are documented here. Versions correspond to `addon/manifest.ini`
and GitHub release tags.

## 1.0.0 — release candidate

### Added

- Full-screen magnifier built on public Windows/NVDA APIs: zoom, color filters, center/relative
  tracking, focus/caret/review/navigator/mouse tracking, panning, screen overview, conflict
  detection, Screen Curtain handling, and safe failure recovery.
- Per-object outline highlighter: focus, navigator, review, browse-mode, and math contexts;
  default style and per-target/role/application rules with priority ordering; click-through
  overlay; secure-desktop and Screen Curtain suspension.
- Visual Tools settings category for the magnifier and diagnostics, highlighter panel under
  Settings → Vision, rule editor, and restore-built-in action.
- Session-scoped suppression and restoration of NVDA's built-in magnifier and Visual Highlight,
  including profile snapshots and uninstall cleanup.
- English and Czech localization for the interface, announcements, manifest, and help pages.
- Automated unit/release/security checks, isolated live NVDA verification scripts, and Windows CI.

### Notes

- The manual environment matrix and Add-on Store submission are still pending before the final
  1.0.0 release; see `docs/M5_REPORT.md`.
- Post-v1 reading modes A/C/B are designed but not implemented; see
  `docs/ASSISTIVE_READING_MODES_DESIGN.md`.

## Unreleased

- Added repository disclaimers, third-party notices, security and contribution documentation, and
  workflow/repository hardening for public development.
- Added the M6 reading compatibility spike (`tools/m6/`), updated the assistive reading design to
  v0.4 from its findings, and recorded the executed evidence in `docs/M6_READING_REPORT.md`.
