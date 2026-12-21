# M7 — Shared reading core + A (Read from Here) report

> **Status:** implementation complete on `feature/assistive_reading`; automated unit/static/release
> verification and bundle build pass. Live NVDA verification, real uninstall/disable, privacy log
> audit with reading content, and the 30-minute A soak remain **pending explicit approval** to
> install test add-ons and restart the live NVDA process (see M7-T8 below).
> **Date:** 2026-12-21. **Basis:** `docs/ASSISTIVE_READING_MODES_DESIGN.md` v0.4,
> `docs/IMPLEMENTATION_PLAN.md` M7, and accepted `docs/M6_READING_REPORT.md`.

## 1. Implemented scope (M7-T1–T7)

| Task | Implementation |
|---|---|
| M7-T1 | `reading/settings.py` frozen validated preferences (schema 1, per-field fallback, fuzz-safe, bounded ranges/colors/fonts, no session persistence); `reading/model.py` enums/state; `reading/controller.py` session state machine (`stopped/starting/playing/paused/switching/suspended`, B reader modes), idempotent start/stop/switch/shutdown, stale-token/session gates, diagnostics with static IDs/counts only; `shared.py` reading config spec and versioned coordinator crash metadata. |
| M7-T2 | `reading/source.py`: selection → caret → validated review resolution; fail-closed protected/password check (`isProtected`, `isPassword`, `State.PROTECTED`, `PASSWORDEDIT`, generic Edit `ES_PASSWORD`); incremental bounded chunk extraction with retained live endpoints; segment-local `moveToCodepointOffset` mapping with client bounds check and returned-text/endpoint validation; `OwnCaretGuard`; follow-mode competing-caret fallback to virtual; public `scrollIntoView` best-effort path; source invalidation generations. |
| M7-T3 | `reading/speech.py`: talk-only availability matrix (`off`/`beeps`/`onDemand`/paused/silence/no synth/missing notifications refused), utterance ownership/token, `CallbackCommand` boundaries plus `RateCommand`, main-thread marshaling for background `synthDoneSpeaking`/`synthChanged`, `synthDoneSpeaking` association, pause/resume/cancel-owned safety, pre-existing global pause token restoration guarded by external-speech epoch, external `pre_speech` synchronous yield, native Shift/Control reconciliation, monotonic boundary filtering, add-on status announcement re-entrancy guard. |
| M7-T4 | `renderService.py`: one lazy add-on render thread with queued immutable snapshots, render-thread-only window creation/update/paint/destroy, reason leases (`object`, `reading`), synchronous acquire listener before window creation, main-thread release dispatch after destroy, **no add-on `gdiPlusTerminate()`**, one capped GDI+ recovery per active interval with safe fault hide, cooperative shutdown; `highlightWindow.py` and vision provider migrated to shared leases; `coordinator.py` suppresses built-in Visual Highlight before the first add-on window, waits for all leases to drain before built-in restore, handles profile-switch deferral, pending restore after provider disable during active reading, versioned crash metadata, and config-reset ordering. |
| M7-T5 | `reading/inPlace.py`: multi-rect deduplicated solid outline snapshots; zero-height fallback via neighbor line spacing or Edit font metrics, otherwise speech continues with one-time limitation; scroll-into-view retry in virtual mode; conditional lease release for granularity `none` and lease error handling; primary-display magnifier follow limitation once; `reading/readingOverlay.py` click-through layered window painted through `renderService`; `magnifier/base.py` reading target override before ordinary/relative mouse sources, manual pan/overview latch, explicit follow/new-session latch reset, stop/shutdown lease cleanup; `magnifier/fullscreen.py` primary geometry query without initializing MagApi. |
| M7-T6 | `__init__.py` static scripts for A toggle (`NVDA+control+shift+r`), pause/resume (`NVDA+control+shift+space`), stop (`NVDA+control+shift+x`), previous/next sentence/paragraph, rate +/−, explicit follow, and return-to-source (optional commands unbound); `event_foreground`/`gainFocus`/`caret`/`documentLoadComplete` forwarding; 250 ms tri-state fail-closed curtain watcher; secure-desktop suspend and exit ordering (clear target before magnifier resume, curtain re-check); idempotent `shutdownForRemoval()` and `installTasks.onUninstall` live teardown before config-only restoration fallback. |
| M7-T7 | `readingSettingsPanel.py` embedded Reading section in the existing single **Visual Tools** category (magnifier section, reading section, Vision pointer, diagnostics); updated category description; color swatch picker/validation; live presentation-safe apply with source-affecting options deferred to next session; localized diagnostics; static speech-unavailable dialog; EN/CS manifest descriptions, POT/PO catalogs (191 entries), and full English/Czech help sections for Read from Here. |

C (Ticker) and B (Document Reader) presenters and gestures remain intentionally unimplemented and
unbound; shared source/settings/session/renderer contracts are in place.

## 2. Automated verification executed

- `python -m unittest discover -s tests`: **245 tests pass**, including new suites:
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
  (`msgfmt --check` catalog check and bundle build; 130,719 bytes at last build).
- Static privacy/forbidden-construct scans pass: no add-on `_` log exceptions/print, no clipboard,
  OCR, input synthesis, network, process hooks, or private `_magnifier` imports in reading code; no
  document/session text fields in reading config schema.

## 3. Remaining M7-T8 live verification (pending approval)

These require staging test add-ons in an isolated NVDA config and starting/stopping the installed
NVDA process, so they are intentionally **not run yet**:

1. Live Read from Here smoke in the WinForms multi-line edit fixture (start, word/sentence outline
   visible, magnifier follow, pause/resume, stop, selection end, finish announcement, no orphan
   windows/timers).
2. Speech matrix on eSpeak/OneCore/SAPI5: Talk/off/beeps/onDemand/silence, pre-existing pause static
   dialog and pause restoration, native Shift/Control, external speech handoff, mid-session
   mode/`synthChanged`, default gesture dispatch and Input Gestures visibility.
3. Renderer/coordinator live matrix: object highlighter + reading leases in both stop orders,
   profile switch/reset/manual re-enable, real built-in highlighter suppression/restoration,
   independent GDI+ fault, real disable/uninstall.
4. Live panel probe (updated `tools/verify/panel_probe` + `check_panel_probe.py`) in English and
   Czech; keyboard section walkthrough and manifest metadata review.
5. Extended log privacy audit with document/application markers during active A, distinguishing
   NVDA core IO speech logging from add-on-origin lines; config marker check.
6. 30-minute A soak plus repeated start/stop/switch-boundary/fault scenarios; CPU/memory/window/timer
   comparison to the v1 baseline.

After approval, update this report with live evidence and any design/doc adjustments before M7 gate
sign-off. C/B milestones remain blocked on the M7 gate.
