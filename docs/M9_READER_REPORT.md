# M9 — B (Document Reader) report

> **Status:** **M9 complete and verified on NVDA 2026.3.2.** Automated unit/static/release
> verification and bundle build pass; the full v1/panel live regression suite (23/23) passes; all M7
> Read from Here functional scenarios (12/12) and M8 Ticker scenarios (7/7) pass again; all nine M9
> Document Reader live scenarios pass; and the 30-minute speech/window soak passes with zero
> unexpected errors and clean teardown. **Date:** 2026-12-22. **Basis:**
> `docs/ASSISTIVE_READING_MODES_DESIGN.md` v0.4, `docs/IMPLEMENTATION_PLAN.md` M9, and accepted
> `docs/M7_READING_REPORT.md` and `docs/M8_TICKER_REPORT.md`.

## 1. Implemented scope (M9-T1–T6)

| Task | Implementation |
|---|---|
| M9-T1 | `reading/model.py` adds immutable `ReaderBlock` (normalized reader offsets plus kind/level/row/column) and `ReaderDocument` (normalized reader text with CRLF/CR→LF mapping to the native edit control, original chunk/word lookup, block navigation, offset location, no text in reprs); `SourceSnapshot` carries optional canonical `blocks` and `structured` while retaining bounded chunks/live endpoints and its text-free repr. `reading/source.py` adds `extractStructureBlocks` and structured snapshot loading from whitelisted `getTextWithFields` fields only: `controlStart`/`controlEnd` roles are degraded to paragraph/heading/listItem/table blocks with levels and table row/column indices, `formatChange`/links/format/embedded objects are ignored, malformed or non-matching field sequences fail back to canonical paragraphs, normalized text is aligned to reader offsets, and `load_snapshot(..., includeStructure=True)` remains bounded and non-mutating. |
| M9-T2 | `reading/readerWindow.py` adds `ReaderWindow`, an ordinary accessible `wx.Frame` with read-only rich-text `wx.TextCtrl` (`TE_MULTILINE \| TE_READONLY \| TE_RICH2`), labelled **Reader text** and **Reading status** fields, and localized transport buttons (**Play/Pause**, **Stop**, **Previous**, **Next**, **Slower**, **Faster**, **Close**); Escape closes through the controller. Reflow/font/colours are validated and applied with `SetStyle` attributes only (automatic non-selection highlight, never selection/caret mutation), automatic auto-scroll uses `ShowPosition`, and static Manual mode disables Play/Pause/Slower/Faster, clears highlight, keeps auto-scroll off, and provides explicit caret publication and paragraph navigation. `ReaderPresenter` handles prepare/stage/commit/open/show_position/clear_highlight/set_reader_mode/apply_settings/manual offset/navigation/close/release, restores source focus only when the reader had focus and the source window is still valid, and cleans all content/window state (explicitly unbinding child/frame event handlers and clearing buttons on destroy to avoid retaining wx/Python wrappers across repeated sessions). `reading/controller.py` still reports status/announcements without pretending progress in Manual. |
| M9-T3 | `reading/controller.py` supports automatic B only when `reader.speechEnabled` and speech is available, using the existing M7 `SpeechEngine`/chunk callbacks; otherwise it opens static Manual with explicit reason (`disabled`, `mode_off`, `mode_beeps`, `mode_on_demand`, `paused`, `silence`, `no_synth`, `unsupported`, ...), no timer/speech/highlight/auto-scroll, and disabled playback/rate controls. Automatic open defers the first utterance until expected reader focus/foreground speech settles, and `reading/speech.py` replaces prior focus announcements under a cancellation-suppression guard so opening B cannot self-pause (`speech_canceled`). Talk/off/beeps/onDemand/silence/pre-pause fall back to Manual; mid-session speech-mode/`synthChanged` loss converts automatic B to Manual at the last acknowledged range; returning to Talk never auto-resumes; explicit Play revalidates availability; external speech pauses without cancelling external speech. B owns no reading render lease and does not suppress built-in Visual Highlight. |
| M9-T4 | Activation `NVDA+control+shift+v` (`script_toggleReadingDocumentReader`; originally `d` before the 2026-12-26 shortcut audit, see `docs/SHORTCUT_AUDIT.md`) starts/stops/switches to B. `reading/controller.py` implements A↔B and C↔B switches in automatic and Manual modes with transactional staging/commit/release, shared return-to-position/follow settings, mapping/speech-unavailable rollback, Manual B→A refusal when Talk is unavailable (B stays open unchanged), source generation invalidation on external source events while B stays open and return/Continue/switch fail closed, own reader-window events ignored, source close handling, and no unexpected caret mutation. Closing B restores source focus only when appropriate; B→A defers A speech until the expected source focus restore settles so it is not misattributed as external speech/cancellation. `coordinator.py` creates `ReaderPresenter` for mode B, and `__init__.py` forwards event objects so reader-owned foreground/focus/caret/document events are filtered. |
| M9-T5 | `readingSettingsPanel.py` adds a **Document Reader** group inside the single shared **Reading** section (speech enabled, auto-scroll, font family/size, foreground/background/highlight colours with `#RRGGBB` validation) and presentation-safe live apply; `addon/doc/en/readme.html`, `addon/doc/cs/readme.html`, `addon/locale/nvda.pot`, `addon/locale/cs/LC_MESSAGES/nvda.po`, `addon/manifest.ini`, and `addon/locale/cs/manifest.ini` cover Document Reader commands, title/buttons/status/manual behavior, settings/help, and English/Czech metadata. Input Gestures exposes the localized command through the script description/category. |
| M9-T6 | Added `tests/test_reader.py` (wx-stub reader window/presenter accessibility, labels, read-only/rich text, non-selection styling, auto-scroll, Manual mode disablement, caret publication/block navigation, live settings, button actions/Escape/close, focus restore and validation/cleanup) and expanded `tests/test_reading_core.py` (structured field whitelisting/heading/list/table degradation/malformed fallback, ReaderDocument normalization/mapping/navigation, B automatic/manual/fallback/speech callbacks/events/external speech/synth change/Continue/return/close/suspend/switch/rollback/settings tests, cancellation-replacement regression). Extended `tools/verify/panel_probe`/`check_panel_probe` for Document Reader controls/labels/ranges, updated `tests/test_release.py`, and added `tools/reader/` isolated live harness (`run.ps1`, `check_result.py`, `text_fixture.ps1`) plus `vtReaderM9Probe` scenarios (`auto`, `manual`, `fallback`, `events`, `switch`, `manual-switch`, `magnifier`, `source-close`, `privacy`, `soak`). |

## 2. Automated verification executed

- `python -m unittest discover -s tests`: **317 tests pass** across all suites, including:
  - `tests/test_reader.py` — reader prepare/window accessibility and labelled buttons, Manual mode
    disabled playback/rate/highlight/auto-scroll, automatic non-selection highlight styling and
    auto-scroll, mode fallback preserving acknowledged range, manual caret publication and block
    navigation, live font/colour/auto-scroll settings, button/Escape/close actions and ownership,
    release clearing content and restoring focus only when the reader had focus, static validation
    and controller-declined close fallback.
  - `tests/test_reading_core.py` — structured snapshot field whitelisting (heading level, list item
    level, table row/column and malformed-field fallback), `ReaderDocument` normalization and
    mapping/navigation, B automatic/Manual/fallback/speech boundary/completion/external speech/
    mode and synth-change fallback/Continue/return/close/suspend/switch/rollback/live settings, plus
    all prior M7/M8 tests and the prior-announcement cancellation regression.
  - `tests/test_release.py` (and other existing suites) — gesture binding for
    `NVDA+control+shift+v` (initially `d`, updated by the 2026-12-26 shortcut audit), single Visual
    Tools category, privacy/no content logging or persistence checks, forbidden-construct scan,
    documentation and EN/CS catalog coverage, and manifest descriptions.
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1 -SkipLive`: **PASS**
  (unit/static/release tests + py_compile; 2/2).
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0`: **PASS**
  (`msgfmt --check` catalog check and bundle build; **170,515 bytes**).
- Static privacy/forbidden-construct scans pass: no add-on `log.exception`/`print`, clipboard,
  OCR, input synthesis, network, process hooks, or private `_magnifier` imports in reading code;
  no document/session text fields in reading config schema; snapshot/reader reprs omit document
  text and live objects; the reader ignores links/format/embedded objects and never activates
  content.

## 3. Live NVDA verification executed (NVDA 2026.3.2)

### Full v1 regression and panel suite

`powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1` → **23/23 PASS**
(unit/static/release, py_compile, live logaudit, M1 start/relative/filter/250/off/fuzz/idle/curtain,
M3 suppress/off/rules/contexts/follow/none, lifecycle restart/stale-repair, uninstall-check,
magnifier-conflict, and `panel-probe-en` / `panel-probe-cs` including the new Document Reader
controls, localized choices/labels/ranges and updated manifest/panel metadata). Per-step log:
`%TEMP%\opencode\m9-verify-live.log`.

### M7 Read from Here and M8 Ticker regressions

- `tools/reading/run.ps1`: **12/12 PASS** (`smoke`, `finish`, `follow-caret`, `protected`,
  `speech-unavailable`, `curtain`, `magnifier`, `leases`, `privacy`, `espeak`, `sapi5`,
  `speech-events`).
- `tools/ticker/run.ps1`: **7/7 PASS** (`smoke`, `continue`, `curtain`, `magnifier`, `leases`,
  `privacy`, `source-close`).

### M9 Document Reader scenarios (`tools/reader/run.ps1`)

All executed in isolated NVDA configurations on the WinForms text fixture (multi-paragraph
Unicode/Czech/combining-mark/bullet/wrapped-line text) with no add-on WARNING/ERROR/CRITICAL log
entries except the privacy scenario's documented positive control:

| Scenario | Result | Evidence highlights |
|---|---|---|
| `auto` | PASS | B automatic opens without self-pause; accessible title/status **Automatic**, reader text/status names, non-trivial read-only rich text focused, all seven labelled buttons enabled; no reading render lease and no built-in suppression; automatic non-selection highlight styled without changing selection/insertion point; auto-scroll changes the view; pause freezes acknowledged word/highlight and keeps reader open; resume advances boundaries; structured snapshot flag/blocks are canonical paragraph fallback over the live fixture; stop clears mode/windows/leases with fixture focus restored, render thread healthy and no GDI+ termination/errors. |
| `manual` | PASS | Speech disabled opens static **Manual** with reason `disabled`, Play/Slower/Faster disabled, Stop/Previous/Next/Close enabled, reader text focused, no highlight/reading lease/speech ownership, and speech mode unchanged; Next paragraph moves the caret and shares the acknowledged position without boundaries or auto-progress; explicit caret movement publishes position while staying paused; closing through the real frame stops cleanly, destroys the window, restores source focus and leaves no leases. |
| `fallback` | PASS | Talk `off`/`beeps`/`onDemand` and pre-existing global pause each open Manual with distinct speech reason/status, preserve speech mode, and do not claim pause ownership; mid-session speech-mode loss converts automatic B to Manual (window/status remain, Play disabled, highlight cleared, reason `speech_unavailable`/`mode_off`); returning to Talk does not auto-resume or create new boundaries and refuses Play; clean stop with zero errors. |
| `events` | PASS | OneCore: native pause/resume changes B state while keeping reader open; native cancel pauses with `speech_canceled` and explicit Play restarts; external `speech.speak` pauses B with `external_speech` without canceling the external announcement, explicit Play continues; mid-session `setSynth("espeak")` converts B to Manual and restores/keeps Manual after returning to OneCore; clean stop. |
| `switch` | PASS | B automatic → C → B automatic → A → B automatic round trips close/reopen reader/windows and shared position correctly; A→B opens automatic with reader focus; B→A closes reader and starts A speech after expected source focus restore; stop restores fixture focus, leaves no leases, speech mode Talk, no errors. |
| `manual-switch` | PASS | Manual B opens focused, Next moves shared position, manual B→C closes reader and starts Ticker; C→manual B reopens Manual status; manual B→A with Talk off is refused while keeping B open/window shown/no error; after Talk restore manual B→A closes reader and starts A from explicit reader position; 3 switches, clean stop. |
| `magnifier` | PASS | With add-on magnifier and both highlighter providers active/suppressed, B opens without a reading lease, keeps the object lease, and reader text stays focused; magnifier zoom in/out and pan work while B is open; disabling the object provider releases only `object` and restores built-in Visual Highlight with B still open; re-enabling adds only the object lease/suppression while B holds no reading lease; stopping B leaves magnifier active, object suppression/lease intact and filters cleared, with no GDI+ termination/fault. |
| `source-close` | PASS | Closing the source fixture during open B leaves the reader window open and usable for its snapshot while invalidating the source generation; Return fails closed with the generic unavailable announcement; subsequent stop cleans reader window/leases with no GDI+ fault or errors. |
| `privacy` | PASS | Verbose IO-level NVDA log with unique `M9SECRET_*` fixture marker: reader spoke 4 boundaries across 18 chunks with zero errors; zero marker occurrences in add-on-origin log lines, probe result JSON, or config (positive control in NVDA core speech logging only). |

### Live findings fixed during verification

- **B automatic self-pause on open:** first live run opened B and immediately paused with
  `pausedReason/errorId = speech_canceled` because the reader's own focus announcement arrived
  after the first reading utterance. Automatic B now stages/opens the reader, schedules the first
  utterance after expected focus/foreground events settle (50 ms guard), and `SpeechEngine`
  cancels any prior announcement under a suppression guard before queuing its owned utterance.
  Regression coverage was added to `tests/test_reading_core.py`.
- **B→A focus-restore cancellation/external speech:** closing a focused reader during B→A restore
  focus to the source, whose asynchronous NVDA announcement could cancel/pause the newly started A
  utterance. B→A now defers A speech start until after the old reader is released and focus is
  restored, matching automatic B start; `switch` and `manual-switch` pass.
- **B→A mapping source:** word mapping for the new A source was resolving through the old reader
  source; `_showChunkOn` now takes the newly prepared source explicitly.
- **Harness cleanup:** after the pre-paused Manual fallback check, OneCore can raise
  `AUDCLNT_E_NOT_STOPPED` on `pauseSpeech(False)` when no utterance is active; the probe now
  catches that and clears NVDA pause state via `cancelSpeech()` before the next phase (test-only
  fix; add-on pause ownership remained correct and unmodified).

### Additional notes

- Manual-only environment items remain release-matrix items per the implementation plan: real
  Word/UIA/Edge/Chrome/VS Code/Java structured-document applications (live fixture verifies
  paragraph fallback and controls; structured heading/list/table/malformed-field extraction is
  covered by unit tests), 150%/200% DPI and physical multi-monitor/negative-coordinate checks,
  real Input Gestures GUI remapping/third-party conflict walkthrough, native Czech proofreading,
  and Add-on Store metadata/GUI submission.

## 4. M9-T6 soak result

- **Instrumented dry runs:** PASS — confirmed the corrected alternating Automatic/Manual session
  and bounded B↔C↔B switch cadence (90 s: 5 sessions/1 manual/1 switch; 360 s: 19 sessions/4
  manual/6 switches) with zero errors and teardown checks passing before the final soak.
- **30-minute (1800 s) B speech/window soak:** **PASS** — elapsed 1800.7 s, 59 heartbeats (30 s
  cadence), **92 sessions** (69 Automatic, **23 Manual**), **69 pauses / 69 resumes**, **30
  transactional B↔C↔B switches**, 2,662 speech word boundaries, **0 errors, 0 interruptions**;
  private usage 128.33 MB → 171.94 MB (+43.61 MB, peak working set 224.09 MB; below the 50 MB
  soak guard), working set 171.25 MB → 223.64 MB; process CPU 2.47 s → 295.16 s total (≈292.7 s
  over 1800.7 s, ≈16.3% of one core on average, including NVDA baseline). All teardown checks
  passed: stopped cleanly, no outstanding leases/reading leases, no reader windows, no GDI+
  fault/termination, render thread healthy, built-in suppression cleared, fixture focus restored,
  speech mode Talk restored, **0 live `ReaderWindow` Python objects** after GC (2 top-level NVDA
  windows), and no add-on WARNING/ERROR/CRITICAL log entries. Full probe output:
  `%TEMP%\opencode\m9-soak-1800-final.log`.

M9 gate criteria are met on NVDA 2026.3.2 for the automated and live fixture scope above; the
remaining manual application/DPI items are recorded in §3 as release-matrix follow-ups.

## 5. M10 automated re-verification (2026-12-27)

On installed NVDA 2026.3.3, all nine M9 Document Reader scenarios were re-run through
`tools\reader\run.ps1` and passed (`auto`, `manual`, `fallback`, `events`, `switch`,
`manual-switch`, `magnifier`, `source-close`, `privacy`). The test-only WinForms fixture now
declares DPI awareness before creating its form for deterministic coordinates at non-100%
scaling; see `M10_RELEASE_REPORT.md`.
