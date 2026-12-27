# M8 — C (Ticker) report

> **Status:** **M8 complete and verified on NVDA 2026.3.2.** Automated unit/static/release
> verification and bundle build pass; the full v1/panel live regression suite (23/23) passes; all M7
> Read from Here functional scenarios pass again; all M8 Ticker scenarios pass (`smoke`, `continue`,
> `curtain`, `magnifier`, `leases`, `privacy`, `source-close`); and the 30-minute visual soak passes
> with zero unexpected errors and clean teardown. **Date:** 2026-12-21. **Basis:**
> `docs/ASSISTIVE_READING_MODES_DESIGN.md` v0.4, `docs/IMPLEMENTATION_PLAN.md` M8, and accepted
> `docs/M7_READING_REPORT.md`.

## 1. Implemented scope (M8-T1–T6)

| Task | Implementation |
|---|---|
| M8-T1 | `reading/model.py` adds immutable `SourceSnapshot` (retained chunks, generation, truncated flag, live start/endpoint/limit ranges, bounded character count; repr omits text/objects) and `TickerSnapshot` (plain bounded visible-run snapshot); `ReadingSession` diagnostics add snapshot cap/truncation. `reading/source.py` adds `ReadingSource.load_snapshot` with hard character cap, first-chunk trimming through validated `moveToCodepointOffset` mapping, saved/restored source cursor, and truncated endpoint retention; `continue_after_snapshot` creates a new generation from the retained endpoint without consulting or mutating the application caret; `source_from_range`, `source_after_range`, and `resume_after_chunk` support non-mutating A↔C switching; stale/generation mismatch/mapping failures fail closed with static `SourceError` IDs. |
| M8-T2 | `reading/ticker.py` adds `TickerDocument` (chunk word offsets, bounded look-ahead of at most 64 words / 1024 characters, Unicode-safe display validation), `computeTickerBounds` (validated top/bottom/center work-area placement on source or primary monitor, DPI-aware height, clamps for negative/multi-monitor coordinates), and `TickerPresenter` renderer snapshots containing only the bounded visible word run, current-word progress, colors, font, padding, and strip bounds. `reading/readingOverlay.py` adds `TickerWindow` (opaque layered topmost `WS_POPUP | WS_DISABLED` tool window with `WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW` click-through/no-activate strip, no controls) and `TickerTextRenderer` (render-thread-only GDI font creation, native `GetTextExtentPoint32W` word-width measurement, bounded LRU cache, `TextOutW` drawing, font/DPI invalidation, error cleanup). Layout measures only words needed to cover the strip plus a small margin; long words are clipped, never scaled; empty/unmeasurable text fails closed. `renderService.py` wires per-window service callbacks and marshals `WM_DPICHANGED` back to the listener on NVDA's main thread. Each Ticker lease uses a unique registered window class so transactional prepare/commit can briefly stage a replacement window without violating `CustomWindow` single-instance rules. |
| M8-T3 | `reading/ticker.py` adds `TickerClock`: monotonic elapsed-time word position (`60000 / wordsPerMinute` ms per word; superseded by the constant-velocity fix in §5), measured-width progress interpolation, pause origin freeze, resume continuation, seek/reset origin on previous/next/chunk navigation, rate change preserving continuous position, and end detection. One timer is scheduled at `updateIntervalMs` (20–60 ms) and ticks never determine velocity; timer callbacks are guarded against stale/released sessions and duplicate timers. The presenter publishes word anchors to the controller (`wordIndex`/`chunkIndex`/visual word count) and calls the controller on end/failure; C never calls speech APIs, never owns speech, and ignores external speech/synth/speech-mode events. |
| M8-T4 | `reading/controller.py` supports `start(TICKER)` without speech availability/dialog checks, visual-only pause/resume, snapshot loading and session generation/cap diagnostics; transactional A↔C switching prepares/copies live ranges, stages the new view hidden, validates mapping/presenter preparation, commits the new view, releases the old view, and rolls back to the old view paused at the same logical position on mapping/presenter/speech failures. `toggle_ticker` and `NVDA+control+shift+b` provide activation/switch/stop (`t` was the original M8 default, changed after the 2026-12-26 shortcut audit); `continue_after_snapshot` performs non-mutating transactional continuation from the retained endpoint with stale/mapping/end/presenter-failure rollback. C remember/return-to-source uses the current visual word; source events invalidate/hide/pause; curtain watcher/secure desktop suspend/release leases and explicit resume recreates the strip at the retained visual word. `TickerPresenter` pins the add-on magnifier to the fixed strip rectangle through the existing reading lease/source-rect arbiter, latches manual pan/overview, clears latch on explicit follow/new session, and announces the primary-display-only limitation once for a secondary-display strip. `coordinator.py` creates `TickerPresenter` for mode C and routes display/DPI refresh to the active presenter. |
| M8-T5 | `readingSettingsPanel.py` adds the Ticker static section inside the existing single **Visual Tools** category: position, monitor, words-per-minute, update interval, installed font family choice, font size, foreground/background color rows with swatches and validation; presentation-safe settings apply live, source-affecting options remain deferred to the next session. `__init__.py` registers Ticker toggle (`NVDA+control+shift+b`, originally `t`) and unbound **Continue after snapshot** command; return-to-source/follow/navigation/rate scripts work for C. English/Czech catalogs and help cover Ticker commands, snapshot continuation, settings, magnifier follow, failure behavior, privacy, and limitations; manifest and Czech manifest descriptions mention Read from Here and Ticker. |
| M8-T6 | Added `tests/test_ticker.py` (document/Unicode/look-ahead/bounds/clock/presenter/magnifier/secondary-display/display-change/failure), `tests/test_tickerWindow.py` (bounded visible-run layout, progress interpolation, long-word clipping, paint/colors, click-through style, DPI/display invalidation, real GDI renderer cache/invalidation), expanded `tests/test_reading_core.py` (real bounded snapshot/cap/trim/selection-limit/stale-endpoint/large-document continuation, controller C lifecycle/visual-only speech isolation/navigation/return/switch/rollback/Continue/display/settings) and `tests/test_renderService.py` (DPI listener dispatch); updated panel probes/checkers and release tests; added `tools/ticker/` live harness/probe/checker. |

B (Document Reader) and its `NVDA+control+shift+v` gesture (originally planned as `d`, changed after
the 2026-12-26 shortcut audit; see `docs/SHORTCUT_AUDIT.md`) remain intentionally unimplemented and
unbound at M8. Shared snapshot/model contracts are ready for M9.

## 2. Automated verification executed

- `python -m unittest discover -s tests`: **291 tests pass** across all suites, including:
  - `tests/test_ticker.py` — display text safety (Czech/Unicode/surrogate/control), bounded document lookup/look-ahead, work-area layout/clamping/DPI, monotonic clock interpolation/pause/seek/rate/end, visible run snapshots, anchor publication, fixed-strip magnifier target/follow/secondary limitation, live settings/display changes, failure callback, hidden stage/commit, release cleanup.
  - `tests/test_tickerWindow.py` — visible-run-only measurement, measured-width progress interpolation, long-word clipping, invalid word/color fail-closed, background clear/COLORREF/text draw, window position/styles, WM_DISPLAYCHANGE/WM_DPICHANGED invalidation and listener notification, real `TickerTextRenderer` word-width cache and font-change invalidation.
  - `tests/test_reading_core.py` — bounded snapshot cap/continuation/non-mutating endpoint/selection limits/oversized first-chunk trim/mapping failure/stale endpoint/large repeated continuation; Ticker controller start/pause/resume/external-speech isolation/navigation/return/end; transactional A↔C switches and rollback; Continue success/paused/rollback/end; return-on-stop error exclusion; live settings/display/follow/WPM; plus all prior M7 tests.
  - `tests/test_renderService.py` — real Win32 render thread, immutable snapshot pass-through, reason leases, shutdown, no GDI+ termination, capped GDI+ recovery, unavailable GDI+ fail-closed, DPI listener dispatch.
  - `tests/test_release.py` — Ticker gesture bound / B unbound, unbound Continue script, single settings category/Reading section, no content logging or persistence, forbidden constructs, documentation and EN/CS catalog coverage, manifest descriptions.
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive`: **PASS**
  (unit/static/release tests + py_compile; 2/2).
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0`: **PASS**
  (`msgfmt --check` catalog check and bundle build; **152,581 bytes**).
- Static privacy/forbidden-construct scans pass: no add-on `log.exception`/`print`, no clipboard,
  OCR, input synthesis, network, process hooks, or private `_magnifier` imports in reading code; no
  document/session text fields in reading config schema; snapshot reprs omit document text and live
  objects.

## 3. Live NVDA verification executed (NVDA 2026.3.2)

### Full v1 regression and panel suite

`powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1` → **23/23 PASS**
(unit/static/release, py_compile, live logaudit, M1 start/relative/filter/250/off/fuzz/idle/curtain,
M3 suppress/off/rules/contexts/follow/none, lifecycle restart/stale-repair, uninstall-check,
magnifier-conflict, and `panel-probe-en` / `panel-probe-cs` including the Ticker controls, localized
choices/labels/ranges and updated manifest/panel metadata). Per-step log:
`%TEMP%\opencode\verify-live-m8.log`.

### M7 Read from Here regression (`tools/reading/run.ps1`)

Re-ran all 12 functional M7 live scenarios after M8 changes → **12/12 PASS**: `smoke`, `finish`,
`follow-caret`, `protected`, `speech-unavailable`, `curtain`, `magnifier`, `leases`, `privacy`,
`espeak`, `sapi5`, `speech-events`. No add-on WARNING/ERROR/CRITICAL log entries.

### M8 Ticker scenarios (`tools/ticker/run.ps1`)

All executed in isolated NVDA configurations on the WinForms multi-line edit fixture; no add-on
WARNING/ERROR/CRITICAL log entries:

| Scenario | Result | Evidence highlights |
|---|---|---|
| `smoke` | PASS | Start Ticker without speech/dialog (mode `ticker`, `not_applicable` speech); reading lease active on render thread; bounded `TickerSnapshot` (40-word / <=1024-char visible run, positive fixed bounds `0,970,1920,70`); window painted with measured words and width cache; `WS_DISABLED` + `WS_EX_NOACTIVATE/TRANSPARENT/TOOLWINDOW` click-through strip, never foreground, fixture keeps focus; word anchors advance; pause freezes state/word/progress while strip stays visible and clock stops; resume advances; next/previous navigation resets chunk origin; switch C→A starts speech at current visual word, releases ticker lease, wait for speech boundary; switch A→C releases A lease, repaints strip, owns no speech; return-to-source keeps playing after own-caret guard; stop clears presenter/source/snapshot/leases/render windows; no GDI+ termination/fault, render thread healthy, speech mode unchanged. |
| `continue` | PASS | 1000-character cap on repeated fixture: initial snapshot truncated with characters <=1000; `continue_after_snapshot` increments source generation, resets word/chunk to 0, keeps cap, repaints new window, advances word anchors, leaves one reading lease/window, and leaves the application caret position unchanged. |
| `curtain` | PASS | Simulated Screen Curtain suspends within watcher bound, releases presenter/lease and reading leases; no automatic resume on curtain clear or secure-desktop exit; explicit resume recreates strip/presenter at the same logical word/chunk and repaints; fail-closed curtain query suspends and refuses explicit resume; no GDI+ fault/termination. |
| `magnifier` | PASS | Add-on magnifier active: Ticker magnifier target equals fixed strip centre, exact reading transform applied; manual pan latches view and manual transform survives later word anchors; explicit follow clears latch/manual source and reapplies strip transform; secure-desktop suspend releases reading lease/pauses magnifier, exit keeps reading suspended and clears target, explicit resume restores strip follow; stop leaves magnifier active. |
| `leases` | PASS | Add-on + built-in highlighter startup takeover; Ticker adds `reading` reason lease with painted strip; disabling add-on provider while Ticker active releases only `object`, built-in remains suppressed with pending restore; stopping Ticker restores built-in Visual Highlight/config; reverse order (Ticker suppresses built-in → add-on provider enabled → Ticker stops) keeps object lease/suppression, then disabling provider restores built-in after leases drain; no GDI+ termination. |
| `privacy` | PASS | IO-level NVDA log with unique `M8SECRET_*` fixture marker: Ticker advanced visual words with zero errors; zero document marker in add-on-origin log lines, probe result JSON, or config. |
| `source-close` | PASS | Closing the source fixture window during Ticker playback caused fail-closed pause with source-change reason (or stop), hid/released the strip, and cleaned all leases/render windows without GDI+ fault/termination or content leaks. |

### Additional notes

- Every M8 scenario passed on the first live run after the pre-live unique-window-class safeguard;
  the font/DPI invalidation cleanup (DeleteDC before DeleteObject rather than selecting NULL) was
  added during final review and covered by `test_tickerWindow`/`test_renderService` automated checks
  and final smoke/static re-verification.
- Manual-only environment items remain release-matrix items per the implementation plan: Word,
  Edge/Chrome, VS Code, Notepad, UIA and Java app variations; 150%/200% DPI and physical
  multi-monitor/negative-coordinate checks; real Input Gestures GUI walkthrough/remapping/third-party
  conflicts; native Czech proofreading; Add-on Store metadata/GUI submission.

## 4. M8-T6 soak result

- **45 s instrumented dry run:** PASS — 3 sessions, 400 visual words, 0 errors, 0 interruptions,
  private memory +0.22 MB, CPU delta ≈2.3 s, clean teardown; verified the fixed CPU timing probe
  and 30 s heartbeat cadence before the final 30-minute run.
- **30-minute (1800 s) C visual soak:** **PASS** — elapsed 1800.6 s, 59 heartbeats (30 s cadence),
  59 Ticker sessions/starts, 16,562 visual word anchors, 59 pauses, 58 resumes, 57 transactional
  C↔A↔C round trips, **2 allowed source/focus interruptions, 0 unexpected errors**; private usage
  127.55 MB → 131.43 MB (+3.88 MB; peak working set 219.39 MB, working set 170.99 MB → 185.62 MB);
  process CPU 2.39 s → 135.86 s total (≈133.5 s over 1800.6 s, ≈7.4% of one core on average,
  including NVDA baseline). All teardown checks passed: stopped cleanly, no outstanding leases, no
  render windows, no GDI+ fault/termination, render thread healthy, built-in suppression cleared,
  fixture kept focus, and no add-on WARNING/ERROR/CRITICAL log entries. Final `-Scenario smoke` and
  `-SkipLive` + bundle build were re-run on the final code after the font/DPI invalidation cleanup.

M8 gate criteria are met on NVDA 2026.3.2 for the automated and live fixture scope above; the
remaining manual application/DPI items are recorded in §3 as release-matrix follow-ups. M9
(B/Document Reader) may proceed on the shared reading foundation.

## 5. Post-M8 correctness fix — constant Ticker scroll velocity (2026-12-26)

Manual testing of Ticker found that the text movement speed changed repeatedly during playback,
depending on word length. Root cause: `TickerClock` gave every word the same fixed duration
(`60000 / wordsPerMinute` ms) while the presenter interpolated across that word's measured pixel
width, so the horizontal velocity was proportional to each word's width and jumped at every word
boundary.

Fix: `TickerClock` now advances at a constant pixel velocity derived from words-per-minute and the
current font's measured average word width (five average characters plus the following space,
measured with the same GDI font/DPI parameters as the render thread). Each word's duration is
proportional to its measured width plus space, so short and long words move at the same speed;
within-word progress remains the fraction of the measured word unit, keeping the renderer layout
contract unchanged. A bounded main-thread `TickerMetrics` cache supplies the clock widths; the
render thread keeps its own bounded native measurement cache for painting. Font, size, DPI, and
rate changes preserve the current word/progress and reconfigure the clock/metering transactionally.
Pause/resume, seek, navigation, snapshot continuation, anchors, and end detection are unchanged.

Updated `tests/test_ticker.py` adds measured-width constant-velocity clock/presenter coverage,
metrics cache/reference-width/fallback coverage, and metric failure fail-closed cleanup; full
automated suite and build verification are re-run for this fix. Design §7.2 and both help pages
describe the constant-velocity timing.

## 6. M10 automated re-verification (2026-12-27)

On installed NVDA 2026.3.3, all seven M8 Ticker scenarios were re-run through
`tools\ticker\run.ps1` and passed (`smoke`, `continue`, `curtain`, `magnifier`, `leases`,
`privacy`, `source-close`). The test-only WinForms fixture now declares DPI awareness before
creating its form for deterministic coordinates at non-100% scaling. The Ticker curtain probe
also now records the frozen word/chunk after the 250 ms Screen Curtain poll suspends the clock
instead of racing it at 240 WPM; the `curtain` check passes on re-run. See
`M10_RELEASE_REPORT.md`.
