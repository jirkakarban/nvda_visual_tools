# Upstream tracking

This file records every NVDA file the add-on derives from or depends on privately, per decision D1.
It is a living document: update it at every NVDA release and before every add-on release.

> **v0.4 / D1 reopened (§16 of DESIGN.md):** the recommended approach is **Option A — a public-API
> magnifier with no `_magnifier` fork**. If A is confirmed, the "Derived files" table below stays
> **empty** (nothing is forked) and only the small private-import list applies. The derived-files
> table is populated only if Option B (patches) or C (full fork) is chosen instead.

## Pinned baseline

| Item | Value |
|---|---|
| NVDA version | 2026.3.1 |
| Source reference | `nvaccess/nvda` master, November 2026 |
| License | GPL-2.0-or-later |

## Derived files

Populate this table when code is ported in M1/M2. Leave a row empty rather than guessing.

| Add-on path | Upstream path | Upstream version/commit | Reason for fork | Upstream issue/PR | Local changes |
|---|---|---|---|---|---|
| `globalPlugins/nvdaVisualTools/magnifier/base.py` | `source/_magnifier/magnifier.py` | 2026.3.1 (TBD) | Full-screen magnifier core | TBD | TBD |
| `globalPlugins/nvdaVisualTools/magnifier/fullscreen.py` | `source/_magnifier/fullscreenMagnifier.py` | 2026.3.1 (TBD) | Windows Mag API wrapper | TBD | TBD |
| `globalPlugins/nvdaVisualTools/magnifier/focusManager.py` | `source/_magnifier/utils/focusManager.py` | 2026.3.1 (TBD) | Tracking + caret fixes | TBD | TBD |
| `globalPlugins/nvdaVisualTools/magnifier/filterHandler.py` | `source/_magnifier/filterHandler.py` | 2026.3.1 (TBD) | Color filters | TBD | TBD |
| `globalPlugins/nvdaVisualTools/magnifier/spotlight.py` | `source/_magnifier/spotlight.py` | 2026.3.1 (TBD) | Screen overview | TBD | TBD |
| `globalPlugins/nvdaVisualTools/magnifier/errorHandling.py` | `source/_magnifier/errorHandling.py` | 2026.3.1 (TBD) | Conflict/recovery handling | TBD | TBD |
| `globalPlugins/nvdaVisualTools/nvdaCompat.py` | multiple private modules | 2026.3.1 (TBD) | Isolated private imports | n/a | Add-on only |

## Private imports

Recorded by M0. Each import must live in `nvdaCompat.py` and fail gracefully.

| Import | Used for | Fallback if unavailable |
|---|---|---|
| `_magnifier` | Built-in magnifier lifecycle and delegation | Disable add-on magnifier; report error |
| `_magnifier.commands` | Gesture delegation when add-on feature is off | Announce unavailable |
| `winBindings.magnification` | Windows Magnification API | Add-on magnifier unavailable |
| `winGDI` | GDI+ pens and dash styles | Highlighter unavailable |
| `windowUtils.CustomWindow` | Layered highlight window | Highlighter unavailable |
| `vision.util.getContextRect` | Focus/navigator/browse/math rectangles | Highlighter unavailable |
| `systemUtils.hasUiAccess` | Input-transform capability check | Skip `MagSetInputTransform` |
| `winAPI.secureDesktop` | Pause during secure desktop | Best-effort timer guard |

## Upstream contribution policy

- Fixes that benefit all NVDA users are prepared as upstream PRs first.
- The add-on keeps a local copy only until the fix ships in a supported NVDA release.
- When upstream lands an equivalent fix, remove the local patch and record it here.
- Never fork unrelated NVDA modules.
