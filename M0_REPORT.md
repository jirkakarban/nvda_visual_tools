# M0 — Compatibility Spike Report

> Status: **template — not yet executed.**
> This is a throwaway spike, not shippable code. M1 starts only when every exit criterion below is
> marked pass (or the design is updated and re-approved).

## Environment

| Item | Value |
|---|---|
| Date | |
| Windows version / build | |
| NVDA version / build | 2026.3.1 |
| NVDA installed or portable | |
| Display DPI / scale | |
| Monitor layout | |
| Windows Magnifier state | off / 100% / 200% |
| Add-on path | |

## Exit criteria

Record evidence (log lines, screenshots, exact exceptions) for each item.

| # | Criterion | Result | Evidence / notes |
|---|---|---|---|
| 1 | `globalPlugins/nvdaVisualTools/` package with minimal `GlobalPlugin` loads and terminates cleanly | ☐ pass ☐ fail | |
| 2 | No-op `visionEnhancementProviders/nvdaVisualToolsHighlighter.py` provider is discovered | ☐ pass ☐ fail | |
| 3 | Provider can be enabled/disabled from Settings → Vision and terminates without traceback | ☐ pass ☐ fail | |
| 4 | Add-on magnifier enabled → `_magnifier.initialize()` does not start the built-in | ☐ pass ☐ fail | |
| 5 | Add-on magnifier disabled → built-in magnifier starts normally | ☐ pass ☐ fail | |
| 6 | Add-on highlighter enabled → `NVDAHighlighter` is not active | ☐ pass ☐ fail | |
| 7 | Add-on highlighter disabled → built-in Visual Highlight restores | ☐ pass ☐ fail | |
| 8 | Add-on `NVDA+shift+w` wins over `globalCommands` | ☐ pass ☐ fail | |
| 9 | Delegation via public `globalCommands.commands.script_toggleMagnifier(gesture)` (or dynamic unbinding) works when add-on feature is off | ☐ pass ☐ fail | |
| 10 | Config save guard does not persist a disabled built-in feature | ☐ pass ☐ fail | |
| 11 | Uninstall/disable leaves built-in features usable | ☐ pass ☐ fail | |
| 12 | 10-minute soak: no crash, traceback, or recovery loop | ☐ pass ☐ fail | |
| 13 | No `_magnifier` import is required anywhere (Option A) | ☐ pass ☐ fail | |
| 14 | Highlighter swap: built-in fully terminated before add-on starts (no GDI+ overlap); restore on disable | ☐ pass ☐ fail | |
| 15 | Forced provider `__init__` failure → built-in stays/restores active, announced once | ☐ pass ☐ fail | |
| 16 | Profile switch keeps built-in suppressed while add-on active; restores correctly | ☐ pass ☐ fail | |
| 17 | Rendering spike: non-black key + `SmoothingModeNone` crisp at 100/150/200% on light/dark; pen-width scaling measured | ☐ pass ☐ fail | |

## NVDA import results (public surface)

> v0.5: all imports below are **public** symbols (no leading `_`). The magnifier is public-API; the
> `_magnifier*` rows are **not used**. `winGDI` is isolated in `nvdaCompat.py` because it is under
> active refactor, not because it is private. `globalCommands.commands` is the delegation path.

| Import | Works | Exact exception / notes |
|---|---|---|
| `_magnifier` | not used (Option A) | |
| `_magnifier.commands` | not used (Option A) | |
| `_magnifier.utils.focusManager` | not used (Option A) | |
| `globalCommands.commands` (public) | ☐ yes ☐ no | delegation path |
| `winBindings.magnification` | ☐ yes ☐ no | |
| `winGDI` | ☐ yes ☐ no | check for deprecation warnings |
| `windowUtils.CustomWindow` | ☐ yes ☐ no | |
| `vision.util.getContextRect` | ☐ yes ☐ no | |
| `vision.handler` (terminate/initializeProvider, getProviderInstance) | ☐ yes ☐ no | exclusivity |
| `systemUtils.hasUiAccess` | ☐ yes ☐ no | |
| `winAPI.secureDesktop` | ☐ yes ☐ no | |

## Windows Magnifier detection

| Windows Magnifier state | Process check | `MagUIClass` window check | Transform probe | Result |
|---|---|---|---|---|
| Off | | | | |
| On, 100% | | | | |
| On, 200% | | | | |

## Config storage checks

| Check | Result | Notes |
|---|---|---|
| Nested `[[[rules]]]` sections survive NVDA config save/load | ☐ pass ☐ fail | If fail, use `rulesJson` fallback (§6.6) |
| Nested rules survive a config profile switch | ☐ pass ☐ fail | configSpec declares only `enabled`; extra scalars proven, nested sections not |
| Add-on root section `["nvdaVisualTools"]` survives save/load | ☐ pass ☐ fail | |
| Provider section `["vision"]["nvdaVisualToolsHighlighter"]` is profile-aware | ☐ pass ☐ fail | |

## Gesture routing checks

| Gesture | Add-on active handler | Add-on inactive handler | Result |
|---|---|---|---|
| `NVDA+shift+w` | | | |
| `NVDA+shift+=` | | | |
| `NVDA+shift+-` | | | |
| `NVDA+shift+i` | | | |
| `NVDA+alt+arrows` | | | |
| `NVDA+shift+l` | | | |

## Rendering spike (D7 refinement)

| Check | Result | Notes |
|---|---|---|
| Non-black color key (magenta) allows black outlines | ☐ pass ☐ fail | |
| `SmoothingModeNone` removes edge fringing on light background | ☐ pass ☐ fail | |
| Crisp at 100% / 150% / 200% DPI | ☐ pass ☐ fail | |
| Pen width scaling measured → width/margin semantics decided | ☐ pass ☐ fail | record physical vs DPI-scaled choice (§6.4) |
| Per-pixel alpha fallback needed? | ☐ yes ☐ no | if yes, update D7 before M1 |

## D2/D7 confirmation (D1 resolved to Option A)

- **D1 public-API magnifier (Option A):** resolved; M0 verifies no `_magnifier` import is needed.
- **D2 full-screen only:** confirmed / needs change:
- **D7 color-key rendering:** confirmed / switch to per-pixel alpha:

## Surprises and design changes

Record any assumption that failed and the design section that must change before M1.

## Sign-off

- M0 result: ☐ pass ☐ fail
- Design updated (commit): 
- M1 approved to start: ☐ yes ☐ no
