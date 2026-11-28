# Upstream tracking

This file records every NVDA file the add-on derives from or depends on privately, per decision D1.
It is a living document: update it at every NVDA release and before every add-on release.

> **v0.4 / D1 = Option A (confirmed, §16 of DESIGN.md):** the magnifier is a **public-API
> implementation with no `_magnifier` fork**. No NVDA source file is copied, so the "Derived files"
> table stays **empty**. Only the small private/supported import list below applies. Built-in
> magnifier control and gesture delegation use public `config` and `globalCommands.commands`.

## Pinned baseline

| Item | Value |
|---|---|
| NVDA version | 2026.3.1 |
| Source reference | `nvaccess/nvda` master, November 2026 |
| License | GPL-2.0-or-later |

## Derived files

**Empty under Option A.** Nothing is forked. If the strategy ever changes to Option B (patches) or
C (full fork), populate this table with every divergent file, its upstream version, and the reason.

| Add-on path | Upstream path | Upstream version/commit | Reason for fork | Upstream issue/PR | Local changes |
|---|---|---|---|---|---|
| _(none — Option A)_ | | | | | |

## Private / supported imports

Recorded by M0. Each private import must live in `nvdaCompat.py` and fail gracefully. Public symbols
are listed for completeness but do not need the compatibility shim.

| Import | Public / private | Used for | Fallback if unavailable |
|---|---|---|---|
| `globalCommands.commands` | public | Built-in magnifier toggle / gesture delegation when add-on feature is off | Announce unavailable |
| `config.conf["magnifier"]` | public | Session-scoped suppression of the built-in magnifier | n/a |
| `winBindings.magnification` | public (ctypes over OS API) | Windows Magnification API | Add-on magnifier unavailable |
| `winGDI` | private/supported | GDI+ pens and dash styles | Highlighter unavailable |
| `windowUtils.CustomWindow` | private/supported | Layered highlight window | Highlighter unavailable |
| `vision.util.getContextRect` | private/supported | Focus/navigator/browse/math rectangles | Highlighter unavailable |
| `systemUtils.hasUiAccess` | private/supported | Input-transform capability check | Skip `MagSetInputTransform` |
| `winAPI.secureDesktop` | supported | Pause during secure desktop | Best-effort timer guard |
| `_magnifier` | **not used (Option A)** | — | — |

## Upstream contribution policy

- No community membership is required to contribute (GPL-2.0-or-later); the add-on store is the
  sanctioned distribution path for non-team developers.
- Upstream contributions are **opportunistic, never a dependency**: the add-on ships and works on its
  own regardless of whether any PR is merged.
- A generally-useful fix that is merged upstream reduces maintenance; record it here.
- Never fork unrelated NVDA modules.
