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
| 9 | Delegation to `_magnifier.commands.toggleMagnifier()` works when add-on feature is off | ☐ pass ☐ fail | |
| 10 | Config save guard does not persist a disabled built-in feature | ☐ pass ☐ fail | |
| 11 | Uninstall/disable leaves built-in features usable | ☐ pass ☐ fail | |
| 12 | 10-minute soak: no crash, traceback, or recovery loop | ☐ pass ☐ fail | |

## Private API import results

> v0.4 / D1: under the recommended Option A (public-API magnifier) the `_magnifier*` rows are **not
> required** and should be marked "not used". They apply only if Option B/C is chosen. The remaining
> rows are the small private/supported surface the highlighter and OS integration need.

| Import | Works | Exact exception / notes |
|---|---|---|
| `_magnifier` | ☐ yes ☐ no | |
| `_magnifier.commands` | ☐ yes ☐ no | |
| `_magnifier.utils.focusManager` | ☐ yes ☐ no | |
| `winBindings.magnification` | ☐ yes ☐ no | |
| `winGDI` | ☐ yes ☐ no | |
| `windowUtils.CustomWindow` | ☐ yes ☐ no | |
| `vision.util.getContextRect` | ☐ yes ☐ no | |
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

## D1/D2/D7 confirmation

- **D1 hybrid fork:** confirmed / needs change:
- **D2 full-screen only:** confirmed / needs change:
- **D7 color-key rendering:** confirmed / switch to per-pixel alpha:

## Surprises and design changes

Record any assumption that failed and the design section that must change before M1.

## Sign-off

- M0 result: ☐ pass ☐ fail
- Design updated (commit): 
- M1 approved to start: ☐ yes ☐ no
