# Upstream tracking

This file records every NVDA file the add-on derives from or depends on privately, per decision D1.
It is a living document: update it at every NVDA release and before every add-on release.

> **v0.5 / D1 = Option A (confirmed, §16 of DESIGN.md):** the magnifier is a **public-API
> implementation with no `_magnifier` fork**. No NVDA source file is copied, so the "Derived files"
> table stays **empty**. The highlighter likewise has **no private imports** — every NVDA symbol it
> uses is public; `winGDI` is isolated only because it is under active refactor. Built-in magnifier
> control and gesture delegation use public `config` and `globalCommands.commands`.

## Pinned baseline

| Item | Value |
|---|---|
| NVDA version | 2026.1, 2026.2, 2026.3.2 runtime-tested (portable) and 2026.3.2 installed; 2026.3.1 historical M0 baseline |
| Source reference | `nvaccess/nvda` `release-2026.3.2` tag for post-review checks (M0/highlighter v0.5 used `release-2026.3.1`) |
| License | GPL-2.0-or-later |

## Derived files

**Empty under Option A.** Nothing is forked. If the strategy ever changes to Option B (patches) or
C (full fork), populate this table with every divergent file, its upstream version, and the reason.

| Add-on path | Upstream path | Upstream version/commit | Reason for fork | Upstream issue/PR | Local changes |
|---|---|---|---|---|---|
| _(none — Option A)_ | | | | | |

## NVDA import surface (all public)

Recorded by M0. Per the developer guide, every symbol below is **public** (no leading `_`). They are
routed through `nvdaCompat.py` for refactor safety (especially `winGDI`) and must fail gracefully.
There are **no private imports** under Option A.

**M0 status (NVDA 2026.3.1):** every import below loaded successfully; `winGDI` produced no
deprecation warning. The static scan of all add-on `.py` files found **no `_magnifier` import**.
See `M0_REPORT.md` for evidence.

| Import | Public / private | Used for | Fallback if unavailable |
|---|---|---|---|
| `globalCommands.commands` | public | Built-in magnifier toggle / gesture delegation when add-on feature is off | Announce unavailable |
| `config.conf["magnifier"]` | public | Session-scoped suppression of the built-in magnifier | n/a |
| `winBindings.magnification` | public (ctypes over OS API) | Windows Magnification API | Local `magnification.dll` fallback for transform APIs missing in NVDA 2026.1; otherwise add-on magnifier unavailable |
| `winGDI` | public (active refactor) | GDI+ pens and dash styles | Highlighter unavailable |
| `windowUtils.CustomWindow` | public | Layered highlight window | Highlighter unavailable |
| `vision.util.getContextRect` | public | Focus/navigator/browse/caret rectangles | Highlighter unavailable |
| `vision.handler` | public | Built-in highlighter terminate/initialize; active-instance check | Announce unavailable |
| `systemUtils.hasUiAccess` | public | Input-transform capability check | Skip `MagSetInputTransform` |
| `winAPI.secureDesktop` | public | Pause during secure desktop | Best-effort timer guard |
| `winAPI.messageWindow.pre_handleWindowMessage` / `WindowMessage` | public | Refresh magnifier geometry on display changes | No automatic refresh |
| `Magnification.dll!MagGetFullscreenTransform` | documented OS API (local ctypes prototype) | Read-only conflict probe | Inconclusive; rely on window check |
| `screenCurtain.screenCurtain` (public instance, `.enabled`) | public | Coordinate color effect with Screen Curtain; fail closed on read error | Treat curtain as active (refuse start) |
| `extensionPoints.post_mathNavigation` (provider callback) | public (NVDA 2026.3+) | Math navigation outline retargeting | Registered only when present; highlighter still starts on 2026.1/2 |
| `winUser.isWindowVisible` / `winUser.getGUIThreadInfo(0).hwndFocus` | public | Detect a focus object left in a hidden popup (e.g. a collapsed drop-down list) | Keep the outline on the last rectangle |
| `NVDAObjects.IAccessible.getNVDAObjectFromEvent` (lazy import) | public | Resolve the actual focused control when NVDA's cached focus object is a hidden popup item | Clear the stale focus outline |
| `addonHandler.initTranslation` / translated manifest / `doc/<lang>` help | public | Localization: English + Czech (§9.2) | English fallback (built in) |
| `controlTypes.Role.displayString` | public | Translated role labels in the rule editor (NVDA core translations, incl. Czech) | Raw enum name |
| `_magnifier` | **not used (Option A)** | — | — |

## Upstream contribution policy

- No community membership is required to contribute (GPL-2.0-or-later); the add-on store is the
  sanctioned distribution path for non-team developers.
- Upstream contributions are **opportunistic, never a dependency**: the add-on ships and works on its
  own regardless of whether any PR is merged.
- A generally-useful fix that is merged upstream reduces maintenance; record it here.
- Never fork unrelated NVDA modules.

## Supply-chain / security posture (DESIGN.md §17)

- Runtime dependencies: Python standard library + NVDA public APIs only. **No third-party packages,
  no bundled native binaries, no network code, no self-update mechanism.**
- System DLLs are loaded only via NVDA `winBindings` or standard system search (no DLL planting).
- The §17.4 forbidden-construct audit runs at M2, at M5 before add-on store submission, and at every
  NVDA release (§16.6). Record audit results alongside this file each release.
