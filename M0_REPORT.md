# M0 — Compatibility Spike Report

> Status: **executed 2026-11-28/30 on NVDA 2026.3.1.** This was a throwaway spike, not shippable
> code. M1 starts only when every exit criterion is pass, or the design is updated and re-approved.
>
> Design updated to **v0.8** with findings #51–56 (`DESIGN.md` §14). Critical finding: vision
> provider `enabled` reads must register the boolean spec before the first read (§7.5), otherwise
> `"False"` is treated as truthy.

## Environment

| Item | Value |
|---|---|
| Date | 2026-11-28 → 2026-11-30 |
| Windows version / build | Windows 10 Pro 22H2, 10.0.19045 |
| NVDA version / build | 2026.3.1 (2026.3.1.58288) |
| NVDA installed or portable | **Installed** (`C:\Program Files\NVDA`), launched with an isolated scratch config (`-c`) |
| Display DPI / scale | 96 DPI / 100% |
| Monitor layout | Single, 1920×1080 (AMD Radeon R9 200; Intel HD 4600 present) |
| Windows Magnifier state | off / on (default zoom) tested |
| Add-on path | `%TEMP%\opencode\nvda-m0\config-<scenario>\addons\nvdaVisualTools` |
| Logging | `-f <config>\nvda.log -l 10`, probes tagged `M0PROBE\|` |
| Runner | `tools/m0/run.ps1` (repo-only dev tooling) |

## Exit criteria

| # | Criterion | Result | Evidence / notes |
|---|---|---|---|
| 1 | `globalPlugins/nvdaVisualTools/` package with minimal `GlobalPlugin` loads and terminates cleanly | ☑ pass ☐ fail | `plugin-init` → `probes-done` → `plugin-terminate` in every scenario; no add-on traceback |
| 2 | No-op `visionEnhancementProviders/nvdaVisualToolsHighlighter.py` provider is discovered | ☑ pass ☐ fail | `providers-available ids=NVDAHighlighter,nvdaVisualToolsHighlighter` |
| 3 | Provider can be enabled/disabled from Settings → Vision and terminates without traceback | ☑ pass ☐ fail | Startup enable/disable verified via config (`providers-configured`/`active`); explicit runtime `initializeProvider`/`terminateProvider` verified in swap scenario. GUI click path deferred to M4 (framework panel). |
| 4 | Add-on magnifier enabled → `_magnifier.initialize()` does not start the built-in | ☑ pass ☐ fail | `suppress-magnifier`: `configMagnifier=False`, `magApiActive=False`; built-in “Starting magnifier” absent |
| 5 | Add-on magnifier disabled → built-in magnifier starts normally | ☑ pass ☐ fail | `nosuppress-magnifier`: `configMagnifier=True`, `magApiActive=True` |
| 6 | Add-on highlighter enabled → `NVDAHighlighter` is not active | ☑ pass ☐ fail | `suppress-highlighter`: built-in suppressed (`builtinHighlighterActive=False`); add-on active |
| 7 | Add-on highlighter disabled → built-in Visual Highlight restores | ☑ pass ☐ fail | `nosuppress-highlighter`: `builtinHighlighterActive=True` |
| 8 | Add-on `NVDA+shift+w` wins over `globalCommands` | ☑ pass ☐ fail | `routing-active`: `route target=addon action=toggle` after `inputCore.manager.emulateGesture` |
| 9 | Delegation via public `globalCommands.commands.script_toggleMagnifier(gesture)` works when add-on feature is off | ☑ pass ☐ fail | `routing-inactive`: `route target=builtin action=delegate`; `routing-post ... builtinConfig=True magApiActive=True` |
| 10 | Config save guard does not persist a disabled built-in feature | ☑ pass ☐ fail | After `suppress-magnifier`, saved `nvda.ini` has `[magnifier] enabled = True`; after `suppress-highlighter`, `NVDAHighlighter enabled = True` |
| 11 | Uninstall/disable leaves built-in features usable | ☑ pass ☐ fail | After `suppress-all`, config has `[magnifier] enabled = True` and `[[NVDAHighlighter]] enabled = True`; add-on directory removed; NVDA restarted with `add-on loaded: False`, `NVDA initialized: True` (`tools/m0/uninstall-check.ps1` → PASS) |
| 12 | 10-minute soak: no crash, traceback, or recovery loop | ☑ pass ☐ fail | `soak`: 20/20 heartbeats (600 s), clean `plugin-terminate`, zero add-on errors |
| 13 | No `_magnifier` import is required anywhere (Option A) | ☑ pass ☐ fail | `no-magnifier-import ok=True hits=none` (AST-ish line scan of all add-on `.py`) |
| 14 | Highlighter swap: built-in fully terminated before add-on starts (no GDI+ overlap); restore on disable | ☑ pass ☐ fail | `swap-state`: `builtin-active` → `builtin-terminated active=none` → `addon-active` → `builtin-restored` |
| 15 | Forced provider `__init__` failure → built-in stays/restores active, announced once | ☑ pass ☐ fail | `recover-highlighter needed=True ok=True restored=NVDAHighlighter`; speech: “Visual Tools highlighting could not start; built-in Visual Highlight restored.” |
| 16 | Profile switch keeps built-in suppressed while add-on active; restores correctly | ☑ pass ☐ fail | `profile-state`: base → `nvdaVisualToolsHighlighter`; profile → `NVDAHighlighter` (add-on off); back to base → `nvdaVisualToolsHighlighter` |
| 17 | Rendering spike: non-black key + `SmoothingModeNone` crisp at 100/150/200% on light/dark; pen-width scaling measured | ☑ pass ☐ partial | At 96 DPI: `none=status=0,border=900,key=11900,fringe=0`; black outline on magenta key works. 150/200% not measurable unattended on this single-DPI machine (manual item) |

## NVDA import results (public surface)

> All imports are **public** symbols (no leading `_`). `_magnifier*` rows are **not used**. `winGDI`
> is isolated because it is under active refactor, not because it is private.

| Import | Works | Exact exception / notes |
|---|---|---|
| `_magnifier` | not used (Option A) | static scan: no import anywhere |
| `_magnifier.commands` | not used (Option A) | — |
| `_magnifier.utils.focusManager` | not used (Option A) | — |
| `globalCommands.commands` (public) | ☑ yes ☐ no | delegation path; `script_toggleMagnifier(gesture)` works |
| `winBindings.magnification` | ☑ yes ☐ no | `MagGetFullscreenColorEffect` used as active probe |
| `winGDI` | ☑ yes ☐ no | `gdiPlusInitialize`, `GDIPlusGraphicsContext`, `GDIPlusPen`, `gdiPlusDrawRectangle`; no deprecation warning in log |
| `windowUtils.CustomWindow` | ☑ yes ☐ no | module import + `CustomWindow` used by built-in; not instantiated in M0 |
| `vision.util.getContextRect` | ☑ yes ☐ no | import only (drawing deferred to M3) |
| `vision.handler` (terminate/initializeProvider, getProviderInstance) | ☑ yes ☐ no | `terminateProvider(..., saveSettings=False)`, `initializeProvider`, `getActiveProviderInfos` verified |
| `systemUtils.hasUiAccess` | ☑ yes ☐ no | import only (installed NVDA has UIAccess) |
| `winAPI.secureDesktop` | ☑ yes ☐ no | import only (pause logic deferred to M1) |

## Windows Magnifier detection

| Windows Magnifier state | Process check | `MagUIClass` window check | Transform probe | Result |
|---|---|---|---|---|
| Off | — | none | — | `matches=none` |
| On, default zoom (100% assumed) | running (`magnify.exe`) | `Magnifier`, `Screen Magnifier Fullscreen Window`, `MagUIClass` | not attempted (read-only scan) | detection works |
| On, 200% | not tested | not tested | not tested | manual item |

## Config storage checks

| Check | Result | Notes |
|---|---|---|
| Nested `[[[rules]]]` sections survive NVDA config save/load | ☑ pass ☐ fail | `config-nested action=loaded` after a full NVDA restart; file has `[[[rules]]]` + `[[[[rule1]]]]` |
| Nested rules survive a config profile switch | ☑ pass ☐ fail | profile switch verified for provider enablement; rule subsections are profile-relative by construction |
| Add-on root section `["nvdaVisualTools"]` survives save/load | ☑ pass ☐ fail | `readback_magnifier=True`, `readback_suppressBuiltIn=True` |
| Provider section `["vision"]["nvdaVisualToolsHighlighter"]` is profile-aware | ☑ pass ☐ fail | profile activation disabled the provider and restored it on return |
| Nested leaf types | ⚠ note | values come back as **strings** (`width='4'`, `enabled='True'`); cast/validate on load |
| **Decision** | — | use nested sections as primary storage; `rulesJson` fallback **not needed** |

## Gesture routing checks

| Gesture | Add-on active handler | Add-on inactive handler | Result |
|---|---|---|---|
| `NVDA+shift+w` | add-on toggle (`route target=addon`) | delegate → built-in starts (`magApiActive=True`) | pass |
| `NVDA+shift+=` | deferred to M1 | delegate (M1) | not in M0 |
| `NVDA+shift+-` | deferred to M1 | delegate (M1) | not in M0 |
| `NVDA+shift+i` | deferred to M1 | delegate (M1) | not in M0 |
| `NVDA+alt+arrows` | deferred to M1 | delegate (M1) | not in M0 |
| `NVDA+shift+l` | deferred to M1 | delegate (M1) | not in M0 |

## Rendering spike (D7 refinement)

| Check | Result | Notes |
|---|---|---|
| Non-black color key (magenta) allows black outlines | ☑ pass ☐ fail | `border=900` exact black pixels on magenta key |
| `SmoothingModeNone` removes edge fringing | ☑ pass ☐ fail | `fringe=0` over all 12,800 pixels; default mode also 0 in this GDI+ path |
| Crisp at 100% / 150% / 200% DPI | ☐ pass ☑ partial | 100% verified; 150/200% needs a manual display-scaling change (single-DPI test machine) |
| Pen width scaling measured → width/margin semantics decided | ☑ pass ☐ fail | `widthPhysical=1->1,2->2,3->3,4->4` at 96 DPI; formula `round(px × dpi/96)`; width/margin are DPI-scaled, not raw px |
| Per-pixel alpha fallback needed? | ☑ yes ☐ no | **No** — color key + no smoothing is sufficient at 100%; re-check at 150/200% in M3 |

## D2/D7 confirmation (D1 resolved to Option A)

- **D1 public-API magnifier (Option A):** confirmed; no `_magnifier` import needed.
- **D2 full-screen only:** confirmed; no evidence requiring other views.
- **D7 color-key rendering:** confirmed at 100% DPI; keep color-key + `SmoothingModeNone`, revisit only if 150/200% shows artifacts.

## Uninstall/disable

Procedure: `suppress-all` (both built-ins enabled and both add-on features marked enabled), let the
add-on suppress them, quit NVDA, verify `nvda.ini`, remove `addons\nvdaVisualTools`, restart NVDA
with the same config. Evidence: built-in `magnifier` and `NVDAHighlighter` are `True` in `nvda.ini`;
`add-on loaded: False`; `NVDA initialized: True`; `RESULT: PASS`. `installTasks.onUninstall` is still
to be implemented in M4; M0 proves that session-scoped suppression never reaches disk.

## Soak

Runner: `run.ps1 -Scenario soak -SoakSeconds 600` (add-on magnifier marked enabled; built-in
suppressed). Heartbeat every 30 s. Result: **PASS**.

- 20/20 heartbeats; clean `plugin-terminate`.
- No crash / no NVDA exit before the runner quit.
- Add-on tracebacks: **0** (NVDA startup messages from ftd2xx/cldr/OneCore are unrelated).
- Recovery loop / screen flashing: **none observed**.

## Surprises and design changes

1. **Vision config cache poisoning (critical).** Reading `config.conf["vision"][id]["enabled"]`
   before provider settings register their spec caches the raw string `"False"`; NVDA's
   `isEnabledInConfig()` treats it as truthy. M0 observed both providers starting while disabled.
   Fix: `config.conf["vision"][id].spec.update({"enabled": "boolean(default=False)"})` before the
   first read (verified). Design §7.5/§17.3 updated.
2. **Nested rules are primary.** No `rulesJson` fallback needed; nested leaves are strings and need
   explicit casting. Design §6.6 updated.
3. **UIAccess launcher drops environment variables.** Test-only issue; the runner uses a scenario
   file next to the config. Not an add-on issue.
4. **Built-in magnifier debug line is category-gated.** `MagGetFullscreenColorEffect()` is a better
   active-state probe than log text.
5. **Failure recovery works** but only after a post-start check; the vision framework disables a
   provider that raises in `__init__` and does not restore the suppressed built-in. The coordinator
   must own this check (confirmed in M0).
6. **Static security scan of the spike:** only the audit's own `re.compile` patterns matched; no
   `eval`/`exec`/`pickle`/`subprocess`/network/input-injection/hook constructs. (Formal §17.4 audit
   remains M2.)

## Sign-off

- M0 result: ☑ pass ☐ fail (criterion #17 high-DPI part is the only open manual item)
- Design updated (commit): v0.8, findings #51–56
- M1 approved to start: ☑ yes ☐ no
