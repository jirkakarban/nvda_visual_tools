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
- The highlighter settings are embedded in the main Visual Tools settings panel (Outline
  Highlighting section, placed before the Reading section) instead of a separate panel under
  Settings → Vision, where a redirect note now points to the new location. Settings keep the
  same configuration keys, so nothing is lost or migrated when updating from an older version
  (or when reverting to one).
- Enabling the add-on magnifier or outline highlighter while NVDA's corresponding built-in
  feature is active now asks for confirmation before the built-in feature is turned off for
  the session; declining keeps the built-in running and the add-on feature off. The add-on
  highlighter also stops NVDA's built-in Visual Highlight if it is started while the add-on
  highlighter is running, and remembers that choice as the new snapshot.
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
- Event-driven magnifier tracking: caret/focus/review/navigator positions refresh immediately on
  NVDA events (object events plus the vision extension points) and are otherwise re-checked every
  200 ms as a safety poll for event-less movement such as mouse-wheel scrolling; a slow query
  temporarily suspends that source's safety poll. Mouse tracking keeps the full update-interval
  rate. This removes the per-tick expensive textInfo queries from NVDA's main thread.
- Scroll-aware magnifier tracking: movement discovered only by the safety poll (no NVDA event, for
  example the focused item of a wheel-scrolled list moving on screen) no longer re-centers the
  magnified view. While the tracked position stays inside the view, the view stays still; once it
  reaches the edge of the view, the view pans just enough to keep it visible. Event-announced
  changes (focus moves, caret moves, review/navigator navigation) still re-center immediately, and
  mouse tracking is unaffected.
- Adaptive highlighter polling: outline positions are re-checked at 100 ms while content moves and
  decay to 200/400 ms after consecutive idle polls, resetting instantly on any movement or NVDA
  event.
- Browse-mode outline highlighting now matches NVDA's built-in Visual Highlight: when the
  navigator object follows the virtual caret (for example after pressing h to jump to a heading on
  a web page), the navigator outline covers the whole element (the heading) while the browse-mode
  outline marks the caret character. Previously the navigator outline was cleared on every
  caret/review-follow move while "Hide extra caret outline in editable fields" was enabled, leaving
  only the first-character outline. That suppression now applies only to editable focus outside
  browse mode.
- New Highlighted targets options in the highlighter settings: checkboxes to switch off system
  focus, navigator object, browse mode cursor (including math navigation), and review cursor
  outlining completely, like NVDA's built-in Visual Highlight checkboxes. A disabled target is no
  longer queried or drawn and its previous outline disappears immediately; rules and the default
  outline do not apply to it. Existing configurations default to all targets enabled (config keys
  `highlightFocus`, `highlightNavigator`, `highlightBrowseMode`, `highlightReview`).
- When NVDA's built-in magnifier or Visual Highlight state cannot be determined while enabling
  the add-on counterpart, the takeover confirmation is still shown (fail closed) instead of being
  skipped. Editable-field outline suppression no longer applies inside an active browse-mode tree
  interceptor, and caret/review-follow moves outside editable fields keep the implicit review
  outline updated; in browse mode the coinciding browse/review caret outline is still drawn once.
- Debounced settings saving for zoom/filter/follow-toggle keystrokes (one coalesced config write
  instead of a synchronous save per keypress).
- Announced when the tracked position moves to another display (the full-screen magnification API
  shows the primary display only).
- Mid-session highlighter render-fault recovery: a faulted render lease now restores the built-in
  Visual Highlight and announces it instead of leaving no outlining until NVDA restarts.
- Escalated magnifier reset failures: if the neutral view cannot be restored on stop, the user is
  told the screen may stay magnified and the reason is persisted; the input transform degrades
  gracefully instead of stopping a working magnifier; a timer-scheduling failure retries once and
  stops safely rather than freezing tracking silently.
- Proper exception handling across the add-on: swallowed exceptions now log with tracebacks
  (speech cancel/release, presenter release, source invalidation, dialog fallback, render-service
  listeners and tasks, wake posts, window teardown), a failed return-to-source on stop announces
  that the reading position is no longer available, and paint failures validate the update region
  to prevent WM_PAINT storms.
- Fixed zoom during reading with a manual pan: the panned view's center is preserved instead of
  jumping back to the pre-reading tracked position; a transiently missing ticker lease no longer
  silently stops the visual clock.
- Document Reader now announces once ("The source changed; reading continues from the saved
  copy.") when the source document changes while it reads its snapshot, instead of continuing
  silently; switch/return/Continue still fail closed on the stale generation.
- The dead "transform" conflict-check option was removed (reading the full-screen transform
  requires MagInitialize, which would disturb the shared magnification session): conflict
  detection always uses the Windows Magnifier window check, now also re-scanned about every
  five seconds while the magnifier runs so a Windows Magnifier started afterwards stops the
  add-on magnifier safely with an announcement instead of fighting over the transform. Stored
  legacy Conflict check values load unchanged and map to the window check.
- Uninstall keeps the suppression snapshots of any profile whose built-in restore failed (so a
  reinstall can repair them) instead of deleting them with the rest of the add-on section; a
  plugin termination after a removal shutdown no longer re-runs the restore; closing the reader
  window while the controller stop fails now force-clears the session instead of leaving speech
  playing against a released window; a transiently failed color filter is retried automatically
  at a bounded rate.
- New test coverage: magnifier runtime-conflict stop and curtain-clear auto-restart, conflict
  normalization, Reader stale-source announcement, config-reset pause, dialog-failure fallback,
  deferred speech start after source invalidation, shutdown during deferred start, ticker seek
  failure and rate clamping, caret end-of-line fallback, real two-phase reader stage/commit,
  real backward seek failures, the pathological-source iteration guard, uninstall snapshot
  preservation, and behavioral tests for the settings panels and the fail-closed Screen Curtain
  compatibility layer. New live scenarios: synthesizer switch mid-utterance (reading), settings
  applied live while Ticker/Document Reader run, and removal while reading is active — all four
  added to the master verification suite.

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
