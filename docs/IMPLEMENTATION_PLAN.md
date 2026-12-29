# NVDA Visual Tools — Implementation Plan

> Basis: `DESIGN.md` **v0.16** (D1–D7 resolved, D1 = Option A public-API magnifier) and
> `ASSISTIVE_READING_MODES_DESIGN.md` **v0.4** (post-v1 reading integration, feasibility, settings
> review, and M6 compatibility findings).
> This plan turns the designs into ordered, verifiable work packages. Task IDs (`M1-T3` etc.) are
> stable and should appear in commit messages. Milestone gates match DESIGN §15; M0 exit criteria
> match DESIGN §13 and the `M0_REPORT.md` template.
>
> **Hard gate: no v1 feature code before M0 passes, and no reading feature code before M6 passes.**
> Installing a spike into live NVDA and restarting NVDA requires **explicit user confirmation first.**

## 0. Ground rules (apply to every task)

From DESIGN guardrails (§4) and §17 — non-negotiable:

1. No `_magnifier` import anywhere; refactor-prone public imports isolated in `nvdaCompat.py`
   with a pinned-version comment.
2. All built-in suppression goes through `coordinator.py` only; never persist a disabled built-in
   feature (save guard from M1 onward).
3. Every magnifier gesture is routed (add-on handler when active, public delegation when not).
4. Every setting validated on load; invalid → defaults + one warning, never a startup exception.
5. Security rules (§17): no `eval`/`exec`/`pickle` on external data, no subprocess/network/hooks/
   input synthesis, click-through overlays, secure-desktop pause, system DLLs only.
6. Every user-visible string written translatable from the first commit of the feature
   (`addonHandler.initTranslation()`, `pgettext` contexts, translator comments; §9.2). English is
   source; Czech entries added to `locale/cs/LC_MESSAGES/nvda.po` in the same task.
7. One commit per task (or small coherent group), message prefixed with the task ID.
8. Reading text is ephemeral untrusted data: refuse password/protected sources before extraction;
   main-thread `textInfos` only, bounded extraction, no clipboard/files/network/content logs, no
   auto-resume, and no active session data in config.
9. Reading gestures use only statically defined, remappable NVDA+Control+Shift defaults; no global
   plain keys or Alt defaults, and no deliberate shadowing of NVDA Say All/OCR/review/magnifier commands.

## 1. Working environment and conventions

| Item | Value |
|---|---|
| Repo | repository root (git; `git` is on PATH) |
| Commit identity | configured in Git (`git config user.name` / `user.email`) |
| Test target | NVDA 2026.3.2 installed, `C:\Program Files\NVDA`; portable 2026.1/2026.2/2026.3.2 integration-tested 2026-12-14; manifest lastTestedNVDAVersion = 2026.3.2 |
| Dev install loop | copy repo add-on dirs → `%APPDATA%\nvda\addons\nvdaVisualTools`, restart NVDA |
| Log evidence | `%APPDATA%\nvda\nvda.log` (enable debug logging for probes) |
| NVDA source reference | `release-2026.3.2` tag for post-review compatibility checks; historical M0/M5 reviews used `release-2026.3.1` |
| Catalog compile | `msgfmt` from NVDA (`miscDeps\tools`) or GNU gettext on PATH; `tools\update-translations.ps1` refreshes the POT/PO |
| Unit tests | `tests/` at repo root (never bundled), plain Python 3.13 + stubs for NVDA modules; pure-logic modules only |
| Bundle contents | `manifest.ini`, `globalPlugins/`, `visionEnhancementProviders/`, `installTasks.py`, `locale/` (compiled `.mo` + cs manifest), `doc/` — nothing else |

Sizes: **S** ≈ one focused session, **M** ≈ a few sessions, **L** ≈ a milestone-scale effort.
Sizes are relative effort, not calendar estimates.

## 2. Dependency overview

```text
v1: M0 spike ──gate──► M1 magnifier ──► M2 hardening ──► M3 highlighter ──► M4 coordinator+UI ──► M5 release
                                                                                                  │
                                                                                     freeze v1 baseline
                                                                                                  │
post-v1:                                             M6 reading spike ──gate──► M7 core + A ──► M8 C ──► M9 B ──► M10 release

Cross-cutting (every milestone): localization (DESIGN §9.2), security/privacy (§17), unit tests,
UPSTREAM.md upkeep. Reading M7–M10 also regression-test the v1 magnifier/highlighter/coordinator.
```

M2 may overlap M3 start for independent tasks, but the M2 security audit and soak must complete
before M5. M4 depends on both M1 and M3 being feature-complete. M6 starts on a frozen v1 baseline;
M8 and M9 reuse the M7 session/source/speech/renderer infrastructure rather than creating parallel
reading implementations.

## 3. M0 — Compatibility spike (throwaway)

**Entry:** user confirms installation into live NVDA. **Exit:** every `M0_REPORT.md` criterion
#1–17 marked pass with evidence, or design updated + re-approved. Nothing here ships.

| ID | Task | Size | Verifies / produces |
|---|---|---|---|
| M0-T1 | Spike scaffold: minimal `globalPlugins/nvdaVisualTools/__init__.py` (`GlobalPlugin` init/terminate, one script) + no-op `visionEnhancementProviders/nvdaVisualToolsHighlighter.py` + minimal manifest. Install, restart, confirm clean load/terminate in log | S | criteria #1–3 |
| M0-T2 | Import probe: import every symbol in the §13 import list; record exact exceptions and any deprecation warnings (esp. `winGDI`). Confirm no `_magnifier` import needed | S | import table, #13 |
| M0-T3 | Suppression probe: config-only suppression of built-in magnifier at plugin init (before `_magnifier.initialize()`); same for `NVDAHighlighter` via `vision.handler`; restore on disable; save-guard check that disabled built-in state never persists | M | #4–7, #10 |
| M0-T4 | Gesture probe: `NVDA+shift+w` shadowing wins over `globalCommands`; delegation via `globalCommands.commands.script_toggleMagnifier(gesture)` when off; compare dynamic `removeGestureBinding` alternative; pick the delegation mechanism for M1 | M | #8–9, gesture table |
| M0-T5 | Highlighter swap probe: terminate-before-start ordering (GDI+ single token); forced provider `__init__` failure → built-in stays active, announced once; profile switch with provider active | M | #14–16 |
| M0-T6 | Config round-trip probe: nested `[[[rules]]]` vs `rulesJson` through save/load **and profile switch**; add-on root section round-trip. **Decision: primary rules storage** (§6.6) | M | config checks table |
| M0-T7 | Rendering spike: magenta color key + `SmoothingModeNone` (ctypes prototype), black/light/dark outlines at 100/150/200% DPI; measure pen-width scaling. **Decisions: width/margin semantics (§6.4), D7 confirm or per-pixel-alpha fallback** | L | #17, rendering table |
| M0-T8 | Windows Magnifier detection probe at off/100%/200%: process check, `MagUIClass` window check, transform probe; record each layer's result | S | detection table |
| M0-T9 | Uninstall/disable probe: built-in features usable afterwards; 10-minute soak with spike enabled (no crash/traceback/recovery loop) | M | #11–12 |
| M0-T10 | Fill `M0_REPORT.md` with evidence; update DESIGN where assumptions failed; commit; sign-off | S | gate to M1 |

**M0 decision outputs (record in report + DESIGN):** rules storage form; delegation mechanism;
D7 rendering path; width/margin DPI semantics; any import that needs a fallback.

**M0 RESULT (executed on NVDA 2026.3.1, report: `M0_REPORT.md`):**

- Rules storage: **nested `[[[rules]]]` sections** (survived save + restart); `rulesJson` fallback not needed.
- Delegation: **public `globalCommands.commands.script_toggleMagnifier(gesture)`** (verified).
- D7: **color-key + `SmoothingModeNone`** confirmed at 100% DPI (zero fringe); 150/200% remains a manual item.
- Width/margin: **DPI-scaled** physical pixels, `round(px × dpi/96)`; style stored as base px.
- Critical: vision `enabled` reads must register `boolean(default=False)` **before** the first read,
  otherwise `"False"` is truthy (§7.5). This is now a guardrail for M1/M3.

M0-T1…T16 passed. M0-T9 is complete (uninstall/disable verified); M0-T17 is **partial** pending the
manual 150/200% display-scaling check. M1 may start; the high-DPI check stays open for M3.

## 4. M1 — Magnifier core (public API, full-screen only)

> **Status: implemented (M1-T1…T13).** Verified on NVDA 2026.3.1: start/stop at 200%, zoom to 250%,
> grayscale/inverted filters, center and relative tracking, pan, overview start/stop, gesture routing
> via `emulateGesture`, built-in suppression and restoration, Czech announcements, conflict refusal
> when Windows Magnifier runs. M2 hardening is next.

**Entry:** M0 sign-off. **Exit:** zoom/filters/tracking/panning/overview work end-to-end with
suppression + routing; unit tests green; strings translatable; manual subset passes.
Configuration until M4: config file + gestures (panels arrive in M4).

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M1-T1 | `nvdaCompat.py`: isolated public imports per M0 results, pinned-version comments, graceful-failure wrappers; `GdipSetSmoothingMode` ctypes prototype | `nvdaCompat.py` | S | §4, §16.2; import unit test |
| M1-T2 | `shared.py` constants/state (no provider imports); add-on configSpec registration + validation for `["nvdaVisualTools"]["magnifier"]` and `["coordinator"]`; **spec-safe vision reads** (`_ensure_vision_specs` before any `[vision]` read; explicit bool parser) | `shared.py`, `magnifier/config.py` | M | §8.1, §8.3, §7.5 (M0 finding #51); validation unit tests (bounds, colors, bool strings, defaults) |
| M1-T3 | Coordinator **skeleton**: snapshot → suppress → restore for the magnifier; save guard; terminate restore; **spec-safe highlighter state read** (no raw-string truthiness). (Highlighter arm added in M3; full state machine in M4.) | `coordinator.py` | M | §7.1–7.4, §7.5, D5; state-machine unit tests with stubs |
| M1-T4 | Magnification wrapper: `MagInitialize`/uninitialize, full-screen window, source rect + transform, color-effect slot, capability checks; strict init/teardown lifecycle | `magnifier/fullscreen.py`, `magnifier/base.py` | L | §5.1–5.2; manual: start/stop, zoom 1–50 |
| M1-T5 | Input transform: gated on `hasUiAccess()`, never on secure desktop; no input synthesis; portable degradation announcement | `magnifier/fullscreen.py` | S | §5.8, §17.3; manual installed vs portable |
| M1-T6 | Tracking: focus/caret/review/navigator/mouse targets on public APIs; caret policy incl. end-of-line fallback and failure backoff; center/relative modes; rate-limited update loop | `magnifier/focusManager.py` | L | §5.3, §5.6; transform-math unit tests; manual Notepad/Explorer/browser |
| M1-T7 | Filters (normal/grayscale/inverted via color matrices) + zoom step config | `magnifier/filterHandler.py` | M | §5.7; manual filter cycle |
| M1-T8 | Panning (step 1–100%, edge jumps) + screen overview (zoom 1.0, follow mouse, idle auto-return, second invocation ends) | `magnifier/base.py`, `magnifier/spotlight.py` | M | §5.7 (#21148/#21111 behavior); manual |
| M1-T9 | Error handling: exception isolation, recovery cap, one-announcement failure policy, rate-limited logs; conflict detection (M0 layered checks) with clear error, no retry loop | `magnifier/errorHandling.py` | M | §5.4–5.5, §17.3; fault-injection manual tests |
| M1-T10 | Secure desktop + screen curtain coordination: pause/resume timers, curtain owns color effect, restore-only-if-was-active | plugin + `magnifier/base.py` | M | §5.7, §17.3; manual UAC + curtain |
| M1-T11 | `GlobalPlugin` lifecycle + gesture routing table (all §7.7 rows) with M0-chosen delegation; scripts with translatable `category`/`__doc__`; display-change handling (primary-only v1) | `__init__.py` | M | §7.7, §5.7; routing unit tests; every gesture tested both modes |
| M1-T12 | Localization pass: extract new strings (`xgettext`), add Czech translations, compile `.mo`, verify in NVDA cs interface | `locale/cs/…` | S | §9.2; cs smoke check |
| M1-T13 | M1 manual subset + unit suite green; commit milestone tag/summary | — | S | §13 subset |

## 5. M2 — Hardening + first security audit

> **Status: executed (M2-T1…T7).** Details in `SECURITY_AUDIT.md` and DESIGN findings #58–60:
> config fuzzing fixed (catch-all read fallback), CPU measured (30 ms = 2.73% total vs 0.39% baseline),
> screen-curtain refusal, exception isolation, 30-minute soak. Audit #1 clean.

**Entry:** M1 feature-complete. **Exit:** fix matrix verified, soak + CPU budget pass, security
audit #1 clean.

| ID | Task | Size | Design ref / verification |
|---|---|---|---|
| M2-T1 | Caret fixes verified against §5.9 fix matrix (#20821, #20360): UIA `COMError` fallback chain, end-of-line edge, prefer-caret toggle; regression cases from M0/M1 | M | §5.3, §5.9 |
| M2-T2 | Overview/panning/secure-desktop fix-matrix rows verified (#21148, #21111, #21156, #20951 gesture audit); remaining §5.9 rows | M | §5.9 |
| M2-T3 | Diagnostics: status, last error, conflict result exposed for the M4 panel; failure announcements finalized (translatable) | S | §7.8, §9.1 |
| M2-T4 | 30-minute soak (tracking active); CPU measurement idle magnification vs agreed budget (<2–3% of one core target — **confirm budget with user**); recovery-loop and flash checks | M | §13 acceptance |
| M2-T5 | **Security audit #1** (§17.4): grep-assisted review for forbidden constructs; record results; fix any hit | S | §17.2, §17.4 |
| M2-T6 | **Config fuzzing**: malformed `rulesJson`/values/oversized lists → defaults + warning, no crash, no execution; corrupted-config manual matrix row | M | §17.3, §13 |
| M2-T7 | Exception-isolation sweep: every event callback and timer wrapped; no unhandled exception paths; log rate limits verified | M | §5.5, guardrails |

## 6. M3 — Highlighter core

> **Status: verified.** Provider, layered click-through window, per-role rules, focus/navigator/
> browse/math contexts, startup suppression and failure recovery all tested (`tools/m3/run.ps1`).
> Settings panel/rule editor are M4.

**Entry:** M2 audit clean (M3 may start in parallel with M2-T4 soak if independent).
**Exit:** focus/navigator/browse/math outlines with per-role rules render correctly at all DPIs;
exclusivity with built-in proven; storage decision from M0 implemented.
Until M4 the provider uses the framework's default enable panel; the custom panel arrives in M4.

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M3-T1 | Rules storage per M0 decision (nested sections or schema-versioned `rulesJson`); `json.loads` only, size cap, full on-load validation, migration path | provider settings module | M | §6.6, §17.3; round-trip + fuzz unit tests |
| M3-T2 | `objectTypes.py`: role-first matching with app/window overrides, explicit priority sort, default fallback; style resolution incl. focus/navigator overlap rule | `objectTypes.py` | M | §6.2–6.3, D4; precedence unit tests |
| M3-T3 | `highlightWindow.py`: layered window with §17.3 extended styles (click-through, no-activate, tool window), magenta color key, `SmoothingModeNone`, dirty-rect repaint, full-window invalidate on settings change, multi-monitor union, secure-desktop hide, destroy on terminate | `highlightWindow.py` | L | §6.5, §17.3; M0 rendering semantics; manual click-through + DPI matrix |
| M3-T4 | Provider: lifecycle (`__init__` GDI+ init + paint thread; no built-in mutation in ctor), contexts via `post_focusChange`/`post_reviewMove`/`post_browseModeMove`/`post_mathNavigation` (math drawn as BROWSEMODE), `getContextRect` via `nvdaCompat` | `visionEnhancementProviders/nvdaVisualToolsHighlighter.py` | L | §6.1, §6.7, D3; manual all four contexts |
| M3-T5 | Coordinator highlighter arm: terminate-before-start swap, post-start configured-vs-active check, restore on disable/failure, one announcement; provider imports only `shared` (no circular import) | `coordinator.py`, provider | M | §7.5, §6.7; swap/failure/profile unit + manual tests |
| M3-T6 | Style fields: color/width/style(solid/dash)/margin per M0 DPI semantics; color-key collision rejection/nudge; no background fills | `objectTypes.py`, `highlightWindow.py` | M | §6.4–6.5, D7; visual matrix light/dark |
| M3-T7 | Localization pass (provider name, announcements, any default-panel strings) + M3 manual subset | `locale/cs/…` | S | §9.2, §13 |

## 7. M4 — Coordinator completion + GUI

> **Status: implemented and smoke-tested.** Settings category registration, magnifier panel,
> provider panel (enable through `providerControl`), rule editor (role/app/window/color/width/style/
> margin/priority), `installTasks.onUninstall`, profile-switch suppression, and runtime provider
> enable/disable. Manual keyboard walkthrough/uninstall matrix remains M5.

**Entry:** M1 + M3 feature-complete. **Exit:** full exclusivity state machine, both settings panels,
rule editor, uninstall safety; **M4 UX decision resolved** (enable checkbox immediate vs OK/Apply).

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M4-T1 | Coordinator full state machine: enable/disable/failure/restore paths, startup repair of stale snapshots, re-suppression announcement when user re-enables built-in, profile-switch guards | `coordinator.py` | L | §7.1–7.6, §8.3; exhaustive state-machine unit tests |
| M4-T2 | **Decision + implementation: magnifier enable checkbox immediate vs OK/Apply** (parity argument in §9.1); apply consistently, document in help | `settingsPanels.py` | S | §9.1 open item — ask user before implementing |
| M4-T3 | Visual Tools settings category + magnifier panel: enable, zoom level/step, tracking targets, preferCaret, tracking mode, filter, pan step, advanced group, restore-built-in button, read-only diagnostics; pointer line to Vision panel | `settingsPanels.py`, `__init__.py` | L | §9.1, §8.1; keyboard-accessibility manual test |
| M4-T4 | Vision provider panel via `getSettingsPanelClass()` `(parent, providerControl)`: enable checkbox drives start/stop through `providerControl` wrapped by coordinator; default style controls; hide-extra-caret-outline option; per-context overrides | provider + `settingsPanels.py` | L | §6.6, §9.1; immediate-apply and option-persistence behavior tests |
| M4-T5 | Rule editor GUI: add/remove/reorder rules (role via `controlTypes.Role.displayString`, app, window class), color/width/style/margin per rule, priority; collision warning; all strings translatable | `settingsPanels.py` | L | §6.2, §9.1–9.2; cs role labels verified |
| M4-T6 | `installTasks.py`: `onUninstall` restore from snapshot + remove add-on config section; `onInstall` sanity; no shell/network/file ops outside scope | `installTasks.py` | M | §7.8, §17.3; uninstall matrix row |
| M4-T7 | Gesture completeness: follow/tracking toggles, view-cycle limitation announcement; Input Gestures discoverability (category + `__doc__`); full routing table re-test | `__init__.py` | M | §7.7; every row both modes |
| M4-T8 | Localization pass (all panel/editor strings — largest catalog growth) + cs panel walkthrough | `locale/cs/…` | M | §9.2 |

## 8. M5 — Release

**Entry:** M4 complete, all unit suites green. **Exit:** v1 acceptance criteria (DESIGN §13) all
pass; bundle submitted to add-on store.

| ID | Task | Size | Notes |
|---|---|---|---|
| M5-T1 | Complete Czech catalog: install full gettext, `xgettext` → `locale/nvda.pot`, `msgmerge -U`, translate all remaining strings, translator comments audit, `msgfmt --check` clean | M | §9.2; no untranslated user-visible string remains |
| M5-T2 | Help: `doc/en/readme.html` + `doc/cs/readme.html` — commands, settings locations, limitations (full-screen only, primary display, portable input), uninstall/restore note, security posture summary | M | §9.1–9.2, §17 |
| M5-T3 | **Security audit #2** (§17.4) on the complete source; record in UPSTREAM.md | S | gate for store submission |
| M5-T4 | Full manual matrix (DESIGN §13): Win10/11 × NVDA 2026.1/2026.2/2026.3.1 × DPI × installed/portable × Magnifier states × curtain/UAC × profiles × apps × **English and Czech**; every settings/dialog field announces its label and no stray caret/review outline appears in edit fields | L | the release gate |
| M5-T5 | Packaging: compile `.mo`, build `.nvda-addon` (README build command), verify bundle contents exclude repo-only docs, install-from-bundle test | S | README §Build |
| M5-T6 | Manifest finalization: `minimumNVDAVersion`, `lastTestedNVDAVersion = 2026.3.1`, version 1.0.0, url; UPSTREAM.md release update | S | §9, §16.6 |
| M5-T7 | Add-on store submission + review follow-up; tag release commit | M | store is the sanctioned distribution path (§16.4) |

## 9. M6 — Reading compatibility spike (throwaway)

> **Post-v1; no user-facing reading feature ships from this milestone.** Detailed contracts:
> `ASSISTIVE_READING_MODES_DESIGN.md`. Entry: the v1 baseline is frozen and the user approves installing
> the spike/restarting NVDA. Exit: every probe is recorded in `docs/M6_READING_REPORT.md`; failed
> assumptions change the reading design before M7.
>
> **Executed 2026-12-21 (NVDA 2026.3.2):** automated T1–T7 probes pass; evidence and manual-only limits
> are recorded in `docs/M6_READING_REPORT.md`; the design was updated to v0.4.

| ID | Task | Size | Verifies / produces |
|---|---|---|---|
| M6-T1 | Public API/import probe: `api`, `textInfos`, `speech`, `speech.commands`, `speech.extensions`, `synthDriverHandler`, `post_configProfileSwitch(prevConf)` + pre/post-reset, public plugin source-invalidation events, wx text controls, native rendering additions; route accepted imports through `nvdaCompat.py`; update UPSTREAM.md | S | Exact signatures, notification/thread/handler-order contracts, in-memory profile identity, fallback table; zero private imports or invented pre-profile hook |
| M6-T2 | Text-source probe: validated selection/caret/review start; protected-source refusal; bounded live endpoints/bookmarks; `moveToCodepointOffset` vs `UNIT_CHARACTER`; multi-rects; source events/generations; virtual vs `updateCaret()`; retained-endpoint continuation | L | App matrix incl. Word bullets, UIA, surrogate pairs/combining text and mapping-failure rollback; source-adapter capabilities/snapshot limit; no exception text/tracebacks or protected content in logs |
| M6-T3 | Speech probe on eSpeak, OneCore and SAPI 5 using `speech.speak` + `CallbackCommand` only: main-thread callback contract, end-callback/`synthDoneSpeaking` completion and session association, Talk/off/beeps/onDemand/silence, pre-existing/global pause and refusal-dialog restoration, mid-session mode/`synthChanged`, per-chunk rate, `speechCanceled`, native Shift/Control, external `pre_speech` handoff | L | Per-synth support/manual fallback; no false playing or direct Index/SSML path; global mode/pause/keys preserved incl. error feedback; external sequence never paused/cancelled; no completion callbacks means no automatic A |
| M6-T4 | Renderer probe: lazy shared thread; immutable queued snapshots; render-thread-only HDC/windowProc/paint; no add-on `gdiPlusTerminate`; built-in swap ordering; object/reading conditional leases; independent GDI+ consumer termination; native Unicode text measurement/visible-run rendering | L | GDI+ fault/recovery evidence and non-`winGDI` go/no-go; no TextInfo in painting or synchronous cross-thread redraw; Czech/RTL/long-word measurements; profile/reset/manual-re-enable and provider-termination matrices |
| M6-T5 | wx reader probe: accessible read-only text, automatic non-selection styling/geometry/auto-scroll, static Manual navigation/status, disabled playback controls, focus return, Czech text and magnifier interaction | M | B control choice plus automatic-vs-manual behavior with speechEnabled=false and Talk/off/beeps/onDemand/silence; keyboard/NVDA accessibility evidence |
| M6-T6 | Gesture runtime probe for `NVDA+control+shift+r/t/d/space/x` (already stock-audited free in NVDA 2026.1–2026.3.2): reconfirm pinned core/add-on bindings; Input Help/remap; desktop/laptop NVDA keys; menus, representative apps, and installed third-party add-ons | M | Final runtime gesture table; no Alt/plain-key fallback; user-specific third-party conflicts resolved by remapping |
| M6-T7 | Measurement and gate: huge/invalid ranges, post-return size validation, cooperative deadlines between small calls, extraction/CPU/memory budgets, 10-minute soak, static/core-IO privacy attribution; write `M6_READING_REPORT.md` | M | M7 entry gate; finalized limits and residual main-thread provider-blocking risk; a hung/pathological provider is release-blocking, not hidden by a hard-timeout claim |

## 10. M7 - Shared reading core + A (Read from Here)

> **Status (2026-12-21):** M7-T1–T8 complete on `feature/assistive_reading`; 247 unit/static/release
> tests, bundle build, full v1 live regression (23/23), all M7 Read from Here live scenarios, and
> the 30-minute A soak pass on NVDA 2026.3.2. Evidence and remaining manual matrix items are in
> `M7_READING_REPORT.md`.

**Entry:** M6 report accepted; v1 regression tests still green. **Exit:** A works end-to-end with public
APIs, safe lifecycle, direct gestures, English/Czech UI, and the shared session/source/speech/renderer
foundation needed by C/B. C/B gestures are not bound until their presenters exist.

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M7-T1 | Reading config/schema and session state machine (`stopped/starting/playing/paused/switching/suspended` plus B `automatic/manual` and speech-availability substates); no active/content state persistence | `reading/settings.py`, `controller.py`, `model.py`, `shared.py` | L | R2/R4/R10; fuzz tests, exhaustive transition/idempotence/stale-session and speech-mode transition tests |
| M7-T2 | Incremental source with retained bounded endpoints/bookmarks and segment-local `moveToCodepointOffset`; validated review fallback, protected-source refusal, source events/generations + own-caret guard, virtual/follow fallback, mapping-failure rollback | `reading/source.py`, `model.py`, `nvdaCompat.py`, `__init__.py` | L | §2/§5/§6.1; fake-TextInfo tests incl. Word bullets/UIA/surrogates; no generic Python→UNIT_CHARACTER mapping, stale review fallback, exception-content logs, or follow/pause loop |
| M7-T3 | Speech engine: one chunk, synth ownership/generation, `CallbackCommand` main-thread boundaries + deferred controller work, Talk/off/beeps/onDemand/silence and pre-pause policy, mode/`synthChanged` rechecks, native Shift/Control, external handoff, end-callback/`synthDoneSpeaking` completion association, Manual fallback | `reading/speech.py`, `controller.py`, `nvdaCompat.py` | L | §6.2; full mode/synth matrix; no direct Index/SSML, global mode/pause/key mutation, content traceback, false playing, or external-speech cancellation during cleanup |
| M7-T4 | Shared render service: persistent lazy render thread, immutable snapshot queue, render-thread-only painting, no add-on GDI+ termination; reason leases, per-profile-stack memory snapshots, ordered post-profile(prevConf), pre/post-reset, manual re-enable, versioned per-feature crash metadata, strict swap/fault recovery | `renderService.py`, `highlightWindow.py`, provider, `coordinator.py`, `nvdaCompat.py` | L | §4.1; independent-provider termination, conditional leases, provider stop both orders, profile/synth ordering, reset/manual/save/startup/reload/failure tests; M3 stays green |
| M7-T5 | A presenter: live rectangles/source anchors, overlay, no-focus behavior; explicit MagnifierController reading lease/source-rect path overriding all automatic sources incl. relative mouse; latched manual pan/overview; primary-display fallback | `reading/inPlace.py`, `readingOverlay.py`, `magnifier/focusManager.py`, `magnifier/base.py` | L | §7.1; visual/scroll/multi-rect/DPI, magnifier toggle during reading, relative mode, secondary-monitor and manual-pan latch tests |
| M7-T6 | GlobalPlugin/common commands: A activation/stop, pause/resume/stop, previous/next, rate, explicit follow and return-to-source; source events; tri-state 250 ms fail-closed curtain watcher; secure-exit ordering; idempotent full `shutdownForRemoval()`/installTasks with config-only fallback | `__init__.py`, `coordinator.py`, `controller.py`, `nvdaCompat.py`, `installTasks.py` | L | §3/§5/§7/§9; every common command/return path, curtain error, stale target, full controller teardown before built-in restart, fallback deferred to NVDA restart |
| M7-T7 | Extend the existing **Visual Tools** category with a Reading section (common + A controls) embedded through `VisualToolsSettingsPanel`; do not register a second category or add reading to Vision; accessible static speech-unavailable error dialog with pause restoration, localized diagnostics/help and English/Czech manifest descriptions | `readingSettingsPanel.py`, `settingsPanels.py`, `__init__.py`, `manifest.ini`, locale + `locale/cs/manifest.ini`, `doc/en`, `doc/cs` | M | §8/§9; panel description updated, one registered category, keyboard section walkthrough, Vision pointer, no document text, cs/en fallback and add-on-manager metadata |
| M7-T8 | A verification: unit/M1/M3 regressions, speech-mode/synth/app matrices, mapping/Unicode cases, profiles/reset/manual re-enable, 30-minute soak, real disable/uninstall, log/core-IO attribution | `tests/`, `tools/reading/`, `tools/logaudit/`, `docs/M7_READING_REPORT.md` | L | §10 A gate; zero add-on-origin/config content markers, safe GDI+ faults, no orphan timers/windows or cross-profile restores |

## 11. M8 — C (Ticker)

> **Status (2026-12-22):** M8-T1–T6 complete on `feature/assistive_reading`; 291 unit/static/release
> tests, bundle build (152,581 bytes), full v1/panel live regression (23/23), M7 Read from Here
> regression (12/12 functional scenarios), all seven M8 Ticker live scenarios, and the 30-minute
> visual soak pass on NVDA 2026.3.2. Evidence and remaining manual matrix items are in
> `M8_TICKER_REPORT.md`.

**Entry:** M7 gate passed. **Exit:** C starts/switches/stops from the shared position, scrolls without
speech or focus theft, and preserves rendering/magnifier safety.

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M8-T1 | Bounded snapshot with retained segment endpoints and range mappings shared with B; selection limits, source generations, non-mutating Continue after snapshot from retained endpoint, mapping-failure rollback | `reading/source.py`, `model.py`, `controller.py` | M | §2.2/§6.1; Word/UIA/Unicode mapping/fuzz/large-document tests; continuation never relies on unchanged app caret |
| M8-T2 | Single-line ticker with native word-width measurement/cache, bounded look-ahead and visible-run-only rendering, font/DPI invalidation, fixed work-area layout, click-through/no-activate presentation | `reading/ticker.py`, `readingOverlay.py`, `renderService.py` | L | §7.2; Czech/Unicode/surrogates/RTL/long-word/empty ranges, contrast/DPI/multi-monitor; never lay out/paint the full snapshot |
| M8-T3 | Monotonic elapsed-time visual clock: per-word `60000/WPM` duration + measured-width interpolation, pause origin, previous/next reset, current-word anchor publication, end/Continue; no speech ownership | `reading/ticker.py`, `controller.py` | M | §5/§7.2; fake-clock/word-width tests, no tick-count velocity, duplicate timers, speech estimation, or external-speech interruption |
| M8-T4 | A↔C transactional switching and Ticker gesture using mapped live ranges; primary-display fixed-strip lease with latched manual-pan/overview and secondary-display limitation | `controller.py`, `__init__.py`, `magnifier/` | M | §2.3/§3/§7.2; both directions, mapping/presenter-failure rollback, magnifier toggle/relative/pan/zoom/display tests |
| M8-T5 | Ticker settings in the shared Reading section, C return-to-source/Continue commands, localized announcements/help/Input Gestures and English/Czech manifest descriptions | `readingSettingsPanel.py`, `settingsPanels.py`, `manifest.ini`, locale + `locale/cs/manifest.ini`, docs | M | §8; single-category keyboard walkthrough, no duplicate panel registration, English/Czech and add-on-manager metadata |
| M8-T6 | C verification: 30-minute visual soak, CPU/memory baseline, secure desktop/curtain, source/app close, nested render leases, privacy audit, M7 regression | tests/tools/report | L | §10 C gate; no text spoofing controls, content leak, orphan strip, or A regression |

## 12. M9 — B (Document Reader)

> **Status (2026-12-22):** M9-T1–T6 complete on `feature/assistive_reading`; 317 unit/static/release
> tests, bundle build (170,515 bytes), full v1/panel live regression (23/23), M7 Read from Here
> regression (12/12 functional scenarios), all seven M8 Ticker live scenarios, all nine M9 Document
> Reader live scenarios, and the 30-minute speech/window soak pass. Evidence: `M9_READER_REPORT.md`.

**Entry:** M8 gate passed and the M6 wx choice remains valid. **Exit:** B provides an accessible
reflowed window with optional synchronized speech and safe focus/source return; all three views share
one session.

| ID | Task | Files | Size | Design ref / verification |
|---|---|---|---|---|
| M9-T1 | Structured snapshot loading from whitelisted `getTextWithFields` data; paragraph/heading/list/table degradation; no active links/embedded content | `reading/source.py`, `model.py` | L | §6.1; structure/malformed-field/large-document unit and app tests |
| M9-T2 | Ordinary accessible wx reader with reflow/font/colours; automatic non-selection styling/auto-scroll plus static Manual mode with visible status, explicit caret/paragraph navigation and disabled playback/rate/highlight/scroll | `reading/readerWindow.py` | L | §7.3; both modes, NVDA keyboard exploration, Czech/Unicode/DPI; no pretend progression or estimated timing |
| M9-T3 | Labelled transport controls and optional speech through M7; startup focus announcements, Talk/off/beeps/onDemand/silence and pre-pause fallback to Manual, mid-session mode/`synthChanged`, explicit Play revalidation, external-speech pause and completion/chunk fallback | `readerWindow.py`, `reading/speech.py`, `controller.py` | L | §6.2/§7.3; no self-pause on open, false playing, automatic resume, selection-echo, or global speech changes |
| M9-T4 | B activation plus A↔B and C↔B switches in both automatic and Manual modes, reader focus/close/restore-source, shared M7/M8 return-to-position setting, mapping/speech-unavailable failure rollback | `controller.py`, `__init__.py`, `readerWindow.py`, `source.py` | L | §2/§3; every switch direction in both B modes, Manual B→A refusal, source close/foreground change, no unexpected caret mutation |
| M9-T5 | Reader settings and accessible controls in the shared Reading section, localized title/buttons/announcements/help and English/Czech manifest descriptions | `readingSettingsPanel.py`, `settingsPanels.py`, `manifest.ini`, locale + `locale/cs/manifest.ini`, docs | M | §8; full keyboard-only single-category walkthrough, English/Czech and add-on-manager metadata |
| M9-T6 | B verification: text-structure apps, magnifier on/off/zoom, object highlighter on/off, 30-minute speech/window soak, memory release, privacy audit, M7/M8 regressions | tests/tools/report | L | §10 B gate; no orphan reader, stale callback, content leak, or earlier-mode regression |

## 13. M10 — Combined reading hardening and feature release

> **Status (2026-12-27):** M10 automated hardening, audits, and packaging checks complete on
> `feature/assistive_reading` on installed NVDA 2026.3.3 (unit/static/release suite, full live
> v1/logaudit/panel verification, all M7–M9 functional reading harnesses, catalog/help audits,
> privacy audit #4, and clean bundle inspection). The manual environment matrix, Add-on Store
> submission, and tag/push remain pending; evidence and the exact remaining gates are in
> `M10_RELEASE_REPORT.md`.

**Entry:** M7–M9 complete. **Exit:** the combined reading acceptance criteria and all v1 regressions
pass; the feature release is packaged with current NVDA compatibility metadata.

| ID | Task | Size | Notes |
|---|---|---|---|
| M10-T1 | Full combined matrix: all six switches with B automatic **and** Manual, Talk/off/beeps/onDemand/silence/pre-pause/mid-session synth changes, selection/end/Continue, mapping/Unicode, apps, DPI/monitors, portable, profiles/reset/manual re-enable, curtain/UAC, English/Czech | L | Reading design §10 plus entire DESIGN §13; include real disable/uninstall and independent GDI+ fault |
| M10-T2 | Security/privacy audit: forbidden constructs, protected-source refusal, source/speech exception-text and traceback suppression, config/font validation, UI spoofing, resource caps, residual provider-blocking review; live A/C/B markers with add-on-vs-core-IO attribution | M | Record `SECURITY_AUDIT.md` audit #4; extend logaudit; zero add-on-origin/config markers, document NVDA core IO speech logging |
| M10-T3 | Performance/reliability: 30-minute soak per mode + repeated switching; CPU/memory/window/timer/callback counts against the v1 baseline; fault injection and no-retry-loop verification | L | Release gate; fix regressions before optimizing further |
| M10-T4 | Final en/cs catalogs and help: all commands, unassigned optional gestures, source-caret/focus semantics, snapshot/synth/app limitations, restore/uninstall/privacy, single Visual Tools category and Vision pointer | M | `msgfmt --check`, hardcoded-string and English-fallback audits |
| M10-T5 | Packaging/maintenance: update UPSTREAM.md, revalidate `minimumNVDAVersion`, set the feature-release version, rebuild/inspect bundle, install and real disable/uninstall tests, bump `lastTestedNVDAVersion` only after testing | M | No spike/test/content artifacts; manifest version and both compatibility bounds match evidence |
| M10-T6 | Release review, tag/push only with explicit user approval, add-on-store submission and findings follow-up | M | Store submission remains gated on metadata, manual evidence, and user approval |

## 14. Decision-point register

| Decision | Due | Owner | Status / outcome |
|---|---|---|---|
| Rules storage: nested sections vs `rulesJson` | M0-T6 | spike evidence | **nested sections** (survived save/load) |
| Delegation: public call vs dynamic unbind | M0-T4 | spike evidence | **public `globalCommands.commands` call** |
| D7: color-key confirmed vs per-pixel-alpha fallback | M0-T7 | spike evidence | **color-key confirmed at 100%**; 150/200% manual |
| Width/margin DPI semantics (physical vs scaled) | M0-T7 | spike evidence | **DPI-scaled** `round(px × dpi/96)` |
| CPU budget confirmation (<2–3% target) | M2-T4 | **user** | open |
| Magnifier enable checkbox: immediate vs OK/Apply | M4-T2 | **user** | open |
| Vision `enabled` spec-safe reads | M0-T3 | spike evidence | **mandatory guardrail** (§7.5) |
| Reading architecture: one session, A→C→B, independent v1 features | M7 entry | reading design R1–R5 | **resolved** (`ASSISTIVE_READING_MODES_DESIGN.md`) |
| Reading settings placement: one Visual Tools category vs a second category | M7 entry | **user** | **resolved** (2026-12-12): one **Visual Tools** category; reading is an embedded section, highlighter stays in Vision |
| Reading default gestures: final NVDA+Control+Shift+H/B/V/Enter/X | M6-T6 + 2026-12-26 audit | compatibility evidence + user decision | **changed from R/T/D/Space/X** after the collision audit (`docs/SHORTCUT_AUDIT.md`) found NAO/translate/ApplicationDictionary/Enhanced Object Navigation and AMD ReLive/Teams conflicts; new chords avoid known AMD/Teams defaults and popular add-on defaults. Original set was confirmed free in stock NVDA 2026.3.2 runtime (403 commands, 22 categories); runtime script dispatch, user-map remap, Input Help suppression and desktop/laptop layouts passed. Release tests check the new chords; real UI/menus/third-party add-ons remain manual |
| Reading renderer: shared service, no add-on GDI+ termination, reason-based built-in leases | M6-T4 | compatibility evidence | **confirmed by M6-T4**: render thread/window/paint, immutable snapshots, GDI+ independent termination detected with one capped re-init recovery, no service `gdiPlusTerminate`; GDI Unicode measurement/render works; M7 must migrate v1 highlighter onto shared service |
| Speech availability and word sync per synth | M6-T3 | compatibility evidence | **M6-T3 verified**: CallbackCommand main thread, direct synth notifications background thread; OneCore/SAPI5 separate mid/end; eSpeak coalesced an intermediate mark (use chunk fallback/recheck); silence no callbacks; pre-pause cleared by `speak`; external `pre_speech` handoff and native Shift/Control effects verified; no estimated timing/direct Index/SSML |
| C/B materialized snapshot cap (proposed 250,000 chars) | M6-T2/T7 | measurement | **250,000 retained**: 300k Edit extraction 3.3 ms but eager line-chunk iteration 2.1 s; post-return size/endpoint validation required; `OffsetsTextInfo.moveToCodepointOffset` accepts out-of-range offsets so client bounds checks are mandatory; no hard hang guarantee |

## 15. Cross-cutting workstreams

- **Localization (§9.2):** every feature task ships English source + Czech entries; per-milestone
  localization pass; M5 completes catalog + language matrix. Config keys, enum names, log messages
  stay English.
- **Security/privacy (§17):** forbidden-construct self-check on every commit (cheap grep); formal audits
  at M2-T5, M5-T3, M10-T2, and per NVDA release (§16.6); security rows in every manual matrix run.
  Reading milestones also fail on document/speech/application markers in add-on logs or config.
- **Testing:** unit tests grow with each pure-logic module (config validation, matching, style
  resolution, coordinator, routing, transform math, reading state/source mapping/leases); manual subset
  per milestone, full v1 matrix at M5 and combined v1+reading matrix at M10.
- **Maintenance (§16.6):** after each NVDA release — re-run import/behavior checks, matrix subset,
  security audit, bump `lastTestedNVDAVersion`; record in UPSTREAM.md.
- **Provenance:** UPSTREAM.md import table updated whenever `nvdaCompat.py` changes (including reading
  APIs at M6/M7); derived-files table must stay empty (Option A).
- **Reading session privacy:** no document text, speech sequence, application title, source bookmark, or
  active reading position in logs/config; run the extended log audit at M7, M8, M9, and M10, not only at
  the final release.

## 16. Explicitly not planned (scope guard)

**v1:** fixed/docked/lens views (D2); caret/mouse/foreground highlight contexts and `post_objectUpdate`
refresh (§6.8, v1.1); background fills; multi-monitor magnification; any network/auto-update code;
NVDA/Tools menu items (§9.1); private-API imports of any kind.

**Reading M6–M10:** OCR/screen capture, audio export, app-specific Word/PDF/browser-DOM models,
read-from-pointer or mouse hooks, reading zones, RSVP/ORP, colour-gradient guidance, generated
accessibility frames, media read-along/speech-mark pipelines, eye tracking, cross-device sync, automatic
reading resume, and persistence/logging of document content or source bookmarks.

## 17. Risks that would trigger re-planning

| Trigger | Response |
|---|---|
| M0 criterion fails (esp. suppression timing, nested config, rendering) | update DESIGN, re-approve affected sections, re-run failed probe; M1 stays blocked |
| Public API break at an annual `.1` release | `nvdaCompat.py` rework + matrix re-test + manifest bump (§16.6); plan unaffected otherwise |
| CPU budget exceeded at M2-T4 | profile paint/tracking; dirty-rect and interval tuning before adding features |
| GDI+ refactor lands mid-development | re-pin `nvdaCompat.py` against new release; no design change expected (isolation pays off) |
| Store review findings | address and re-submit; no self-update channel ever added (§17) |
| M6 text/speech/renderer/gesture probe fails | update `ASSISTIVE_READING_MODES_DESIGN.md`, re-run the spike; M7 stays blocked; never fall back to private speech/magnifier APIs or independent GDI+ tokens |
| Public speech callbacks are unreliable on a supported synth | use whole-chunk highlighting only with proven completion callbacks; otherwise disable automatic A and keep B Manual; do not add estimated timing, direct Index/SSML, or private Say All imports |
| Reading extraction or rendering exceeds CPU/memory bounds | reduce chunk/snapshot/timer/visible-run limits, release cached ranges, and re-run the gate before adding the next view |
| A provider blocks the NVDA main thread or returns pathological data before validation | record the residual public-provider risk as an M6 release blocker; cooperative deadlines cannot preempt a hung call, so no automatic-A claim for that provider |
| An unrelated GDI+ consumer terminates the shared token during reading | run the capped failure/recovery path and prove safe restoration; otherwise switch A/C to a non-`winGDI` renderer before M7 |
| Reading regresses v1 restore/suppression/gestures | stop the reading milestone, fix the shared coordinator regression, and re-run M1/M3/M5 evidence before continuing |

## 18. Immediate next action

Complete the open v1 M5 manual matrix and release metadata first (`M5_REPORT.md`). Do not start reading
work on an unstable release candidate. Once the v1 baseline is frozen, **M6-T1…T7** are the next reading
steps; installing their spike and restarting NVDA still requires explicit user confirmation. M7 (shared
core + A) starts only after the M6 report and design updates are accepted.