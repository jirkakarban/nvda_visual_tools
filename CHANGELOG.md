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

- Assistive reading modes: Read from Here (in-place outline, speech synchronization, magnifier
  follow), Ticker (single-line visual ticker with bounded snapshots, Continue after snapshot,
  constant measured scroll velocity, and full-screen variant), and Document Reader (accessible
  reflowed reader with automatic speech, static Manual mode, and full-screen variant), sharing
  one session, transactional switching, source mappings, Reading settings, localized help, and
  the Visual Tools settings category.
- M10 automated hardening: release/live regression coverage, log-privacy audit across A/C/B,
  catalog/help and forbidden-construct audits, DPI-aware live fixtures (including the M3/M7/M8/M9
  and log-audit harnesses) with a frozen-position Ticker curtain probe, and release bundle
  verification; see `docs/M10_RELEASE_REPORT.md`.

### Notes

- The manual environment matrix and Add-on Store submission are still pending before the final
  1.0.0 release; see `docs/M5_REPORT.md` and `docs/M10_RELEASE_REPORT.md`.
- Reading features follow `docs/ASSISTIVE_READING_MODES_DESIGN.md` and `docs/IMPLEMENTATION_PLAN.md`
  M6–M10; full-screen Ticker/Document Reader variants and the collision-audited H/B/V/Enter/X
  reading defaults are included in this release candidate.

## Unreleased

- Added repository disclaimers, third-party notices, security and contribution documentation, and
  workflow/repository hardening for public development.
- Added the M6 reading compatibility spike (`tools/m6/`), updated the assistive reading design to
  v0.4 from its findings, and recorded the executed evidence in `docs/M6_READING_REPORT.md`.
- Added M7 shared reading core and Read from Here (Read from Here gesture `NVDA+control+shift+h`,
  live outline and magnifier follow, speech arbitration, Reading settings, privacy/help/catalogs)
  with evidence in `docs/M7_READING_REPORT.md`.
- Added M8 Ticker (mode C): bounded in-memory source snapshots with retained endpoints and
  non-mutating Continue after snapshot, monotonic elapsed-time horizontal ticker with native
  word-width measurement/cache and visible-run-only rendering, fixed click-through strip layout
  across work areas, transactional A↔C switching, fixed-strip magnifier follow with manual
  pan/overview latch, Ticker settings and localized help/catalogs, and the `NVDA+control+shift+b`
  gesture.
- Added isolated live probes for Ticker (`tools/ticker/`) covering rendering/focus safety,
  Continue, curtain, magnifier, nested leases, privacy and the 30-minute visual soak.
- Added M9 Document Reader (mode B): structured bounded snapshots from whitelisted
  `getTextWithFields` with safe paragraph/heading/list/table degradation, an ordinary accessible
  reflowed `wx.Frame`/read-only rich-text reader with labelled transport controls, optional
  synchronized speech and static Manual mode, automatic non-selection highlight/auto-scroll,
  explicit caret/paragraph navigation, A↔B and C↔B switching with focus/source restore,
  `NVDA+control+shift+v`, Document Reader settings in the shared Reading section, and localized
  help/catalogs.
- Added isolated live probes for Document Reader (`tools/reader/`) covering automatic/manual
  controls, speech fallback/events, switching, magnifier on/off/zoom, source close, privacy and
  the 30-minute speech/window soak.
- Reject placeholder-only web-page text (U+FFFC/zero-width) so Read from Here refuses unavailable
  web content cleanly, log privacy-safe reading command results, and document the Firefox
  browse-buffer prerequisite in English and Czech help.
- Added the default shortcut origin and collision audit (`docs/SHORTCUT_AUDIT.md`) and
  troubleshooting guidance for shortcuts intercepted by AMD ReLive, Teams, or other add-ons.
- Changed the reading defaults before release to avoid known collisions: Read from Here
  `NVDA+control+shift+h`, Ticker `NVDA+control+shift+b`, Document Reader `NVDA+control+shift+v`,
  Pause/Resume `NVDA+control+shift+enter`, and Stop `NVDA+control+shift+x` (previously
  r/t/d/space/x); English/Czech help and release tests updated.
- Added full-screen presentation variants to reduce visual noise during long reading sessions:
  Full-screen Ticker fills the selected monitor with the background color and centers the single
  scrolling line on screen (click-through, no focus); Full-screen Document Reader fills the display
  with the same accessible reader window and controls, toggling live.
- Clarified source-change recovery messages: Read from Here/Ticker announce when the source change
  pauses them, mode switches from an invalidated session direct the user to stop reading and start
  again instead of reporting a generic mapping error, and resuming an invalidated session asks the
  user to start reading again.
- Hardened reading reliability and privacy after review: malformed configuration validator errors
  and uninstalled fonts fall back safely; reading diagnostics show localized labels; render
  notifications never run synchronously on the render thread; uninstall no longer waits on the
  renderer; Ticker switch/Continue commit only after asynchronous renderer readiness and delayed
  ticks drain measurements in bounded steps; truncated Ticker snapshots offer Continue at the
  snapshot end; coalesced word callbacks fall back to whole-chunk highlighting; external source
  events (including follow-caret changes) fail closed while only the expected Reader focus restore
  is filtered; Reader focus restore validates source/application identity; and the log-privacy
  audit now drives Read from Here, Ticker, and Document Reader with unique markers.
