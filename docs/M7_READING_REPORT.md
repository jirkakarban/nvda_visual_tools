# M7 — Shared reading core + A (Read from Here) report

> **Status:** **M7 complete and verified on NVDA 2026.3.2.** Automated unit/static/release
> verification and bundle build pass; the full v1 live regression suite (23/23) passes; all M7
> Read from Here scenarios pass (smoke, selection finish, follow-caret, protected refusal,
> speech-unavailable dialog modes/pause restoration, curtain/fail-closed suspend, magnifier
> follow/latch/secure desktop, conditional render leases in both stop orders, live privacy audit,
> eSpeak/SAPI5 synth smoke, and native/external/mode/synth speech events); and the 30-minute A
> soak passes with zero errors, zero interruptions, and clean teardown. All 12 functional M7
> scenarios and the 23-step regression suite were rerun after the final live fixes.
> **Date:** 2026-12-21. **Basis:** `docs/ASSISTIVE_READING_MODES_DESIGN.md` v0.4,
> `docs/IMPLEMENTATION_PLAN.md` M7, and accepted `docs/M6_READING_REPORT.md`.

## 1. Implemented scope (M7-T1–T7)

| Task | Implementation |
|---|---|
| M7-T1 | `reading/settings.py` frozen validated preferences (schema 1, per-field fallback, fuzz-safe, bounded ranges/colors/fonts, no session persistence); `reading/model.py` enums/state; `reading/controller.py` session state machine (`stopped/starting/playing/paused/switching/suspended`, B reader modes), idempotent start/stop/switch/shutdown, stale-token/session gates, diagnostics with static IDs/counts only; `shared.py` reading config spec and versioned coordinator crash metadata. |
| M7-T2 | `reading/source.py`: selection → caret → validated review resolution; fail-closed protected/password check (`isProtected`, `isPassword`, `State.PROTECTED`, `PASSWORDEDIT`, generic Edit `ES_PASSWORD`); incremental bounded chunk extraction with retained live endpoints; segment-local `moveToCodepointOffset` mapping with client bounds check and returned-text/endpoint validation; `OwnCaretGuard`; follow-mode competing-caret fallback to virtual; public `scrollIntoView` best-effort path; source invalidation generations. |
| M7-T3 | `reading/speech.py`: talk-only availability matrix (`off`/`beeps`/`onDemand`/paused/silence/no synth/missing notifications refused), utterance ownership/token, `CallbackCommand` boundaries plus end-completion `CallbackCommand` and `RateCommand`, main-thread marshaling for background `synthChanged`, pause/resume/cancel-owned safety, pre-existing global pause token restoration guarded by external-speech epoch and modal-dialog guard, external `pre_speech` synchronous yield, native Shift/Control reconciliation, monotonic boundary filtering, add-on status announcement re-entrancy guard. Chunk completion uses the end callback rather than `synthDoneSpeaking` because the public done notification carries no utterance identifier (see live finding 4). |
| M7-T4 | `renderService.py`: one lazy add-on render thread with queued immutable snapshots, render-thread-only window creation/update/paint/destroy, reason leases (`object`, `reading`), synchronous acquire listener before window creation, main-thread release dispatch after destroy, **no add-on `gdiPlusTerminate()`**, one capped GDI+ recovery per active interval with safe fault hide, cooperative shutdown; `highlightWindow.py` and vision provider migrated to shared leases; `coordinator.py` suppresses built-in Visual Highlight before the first add-on window, waits for all leases to drain before built-in restore, handles profile-switch deferral, pending restore after provider disable during active reading, versioned crash metadata, and config-reset ordering. |
| M7-T5 | `reading/inPlace.py`: multi-rect deduplicated solid outline snapshots; zero-height fallback via neighbor line spacing or Edit font metrics, otherwise speech continues with one-time limitation; scroll-into-view retry in virtual mode; conditional lease release for granularity `none` and lease error handling; primary-display magnifier follow limitation once; `reading/readingOverlay.py` click-through layered window painted through `renderService`; `magnifier/base.py` reading target override before ordinary/relative mouse sources, manual pan/overview latch, explicit follow/new-session latch reset, stop/shutdown lease cleanup; `magnifier/fullscreen.py` primary geometry query without initializing MagApi. |
| M7-T6 | `__init__.py` static scripts for A toggle (`NVDA+control+shift+h`, originally M7 `NVDA+control+shift+r` before the 2026-12-26 shortcut audit), pause/resume (`NVDA+control+shift+enter`, originally `NVDA+control+shift+space`), stop (`NVDA+control+shift+x`), previous/next sentence/paragraph, rate +/−, explicit follow, and return-to-source (optional commands unbound); `event_foreground`/`gainFocus`/`caret`/`documentLoadComplete` forwarding; 250 ms tri-state fail-closed curtain watcher; secure-desktop suspend and exit ordering (clear target before magnifier resume, curtain re-check); idempotent `shutdownForRemoval()` and `installTasks.onUninstall` live teardown before config-only restoration fallback. |
| M7-T7 | `readingSettingsPanel.py` embedded Reading section in the existing single **Visual Tools** category (magnifier section, reading section, Vision pointer, diagnostics); updated category description; color swatch picker/validation; live presentation-safe apply with source-affecting options deferred to next session; localized diagnostics; static speech-unavailable dialog; EN/CS manifest descriptions, POT/PO catalogs (191 entries), and full English/Czech help sections for Read from Here. |

C (Ticker) and B (Document Reader) presenters and gestures remain intentionally unimplemented and
unbound; shared source/settings/session/renderer contracts are in place.

## 2. Automated verification executed

- `python -m unittest discover -s tests`: **247 tests pass**, including new suites:
  - `tests/test_reading_core.py` — settings fuzzing, protected checks (`ES_PASSWORD`/`isPassword`),
    start-position/review fallback, mapping rollback, own-caret guard, speech availability/ownership,
    external handoff, pause token restoration, owned-pause resume, boundary filtering, background
    notification marshaling, controller transitions/events/curtain fail-closed/profile-reset/settings
    scope/shutdown.
  - `tests/test_renderService.py` — real Win32 message-loop render thread, render-thread-only
    create/update/show/destroy, reason lease isolation, shutdown cleanup, no GDI+ termination,
    capped GDI+ recovery/fail-closed behavior, unavailable GDI+ refusal.
  - `tests/test_reading_presenter.py` — zero-height neighbor/font fallback/dedup, virtual scroll
    retry, lazy lease release on granularity `none`, secondary-display limitation once, follow
    latch command, lease error cleanup.
  - `tests/test_readingOverlay.py` — transparent key nudge, bounds clipping/margin mapping, paint
    draw sequence, WM_PAINT topmost and WM_DISPLAYCHANGE relocation.
  - Extended coordinator/magnifier/highlighter/release/installTasks suites for reading leases,
    provider stop both orders, profile deferral, magnifier reading override/latch/primary-only target,
    no-provider GDI+ termination, live teardown before uninstall config restore, single
    category/gesture/catalog/docs/manifest/privacy checks.
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive`: **PASS**
  (unit/static/release tests + py_compile).
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0`: **PASS**
  (`msgfmt --check` catalog check and bundle build; 131,179 bytes at last build).
- Static privacy/forbidden-construct scans pass: no add-on `_` log exceptions/print, no clipboard,
  OCR, input synthesis, network, process hooks, or private `_magnifier` imports in reading code; no
  document/session text fields in reading config schema.

## 3. Live NVDA verification executed (NVDA 2026.3.2)

### Full v1 regression and panel suite

`powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1` → **23/23 PASS**
(unit/static/release, py_compile, live logaudit, M1 start/relative/filter/250/off/fuzz/idle/curtain,
M3 suppress/off/rules/contexts/follow/none, lifecycle restart/stale-repair, uninstall-check,
magnifier-conflict, and `panel-probe-en` / `panel-probe-cs` with the embedded Reading section and
localized diagnostics).

### M7 Read from Here scenarios (`tools/reading/run.ps1`)

All executed in isolated NVDA configurations on the WinForms multi-line edit fixture with OneCore
speech unless noted; no add-on WARNING/ERROR/CRITICAL log entries:

| Scenario | Result | Evidence highlights |
|---|---|---|
| `smoke` | PASS | Direct controller start → playing; outline lease active with non-empty rects on the render thread; pause freezes speech/highlight; resume advances; next/previous sentence; rate +/−; explicit follow; return-to-source keeps playing (two own caret events absorbed); stop releases presenter/source/lease with no outstanding leases and no GDI+ termination. |
| `finish` | PASS | Non-collapsed selection source starts at selection and stops at its end without error; one chunk/4 word boundaries; source/presenter/lease cleaned up; application selection unchanged (virtual reading). |
| `follow-caret` | PASS | `sourceCaretMode=follow`: reading advanced multiple chunks while staying playing with no errors/suspensions; follow fallback flag remained clear. |
| `protected` | PASS | WinForms `UseSystemPasswordChar` password edit refused before presentation with generic unavailable message, `errorId=protected`, no source/presenter/lease, speech mode untouched. |
| `speech-unavailable` | PASS | `off`, `beeps`, `onDemand` each showed the static localized dialog, kept the speech mode, left session stopped with `speech_unavailable`, no source/lease; pre-existing pause showed the dialog, restored `isPaused=true` after dismissal, and kept Talk mode. |
| `curtain` | PASS | Simulated curtain activation suspended within watcher bound, released presenter/lease and cleared built-in suppression; no automatic resume; explicit resume recreated presenter/lease; simulated curtain query exception failed closed and suspended; stop cleaned up. |
| `magnifier` | PASS | Add-on magnifier active: reading source-rect transform applied (verified exact geometry), manual pan latched across later spoken words, explicit follow cleared latch/manual source and reapplied reading transform; secure-desktop suspend released reading lease and paused magnifier, exit kept reading suspended/cleared target/resumed magnifier, explicit resume restored reading follow; stop left magnifier active. |
| `leases` | PASS | Add-on + built-in highlighter startup takeover; reading added second reason; disabling add-on highlighter while reading active released only object lease while built-in remained suppressed with pending restore; stopping reading restored built-in Visual Highlight/config; reverse order (reading suppresses built-in → enable add-on provider → stop reading) kept object lease and suppression, then disabling provider restored built-in after all leases drained; no add-on GDI+ termination. |
| `privacy` | PASS | IO-level NVDA log on fixture with unique document marker: 4 boundaries read; zero document markers in add-on-origin log lines, probe JSON, or config; NVDA core logged the spoken marker (positive control). |
| `espeak` | PASS | eSpeak NG active: reading starts, advances through multiple chunks with end-callback completion and word boundaries, no errors, clean stop. |
| `sapi5` | PASS | SAPI 5 active: reading starts, advances through multiple chunks with callbacks, no errors, clean stop. |
| `speech-events` | PASS | OneCore: native `pauseSpeech` pauses/auto-resumes via `post_speechPaused`; native `cancelSpeech` pauses with `speech_canceled` and explicit resume restarts current word; external `speech.speak` yields ownership, pauses `external_speech`, and explicit resume continues; mid-session `SpeechMode.off` pauses with `speech_unavailable`/`mode_off` and resume after Talk revalidates; `setSynth("espeak")` pauses with `synth_changed` and resume after restoring OneCore succeeds; clean stop. |

### Live findings fixed during verification

1. **Immutable snapshot update:** `RenderLease.update` assumed an iterable snapshot and rejected the
   frozen `ReadingSnapshot` object (`TypeError`). Updated to pass frozen snapshot objects through
   unchanged while tuples/lists remain normalized; added regression test.
2. **Own-caret guard on real Edit controls:** one `TextInfo.updateCaret()` call emitted two
   caret/selection events on the WinForms edit, so the single-event guard paused on
   return-to-source. Changed `OwnCaretGuard` to a bounded expectation window accepting all own
   caret events within 0.25 s; unit tests and live smoke now pass.
3. **Paused-state dialog restoration:** the real NVDA MessageDialog's own speech canceled the
   pre-existing pause and emitted external-looking `pre_speech`/`speechCanceled` notifications.
   Added `SpeechEngine.runModalDialog` to bracket the static dialog so its own UI speech/cancel is
   not treated as external ownership, and restored the captured pause after dismissal; verified
   live for `off`/`beeps`/`onDemand` and pre-paused Talk.
4. **Stale synthDoneSpeaking completion:** during the first long soak, OneCore's
   `synthDoneSpeaking` from the previous utterance could arrive after the next chunk started and
   prematurely complete it; once this race occurred, all subsequent word boundary callbacks were
   stale-token and ignored while chunks still advanced via synthDoneSpeaking (boundaries froze at
   627 around 275 s). Chunk completion now uses only the end `CallbackCommand` index path; the
   `synthDoneSpeaking` notification capability remains part of availability checking but it never
   completes an utterance. Added a regression test proving a stale done cannot complete the next
   chunk; a 330 s soak then continued producing word boundaries past the former 275 s failure point.

### Additional live coverage

- `tools/verify/panel_probe` now records/checks the embedded Reading section controls, localized
  choices, ranges, diagnostics name/label, and updated panel description in both English and Czech;
  both live panel probes pass.
- M6-T3/M6-T6 already verified OneCore/SAPI5/eSpeak callback behavior, native Shift/Control and
  external handoff semantics, and default gesture collisions/dispatch; M7 unit tests cover the
  controller reconciliation paths for those public signals, and live `smoke`/`speech-events`/
  `espeak`/`sapi5` verify the integrated session behavior across all three output synths.
- Manual-only application/DPI matrix items (Word, Edge/Chrome, VS Code, UIA/Java app variations,
  150/200% DPI, physical multi-monitor/negative coordinates, real Input Gestures UI walkthrough)
  remain manual release-matrix items per the implementation plan; the live WinForms Edit fixture,
  panel probes, and generated-display/magnifier checks cover the automated portion.

## 4. M7-T8 soak result

- **45 s dry run:** PASS — 3 sessions, 107 boundaries, 25 chunks, 0 errors, +1.96 MB private
  usage, clean teardown.
- **330 s regression soak:** PASS — 21 sessions, 777 word boundaries, 182 chunks, 0 errors,
  0 interruptions, +1.08 MB private usage, clean cleanup/renderer/lease checks (confirmed the
  stale-done completion fix past the former 275 s failure point).
- **30-minute (1800 s) A soak:** **PASS** — elapsed 1801.1 s, 58 heartbeats, 114 sessions/starts,
  1023 chunks, 4436 word boundaries, **0 errors, 0 interruptions**; private usage 126.35 MB →
  129.50 MB (+3.15 MB, peak 129.57 MB), working set 170.66 MB → 180.09 MB; all teardown checks
  passed (stopped cleanly, no leases, no render windows, no GDI+ fault/termination, render thread
  healthy, built-in suppression cleared, no add-on WARNING/ERROR/CRITICAL log entries).

M7 gate criteria are met on NVDA 2026.3.2 for the automated and live fixture scope above; the
remaining manual application/DPI items are recorded in §3 as release-matrix follow-ups. C/B
milestones may proceed on the verified shared reading foundation.

> **Shortcut update (2026-12-26):** after the collision audit in `docs/SHORTCUT_AUDIT.md`, the
> default reading gestures were changed before release from `NVDA+control+shift+r/t/d/space/x` to
> `NVDA+control+shift+h/b/v/enter/x`. M7 live runs above were executed with the original
> R/Space/X defaults; the M7 features and tests were updated to the final H/Enter/X gestures.

## 5. Post-M7 web-page repair (2026-12-26)

A manual Firefox test found that when NVDA's browse-mode virtual buffer for an already-focused
page was not prepared (NVDA starts while Firefox is focused; upstream NVDA #5758), the raw document
TextInfo exposes only the object-replacement character U+FFFC. The source accepted that placeholder
as usable text, so Read from Here could start with no words, no outline lease, and no log entry.

Fix: `reading/source.py` adds `hasReadableText()` and applies it to `_hasUsableText()` and
`next_chunk()`, so placeholder/zero-width-only ranges are skipped and a session with no readable
text is refused with the existing generic unavailable announcement instead of silently starting.
`__init__.py` logs one privacy-safe INFO line per reading command (`result`, `mode`, `state`,
`errorId`, `pausedReason`, `speechReason`) so future logs show command delivery and failure
reasons. Help pages document the Firefox browse-buffer prerequisite (refocus or reload the page
once after starting NVDA on an already-focused page). `tests/test_reading_core.py` covers
placeholder-only rejection.

## 6. M10 automated re-verification (2026-12-27)

On installed NVDA 2026.3.3, all 12 functional M7 Read from Here scenarios were re-run through
`tools\reading\run.ps1` and passed: `smoke`, `finish`, `follow-caret`, `protected`,
`speech-unavailable`, `curtain`, `magnifier`, `leases`, `privacy`, `espeak`, `sapi5`, and
`speech-events`. The `magnifier` scenario passed with the current add-on and exercised the real
reading-target transform, manual-pan latch, explicit follow, secure-desktop suspension, and
clean teardown.

The test-only WinForms fixture now calls `SetProcessDPIAware()` before creating its form. Without
this, at 125% display scaling the PowerShell process reported virtualized coordinates while
NVDA's `EditTextInfo` point queries and outline rectangles were physical, causing the fixture's
`boundingRects` call to raise `LookupError` (`Point with client coordinates x=-1, y=-1 ...`) even
though production reading code was correct. The same DPI-awareness fix was applied to the
other live WinForms fixtures and `tools\m3\run.ps1`; see `M10_RELEASE_REPORT.md`.
