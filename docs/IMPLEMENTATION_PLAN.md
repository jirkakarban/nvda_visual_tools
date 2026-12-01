# NVDA Visual Tools — Implementation Plan

> Basis: `DESIGN.md` **v0.7** (approved; D1–D7 resolved, D1 = Option A public-API magnifier).
> This plan turns the design into ordered, verifiable work packages. Task IDs (`M1-T3` etc.) are
> stable and should appear in commit messages. Milestone gates match DESIGN §15; M0 exit criteria
> match DESIGN §13 and the `M0_REPORT.md` template.
>
> **Hard gate: no feature code before M0 passes.** M0 installs a throwaway spike into the live
> NVDA 2026.3.1 and requires an NVDA restart — **explicit user confirmation is required first.**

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

## 1. Working environment and conventions

| Item | Value |
|---|---|
| Repo | `F:\projects\nvda_visual_tools` (git; `git.exe` at `C:\Program Files\Git\cmd\git.exe`, not on PATH) |
| Commit identity | `-c user.email=dev@example.com -c user.name=Developer` |
| Test target | NVDA 2026.3.1 installed, `C:\Program Files\NVDA` |
| Dev install loop | copy repo add-on dirs → `%APPDATA%\nvda\addons\nvdaVisualTools`, restart NVDA |
| Log evidence | `%APPDATA%\nvda\nvda.log` (enable debug logging for probes) |
| NVDA source reference | `release-2026.3.1` tag; cached copies in `C:\Users\jirka\AppData\Local\Temp\opencode\nvda2026src\` |
| Catalog compile | `C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe` (only bundled gettext tool; install full gettext for `xgettext`/`msgmerge` before M5) |
| Unit tests | `tests/` at repo root (never bundled), plain Python 3.13 + stubs for NVDA modules; pure-logic modules only |
| Bundle contents | `manifest.ini`, `globalPlugins/`, `visionEnhancementProviders/`, `installTasks.py`, `locale/` (compiled `.mo` + cs manifest), `doc/` — nothing else |

Sizes: **S** ≈ one focused session, **M** ≈ a few sessions, **L** ≈ a milestone-scale effort.
Sizes are relative effort, not calendar estimates.

## 2. Dependency overview

```text
M0 spike ──gate──► M1 magnifier core ──► M2 hardening ──► M3 highlighter ──► M4 coordinator+UI ──► M5 release
   │                    │                                     │                    │
   │                    └── coordinator skeleton ─────────────┴── extended ───────┘ completed
   │
   └── decisions feed M1/M3: rules storage (nested vs rulesJson), D7 rendering fallback,
       width/margin DPI semantics, delegation mechanism (call vs unbind)

Cross-cutting (every milestone): localization (§9.2), security (§17), unit tests, UPSTREAM.md upkeep.
```

M2 may overlap M3 start for independent tasks, but the M2 security audit and soak must complete
before M5. M4 depends on both M1 and M3 being feature-complete.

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
| M4-T4 | Vision provider panel via `getSettingsPanelClass()` `(parent, providerControl)`: enable checkbox drives start/stop through `providerControl` wrapped by coordinator; default style controls; per-context overrides | provider + `settingsPanels.py` | L | §6.6, §9.1; immediate-apply behavior test |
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
| M5-T4 | Full manual matrix (DESIGN §13): Win10/11 × NVDA 2026.1/2026.2/2026.3.1 × DPI × installed/portable × Magnifier states × curtain/UAC × profiles × apps × **English and Czech** | L | the release gate |
| M5-T5 | Packaging: compile `.mo`, build `.nvda-addon` (README build command), verify bundle contents exclude repo-only docs, install-from-bundle test | S | README §Build |
| M5-T6 | Manifest finalization: `minimumNVDAVersion`, `lastTestedNVDAVersion = 2026.3.1`, version 1.0.0, url; UPSTREAM.md release update | S | §9, §16.6 |
| M5-T7 | Add-on store submission + review follow-up; tag release commit | M | store is the sanctioned distribution path (§16.4) |

## 9. Decision-point register

| Decision | Due | Owner | Status / outcome |
|---|---|---|---|
| Rules storage: nested sections vs `rulesJson` | M0-T6 | spike evidence | **nested sections** (survived save/load) |
| Delegation: public call vs dynamic unbind | M0-T4 | spike evidence | **public `globalCommands.commands` call** |
| D7: color-key confirmed vs per-pixel-alpha fallback | M0-T7 | spike evidence | **color-key confirmed at 100%**; 150/200% manual |
| Width/margin DPI semantics (physical vs scaled) | M0-T7 | spike evidence | **DPI-scaled** `round(px × dpi/96)` |
| CPU budget confirmation (<2–3% target) | M2-T4 | **user** | open |
| Magnifier enable checkbox: immediate vs OK/Apply | M4-T2 | **user** | open |
| Vision `enabled` spec-safe reads | M0-T3 | spike evidence | **mandatory guardrail** (§7.5) |

## 10. Cross-cutting workstreams

- **Localization (§9.2):** every feature task ships English source + Czech entries; per-milestone
  localization pass; M5 completes catalog + language matrix. Config keys, enum names, log messages
  stay English.
- **Security (§17):** forbidden-construct self-check on every commit (cheap grep); formal audits at
  M2-T5 and M5-T3 and per NVDA release (§16.6); security rows in every manual matrix run.
- **Testing:** unit tests grow with each pure-logic module (config validation, matching, style
  resolution, coordinator, routing, transform math); manual subset per milestone, full matrix at M5.
- **Maintenance (§16.6):** after each NVDA release — re-run import/behavior checks, matrix subset,
  security audit, bump `lastTestedNVDAVersion`; record in UPSTREAM.md.
- **Provenance:** UPSTREAM.md import table updated whenever `nvdaCompat.py` changes; derived-files
  table must stay empty (Option A).

## 11. Explicitly not planned (v1 scope guard)

Fixed/docked/lens views (D2); caret/mouse/foreground highlight contexts and `post_objectUpdate`
refresh (§6.8, v1.1); background fills; multi-monitor magnification; any network/auto-update code;
NVDA/Tools menu items (§9.1); private-API imports of any kind.

## 12. Risks that would trigger re-planning

| Trigger | Response |
|---|---|
| M0 criterion fails (esp. suppression timing, nested config, rendering) | update DESIGN, re-approve affected sections, re-run failed probe; M1 stays blocked |
| Public API break at an annual `.1` release | `nvdaCompat.py` rework + matrix re-test + manifest bump (§16.6); plan unaffected otherwise |
| CPU budget exceeded at M2-T4 | profile paint/tracking; dirty-rect and interval tuning before adding features |
| GDI+ refactor lands mid-development | re-pin `nvdaCompat.py` against new release; no design change expected (isolation pays off) |
| Store review findings | address and re-submit; no self-update channel ever added (§17) |

## 13. Immediate next action

**M0-T1 requires user confirmation** (installs a throwaway spike into the live NVDA 2026.3.1 and
restarts NVDA). On confirmation: build the spike, run M0-T1…T9, fill `M0_REPORT.md`, update design
if needed, commit — then M1 starts.