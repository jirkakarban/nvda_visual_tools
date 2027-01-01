# NVDA Visual Tools - Design Document (v0.17, post-v1 review hardening and reading feasibility)

> Status: **D1–D7 resolved** (§12). D1 = **Option A: public-API magnifier, no `_magnifier` fork**
> (maintenance review §16; confirmed by maintainer). M0–M4 are implemented; M5 release evidence remains
> the v1 gate. Post-v1 reading modes A/C/B are specified in `ASSISTIVE_READING_MODES_DESIGN.md` and
> implemented through M6–M9; M10 automated hardening/release verification is recorded in
> `M10_RELEASE_REPORT.md`, with the manual environment matrix and store submission still pending.
> Review basis: NVDA 2026.3.1 installed build plus `nvaccess/nvda` `release-2026.3.1` tag sources
> (highlighter review v0.5 verified against the exact release, not master).
> Revision history: v0.1 draft; v0.2 post-review corrections; v0.3 decisions resolved + fix matrix +
> M0 plan; v0.4 maintenance/private-API review (§16), D1 resolved to Option A; v0.5 highlighter
> review (§6, §7.5) against release-2026.3.1; v0.6 GUI access (§9.1) and localization (§9.2,
> English + Czech required); v0.7 security review (§17, binding rules + audit); v0.8 M0 compatibility
> spike executed on NVDA 2026.3.1 (findings #51–56; see `M0_REPORT.md`); v0.9 M1 public-API
> full-screen magnifier implemented and tested (finding #57); v0.10 M2 hardening (findings #58–60:
> config fuzzing, CPU measurement, curtain/exception isolation); v0.11 M3 highlighter verified
> (findings #61–62: outlines, per-role rule, click-through, failure recovery); v0.12 M4 settings
> panels/rule editor/provider control (findings #64–66); v0.13 post-release fixes; v0.14 post-v1
> reading integration (§18); v0.15 reading API/lifecycle feasibility corrections; v0.16 one Visual
> Tools settings category for magnifier and reading; v0.17 post-v1 review hardening (non-blocking
> highlighter teardown/GDI+ handoff, per-profile suppression snapshots and reset handling, fail-closed
> hooks, UI diagnostics/warnings, manifest API version format). Findings in §14.

## 0. Review verdict

The overall direction is sound: use the **Windows Magnification API** for magnification and a
**custom `VisionEnhancementProvider`** for per-type outlines. However, v0.1 contained several
technical assumptions that would fail during implementation:

1. The proposed add-on package layout is not importable by NVDA, and a top-level `_magnifier`
   package would not shadow NVDA's `_magnifier` — it would simply not load.
2. The built-in magnifier's configuration path was wrong, startup ordering was not considered,
   and the design could leave the built-in magnifier permanently disabled after uninstall.
3. Gesture takeover was not addressed, so `NVDA+shift+w` and `NVDA+shift+=` would still control
   the built-in magnifier.
4. "Reimplement from scratch" would duplicate fixes that already exist upstream and would depend
   on private NVDA modules; the fork/upstream strategy needs an explicit decision.
5. The highlighter's "object type" model, overlap rules, DPI handling, math/browse-mode context,
   and settings storage were underspecified.

The revised design below fixes these points, resolves the open decisions D1–D7 (§12), adds an
explicit known-issue fix matrix (§5.9), and defines a compatibility spike (M0) before feature work.

## 1. Goals

1. **Replace NVDA's built-in full-screen magnifier** with an add-on magnifier that:
   - uses the Windows Magnification API (no proprietary renderer);
   - keeps all full-screen commands working (zoom, filters, panning, overview, follow modes);
   - fixes or mitigates the issues that matter most to low-vision users:
     conflict detection, tracking freezes, flicker/recovery loops, caret tracking, configurable
     zoom step, and early exit from screen overview;
   - degrades gracefully when the OS API cannot do something (smooth edges, UIAccess input remap).
2. **Enhanced per-type highlighting** of the currently highlighted object(s):
   - border color, width, dash style, and margin per object type;
   - outline only (no background fill in v1);
   - contexts: system focus, navigator object, browse-mode cursor (including OCR/math).
3. **Mutual exclusivity** with the built-in features:
   - when the add-on magnifier is active, NVDA's magnifier is stopped and suppressed;
   - when the add-on highlighter is active, NVDA's Visual Highlight provider is stopped and suppressed;
   - suppression is **session-scoped** and never leaves a built-in feature disabled on disk.

## 2. Scope and non-goals

### In scope (v1)

- Full-screen magnifier with feature parity for the built-in full-screen view:
  zoom 1.0–50.0, color filters, follow mouse/focus/review/navigator, center/relative tracking,
  manual panning, screen overview, configurable zoom step.
- Per-type outlines for focus/navigator/browse-mode, with a settings panel.
- Session-scoped suppression of the built-in magnifier and Visual Highlight.
- Gesture routing so the built-in magnifier cannot be started accidentally while the add-on
  magnifier is active.
- Diagnostics: status, last error, "restore built-in features" action.
- Localization: **all user-visible text in English (source) and Czech (`cs`)** — settings panels,
  script descriptions, announcements, help, manifest metadata (§9.2).
- Security hardening: no known vulnerability classes introduced; binding rules, per-surface
  analysis, and audits in §17.

### Out of scope (v1)

- Fixed, docked, and lens magnifier views (the built-in has all four; see §12 decision D2).
- Background fills (outlines only). The renderer is designed so fills can be added later.
- Custom screen capture / DXGI rendering, smooth-edge font enhancement, or proprietary effects.
- Highlighting every object on screen; only the current context objects are outlined.
- Highlighting the physical caret, mouse pointer, or foreground object as separate contexts
  (v1.1 candidates — the public extension points exist; see §6.8).
- Multi-monitor magnification beyond best-effort primary-display support.
- Reporting Windows Magnifier actions (that is the separate `winMag` add-on's job).

## 3. Verified NVDA facts (review evidence)

These were verified against the installed build and current NVDA sources; they drive the design.

| Fact | Evidence |
|---|---|
| Add-ons may extend only `appModules`, `brailleDisplayDrivers`, `globalPlugins`, `synthDrivers`, `visionEnhancementProviders`. | `source/addonHandler/packaging.py`, `initializeModulePackagePaths()` |
| A global plugin may be a package: `globalPlugins/<name>/__init__.py` defining `GlobalPlugin`. | `source/globalPluginHandler.py`, `listPlugins()` |
| Vision providers are discovered from `visionEnhancementProviders` and must expose a `VisionEnhancementProvider` class with a unique settings ID. | `source/vision/visionHandler.py`, `_getProvidersFromFileSystem()` |
| The vision handler singleton is `vision.handler`; provider list is populated in a queued `postGuiInit`, so `getProviderInfo()` may raise `LookupError` during plugin init. | `source/vision/__init__.py`, `source/vision/visionHandler.py` |
| The built-in highlighter provider ID is `NVDAHighlighter`; `terminateProvider()` disables it in config, `initializeProvider()` re-enables it. | `source/visionEnhancementProviders/NVDAHighlighter.py`, `source/vision/visionHandler.py` |
| The built-in magnifier config is top-level `config.conf["magnifier"]` (`enabled`, `zoom`, `filter`, follow flags, `magnifiedView`, `panStep`), not `config.conf["vision"]`. | `source/config/configSpec.py`, `source/_magnifier/config.py` |
| Global plugins initialize before `_magnifier.initialize()` at NVDA startup. | `source/core.py` (plugin init ~line 923, magnifier init ~line 1067) |
| Global-plugin scripts are searched before `globalCommands`, so an add-on can shadow built-in magnifier gestures. | `source/scriptHandler.py`, `_findScript()` |
| The built-in magnifier has four views: fullscreen, fixed, docked, lens. | `source/_magnifier/__init__.py`, `createMagnifier()` |
| Current master already has a 12 ms timer, capped recovery (`_MAX_RECOVERY_ATTEMPTS = 1`), secure-desktop pause, screen-curtain handling, and a caret end-of-line fallback. | `source/_magnifier/magnifier.py`, `fullscreenMagnifier.py`, `utils/focusManager.py` |
| `MagSetInputTransform` requires UIAccess; the installed NVDA has it, portable copies may not. | `source/_magnifier/fullscreenMagnifier.py`, `systemUtils.hasUiAccess()` |
| A `MagUIClass` check is **not** in current master; issue #21152 / PR #21153 are still relevant. | source search, issue tracker |
| The built-in highlighter uses a topmost layered window with `SetLayeredWindowAttributes` color-key transparency and GDI+ pens; `HighlightStyle` includes a margin. | `source/visionEnhancementProviders/NVDAHighlighter.py` |
| Provider settings live under `config.conf["vision"][providerId]` and are profile-aware. | `source/config/configSpec.py`, `source/vision/providerBase.py` |
| `config.pre_configSave`, `post_configSave`, `post_configProfileSwitch(prevConf=...)`, and `pre/post_configReset` are available. There is no public pre-profile-switch event. | `source/config/__init__.py` |
| Public API = all NVDA symbols except underscore-prefixed ones, transitive imports, and packages. Private (any leading `_`, incl. `_magnifier`) "may change or disappear in any release without notice… at their own risk." | installed `developerGuide.html`, "Add-on API stability" |
| Signature-breaking API changes are allowed only in the annual `.1` release; minor/patch releases preserve signatures but may change behavior. Breaks are preceded by deprecation warnings and listed in "Changes for Developers." | installed `developerGuide.html`, "The API release cycle" |
| An add-on loads only if `minimumNVDAVersion <= current` AND `lastTestedNVDAVersion >= BACK_COMPAT_TO`; otherwise it is blocked until re-tested and the manifest is bumped. | `source/addonHandler/addonVersionCheck.py`, `isAddonCompatible()` |
| The built-in highlighter color key is **black (0)** with `LWA_ALPHA \| LWA_COLORKEY` and default (anti-aliased) GDI+ smoothing → black outlines are impossible and edges fringe toward black on light backgrounds. | `source/visionEnhancementProviders/NVDAHighlighter.py`, `HighlightWindow` |
| `winGDI.gdiPlusInitialize/gdiPlusTerminate` use a **single global token, not refcounted** — overlapping providers shut down GDI+ for each other. | `source/winGDI.py` |
| `VisionHandler.terminateProvider(info, saveSettings=True)` saves settings, sets `enabled=False`, and **recreates all extension points** (remaining providers re-register). `initializeProvider` disables a provider in config if its `__init__` raises; startup errors are swallowed by `handleConfigProfileSwitch`. | `source/vision/visionHandler.py` |
| `vision.initialize()` runs **before** `globalPluginHandler.initialize()`, but provider start is deferred to a queued `postGuiInit` that runs after plugin init → config-only suppression in `GlobalPlugin.__init__` works. | `source/core.py` (~845 vs ~934), `VisionHandler.__init__` |
| `configSpec.py` declares only `enabled = boolean` under `[vision][[__many__]]`; the built-in stores extra scalar keys and NVDA validates with `preserve_errors=True`. Nested rule subsections are unproven. | `source/config/configSpec.py`, `source/config/__init__.py` |
| Math content arrives as an explicit rect via `post_mathNavigation` (None on exit) and is drawn as the BROWSEMODE context; `Context` has no MATH member. `getContextRect` supports FOCUS/NAVIGATOR/REVIEW/BROWSEMODE/CARET/MOUSE. | `source/vision/visionHandlerExtensionPoints.py`, `vision/util.py`, `vision/constants.py` |
| A provider's settings panel is constructed with `(parent, providerControl: VisionProviderStateControl)`; the built-in applies enable/disable immediately on checkbox via `providerControl.startProvider/terminateProvider`. | `source/vision/providerBase.py`, `NVDAHighlighterGuiPanel` |
| `winGDI` is under active refactor: a `__getattr__` deprecation layer moves symbols to `winBindings`/`winAPI`; its pen/graphics helpers are the stable core. | `source/winGDI.py` |

## 4. Architecture

```text
nvdaVisualTools (add-on)
├── manifest.ini
├── globalPlugins/
│   └── nvdaVisualTools/
│       ├── __init__.py              # GlobalPlugin: lifecycle, gesture routing
│       ├── coordinator.py           # session-scoped exclusivity state machine
│       ├── magnifier/
│       │   ├── __init__.py
│       │   ├── base.py              # public-API magnifier core (no _magnifier fork)
│       │   ├── fullscreen.py        # Windows Magnification API wrapper
│       │   ├── focusManager.py      # tracking reimplemented on public APIs + caret fixes
│       │   ├── filterHandler.py
│       │   ├── spotlight.py
│       │   ├── errorHandling.py
│       │   └── config.py            # add-on magnifier settings
│       ├── nvdaCompat.py            # isolated public imports, refactor-prone winGDI (no _magnifier)
│       ├── highlightWindow.py       # shared layered window + GDI+ renderer
│       ├── objectTypes.py           # role/rule matching and style lookup
│       ├── settingsPanels.py
│       └── shared.py                # constants/state only (no provider imports)
├── visionEnhancementProviders/
│   └── nvdaVisualToolsHighlighter.py  # provider; imports globalPlugins.nvdaVisualTools.shared
├── installTasks.py                  # onUninstall: restore built-in features
├── locale/
│   ├── nvda.pot                     # extracted strings (repo only)
│   └── cs/
│       ├── manifest.ini             # Czech summary/description for add-on manager
│       └── LC_MESSAGES/nvda.po/.mo  # Czech UI catalog (English = source, no catalog)
└── doc/
    ├── en/readme.html               # help; NVDA resolves doc/<lang>/<docFileName>
    └── cs/readme.html
```

### Why this layout

> **Repository note (post-restructure):** the repository follows the NV Access `AddonTemplate`
> convention — everything that ships in the bundle lives under `addon/` at the repository root
> (e.g. `addon/globalPlugins/...`). Paths in this document are **bundle-relative** (what NVDA sees
> after installation) unless stated otherwise, so `globalPlugins/nvdaVisualTools/` means
> `addon/globalPlugins/nvdaVisualTools/` in the repository. Build, test, and report tooling
> (`tools/`, `tests/`, `docs/`) stays outside `addon/` and never enters the bundle.

- `globalPlugins/nvdaVisualTools/` is a package, so `globalPlugins.nvdaVisualTools.*` is importable
  through NVDA's extended package path. A top-level `_magnifier/` at the add-on root is **not**
  importable and must not be used.
- Do not name any add-on package `_magnifier` or `vision`; those are NVDA private/package names and
  create confusion even when they do not technically collide.
- The vision provider module must live in `visionEnhancementProviders/`. It imports only
  `globalPlugins.nvdaVisualTools.shared` (constants/state), never the plugin `__init__`, to avoid a
  circular import.
- The magnifier is owned by the global plugin, not by a vision provider. The highlighter is owned by
  the vision framework, not by the global plugin.
- Shared rendering code lives in `highlightWindow.py` so a future caret/mouse context can reuse it.

Alternative (acceptable but less conventional): put the shared code in a top-level
`nvdaVisualTools/` package and load it with `addonHandler.getCodeAddon().loadModule(...)`.
The package-under-`globalPlugins` layout is preferred because it uses NVDA's documented extension point.

> **Note (v0.5 / D1 = A, confirmed):** the `magnifier/` subtree is a **public-API implementation with no
> `_magnifier` port**. `nvdaCompat.py` holds only the small public import surface the highlighter
> and OS integration need (`winGDI`, `windowUtils`, `vision.util`, `systemUtils`, `winAPI.secureDesktop`).
> There is no forked NVDA code. Built-in start/stop and gesture delegation go through the public
> `globalCommands.commands` object and `config`, never through `_magnifier`.

### Implementation guardrails

These are non-negotiable rules for every milestone:

1. **No `_magnifier` import at all (D1 = A); isolate the refactor-prone public surface.** The
   highlighter/OS imports (`winGDI`, `windowUtils`, `vision.util`, `vision.handler`,
   `systemUtils.hasUiAccess`, `winAPI.secureDesktop`) are all **public** symbols (no leading `_`), but
   route them through `nvdaCompat.py` with a comment naming the pinned NVDA version — `winGDI` in
   particular is being refactored. Built-in magnifier control uses public `config` and
   `globalCommands.commands`, never `_magnifier`.
2. **All built-in suppression goes through `coordinator.py`.** No other module may change built-in
   `config`, call `NVDAHighlighter.enableInConfig()`, or `vision.handler.terminateProvider()`.
   **Never let the built-in and add-on highlighter instances overlap:** GDI+ uses a single global
   token, so fully terminate one before starting the other (§7.5).
3. **Never persist a disabled built-in feature.** Suppression is in memory, guarded across config
   saves, and restored on terminate/uninstall. A stale snapshot may repair, never break, startup.
4. **Every magnifier gesture is routed.** If the add-on magnifier is active, the add-on handles it;
   otherwise the built-in handler is called. No gesture may silently do nothing.
5. **Every setting is validated on load.** Invalid colors, widths, roles, priorities, or schema
   versions fall back to defaults and log a warning; never raise during provider startup.
6. **No feature code before M0 passes.** M0 is a throwaway spike; its report updates this design
   before M1 begins.
7. **Security rules (§17) are binding on every line of code.** No `eval`/`exec`/`pickle` on external
   data, no subprocess/network/hooks/input synthesis, click-through outline overlays, secure-desktop
   pause, system DLLs only. Static security audit at M2 and again at M5 (§17.4).

## 5. Magnifier design

### 5.1 Backend

Use the Windows Magnification API through NVDA's `winBindings.magnification`:

- `MagInitialize` / `MagUninitialize`
- `MagSetFullscreenTransform` (zoom + origin)
- `MagSetFullscreenColorEffect` (filters)
- `MagSetInputTransform` (only when UIAccess is available)

The add-on does not render screen content. The OS compositor magnifies; the add-on computes
coordinates and applies transforms. This keeps the implementation public-API-only and avoids a
custom capture pipeline.

### 5.2 Strategy: public-API magnifier, no `_magnifier` fork (D1 = A, confirmed)

The maintenance review (§16) showed `_magnifier` is the only strongly-private, actively-changing
dependency in the design, and forking it is the dominant recurring cost for a solo developer outside
the NVDA community. **D1 is resolved to Option A:**

- Build the magnifier on the **Windows Magnification API** plus NVDA's **public** APIs (`api`,
  `NVDAObjects`, `controlTypes`, `config`, `ui`) and **documented extension points**
  (`post_focusChange`, `post_reviewMove`, …). **Do not import `_magnifier`** — not for the core, not
  for tracking, not for delegation.
- **Mutual exclusion** is achieved through `config.conf["magnifier"]` (session-scoped, §7) and gesture
  shadowing, never through `_magnifier` internals.
- **Gesture delegation when the add-on feature is off** uses the public built-in command object
  `globalCommands.commands` (e.g. `script_toggleMagnifier(gesture)`), or dynamically binds/unbinds our
  gestures via `ScriptableObject.bindGesture`/`removeGestureBinding` so the built-in handles them
  natively. Both are public; M0 confirms which is cleaner (§13).
- **Tracking** is reimplemented against public APIs. Port the *algorithm and test cases* of the
  built-in `FocusManager` conceptually (priority ordering, mouse-drag priority, focus stickiness,
  caret fallback, RTL, COM/UIA error handling) — do not copy the private module and do not blind-rewrite.

Standing rules:

- Isolate any private NVDA import in `nvdaCompat.py`. Under Option A this is only the small
  highlighter/OS surface: `winGDI`, `windowUtils`, `vision.util`, `systemUtils`, `winAPI.secureDesktop`.
- Pin development to NVDA 2026.3.1; gate startup on a supported-version check; log a clear warning
  (do not crash) on untested versions.
- Audit the issue list against the pinned version before claiming a fix; several v0.1 "fixes" are
  already upstream.
- Keep `UPSTREAM.md` accurate: under Option A no NVDA file is forked, so its derived-files table stays
  empty; record only the small public import surface.

**Upstream contribution policy (answers "should I update NVDA directly?"):** contributing is allowed
without any community membership (GPL-2.0-or-later), and a merged upstream fix lets you drop a local
copy. But upstream acceptance is slow and uncertain for an outsider, so it must be **opportunistic,
never a dependency**: the add-on ships and works on its own regardless of whether any PR is merged.

### 5.3 Tracking targets

Independently toggleable: system focus, caret (within focus), review cursor, navigator object, mouse.

Caret policy (fixes #20821, addresses #20360):

1. If the focused object has a usable caret (`api.getCaretPosition()`), track the caret.
2. If the caret is collapsed at end-of-line, use the previous character's right edge (equivalent of
   the built-in end-of-line fallback).
3. If caret retrieval fails (UIA `COMError`, `NotImplementedError`, etc.), fall back to the focus
   object rectangle, then to the last valid position.
4. Expose a "prefer caret over focus rectangle" toggle. Do **not** add a separate "follow caret"
   source that competes with focus; that would duplicate the existing priority logic.
5. Rate-limit failure logs and back off after repeated failures; never let a failing caret query
   stop the magnifier loop.

### 5.4 Conflict detection

The current API probe (`MagSetFullscreenTransform`) only detects another magnifier when that
magnifier holds the transform. Windows Magnifier at 100% may not, which is issue #21152.

Use a layered check:

1. **Window check**: best-effort enumeration for the Windows Magnifier window classes
   (`MagUIClass` / names containing `Magnifier`; undocumented class names, so not the only check).
2. **Transform probe**: read the current full-screen transform with the documented OS getter and
   treat a non-neutral level/offset as a conflict. A failed probe is inconclusive.
   A separate `Magnify.exe` process check is intentionally omitted because it would require
   `OpenProcess`, which §17.2 forbids.
4. If any check indicates a conflict, refuse to start with a clear message. Do not retry in a loop.

If all checks are inconclusive, start and let the first real transform fail; the normal recovery
path then stops the magnifier with the existing message.

### 5.5 Tracking robustness and recovery

- Wrap each timer tick and each event handler in exception isolation; keep the last valid position.
- Use a configurable timer (default 30 ms, 10–1000 ms allowed), 5 consecutive errors before stopping,
  and no automatic restart loop. Do not auto-restart indefinitely (seizure/flicker risk, #20860).
- On unrecoverable failure: stop, set `active = False`, announce once, and leave `enabled` (user
  intent) unchanged so the user can retry from settings.
- Announce tracking failure at most once per activation; make it optional.
- Never call `MagSetInputTransform` while the secure desktop is active (known access-denied error).

### 5.6 Update strategy

- Keep the one-shot timer (configurable; default 30 ms) and the event-driven mouse path.
- Optional smooth interpolation is **experimental and off by default**. `MagSetFullscreenTransform`
  jumps by design; interpolating every 12 ms can add lag and CPU load. Measure before enabling.
- Define acceptance metrics (see §13) rather than promising "smooth like Windows Magnifier".

### 5.7 Features and commands

- **Full-screen view only (D2).** The built-in fixed, docked, and lens views are not implemented in
  v1. The view-cycle gesture must not silently fail: it announces "Visual Tools supports the
  full-screen view only; disable the Visual Tools magnifier to use other built-in views." The
  settings panel states this limitation. Revisit after full-screen parity is stable.
- Zoom 1.0–50.0, configurable step (0.1/0.25/0.5/1.0), default 0.5.
- Filters: normal, grayscale, inverted (via color matrices).
- Tracking mode: center / relative, per full-screen session (not per target in v1).
- Panning: manual pan commands with configurable step 1–100%; edge jumps.
- Screen overview: zoom to 1.0, follow mouse, auto-return after idle; second invocation ends it
  immediately (fixes #21148/#21111 behavior).
- Secure desktop: pause timer on entry, restart on exit.
- Screen curtain: when screen curtain is enabled, stop the magnifier (the curtain owns the color
  effect); restore only if the magnifier was active before the curtain. Restoring built-in
  magnifier config while the curtain is active does not attempt to start the built-in or emit a
  failed-restore warning, because the curtain owns the shared magnification API.
- Display changes: re-read display orientation and reapply the transform; handle display removal
  without crashing.
- Multi-monitor: primary display only in v1; document the limitation and test negative coordinates.

### 5.8 Input transform

- Use `MagSetInputTransform` only when `systemUtils.hasUiAccess()` is true.
- Installed NVDA has UIAccess; portable/temporary copies may not. If unavailable, continue without
  input remapping, log once at debug, and document that mouse clicks may be inaccurate (#21156).
- Do not attempt to elevate or acquire UIAccess from the add-on; that is outside NVDA's process model.
- **The add-on never synthesizes keyboard or mouse input** (no `SendInput`/`keybd_event`/
  `mouse_event`, no Windows hooks). The OS performs the coordinate remapping; panning and zoom
  change the source rect/transform only (§17.3).

### 5.9 Known-issue fix matrix

Do not claim a fix until M0/M2 verifies it on the pinned NVDA version. This table is the contract
between the design and the release notes.

| Issue | Problem | v1 approach | Status |
|---|---|---|---|
| #21152 | NVDA magnifier starts while Windows Magnifier runs at 100% | Layered process/window/transform detection; refuse with a clear message; no retry loop | Mitigated (best-effort) |
| #21148, #21111 | Screen overview cannot end early; can get stuck | Second invocation ends overview; exception guard around focus reads | Fixed |
| #20860, #20488 | Flicker/crash/re-activation; tracking freezes | Implement capped recovery + exception isolation (mirroring upstream thresholds); no auto-restart loop; tracking failure keeps last position | Mitigated/fixed |
| #20821, #20360 | Caret at end-of-line not followed; focus and caret conflated | Caret policy in §5.3; end-of-line fallback; focus-rect fallback; `preferCaret` toggle | Mitigated |
| #20060 | View jumps instead of animating | Optional interpolation, off by default; measured before enabling | Not fixed (experimental) |
| #21156 | Mouse/touch inaccurate in portable/temporary NVDA | UIAccess limitation; continue without input transform; document | Documented limitation |
| #20410 | Browse-mode cursor not highlighted/followed in browseable messages | Use the browse-mode context rect; verify in M2 and add a regression test | Fixed if verified |
| #20951 | Alt-key pan commands close open menus | Avoid Alt in new default gestures; document the conflict | Mitigated |
| #19492 | Fixed zoom increment with no user setting | Configurable zoom step | Fixed |
| #20774 | No smooth edges for text/images | Requires a custom renderer; out of scope | Out of scope |
| #15243 | Windows Magnifier actions not reported | Separate integration concern; out of scope | Out of scope |

What cannot be fixed within this approach (state this in the readme):

- Smooth edges / font enhancement (#20774) require a custom renderer.
- Perfect smooth animation (#20060) is limited by the API; interpolation is optional/experimental.
- Windows Magnifier at 100% may evade API-based detection; the layered check is best-effort.
- Portable copies cannot remap input without UIAccess.
- Alt-key pan gestures may close menus (#20951); choose non-Alt defaults where possible.

## 6. Enhanced highlighter design

### 6.1 Provider

- Module: `visionEnhancementProviders/nvdaVisualToolsHighlighter.py`.
- Exposes `VisionEnhancementProvider` (required by discovery) and a settings class with a unique ID,
  e.g. `nvdaVisualToolsHighlighter`.
- Minimum discovery skeleton (names are requirements; implementation comes in M3):

  ```python
  class NVDAVisualToolsHighlighterSettings(VisionEnhancementProviderSettings):
      @classmethod
      def getId(cls) -> str: return "nvdaVisualToolsHighlighter"
      @classmethod
      def getDisplayName(cls) -> str: return _("Visual Tools Highlight")

  class NVDAVisualToolsHighlighter(VisionEnhancementProvider):
      @classmethod
      def getSettings(cls): return cls._settings
      @classmethod
      def canStart(cls) -> bool: ...
      def registerEventExtensionPoints(self, extensionPoints) -> None: ...
      def terminate(self) -> None: ...

  VisionEnhancementProvider = NVDAVisualToolsHighlighter
  ```

- Registers: `post_focusChange`, `post_reviewMove`, `post_browseModeMove`, `post_mathNavigation`.
  `registerEventExtensionPoints` may be called **multiple times** (the handler recreates all extension
  points whenever any provider terminates), so registration must be idempotent and side-effect-free.
- **Math contract:** `handleMathNavigation(rect)` receives the screen rect directly (or `None` when
  math navigation exits). On `None`, clear and fall back to the browse-mode caret rect, as the
  built-in does. There is no MATH context; math is drawn as BROWSEMODE.
- Mirror the built-in `handleFocusChange`: when focus leaves the active tree interceptor, clear the
  BROWSEMODE rect; otherwise refresh it.
- Discovery imports this module and constructs the settings instance **even when the provider is
  disabled**, so module import must be side-effect-free and `getSettings()` must never raise.
- Uses the same layered topmost window approach as the built-in highlighter: `WS_EX_TOPMOST |
  WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW`, color-key transparency,
  GDI+ pens, dirty-rect invalidation — but with a **non-black color key and `SmoothingModeNone`**
  (§6.5).
- Runs its paint loop on a dedicated thread with a 100 ms timer, as the built-in does.
- `getSettingsPanelClass()` returns a panel constructed with `(parent, providerControl)`; the panel
  drives start/stop through `providerControl` (§6.6), wrapped by the coordinator.
- The module imports `shared` (constants/state), `nvdaCompat` (isolated public OS/NVDA imports),
  `highlightWindow` (layered renderer), and `objectTypes` (rules). None of these imports the plugin
  `__init__` or the coordinator; provider discovery runs after plugin init, so the package is already
  loaded. Use lazy imports inside methods for any coordinator action.

### 6.2 Object type model

"Object type" means an NVDA object classification plus the drawing target used to choose a style.
A rule may match on any combination of:

1. `context`: the highlight target (`focus`, `navigator`, `review`, `browse`, `math`); empty means
   any target,
2. `appName` / `windowClassName`: optional app/window override,
3. `role`: the object's role (`controlTypes.Role`, stored by enum name).

Rules are ordered by an explicit `priority` integer (lower wins), so config ordering is stable.
Omitted fields are wildcards. This supports "buttons are red everywhere", "buttons in app X are
green", and "the navigator object is always blue regardless of role" (a rule with only `context`
set acts as a per-target default).

Do not use raw "control type" strings from the OS; NVDA's `Role` is the stable cross-API abstraction.
Store role names (e.g. `"BUTTON"`, `"EDITABLETEXT"`, `"LINK"`) rather than integer values.

### 6.3 Contexts and per-context styles

Each context resolves its style from the same priority-ordered rule list, with the context name
passed as a match dimension:

| Context | Rule target | Source |
|---|---|---|
| Focus | `focus` | focus object |
| Navigator | `navigator` | navigator object |
| Browse mode | `browse` | browse-mode cursor object/rect (incl. OCR) |
| Math | `math` | math navigation rectangle (drawn as browse mode) |
| Review | `review` | review cursor rectangle |

Per-target styling is therefore configured by rules, not by separate global color fields: create a
rule with the target set and Role/Application/Window empty to give that target a default style, or
combine the target with a role for "blue navigator buttons".

When two targets produce the same rectangle, only one outline is drawn, in the order
focus > navigator > browse > review. Overlapping targets cannot show two outlines at once.

Review moves (`post_reviewMove`) arrive with a context: explicit review navigation uses
`Context.REVIEW`; caret/mouse-following updates use `Context.CARET` / `Context.MOUSE`. Explicit
review moves update both the review and navigator outlines. Caret/mouse-following updates keep the
navigator outline updated like NVDA's built-in Visual Highlight — in browse mode the navigator
object is the element at the virtual caret (for example the whole heading reached with quick
navigation), so it gets its own outline next to the browse-mode caret outline (the virtual caret
character) — and update the implicit review outline too. In browse mode the review caret rectangle
usually coincides with the browse-mode caret rectangle, so the renderer draws that rectangle once
(focus > navigator > browse > review deduplication). When focus is editable outside an active
browse-mode tree interceptor and `suppressCaretOutlineInEditableFields` is enabled, both implicit
outlines are cleared instead (they would appear as small squares inside the field); editable-field
suppression never applies inside an active tree interceptor. Review is event-driven and is not
position-polled inside edit fields for the same reason. Focus entering an ordinary edit/spin field
also clears both before drawing its focus outline.

For browse-mode and math rects, the role lookup uses the caret object (`api.getCaretObject()`) when
available; math rects arrive without an object, so they use the `math` target rules or the default.

### 6.4 Style fields

- `color`: `#RRGGBB` (use NVDA's `colors.RGB` internally).
- `width`: 1–20 px, DPI-scaled (see below).
- `style`: solid, dash, dot, dash-dot, dash-dot-dot (map to `winGDI.DashStyle*`).
- `margin`: 0–20 px, DPI-scaled; expands the outline beyond the object rectangle.
- `enabled`: per rule.
- No background fill in v1.

**DPI (mechanism to be verified in M0):** the built-in maps rects with `toLogical()`/`toClient()`,
which use the `PhysicalToLogicalPointForPerMonitorDPI` helpers; the net pen scaling at 150%/200% is
**not yet measured**. The M0 rendering spike must measure how a fixed pen width renders across DPIs
and then fix the semantics: either scale `width`/`margin` by the target window's DPI (recommended for
consistent visual weight) or document them as physical pixels. Test at 100%, 150%, and 200%.

### 6.5 Rendering details

- Reuse `vision.util.getContextRect(context, obj=...)` (public, proven) to get focus/navigator/
  browse-mode rectangles, including OCR and math. Isolate the import in `nvdaCompat.py`.
- **Follow content movement (v0.13):** the built-in highlighter only repaints cached rectangles, so
  outlines lag when the user scrolls with the mouse wheel. The add-on re-queries the active
  rectangles on the main thread every 100 ms using `core.callLater` (a wx timer) and repaints only
  when a rectangle actually moved. `post_coreCycle` was rejected because it runs only on wx idle
  events and lagged by 1–2 s in testing. Measured cost: 0.25% total CPU vs a 0.09–0.18% baseline
  over 30 s (4 CPUs); this figure predates viewport clipping, whose ancestor/window clip walk is
  now skipped on stationary ticks and re-evaluated every 0.5 s (moving rectangles are re-clipped
  immediately). Math rects have no object; the browse-mode caret is used as an anchor
  and the math rect is shifted by the caret delta.
- **Viewport clipping:** each rectangle is intersected with the target window's client area and valid
  ancestor object bounds. A rectangle completely outside the visible viewport remains an active context
  but is not drawn, so it reappears when scrolled back without requiring a new event; partially visible
  rectangles are clipped to the viewport. The overlay receives the viewport clip rectangle and applies
  the outline margin before intersecting with it, so margin/pen pixels cannot be drawn outside the
  visible viewport for a partially scrolled-out object.
- Dirty-rect repaint: invalidate the previous and current rect for each context; expand by
  `width + margin + 2` to erase anti-aliasing residue.
- Draw order: navigator first, focus last (focus wins visually). If focus and navigator have the
  same rectangle, draw only the overlap style.
- **D7 rendering decision (refined v0.5):** v1 uses the color-key layered window (simplest, proven,
  no per-pixel bitmap cost). Two changes from the built-in, confirmed in the M0 rendering spike:
  - **Non-black color key** (e.g. magenta `0xFF00FF`). The built-in keys out black, which makes black
    outlines impossible. With a magenta key, black/dark outlines work; a default/rule color equal to
    the key color is nudged at paint time, logged at load, and warned about next to the color field in
    both the highlighter panel and the rule dialog.
  - **`SmoothingModeNone`** via `GdipSetSmoothingMode` (not exported by `winBindings.gdiplus`, so
    declare the ctypes prototype in `nvdaCompat.py` — a documented OS API). Disabling anti-aliasing
    makes every pixel either exact border color or exact key color, eliminating the dark fringing the
    built-in shows on light backgrounds; borders stay crisp at all DPIs.
  - If the spike still shows unacceptable artifacts at 150%/200%, fall back to per-pixel alpha via
    `UpdateLayeredWindow` (accepting the full-window bitmap upload cost). No background fills either
    way.
- **Known limitation (v1):** rects update only on NVDA events, as the built-in. If a highlighted
  object moves without a focus/review/browse event (e.g. mouse-wheel scroll of a focused list), the
  outline can lag until the next event. `post_objectUpdate`-based refresh is a v1.1 candidate (§6.8).
- Multi-monitor: cover the union of all displays (as the built-in does), with the bottom row
  shortened by 1 px to preserve desktop hotkeys.
- Settings changes: invalidate the **whole window** (`InvalidateRect(None)`) and repaint immediately.
  The built-in's `refresh()` only repaints changed rects, so a style change while stationary would not
  repaint; do not inherit that behavior.
- **Window styles are a security requirement (§17.3):** extended styles
  `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE`.
  Click-through (the overlay can never intercept or redirect a click), never takes keyboard focus,
  excluded from alt-tab. Outlines only — no text, no fills, no interactive content, so the overlay
  cannot impersonate a dialog or security prompt. Hide the window on secure-desktop entry; destroy
  it on terminate/uninstall so no orphaned topmost window survives.

### 6.6 Settings storage

Use `config.conf["vision"]["nvdaVisualToolsHighlighter"]` so settings are profile-aware:

```ini
[vision]
  [[nvdaVisualToolsHighlighter]]
    enabled = true
    defaultColor = "#FF0000"
    defaultWidth = 3
    defaultStyle = "solid"
    defaultMargin = 5
    highlightFocus = true
    highlightNavigator = true
    highlightBrowseMode = true
    highlightReview = true
    suppressCaretOutlineInEditableFields = true
    [[[rules]]]
      [[[[rule1]]]]
        priority = 10
        role = "BUTTON"
        appName = ""
        windowClassName = ""
        color = "#FF0000"
        width = 4
        style = "dash"
        margin = 5
        enabled = true
```

`AutoSettings` cannot express this dynamic rule list, so implement a custom
`getSettingsPanelClass()` panel. The framework constructs it with `(parent, providerControl)` where
`providerControl` is a `VisionProviderStateControl` (`startProvider` / `terminateProvider` /
`getProviderInstance`). The panel's enable checkbox drives start/stop **through `providerControl`**
on OK/Apply, together with the other options, wrapped by the coordinator so enabling cannot bypass
mutual exclusivity. It is intentionally not immediate: NVDA's parent `VisionSettingsPanel.onDiscard()`
independently reconciles `initialProviders` through `vision.handler` after each panel's
`onDiscard()`, so an immediate toggle whose Cancel restore failed could start/stop providers
outside the coordinator's strict GDI+ ordering and suppression state. Do not call `vision.handler`
directly from the panel. Add a schema version and a migration path; validate colors, widths, and
role names on load.

`suppressCaretOutlineInEditableFields` defaults to true. When enabled, browse/review caret rectangles
are not drawn if the focused object is an editable field and the caret rectangle lies within its focus
rectangle, and implicit review/navigator outlines that follow the caret are hidden in that case too;
the focus outline and document browse-mode highlighting (including the whole-element navigator
outline) are unchanged.

**Storage validation (v0.5 evidence):** `configSpec.py` declares only `enabled = boolean` under
`[vision][[__many__]]`. The built-in stores extra scalar keys (`highlightFocus`, …) and NVDA validates
with `preserve_errors=True`, so extra scalars are proven safe. **Nested rule subsections are not
proven.** M0 must round-trip the nested `rules` structure through save/load and a profile switch. If
it does not survive, store the rules as a single schema-versioned `rulesJson` string under the
provider section and let the panel serialize/deserialize it (prefer this if in doubt — simpler and
equally profile-aware). Do not store rules in a separate file: that would lose configuration-profile
awareness.

**M0 result — nested sections are proven and primary:** `[[[rules]]]` / `[[[[rule1]]]]` survived a
config save and a full NVDA restart (file and in-memory readback both correct), so **use nested
sections**, not `rulesJson`. Caveat: nested leaf values come back as **strings** (`width = '4'`,
`enabled = 'True'`) because the framework has no typed spec for them; every rule field must be
cast/validated on load (color regex, bounded ints, role whitelist, bool parser) before use. The
`rulesJson` fallback remains documented but is not needed (M0 decision).

**Parsing is a security boundary (§17.3):** config files are user-editable and must be treated as
untrusted input. Parse `rulesJson` with `json.loads` only (size-capped) — never `eval`, `exec`,
`pickle`, or `yaml.load`. Validate every field on load (color regex, bounded numbers, role whitelist,
rule-count cap); `appName`/`windowClassName` are match strings only and must never be used as file
paths, commands, or format arguments.

### 6.7 Provider lifecycle and exclusivity

- `__init__`: `gdiPlusInitialize` and start the paint thread; do not mutate built-in state here.
- `registerEventExtensionPoints`: idempotent registration only; no side effects (may be called again).
- `terminate`: stop the paint thread and window cooperatively without blocking (post `WM_QUIT`,
  hide the overlay, stop polling; the window thread destroys its window and releases GDI+). Never
  call `thread.join()` on NVDA's main thread. `isShutdownComplete` becomes true **after** the window
  is destroyed and GDI+ is released; the coordinator polls it with bounded `wx.CallLater` retries
  (10 ms, up to ~2 s) and only then starts the built-in highlighter, so neither provider can overlap
  or terminate the other's single process-global GDI+ token. If the add-on provider is re-enabled
  while a previous thread is still shutting down, token ownership is handed to the newer instance so
  the old thread's deferred release cannot shut GDI+ down underneath it. Call `gdiPlusTerminate`
  **only under exclusivity** (single global GDI+ token, §7.5); do not restore the built-in highlighter
  here (terminate also runs on NVDA shutdown and profile switches).
- Overlay updates from NVDA's main thread only invalidate the layered window (`RedrawWindow` without
  `RDW_UPDATENOW`) so they never wait on the paint thread. The provider never paints or updates the
  overlay while suspended for the secure desktop or hidden for Screen Curtain; `resume()` renders the
  current state when safe.
- Enabling/disabling goes through the coordinator, which snapshots and restores built-in state. A
  quick disable/re-enable or profile switch increments a restore generation so stale deferred
  built-in-start callbacks become no-ops, and a runtime enable schedules the post-start failure check.
  Because `VisionHandler.terminateProvider()` unconditionally clears the provider's `enabled` config
  value, coordinator-initiated termination preserves the add-on provider's own configured value for
  shutdown, profile switches, and failure recovery; explicit panel disable intentionally leaves it
  off. Missing optional config keys use their defaults silently; malformed config sections/values
  log a warning.
- **Failure detection (v0.5):** `VisionHandler.initializeProvider` catches `__init__` exceptions,
  disables our provider in config, and re-raises; at startup `handleConfigProfileSwitch` swallows the
  error, so the coordinator cannot rely on catching it. After any start (panel or startup), schedule
  a `core.callLater` check: if our provider is enabled in config but
  `vision.handler.getProviderInstance(info)` is `None`, restore the built-in highlighter and announce
  the failure once. The panel path additionally uses `providerControl.startProvider()`'s return value.
  Never leave both highlighters disabled.

### 6.8 Deferred enhancements (v1.1 candidates)

Supported by public extension points, deliberately out of v1 scope:

- **Physical caret context** in plain edit fields: register `post_caretMove` and use
  `getContextRect(Context.CARET)`. The built-in does not highlight the caret outside browse mode.
- **Object-move refresh**: register `post_objectUpdate` (property `location`) for currently
  highlighted objects to fix stale outlines on scroll/animation. Budget the extra COM calls.
  Alternative: periodic position re-checks on the existing paint timer (the approach the
  "NVDA Highlighter Plus" proof-of-concept uses to reduce flicker/stale rects); simpler, but costs
  COM calls even when nothing moves. Choose between the two in v1.1 based on measured cost.
- **Mouse / foreground contexts**: `Context.MOUSE` and `post_foregroundChange` exist; not needed for v1.

## 7. Mutual exclusivity and gesture routing

### 7.1 Principle: session-scoped suppression

Never persist "built-in disabled" to disk. The built-in feature must work normally if the add-on is
disabled, uninstalled, or fails to load. Suppression is applied in memory for the session and
restored on add-on termination. A `pre_configSave`/`post_configSave` guard prevents an intermediate
save from writing the suppressed value.

This is the most important correction to v0.1: persisting `config.conf["magnifier"]["enabled"] =
False` would leave users without a magnifier after uninstalling the add-on.

**Save guard (exact behavior):**

```text
pre_configSave:
    if suppressionActive:
        write snapshot values into config.conf (built-in appears enabled on disk)
post_configSave:
    if suppressionActive:
        re-apply the suppressed values in memory
GlobalPlugin.terminate():
    stop add-on features
    restore snapshot values in memory
    unregister the config hooks
```

The same guard applies to the highlighter provider's `enabled` value. The goal is simple: the config
file on disk always describes what should happen if the add-on disappears.

**Option A mechanism (D1):** every interaction with the built-in magnifier — suppressing it, stopping
it, restarting it, or delegating a gesture — goes through public `config.conf["magnifier"]` and the
public `globalCommands.commands` object (or dynamic gesture binding). The add-on never imports
`_magnifier`. "Stop/start the built-in" below means invoking the public built-in toggle command.

### 7.2 Startup ordering (magnifier)

1. `globalPluginHandler.initialize()` runs before `_magnifier.initialize()`.
2. If the add-on magnifier is enabled in add-on config:
   - set `config.conf["magnifier"]["enabled"] = False` in memory immediately;
   - schedule the add-on start after GUI init (`wx.CallAfter` or `core.callLater`);
   - if the built-in is already active (plugin reload), turn it off via the public built-in toggle
     (`globalCommands.commands`), not by importing `_magnifier`.
3. `_magnifier.initialize()` then sees `False` and does not start the built-in.
4. On `GlobalPlugin.terminate()`: stop the add-on magnifier, restore the snapshot in memory, and
   unregister the config hooks. Do **not** start the built-in during shutdown; the next NVDA start
   honors the restored config. Immediate restoration is handled by §7.4.

### 7.3 Runtime enabling (magnifier)

1. Snapshot: built-in `enabled` value, built-in active state, and a timestamp.
2. Set built-in `enabled = False` in memory; stop it if active.
3. Start the add-on magnifier. On failure:
   - stop the add-on;
   - restore the built-in snapshot and start the built-in if the snapshot was enabled;
   - announce the error and leave the add-on feature's user intent unchanged.
4. On success, announce "Visual Tools magnifier enabled".

### 7.4 Runtime disabling (magnifier)

1. Stop the add-on magnifier.
2. Restore the built-in snapshot **only if** the built-in config still has the value the coordinator
   wrote (i.e. the user did not explicitly change it during takeover). If the user changed it,
   respect the user's latest choice.
3. If the snapshot was enabled, start the built-in and report a failure if it cannot start (e.g.
   another magnifier is running). If the snapshot was disabled, leave the built-in disabled.
4. Clear the coordinator's active suppression flag and save the add-on config.

### 7.5 Highlighter exclusivity (mechanics verified v0.5)

- Snapshot `NVDAHighlighter.isEnabledInConfig()` and whether an instance is active.
- Disable it in memory: if active, `vision.handler.terminateProvider(info, saveSettings=False)`;
  otherwise `info.providerClass.enableInConfig(False)`. Verified side effects of `terminateProvider`:
  it removes the instance, (optionally) saves settings, sets `enabled=False` in config, and
  **recreates all extension points**, re-registering remaining providers — our provider's
  `registerEventExtensionPoints` must therefore be idempotent. `saveSettings=False` avoids touching
  the built-in's other settings.
- **Strict ordering (GDI+):** `winGDI.gdiPlusInitialize/gdiPlusTerminate` share a single global token
  (not refcounted). Fully terminate the built-in **before** starting the add-on provider, and fully
  terminate the add-on **before** restarting the built-in. Never let both instances overlap, or one's
  `gdiPlusTerminate` shuts down GDI+ for the other.
- Restore on add-on highlighter disable: `info.providerClass.enableInConfig(snapshot)`; if the
  snapshot was enabled, `vision.handler.initializeProvider(info)` only after the add-on provider
  reports `isShutdownComplete` (deferred polling, never a main-thread join), and report a failure if
  it cannot start. Config is set back to the snapshot when the restore starts; on a profile switch
  the built-in config stays disabled until the old thread releases GDI+ so the vision handler cannot
  start it early.
- On add-on terminate (NVDA shutdown/profile switch), only restore the config value in memory; do
  not start the built-in during shutdown.
- **Startup ordering:** `vision.initialize()` runs *before* `globalPluginHandler.initialize()`
  (core.py), but provider start is deferred to a queued `postGuiInit` that runs after plugin init. So
  the GlobalPlugin suppresses the built-in via `config` alone during `__init__`; no `vision.handler`
  access is needed at startup. Defer any `vision.handler` access until after `postGuiInit`; handle
  `LookupError` by retrying with `core.callLater` (`_allProviders` may be empty during plugin init).
- **M0 finding — vision config reads must be spec-safe.** The vision framework adds the `enabled`
  boolean spec only when a provider's settings are first instantiated (during provider discovery,
  after plugin init). Reading `config.conf["vision"][providerId]["enabled"]` before that caches the
  **raw string** (e.g. `"False"`); `isEnabledInConfig()` then returns that string and treats it as
  truthy, so `enabled = False` providers start anyway. M0 confirmed this for both the built-in and the
  add-on provider. Before the first read, register the spec exactly as the framework would:
  `config.conf["vision"][providerId].spec.update({"enabled": "boolean(default=False)"})`
  (M0 verified). Never rely on config truthiness; convert with an explicit boolean parser.
- On profile switch, handle `post_configProfileSwitch(prevConf=...)` before the vision handler re-syncs
  providers (registration order); there is no public pre-profile-switch event. The vision handler
  registers its own post hook in `postGuiInit`; M0 verified that the coordinator can run first and that
  the handler swaps providers correctly. The coordinator mirrors per-profile suppression state
  (keyed by the active profile object), resolves a profile's stored snapshot when session memory has
  none, persists snapshot keys on guarded saves (including manual built-in re-enables), clears the
  memory keys on configuration reset, and never logs `prevConf` or profile/application names.

### 7.6 Guard against manual re-enabling

Register `config.post_configSave`, `config.post_configProfileSwitch`, and `config.post_configReset`.
If an add-on feature is active and its built-in counterpart is enabled, suppress it again and
announce once per session:

> "Built-in magnifier disabled because Visual Tools magnifier is active."

This makes the requirement enforceable even if the user toggles the built-in feature in NVDA's
settings dialog. The coordinator saves the latest built-in choice in the active profile snapshot
so disabling the add-on feature (or restarting NVDA) restores that choice. If the user wants the
built-in back immediately, they must disable the add-on feature first.

### 7.7 Gesture routing

The magnifier gestures below are inherited from NVDA 2026.2+ built-in magnifier defaults; the
shortcut origin and cross-product / add-on / global-hook collision audit, including the reading
gestures, is recorded in `docs/SHORTCUT_AUDIT.md`.

Global-plugin scripts are searched before `globalCommands`, so bind the built-in magnifier gestures
in the add-on plugin and route them:

| Gesture | Add-on magnifier active | Add-on magnifier inactive |
|---|---|---|
| `NVDA+shift+w` | stop add-on magnifier | delegate via public `globalCommands.commands.script_toggleMagnifier(gesture)` |
| `NVDA+shift+=` | add-on zoom in | delegate to built-in |
| `NVDA+shift+-` | add-on zoom out | delegate to built-in |
| `NVDA+shift+i` | add-on filter cycle | delegate to built-in |
| `NVDA+alt+arrows` | add-on pan | delegate to built-in |
| `NVDA+shift+alt+arrows` | add-on pan to edge | delegate to built-in |
| `NVDA+shift+l` | add-on overview | delegate to built-in |
| view cycle (unassigned default) | announce full-screen-only limitation and suggest disabling the Visual Tools magnifier | announce the command is not available (no built-in view-cycle global command) |
| follow/tracking toggles (unassigned defaults) | add-on equivalents | delegate to built-in |

Binding all magnifier gestures is intentional: `NVDA+shift+=` starts the built-in magnifier if it is
not running, so shadowing only the toggle is not enough. Keep the delegation table in one place and
test every gesture.

Avoid using `Alt` in new default gestures where possible (#20951). If a built-in gesture has no
add-on equivalent in v1 (e.g. fixed/docked/lens view cycle), do not silently swallow it: the
active add-on announces the full-screen-only limitation, and the inactive add-on announces a clear
"not available" message because NVDA exposes no built-in view-cycle global command to delegate to.

### 7.8 Uninstall/disable safety

- `installTasks.py` `onUninstall()` restores the built-in magnifier/highlighter config values from
  the snapshot stored in add-on config, then removes the add-on config section.
- **Known private-config exception (documented review deviation):** `ConfigManager` exposes no
  public API to delete a config section, so `installTasks._removeAddonConfig` removes the add-on's
  own section from each underlying profile and clears the generated spec/cache using feature-detected
  private members (`profiles`, `_dirtyProfiles`, `rootSection._cache`). Each access is guarded and
  optional; if an NVDA release changes them, the public fallback (`conf.pop`) is used where present
  and the rest is skipped with a debug warning rather than risking config corruption. Re-verify the
  uninstall cleanup on every NVDA `.1` release and in the M5 manual matrix.
- On add-on startup, if the add-on features are off but a stale snapshot exists, restore the
  built-in values (repair after a crash or a disabled add-on).
- Provide a "Restore built-in magnifier and highlight" button in settings as a manual escape hatch.
  It stops both add-on features, restores the built-in values, and persists the add-on features as
  disabled, so the next NVDA start stays on the built-in features (matching the unchecked checkbox).
- Never rely on `GlobalPlugin.terminate()` alone; it is not called when the add-on is disabled or
  uninstalled.

## 8. Settings schema

### 8.1 Add-on magnifier (`config.conf["nvdaVisualTools"]["magnifier"]`)

- `enabled` (bool): user intent; persists across sessions.
- `zoomLevel` (int, 100–5000), `zoomStep` (int, 10–100).
- `colorFilter` (`normal`/`grayscale`/`inverted`).
- `followMouse`, `followFocus`, `followReview`, `followNavigator` (bool).
- `preferCaret` (bool).
- `trackingMode` (`center`/`relative`).
- `panStepPercent` (1–100).
- `updateIntervalMs` (int; default **30**, advanced; measured at 12 ms = 5.4% of one core, at 30 ms =
  2.73% total vs 0.39% baseline — §14 finding #59).
- `announceTrackingFailure` (bool).
- `conflictCheck` (`window`/`transform`/`all`; legacy `process` maps to `window`; advanced).
- `overviewIdleMs` (int, 1000–60000; default 5000).
- `lastError` (string; diagnostics, not user-editable).

### 8.2 Highlighter (`config.conf["vision"]["nvdaVisualToolsHighlighter"]`)

- `enabled` (bool; managed by the vision framework).
- `schemaVersion` (int, currently 1; unsupported values log a warning and use version 1 defaults).
- `defaultColor`, `defaultWidth`, `defaultStyle`, `defaultMargin`.
- `highlightFocus`, `highlightNavigator`, `highlightBrowseMode`, `highlightReview` (bool; default
  true). Each switches one drawing target off completely: a disabled target is not queried by
  events or the position poll, its existing outline is removed, and the default outline/rules do
  not apply to it. `highlightBrowseMode` also covers math navigation because math is drawn in the
  `BROWSEMODE` context. Missing keys default to true so existing configurations keep highlighting
  every target after updating.
- `suppressCaretOutlineInEditableFields` (bool; default true).
- `rules`: ordered by `priority`; fields as in §6.6. Rules are parsed and sorted by priority before
  the 200-rule cap is applied, and overflow/invalid entries are reported as warnings and skipped.
- The scalar provider keys are registered in the config spec at startup (`shared.ensureVisionSpecs`)
  so malformed hand-edited values fall back through the normal config validator; nested rule
  subsections stay validated per-rule by the panel/parser.

### 8.3 Coordinator state (`config.conf["nvdaVisualTools"]["coordinator"]`)

- `builtInMagnifierSnapshot` (bool), `builtInHighlighterSnapshot` (bool).
- `snapshotTimestamp` (string).
- `suppressMagnifier`, `suppressHighlighter` (bool; per-feature session suppression flags).
- `suppressBuiltIn` (bool; legacy combined flag kept for downgrades; true while an add-on feature is active).

Do not reuse NVDA's `["magnifier"]` section for add-on settings; it is validated by NVDA's config
spec and is semantically the built-in feature's section.

## 9. NVDA integration

- `manifest.ini`: `minimumNVDAVersion = 2026.1.0` (first version whose public API surface the add-on
  relies on) and `lastTestedNVDAVersion = 2026.2.0` (the newest API version in
  `nvaccess/addon-datastore-transform/nvdaAPIVersions.json` at release time; the manual integration pass
  also covered NVDA 2026.3.2). Both use the three-part API version format; update after each test
  cycle.
- `globalPlugins/nvdaVisualTools/__init__.py`: `GlobalPlugin` with lifecycle, scripts, and settings
  registration.
- Settings: one **Visual Tools** category hosts the magnifier (v1) and, post-v1, the reading section;
  the highlighter provider panel remains under Settings → Vision. The provider panel must include the
  enable checkbox and call the coordinator. Details in §9.1 and
  `ASSISTIVE_READING_MODES_DESIGN.md` §8.
- `addonHandler.initTranslation()` in every module containing translatable strings; use
  `pgettext` with a stable context for script/setting labels. Full localization design: §9.2.
- Logging: `logHandler` at debug level, gated by a debug flag; never log every 12 ms tick. Include
  a diagnostics section in settings (last error, active state, conflict check result).
  **Privacy rule:** never log object names, window titles, document text, clipboard contents, speech
  output, or file paths. Log only feature states, settings values, counts, booleans, coordinates,
  rectangles, context names, and static error identifiers; exception logging must rely on the
  traceback only (no object reprs, no locals). Verified by `tools/logaudit/run.ps1`
  (see `SECURITY_AUDIT.md`, audit #3).
- Help: `doc/en/readme.html` + `doc/cs/readme.html` with commands, settings, known limitations, and
  the uninstall/restore note (language resolution: §9.2).

### 9.1 User configuration and GUI access

NVDA has no traditional menu bar and **no documented extension point for adding NVDA/Tools menu
items** (appending to `gui.mainFrame.sysTrayIcon.toolsMenu` is an undocumented wx surface — do not
use it, per the maintenance policy). The documented, fully accessible GUI surfaces are **settings
panels** and **gestures**. All features are reachable from the NVDA menu (`NVDA+N`):

| Surface | Path | Contents |
|---|---|---|
| Visual Tools settings panel — Magnifier section | NVDA menu → Preferences → Settings → **Visual Tools** (one dedicated category, `gui.SettingsPanel` registered by the GlobalPlugin) | Enable checkbox (user intent, §8.1); zoom level + step; tracking targets (focus/caret/review/navigator/mouse); `preferCaret`; center/relative tracking; color filter; pan step; overview idle time; advanced group (update interval, conflict check, failure announcements); full-screen-only limitation note; **"Restore built-in magnifier and highlight"** button (§7.8); read-only diagnostics (active state, last error, conflict result: None/Windows Magnifier detected/Another magnifier transform detected/Could not determine) |
| Visual Tools settings panel — Reading section (post-v1) | Same **Visual Tools** category (no second top-level category) | Common A/C/B preferences, speech/rate policy, in-place outline, ticker, and reader appearance; read-only privacy-safe diagnostics; config under `[nvdaVisualTools][reading]`; never persists an active session |
| Highlighter settings panel | NVDA menu → Preferences → Settings → **Vision** → "Visual Tools Highlight" (location required by the vision framework) | Enable checkbox applied on OK/Apply via `providerControl` (§6.6); default color/width/style/margin; hide extra caret outline in editable fields; per-context overrides via target rules (§6.3); rule editor: add/edit/remove rules matching target/role/app/window class, with the Priority field controlling evaluation order (lower wins, §6.2); color-key collision warning shown under both color fields (§6.5) |
| Quick commands | Gestures (§7.7); listed and remappable under NVDA menu → Preferences → **Input Gestures** | Toggle magnifier, zoom in/out, filter cycle, pan, overview; post-v1 reading mode/pause/stop commands. Every script defines a `category` (e.g. "Visual Tools") and a translatable `__doc__` so it is discoverable and grouped in the Input Gestures dialog |
| Help | Add-on help (`doc/<lang>/readme.html`, English/Czech) via NVDA menu → Help | Commands, settings locations, limitations, uninstall/restore note |

UX notes:

- The highlighter remains in Vision (framework-mandated). The single **Visual Tools** category hosts
  the magnifier and, post-v1, the reading section, and includes a one-line pointer: "Outline
  highlighting is configured under Settings → Vision → Visual Tools Highlight", so users do not have
  to guess. No second reading category or standalone dialog is added.
- Panel controls use `guiHelper.BoxSizerHelper`/`addLabeledControl`: labels are created before their
  controls, and controls inside a `wx.StaticBoxSizer` are parented to the static box. This is required
  for NVDA to announce the label when focus enters the control.
- Enabling either feature from its panel goes through the coordinator (§7); the panel never
  bypasses mutual exclusivity. Disabling restores the built-in feature per the snapshot. If the user
  turns a built-in feature back on while its add-on counterpart is active, the coordinator suppresses
  it again, announces once which built-in feature was disabled, and remembers the latest built-in
  choice in the profile snapshot for the next disable/restart.
- The Visual Tools magnifier enable checkbox applies immediately (parity with NVDA's built-in
  magnifier panel) and `onDiscard()` restores the state captured when the dialog opened, so Cancel
  reverts it. The remaining magnifier options apply on OK/Apply.
- The highlighter enable checkbox applies on OK/Apply together with all other highlighter options;
  Cancel discards everything. This avoids NVDA's parent `VisionSettingsPanel.onDiscard()` provider
  reconciliation running after a failed immediate-restore attempt outside the coordinator.
- If loading the rule list fails, the rule list and its buttons are disabled and `onSave` skips
  writing `rules`, so a malformed config cannot silently overwrite the user's existing rules; hand-
  edited role/context/style spelling is normalized on load so opening and confirming a rule does not
  reset it.
- All panels are standard wx controls with proper labels and tab order, usable with keyboard and
  screen reader; no custom-drawn-only controls.

### 9.2 Localization (English + Czech required)

Requirement: every user-visible string ships in **English** (source language) and **Czech (`cs`)**.
Mechanics verified against release-2026.3.1 (`addonHandler`, `controlTypes`, `utils.displayString`).

**Mechanism (all public API):**

- `addonHandler.initTranslation()` at the top of every module containing user-visible strings
  injects `_`, `ngettext`, `pgettext`, `npgettext` bound to the add-on catalog
  `locale/<lang>/LC_MESSAGES/nvda.mo` (domain `nvda`). Language = NVDA's interface language
  (`languageHandler.getLanguage()`); `fallback=True`, so missing translations fall back to the
  English source string. English therefore needs no catalog file.
- **Translated manifest:** `locale/cs/manifest.ini` overrides `summary`/`description` shown in the
  add-on manager / add-on store (`_translatedManifestPaths`).
- **Translated help:** `Addon.getDocFilePath` resolves `doc/<lang>/<docFileName>` with fallback
  full language → base language → `en`. Ship `doc/en/readme.html` and `doc/cs/readme.html`;
  manifest keeps `docFileName = "readme.html"`. (A root-level `readme.html` is **not** found.)
- **Role labels in the rule editor:** display `controlTypes.Role.displayString` — NVDA core already
  translates role labels (Czech included), so the editor gets Czech role names for free. Config
  still stores enum names (§6.2); stored values are never translated.
- `installTasks.py` messages may also call `initTranslation()` (supported by `addonHandler`).
- Language change follows NVDA's interface language setting and applies after an NVDA restart
  (standard NVDA behavior; catalogs are bound at module import).

**What must be translatable:** script descriptions and categories (Input Gestures dialog), all
settings panel labels and buttons (§9.1), the provider display name, the rule editor, every spoken
announcement (conflict, start failure, limitation, restore), diagnostics labels, help pages, and
manifest summary/description. **Not translated:** log messages, config keys/values, role enum names
in storage, `#RRGGBB` colors, gesture identifiers.

**Czech specifics:**

- PO header: `Plural-Forms: nplurals=3; plural=(n==1) ? 0 : (n>=2 && n<=4) ? 1 : 2;` — use
  `ngettext` for every count-dependent string (e.g. rule counts).
- Use `pgettext` with stable contexts for short ambiguous labels ("Style", "Margin", "Enabled").
- Translator comments (`# Translators: ...`) on every non-obvious string.

**Workflow:**

- Extract: `xgettext` (Python, keywords `_`, `pgettext:1c,2`, `ngettext:1,2`, `npgettext:1c,2,3`,
  `--from-code=UTF-8`) → `locale/nvda.pot`; update catalogs with `msgmerge -U`.
- Compile: `msgfmt locale/cs/LC_MESSAGES/nvda.po -o locale/cs/LC_MESSAGES/nvda.mo`. Installed NVDA
  bundles `msgfmt.exe` (`C:\Program Files\NVDA\miscDeps\tools\msgfmt.exe`, verified);
  `xgettext`/`msgmerge` are **not** bundled — install gettext tools for catalog maintenance.
- Bundle ships compiled `.mo` files, `locale/cs/manifest.ini`, and `doc/en` + `doc/cs`; `.po`/`.pot`
  sources live in the repo (including them in the bundle is harmless but unnecessary).
- Strings must be written translatable from M1/M3/M4 onward (no retrofit at M5); M5 completes the
  Czech catalog and runs the language matrix.

**Testing:** manual matrix (§13) runs with NVDA interface in English **and Czech**: every panel,
script description, announcement, and help page appears in Czech; audit for hardcoded user-visible
strings; removing the cs catalog must fall back to English cleanly.

## 10. Risks and mitigations

| Risk | Severity | Mitigation |
|---|---|---|
| Private NVDA APIs change | High | `nvdaCompat.py` isolation; version gate; test each NVDA release; prefer upstream fixes |
| Public API changes at annual `.1` | Medium | Deprecation warnings precede breaks; read "Changes for Developers"; `nvdaCompat.py` isolation; re-test + bump manifest each release (§16.6) |
| Built-in left disabled after uninstall | High | Session-scoped suppression; save guard; `onUninstall` restore; repair on startup |
| Gesture takeover breaks built-in use | High | Delegate when add-on feature is off; test all gestures; avoid broad gestures |
| Windows Magnifier conflict at 100% | Medium | Layered process/window/transform check; clear error; no retry loop |
| Flicker/seizure risk | Medium | Cap recovery; no auto-restart loop; respect 3 Hz flash guidance; test |
| Tracking regressions (Option A rebuild) | Medium | Port `FocusManager` algorithm/test cases conceptually against public APIs; modular tracker; regression tests |
| Highlighter edge artifacts | Low–Medium | Non-black color key + `SmoothingModeNone` (crisp, no AA fringe); M0 rendering spike at 100/150/200%; per-pixel alpha fallback only if needed |
| GDI+ shared token / provider overlap | Medium | Strict terminate-before-start ordering in coordinator; never both highlighters active (§7.5) |
| Silent provider start failure | Medium | Post-start configured-vs-active check restores built-in + announces once (§6.7) |
| Performance (paint/tracking) | Medium | 100 ms paint; cache style lookups; profile CPU; dirty rects |
| Secure desktop / screen curtain | Medium | Reuse NVDA hooks; pause input transform; coordinate color effect |
| Multi-monitor / DPI | Medium | Primary-only v1; test 100/150/200%; document |
| Accessibility of settings | Medium | Keyboard navigation, labels, contrast, high-contrast test |
| Config file as code-execution vector | High (if unmitigated) | `json.loads` + schema validation only; no `eval`/`pickle`; fuzz test (§17) |
| Overlay input spoofing / focus theft | Medium | `WS_EX_TRANSPARENT`/`NOACTIVATE`, outlines only, click-through test (§17.3) |
| Secure-desktop isolation weakened | High (if unmitigated) | Pause on entry; never render/capture/transform there; respect OS Mag API limits (§17.3) |
| Supply chain / untrusted update channel | Low | No third-party deps, no network code, no self-update; add-on store review (§17.3) |
| IP/licensing | Low | GPL-compatible; preserve headers; public APIs only; no proprietary code |

## 11. IP / licensing

- Under Option A the magnifier is **original add-on code** built on public Windows/NVDA APIs; no NVDA
  source file is copied. License the add-on GPL-2.0-or-later. If any NVDA code is ever copied (e.g. a
  future Option B/C change), preserve its copyright headers and the NVDA license notice.
- "Clean-room" in this project means **no proprietary magnifier code or patented techniques**, not
  "no GPL code". Update the wording in the readme and design notes accordingly.
- Use only public Windows APIs and standard algorithms (nearest/bilinear/bicubic interpolation,
  GDI+/Direct2D drawing, color matrices, standard tracking).
- Do not decompile or copy behavior from ZoomText, MAGic, SuperNova, or other proprietary tools.
- The `MagUIClass` window class name is undocumented; using it as a best-effort conflict check is
  acceptable, but do not make it the sole mechanism or claim it is a public API.

## 12. Decisions (resolved)

These are now requirements, not open questions. Each decision includes its implementation consequence
so M0–M5 can be checked against it.

| ID | Decision | Implementation consequence |
|---|---|---|
| D1 | **Public-API magnifier, no `_magnifier` fork** (Option A, confirmed; §16) | Windows Mag API + NVDA public APIs + documented extension points; exclusivity via `config` + gesture shadowing; delegation via public `globalCommands.commands`; no forked NVDA code. Upstream contributions optional, never a dependency |
| D2 | **Full-screen only in v1** | Fixed/docked/lens are not implemented; view-cycle gesture announces the limitation and suggests disabling the Visual Tools magnifier for built-in views; settings documents it; revisit after parity |
| D3 | **Focus + navigator + browse mode + math** | Register `post_focusChange`, `post_reviewMove`, `post_browseModeMove`, `post_mathNavigation`; no caret/mouse/foreground contexts in v1 |
| D4 | **Role first**, optional app/window overrides | Rules match `role`, `appName`, `windowClassName`; sort by explicit `priority`; default profile fallback; store role enum names |
| D5 | **Session-scoped suppression** | Never persist built-in disabled; save guard; per-profile stored snapshots; restore on disable/terminate; per-profile `onUninstall` restore; startup repair; config reset/profile switch reconciliation |
| D6 | **Windows 10/11; NVDA 2026.1–2026.3.2; installed + portable** | `manifest.ini` API version range (`2026.1.0`–`2026.2.0` store API values) and version gate; portable input-transform limitation documented; manual matrix covers both |
| D7 | **Color-key rendering first** | v1 uses `SetLayeredWindowAttributes`; M0 spikes `UpdateLayeredWindow` only if edge quality fails; no background fills |

## 13. Test plan and acceptance criteria

### Automated / unit

- Config schema validation and migration (colors, widths, role names, priority ordering).
- Object-type matching precedence (app/window/role/default).
- Style resolution for focus/navigator/browse/overlap.
- Coordinator state machine (enable/disable/failure/restore; no stale suppression).
- Gesture routing table (active vs. inactive).
- Compatibility module imports on the pinned NVDA version.

### M0 exit criteria (compatibility spike)

> **Executed 2026-11-28/30 on NVDA 2026.3.1 — see `M0_REPORT.md`.** All criteria pass except the
> high-DPI part of #17 (manual 150/200% display scaling), which remains open for M3. Critical
> finding #51 (vision `enabled` spec-safe reads) is now a guardrail.

M0 is a throwaway spike, not shippable code. It is complete only when all of these are recorded in
`M0_REPORT.md`:

- A package `globalPlugins/nvdaVisualTools/` with a minimal `GlobalPlugin` loads and terminates
  cleanly on NVDA 2026.3.1.
- A no-op `visionEnhancementProviders/nvdaVisualToolsHighlighter.py` provider is discovered, can be
  enabled/disabled from NVDA Settings → Vision, and terminates without a traceback.
- Startup suppression works: with the add-on magnifier marked enabled, `_magnifier.initialize()`
  does not start the built-in; with the add-on feature off, the built-in starts normally.
- Startup suppression works for `NVDAHighlighter`: the built-in provider is not active while the
  add-on provider is configured, and is restored when the add-on provider is disabled.
- Gesture shadowing is proven: the add-on `NVDA+shift+w` handler wins over `globalCommands`, and
  delegation via the public `globalCommands.commands.script_toggleMagnifier(gesture)` (or dynamic
  gesture unbinding) works when the add-on feature is off. Confirm **no `_magnifier` import is needed**.
- Every NVDA import the design uses (`winBindings.magnification`, `winGDI`, `windowUtils`,
  `vision.util`, `vision.handler`, `systemUtils.hasUiAccess`, `winAPI.secureDesktop`) is importable
  and behaves as expected; failures are recorded with the exact exception. These are all **public**
  symbols (no leading `_`); `_magnifier` is **not used** under Option A.
- Highlighter swap safety: enabling the add-on provider fully terminates the built-in first (no GDI+
  overlap); disabling restores it; a forced provider `__init__` failure leaves the built-in active and
  announces once (§6.7).
- Config rules round-trip: the nested `rules` structure (or `rulesJson` fallback) survives save/load
  and a profile switch; decide primary storage from the result (§6.6).
- Rendering spike: non-black color key + `SmoothingModeNone` outlines are crisp on light/dark
  backgrounds at 100/150/200% DPI; measure pen-width scaling and fix width/margin semantics (§6.4).
- Profile switch with the add-on highlighter active keeps the built-in suppressed and restores it
  correctly when the add-on is disabled in the new profile (§7.5).
- Windows Magnifier detection is tested at 100% and 200%; the result of each layered check
  (process/window/transform) is recorded.
- A 10-minute soak with the spike enabled produces no crash, no traceback, and no recovery loop.
- D2/D7 assumptions are confirmed or the design is updated before M1 (D1 is resolved to Option A).

### Manual matrix

- Windows 10 and 11; NVDA 2026.1, 2026.2, 2026.3.2.
- DPI 100%, 150%, 200%; single and dual monitor; negative coordinates.
- Installed vs. portable NVDA (input transform difference).
- Windows Magnifier off, on at 100%, on at 200%.
- Screen curtain on/off; secure desktop (UAC/lock screen): magnifier pauses, no overlay or
  magnified content on the secure desktop, clean resume afterwards (§17.3).
- Click **through** a highlight outline: the underlying control receives the click; the overlay
  never takes focus (§17.4).
- Corrupted add-on config (malformed `rulesJson`, out-of-range numbers, invalid colors, oversized
  rule list): defaults + one warning, no crash, no code execution (§17.3).
- NVDA restart, Reload Plugins, config profile switch, settings save/reset.
- Add-on enable/disable/uninstall with features active; verify built-in restored.
- Apps: Notepad, Explorer, Edge/Chrome, VS Code, Office, a Java app, a UIA app.
- Browse mode, focus mode, OCR, math navigation.
- NVDA interface language: English and Czech (all panels, gestures, announcements, help; §9.2).

### Acceptance criteria (v1)

- No crash or unhandled exception in a 30-minute soak test with tracking and highlighting active.
- No recovery loop / screen flashing; failures stop cleanly with one announcement.
- Built-in magnifier and highlighter are not both active with their add-on counterparts at any time.
- Uninstalling the add-on restores the built-in features.
- CPU usage during idle magnification is within an agreed budget (measure before/after; target
  < 2–3% of one core on a typical machine, to be confirmed).
- All magnifier gestures in the routing table work in both modes.
- Highlighter outlines are visible at 100/150/200% DPI and on light/dark backgrounds.
- Settings are fully keyboard accessible.
- All user-visible text available in English and Czech; no hardcoded user strings; English fallback
  works without the cs catalog (§9.2).
- Security audit passes (§17.4): no forbidden constructs in the source; overlay click-through and
  secure-desktop pause verified; corrupted config falls back to defaults without crash or code
  execution.

## 14. Review findings (v0.1 → v0.16)

### v0.15 → v0.16 (reading settings placement)

Reading shares the existing **Visual Tools** category as an embedded section rather than adding a second
top-level category or reusing Vision. `VisualToolsSettingsPanel` remains the only `categoryClasses`
registration; `readingSettingsPanel.py` supplies the section; the highlighter stays in Vision. Reading
config remains under `[nvdaVisualTools][reading]`, so panel layout can change without migration.

Follow-up v1 accessibility fixes: panel labels are associated via `guiHelper.addLabeledControl` (label
created before control, static-box parent); the highlighter tracks browse mode only inside an active tree
interceptor and clears caret/mouse-following review outlines. Czech terminology now follows NVDA's
official terms (`fokus`, `čtecí kurzor`, `režim prohlížení`, `prohlížený objekt`, `Vizuální`).

### v0.13 → v0.15 (post-v1 reading design and feasibility review)

Added the A→C→B reading integration and M6–M10 plan, then corrected its feasibility assumptions against
release-2026.3.1 source: Talk/off/beeps/onDemand/silence and pause policy; Manual B without speech; retained
TextInfo ranges + `moveToCodepointOffset`; render-thread painting vs main-thread TextInfos; cooperative
rather than hard extraction deadlines; no add-on GDI+ termination and independent-consumer fault tests;
per-profile snapshots using ordered `post_configProfileSwitch(prevConf)` (there is no pre-profile event);
reset/manual re-enable/uninstall paths; explicit MagnifierController leases; fail-closed curtain polling;
retained-endpoint snapshot continuation; measured visible-run ticker timing; and common-command/manifest
task ownership. Authoritative details: `ASSISTIVE_READING_MODES_DESIGN.md` v0.3. No v1 runtime code changed.

### v0.12 → v0.13 (post-release fixes)

67. **Outlines follow scrolling.** A 100 ms `core.callLater` timer re-queries the active rectangles
    on the main thread, keeping outlines aligned with content that moves without an NVDA event.
    `post_coreCycle` was tried first but only runs on wx idle events (1–2 s lag). Verified by moving
    the target window +150/+100 px: the outline moved by exactly +150/+100 px
    (`tools/m3/run.ps1 -Scenario follow`), with CPU 0.25% total vs a 0.09–0.18% baseline over 30 s.
68. **Per-target rules.** `context` is a first-class rule field (`focus`, `navigator`, `review`,
    `browse`, `math`); an empty value is a wildcard. A target-only rule is a per-target default.
    Verified: focus rule blue with default red (`-Scenario contexts`: 2,752 blue pixels, 0 red).
    Overlapping targets draw once, in order focus > navigator > browse > review.
69. **Color picker.** Both color fields have a live swatch and a "Choose…" button opening the
    standard `wx.ColourDialog`; `#RRGGBB` stays the stored format. Verified in-process: conversion
    round-trips (`#12AB34`), `wx.ColourDialog` is available, and the panel/rule dialog build.

### v0.11 → v0.12 (M4 GUI integration)

64. **Settings panels build and register.** `NVDASettingsDialog.categoryClasses` contains the
    "Visual Tools" panel after plugin init; the panel, the provider panel, and the rule dialog were
    instantiated in-process without exceptions (rule dialog exposes 157 role names via
    `Role.displayString`, giving Czech role labels for free).
65. **Provider control path works.** `Coordinator.setHighlighterEnabled(True, providerControl)`
    suppresses/terminates the built-in first, starts the add-on provider (`active=True`); disabling
    terminates it and restores the built-in (`active=[]`). The panel checkbox drives this path.
66. **M4 limits:** panel keyboard walkthrough, profile-switch matrix, and real uninstall are M5
    manual items; `installTasks.onUninstall` restores snapshots but has not been exercised by a real
    add-on removal yet.

### v0.10 → v0.11 (M3 highlighter verification)

61. **Provider works end-to-end.** Startup suppression of `NVDAHighlighter` (snapshot True), default
    red outline (3,860 sampled red pixels in a 1920×1080 screenshot), and a per-role rule
    (`BUTTON` → green, 644 sampled green pixels on a focused WinForms button). The add-on provider is
    active; the built-in is not.
62. **Click-through and safety verified.** The overlay exists (screenshot) but `WindowFromPoint` at
    an outlined point returns the underlying `Chrome_RenderWidgetHostHWND`, not
    `NVDAVisualToolsHighlightWindow`; extended styles are `TOPMOST|LAYERED|NOACTIVATE|TRANSPARENT|
    TOOLWINDOW`, outlines only. Forced provider failure (test hook, removed) restored the built-in
    and announced once. Provider does not call `gdiPlusTerminate`, avoiding GDI+ token damage.
63. **M3 limits:** full-window invalidation (dirty rects/M4), no settings panel/rule editor (M4), no
    `post_objectUpdate` refresh; high-DPI 150/200% still a manual item.

### v0.9 → v0.10 (M2 hardening)

58. **Malformed config values raise from NVDA's validator.** `config.conf` can raise
    `configobj.validate.VdtValueError`/`VdtTypeError`/`ValueError` from `AggregatedSection._cacheLeaf`
    for `zoomLevel = not-a-number`, `colorFilter = bogus`, etc. `shared.readValue` now catches **all**
    exceptions and returns the default; fuzz scenario starts with defaults (200 / center / normal) and
    no add-on traceback (guardrail 5; `SECURITY_AUDIT.md`).
59. **CPU budget measured.** Info logging, one core: baseline NVDA 0.39%; add-on at 12 ms = 5.4%,
    at 30 ms = **2.73%** (≈2.3% overhead). Default changed to **30 ms** (still smooth; 33 fps), within
    the <2–3% target. Debug logging inflates the figure and is not the measurement baseline.
60. **Hardening verified:** screen-curtain start refusal (curtain=True → no start, built-in restored);
    plugin init/post-startup/magnifier commands are exception-isolated; expected caret/review failures
    back off for 2 s and log at debug, not warning.

### v0.8 → v0.9 (M1 implementation)

57. **`initTranslation()` is per module, not global.** Modules that use `_` without calling
    `addonHandler.initTranslation()` silently fall back to NVDA core's English `_`; M1 initially
    announced English under a Czech interface. Fixed by calling `initTranslation()` at the top of
    `coordinator.py`, `magnifier/base.py`, `magnifier/fullscreen.py`, and `magnifier/spotlight.py`
    (verified in Czech). Help/headers are unaffected.

### v0.7 → v0.8 (M0 compatibility spike, NVDA 2026.3.1)

51. **Critical: vision provider `enabled` reads must be spec-safe.** Before provider settings are
    instantiated, `config.conf["vision"][id]["enabled"]` returns the raw string (`"False"`), which
    NVDA's `isEnabledInConfig()` treats as truthy. M0 confirmed disabled providers starting. Fix:
    register `enabled` as `boolean(default=False)` on the provider section before the first read
    (§7.5); never trust config truthiness.
52. **Nested rule storage is primary.** `[[[rules]]]` / `[[[[rule1]]]]` survived save + NVDA restart;
    the `rulesJson` fallback is not needed. Nested leaves are strings and must be cast/validated
    (§6.6).
53. **Suppression verified end-to-end.** Add-on magnifier enabled → built-in not started
    (`MagGetFullscreenColorEffect` fails); add-on off → built-in starts. Same for `NVDAHighlighter`.
    Built-in state restored on add-on terminate, and the save guard keeps the disabled value out of
    the config file.
54. **Gesture routing verified.** The global-plugin `NVDA+shift+w` script wins over `globalCommands`;
    when the add-on feature is off it delegates via public `globalCommands.commands.script_toggleMagnifier`
    and the built-in starts. `inputCore.manager.emulateGesture` is a reliable test method.
55. **Swap, failure recovery, and profile switching verified.** Strict terminate-before-start leaves
    no overlap; a forced provider `__init__` failure disables the add-on in config and the post-start
    check restores + starts the built-in with one announcement; profile activation/deactivation swaps
    providers correctly.
56. **Rendering spike:** magenta color key + `SmoothingModeNone` on the real `winGDI` path produced
    **zero fringe pixels** (exact border/key colors only). System DPI was 96 (100%); 150/200% remains a
    manual item because the test machine cannot change display scaling unattended.

### v0.6 → v0.7 (security review)

45. **Config is an attack surface:** user-editable config must be parsed with `json.loads` + schema
    validation only — no `eval`/`exec`/`pickle`/`yaml.load` (code injection / unsafe deserialization,
    CWE-94/502). Match strings never become paths or commands (§6.6, §17.3).
46. **Overlay input-spoofing surface eliminated by construction:** click-through, no-activate,
    tool-window extended styles; outlines only, no text/fills/interactive content; hidden on secure
    desktop; destroyed on terminate (§6.5, §17.3).
47. **Secure-desktop isolation is preserved, never worked around:** the Magnification API's OS-level
    secure-desktop exclusion is respected; pause on entry via public `winAPI.secureDesktop`, no
    input transform there (§5.5, §5.7, §17.3).
48. **Forbidden-construct audit added (M2 + M5):** no subprocess/shell, no network/telemetry/
    self-update, no Windows hooks or input synthesis, no cross-process memory access (§17.2, §17.4).
49. **DLL-planting avoided:** system libraries only, via NVDA `winBindings`/standard system search;
    no bundled native binaries, no DLL loading from add-on/CWD/user-writable paths (§17.3).
50. **Privacy by construction:** no screen content ever written to disk or sent anywhere; logs carry
    rectangles/roles/error codes only, never control text or caret content (§17.3).

### v0.5 → v0.6 (GUI access + localization, verified against release-2026.3.1)

40. **Add-on translation mechanics verified:** `initTranslation()` binds `_`/`ngettext`/`pgettext`/
    `npgettext` to `locale/<lang>/LC_MESSAGES/nvda.mo` (domain `nvda`), language from
    `languageHandler.getLanguage()`, English fallback built in (§9.2).
41. **Manifest and help are localizable:** `locale/<lang>/manifest.ini` overrides summary/description;
    help resolves `doc/<lang>/<docFileName>` with `en` fallback — a root-level `readme.html` is not
    found, so the scaffold moves to `doc/en/` + `doc/cs/` (§9.2).
42. **Czech role names come free:** `controlTypes.Role.displayString` uses NVDA core translations;
    the rule editor displays it while config stores enum names (§6.2, §9.2).
43. **Tooling:** installed NVDA bundles only `msgfmt.exe` (`miscDeps/tools`); `xgettext`/`msgmerge`
    must be installed separately for catalog maintenance (§9.2).
44. **No documented menu extension point:** NVDA/Tools menu items are not an add-on extension point;
    GUI access = settings panels + gestures (§9.1).

### v0.4 → v0.5 (highlighter review against release-2026.3.1 source)

30. **Highlighter has zero private imports.** `winGDI`, `windowUtils.CustomWindow`,
    `vision.util.getContextRect`, `vision.handler` are all public symbols. Only `winGDI` is under
    active refactor (deprecation machinery moving symbols to `winBindings`/`winAPI`); keep it isolated.
31. **GDI+ lifetime is a single global token**, not refcounted → strict terminate-before-start
    ordering is mandatory (§7.5).
32. **`terminateProvider` recreates all extension points** and writes config; use `saveSettings=False`;
    idempotent registration (§6.1, §7.5).
33. **Provider start failures are silent at startup** → configured-vs-active post-check restores the
    built-in (§6.7).
34. **Settings panel must use the framework `providerControl`**, applied on OK/Apply for the
    highlighter enable checkbox and immediately (reverted on Cancel) for the magnifier checkbox (§6.6, §9.1).
35. **Math arrives as an explicit rect via `post_mathNavigation`** (no MATH context); browse-role
    lookup clarified (§6.1, §6.3).
36. **Rendering improvements:** non-black color key (black outlines possible) + `SmoothingModeNone`
    (no anti-alias fringe), likely removing the per-pixel-alpha fallback (§6.5).
37. **Config spec only declares `enabled`** for providers; nested rule sections unproven → M0
    round-trip test, `rulesJson` fallback (§6.6).
38. **Highlighter startup ordering verified:** `vision.initialize` before plugins, but provider start
    deferred to `postGuiInit` after plugins → config-only suppression works (§7.5).
39. **DPI pen-scaling mechanism unverified** → M0 rendering spike measures it; width/margin semantics
    decided from evidence (§6.4).

### v0.3 → v0.4 (maintenance / private-API review)

26. **Fork of `_magnifier` was the dominant maintenance cost.** §16 shows `_magnifier` is the only
    strongly-private, actively-changing dependency; everything else is public/supported. D1 resolved to
    **Option A** (public-API magnifier, no fork), reversing v0.2's "port, don't rewrite" because the
    maintainer's priority is long-term maintenance as a solo outsider, not effort-now.
27. **Forced per-release cost was not stated.** NVDA's compatibility gate blocks the add-on once
    `BACK_COMPAT_TO` passes `lastTestedNVDAVersion`; re-test + manifest bump is mandatory every release
    regardless of approach (§16.1, §16.6).
28. **Upstream strategy clarified.** No community membership is required to contribute, but upstream is
    opportunistic, never a dependency (§16.4).
29. **Delegation can be fully public.** Built-in gestures live in `globalCommands` and forward to
    `_magnifier.commands`; the add-on delegates via the public `globalCommands.commands` object or
    dynamic `bindGesture`/`removeGestureBinding`, so no `_magnifier` import is needed (§5.2).

### v0.2 → v0.3 (decisions resolved and made testable)

18. **Open decisions left the design ambiguous.** D1–D7 are now resolved requirements with
    implementation consequences (§12), not a menu.
19. **No fix matrix.** §5.9 now maps each referenced issue to a v1 approach and an honest status
    ("fixed", "mitigated", "documented limitation", "out of scope"). Release notes must match it.
20. **No executable M0.** M0 now has explicit exit criteria (§13) and a report template
    (`M0_REPORT.md`); it is a throwaway spike, not shippable code.
21. **Missing implementation guardrails.** Added six non-negotiable rules (§4): private imports only
    via `nvdaCompat.py`, suppression only via the coordinator, never persist a disabled built-in,
    route every gesture, validate every setting, no feature code before M0 passes.
22. **Shutdown behavior was contradictory.** `terminate()` no longer starts the built-in; it only
    restores config in memory. Runtime disable (§7.4) is the path that restarts the built-in.
23. **Highlighter discovery skeleton was implicit.** §6.1 now shows the required class names and
    the import restriction that prevents a circular import with the plugin.
24. **Config storage risk unaddressed.** §6.6 now requires M0 to verify nested rule sections and
    defines a `rulesJson` fallback that keeps profile awareness.
25. **View-cycle behavior for unsupported views.** §5.7/§7.7 now require an explicit announcement
    instead of a silent no-op when fixed/docked/lens are requested.

### v0.1 → v0.2

### Blocking

1. **Invalid package layout.** `_magnifier/` at the add-on root is not importable; only specific
   package paths are extended. Fixed in §4.
2. **Wrong built-in magnifier config path.** It is `config.conf["magnifier"]`, not
   `config.conf["vision"]["..."]`. Fixed in §7/§8.
3. **No startup ordering.** Built-in magnifier initializes after global plugins; the add-on must
   suppress it in memory before `_magnifier.initialize()`. Fixed in §7.2.
4. **Permanent disable on uninstall.** Persisting `enabled = False` would leave users without a
   magnifier. Fixed by session-scoped suppression + save guard + `onUninstall` restore (§7.1, §7.8).
5. **No gesture takeover.** Built-in gestures would still start the built-in magnifier. Fixed in §7.7.
6. **Vision handler timing.** `getProviderInfo()` can raise `LookupError` before `postGuiInit`.
   Fixed in §7.5.

### High

7. **Fork strategy unclear.** v0.1 implied a rewrite; current master already fixes several listed
   issues. Fixed by "port, don't rewrite" and M0 audit (§5.2, §15).
8. **Highlighter object model underspecified.** Added rule precedence, role storage, contexts,
   overlap rules, margin, DPI, math navigation (§6).
9. **Overlap/merge ambiguity.** Built-in merges identical focus/navigator rects; per-type styles
   need explicit precedence. Fixed in §6.3/§6.5.
10. **Settings storage.** `AutoSettings` cannot express dynamic rules; custom panel and schema
    needed. Fixed in §6.6.
11. **Caret design too vague.** Added a concrete caret policy and warned against duplicating the
    existing priority logic (§5.3).

### Medium

12. **Conflict detection assumption.** `MagUIClass` is not in current master and is undocumented;
    use a layered check (§5.4).
13. **Screen curtain omitted.** Added coordination (§5.7).
14. **Secure desktop input transform.** Added explicit restriction (§5.5).
15. **Multi-monitor/DPI.** Added scope and test requirements (§5.7, §13).
16. **Testing/acceptance criteria missing.** Added §13.
17. **IP wording.** "Clean-room" was ambiguous; clarified GPL derivation vs. proprietary code (§11).

### What v0.1 got right

- Windows Magnification API is the right backend for a public-API-only add-on.
- A custom `VisionEnhancementProvider` is the right mechanism for per-type outlines.
- Outlines only (no background fill) is the right v1 scope.
- Mutual exclusivity is the right requirement; it just needs a session-scoped implementation.
- The risk list correctly identified version fragility, API conflicts, and flicker/seizure risk.

## 15. Milestones (revised)

Task-level breakdown (work packages, sizes, verification, decision gates): `IMPLEMENTATION_PLAN.md`.

0. **M0 — Compatibility spike (throwaway; no user-facing features).**
   - Create the minimal `globalPlugins/nvdaVisualTools/` package and a no-op highlighter provider.
   - Verify provider discovery and enable/disable from Settings → Vision.
   - Verify startup suppression of the built-in magnifier and highlighter.
   - Verify gesture shadowing order and delegation.
   - Verify private API imports and `vision.handler` timing.
   - Verify Windows Magnifier detection at 100%/200%.
   - Record results in `M0_REPORT.md`; update this design if an assumption fails.
   - **Exit criteria:** §13 "M0 exit criteria" all pass. M1 does not start before this.
1. **M1 — Magnifier core.** Implement the public-API full-screen magnifier (Option A, no `_magnifier`
   fork); zoom/filters/tracking/panning/overview; settings; conflict detection; screen curtain/secure
   desktop. Full-screen only (D2).
2. **M2 — Hardening.** Exception isolation, recovery caps, caret fixes, diagnostics, soak tests;
   verify the fix matrix in §5.9. **Security audit + config fuzzing (§17.4).**
3. **M3 — Highlighter core.** Provider, focus/navigator/browse/math contexts, object-type rules,
   layered window rendering, DPI; verify the D7 rendering decision.
4. **M4 — Coordinator and UI.** Exclusivity state machine, gesture routing, settings panels,
   restore/uninstall safety, profile-switch guards.
5. **M5 — Release.** Docs, localization, packaging, add-on store review, manual matrix.
   **Repeat the §17.4 security audit before store submission.**
6. **M6 — Reading compatibility spike (post-v1).** Prove textInfos acquisition, speech callbacks and
   arbitration, shared rendering/GDI+ leases, wx reader accessibility, and collision-free gestures.
7. **M7 — Shared reading core + A.** One session/state machine, bounded source model, NVDA speech,
   render-service refactor, Read from Here, settings/gestures/localization.
8. **M8 — C.** Bounded snapshot mapping, click-through Ticker, visual transport, mode switching and
   magnifier strip tracking.
9. **M9 — B.** Accessible reflow Document Reader, optional speech/highlighting, auto-scroll, focus and
   source-return behavior.
10. **M10 — Combined reading hardening/release.** All switch directions, v1 regressions, security/log
    privacy, performance, English/Czech docs, packaging and store review. Task details and gates are in
    `IMPLEMENTATION_PLAN.md`; binding reading decisions are in `ASSISTIVE_READING_MODES_DESIGN.md`.

## 16. Maintenance model and private-API surface (v0.4 review)

This section answers two questions raised by the maintainer, who is **not** an NVDA team/community
member: (1) should fixes go into NVDA directly, and (2) does depending on private NVDA code raise
maintenance cost when NVDA updates?

### 16.1 What NVDA actually guarantees (authoritative)

From the installed developer guide and `addonHandler` source:

- **Public vs private.** The public add-on API is every NVDA Python symbol *except* underscore-prefixed
  symbols, transitive imports, and packages. Anything with a leading `_` — including anything "below"
  it, e.g. `_magnifier`, `_magnifier.utils.focusManager` — is **private** and "may change or disappear
  in any release without notice. Add-ons relying on private symbols do so at their own risk."
- **Release cycle.** Signature-breaking changes are permitted **only in the annual `.1` release**.
  Minor/patch releases preserve signatures but may change behavior (bug fixes). Breaks are preceded by
  deprecation warnings and listed in "Changes for Developers" / the API announcements group.
- **Compatibility gate.** `isAddonCompatible()` requires `minimumNVDAVersion <= current` **and**
  `lastTestedNVDAVersion >= BACK_COMPAT_TO`. When NVDA advances `BACK_COMPAT_TO` past your
  `lastTestedNVDAVersion`, the add-on is **blocked** until you re-test and bump the manifest. This is a
  forced recurring task *even if your code still works*.

### 16.2 Private-API surface inventory

| Dependency | Public / private | Stability | Used by |
|---|---|---|---|
| Windows Magnification API (`Magnification.dll` via ctypes) | public OS API | stable | magnifier |
| `globalPlugins`, `visionEnhancementProviders` extension points | documented | stable | both |
| `api`, `config`, `ui`, `NVDAObjects`, `controlTypes`, `extensionPoints` | public | breaks only at `.1`, with warning | tracking, highlighter |
| `winGDI`, `windowUtils`, `vision.util.getContextRect`, `vision.handler`, `systemUtils.hasUiAccess`, `winAPI.secureDesktop` | public (no `_`) | low risk; `winGDI` under active refactor (deprecations move symbols to `winBindings`/`winAPI`) — isolate in `nvdaCompat.py` | highlighter, input transform, secure desktop |
| `winBindings.magnification` | thin ctypes wrapper over public OS API | stable | magnifier |
| **`_magnifier` and `_magnifier.*`** | **PRIVATE** | **can change any release; actively developed** | **only if we fork/patch** |

**Conclusion:** the only strongly-private, actively-changing dependency is `_magnifier`. Everything
else is public or supported. The maintenance problem therefore reduces almost entirely to *whether we
fork or patch `_magnifier`*. The highlighter (a vision provider) is already low-maintenance: it has
**no private imports at all**, and its only actively-refactoring surface is `winGDI`, whose
pen/graphics helpers are stable-core.

### 16.3 Cost of the rejected fork approach (Option C)

- You own a divergent copy of a private module that upstream is actively fixing — the very issues this
  add-on targets. Every release you must diff/merge upstream changes or drift and miss fixes.
- Forced per-release work regardless of approach: re-test + bump `lastTestedNVDAVersion` (compat gate).
- At each annual `.1`, private signatures can break without deprecation → likely rework.
- Rough cadence: ~4 NVDA releases/year. The fork adds a merge + regression pass on top of the mandatory
  re-test each time. For a solo outsider this is the dominant recurring cost.

### 16.4 Should you contribute to NVDA directly? (question 1)

- **No membership is required.** NVDA is GPL-2.0-or-later and accepts outside pull requests; the add-on
  store is the sanctioned distribution path for non-team developers.
- **But upstream-first is a poor primary strategy for a solo outsider:** review latency is high,
  acceptance is uncertain, and you cannot ship until a fix is merged. Treat upstream as *opportunistic*.
- **Silver lining:** a generally-useful fix that *is* merged upstream lets you delete your local copy,
  reducing maintenance. So contribute broadly-useful fixes when convenient, but never gate the add-on
  on acceptance.

### 16.5 Options to reduce maintenance (revised D1 — confirm before M0)

| Option | What it is | Upfront cost | Per-NVDA-release cost | Owns correctness? |
|---|---|---|---|---|
| **A — public-API magnifier (CHOSEN)** | Windows Mag API + NVDA public APIs + documented extension points; no `_magnifier` import; exclusivity via config + gesture shadowing; delegation via public `globalCommands.commands` | Higher (rebuild tracking) | Low: mandatory re-test + manifest bump + verify small stable public surface | Yes (you own tracking) |
| **B — targeted version-gated patches** | Keep NVDA's magnifier; override only the specific behaviors; auto-skip a patch once upstream lands the fix | Lowest | Low–medium: re-test + rework a few guarded patches at `.1` | No (rides upstream) |
| **C — full fork (previous default)** | Port `_magnifier` and maintain a divergent copy | Medium | **High: re-test + merge upstream `_magnifier` every release** | Yes |

**Chosen: A (confirmed by maintainer).** It matches the original "reimplement and fix" goal and has the
lowest *release-induced* maintenance, which is exactly the stated concern. B and C are recorded for
context but are not the plan.

**Honest trade-off / why this reverses v0.2:** v0.2 said "port, don't rewrite" to optimize for
correctness and effort *now* (upstream `FocusManager` already handles mouse-drag priority, focus
stickiness, RTL, COM/UIA errors). You have now said long-term maintenance as a solo outsider dominates.
That is a different objective, so the recommendation changes. Option A's price is rebuilding tracking
logic and its regression risk; mitigate by porting the *algorithm and test cases* conceptually and
keeping the tracker modular, not by blind rewrite. There is no option that is both zero-upfront-risk
and zero-maintenance.

### 16.6 Per-release maintenance checklist (all options)

1. Read "Changes for Developers" / API announcements for the new NVDA version.
2. Re-run the M0-style import/behavior checks on the new version.
3. Re-test the manual-matrix subset; bump `lastTestedNVDAVersion`.
4. Option B/C only: diff upstream `_magnifier`; merge or rework patches.
5. Option A: verify the public APIs are unchanged; no fork merge needed.
6. Re-run the §17.4 static security audit and the security rows of the manual matrix.

## 17. Security review (v0.7, binding)

Requirement: the add-on must not introduce any known class of security vulnerability. No design can
guarantee the absence of *all* bugs, but this section eliminates the known vulnerability classes **by
construction** and covers the remainder with audits and tests. It is binding on every milestone
(guardrail 7); the per-release checklist (§16.6) repeats the audit.

### 17.1 Trust model and boundaries

- The add-on runs **inside NVDA's process with NVDA's token**. It never elevates, never impersonates,
  never requests privileges (§5.8). UIAccess is inherited from installed NVDA, not acquired.
- **Untrusted inputs:** the config file (user-editable, possibly synced or corrupted); object data
  reported by applications (rectangles, roles, names — a hostile app can report anything); screen
  pixels (rendered live, never parsed or stored). Gesture identifiers come from NVDA core (trusted).
- **Attacker goals addressed:** code execution via config; input interception or UI spoofing via the
  overlay; weakening UAC/secure-desktop isolation; exfiltration of screen content; denial of service
  via resource exhaustion; supply-chain compromise.

### 17.2 Forbidden constructs (hard rules; audited at M2 and M5)

| Forbidden | Vulnerability class avoided |
|---|---|
| `eval` / `exec` / `compile` on config or any external data | Code injection (CWE-94/95) |
| `pickle` / `marshal` / `yaml.load` | Unsafe deserialization (CWE-502) |
| `subprocess` / `os.system` / any shell call | Command injection (CWE-78); nothing in the design needs a subprocess |
| Any network I/O (sockets, `urllib`, HTTP, telemetry) and self-update downloads | Data exfiltration; untrusted update channel (CWE-829/494). Updates only via the NVDA add-on store or manual `.nvda-addon` install |
| `SetWindowsHookEx`, `SendInput`, `keybd_event`, `mouse_event` | Keystroke capture/injection (classic malware technique); would also fight NVDA's own input handling |
| `OpenProcess` / `ReadProcessMemory` / `WriteProcessMemory` / `CreateRemoteThread` | Cross-process access/injection. Object data comes only from NVDA's public object APIs |
| Screen capture to file; clipboard access | Privacy. The magnifier renders live pixels and never stores them |
| Loading DLLs from the add-on dir, CWD, or user-writable paths; bundled native binaries | DLL planting (CWE-426/427). System libraries only, via NVDA `winBindings` or standard system search; ctypes prototypes are declared locally (§6.5) |
| Registry writes, services, scheduled tasks, files outside the NVDA config API and the add-on's own directory; predictable temp files | Persistence / least privilege |
| Executing scripts or gestures defined in config | Code injection. Gesture bindings map only to statically defined scripts |
| Logging control text, values, or caret content | Sensitive-data exposure (CWE-532). Logs carry rectangles, roles, and error codes only |

### 17.3 Per-surface analysis

1. **Magnification API.** The OS itself excludes the secure desktop from magnification; never work
   around that restriction. Pause on secure-desktop entry via public `winAPI.secureDesktop`, resume
   on exit (§5.7). Coordinate with the screen curtain rather than fighting it (§5.7) — the curtain is
   a privacy feature. Windows-Magnifier conflict detection is **read-only window enumeration**; the
   add-on never manipulates another process.
2. **Input transform.** `MagSetInputTransform` only when `systemUtils.hasUiAccess()`, never on the
   secure desktop (§5.5, §5.8). The OS performs the remapping; the add-on never synthesizes input —
   panning/zoom change the source rect/transform only. Without UIAccess (portable): degrade with one
   announcement, no elevation attempts, no retry loop.
3. **Highlight overlay.** Extended styles
   `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` (§6.5):
   click-through, so the overlay can never intercept or redirect a click; never takes focus; excluded
   from alt-tab. **Outlines only** — no text, no fills, no interactive content — so it cannot
   impersonate a dialog or a security prompt. Hidden on secure-desktop entry; destroyed on
   terminate/uninstall (no orphaned topmost window). The color-key collision handling (§6.5) is a
   visual concern, not a security one.
4. **Config and rules.** Treat the config file as attacker-controllable. `configSpec` + on-load
   validation (guardrail 5): `#RRGGBB` regex, bounded numeric ranges (zoom, width, margin, update
   interval, pan step), role-name whitelist, rule-count cap, schema version. `rulesJson` parsed with
   `json.loads` only, size-capped (§6.6). `appName`/`windowClassName` are match strings only — never
   file paths, commands, or format arguments. Malformed input → defaults + one warning; never an
   exception during startup, never code execution. **M0 finding:** unvalidated vision sections return
   raw strings; never use truthiness on config values (register the boolean spec first and parse
   explicitly; §7.5).
5. **installTasks.** `onInstall`/`onUninstall` only read/write NVDA config through the public config
   API (§7.8). No shell, no network, no file operations outside the add-on's scope.
6. **Privacy.** No telemetry, no network code, no screen content written to disk. Rate-limited logs
   contain rectangles/roles/error codes only; never object values or caret text (password fields).
7. **Supply chain and updates.** Standard library + NVDA public APIs only; **zero third-party runtime
   dependencies**; no bundled binaries; GPL-2.0-or-later clean-room (§11). Distribution through the
   NVDA add-on store (reviewed) or manual install; **no auto-update mechanism**. The manifest version
   gate blocks untested NVDA versions, limiting exposure to changed behavior.
8. **Robustness / DoS.** Recovery caps, rate-limited failure logs, bounded timers/zoom/pan, strict
   GDI+ token lifecycle (guardrails, §5.5, §7.5) prevent resource exhaustion and log flooding.
   Config fuzzing is part of M2 (§17.4).

### 17.4 Verification

- **Static audit (M2, repeated at M5 before store submission, and per §16.6 each release):**
  grep-assisted manual review of the entire add-on source for the forbidden constructs in §17.2
  (`eval`, `exec`, `compile`, `pickle`, `marshal`, `subprocess`, `os.system`, `socket`, `urllib`,
  `http`, `SendInput`, `keybd_event`, `mouse_event`, `SetWindowsHookEx`, `OpenProcess`,
  `ReadProcessMemory`, `WriteProcessMemory`, `CreateRemoteThread`, `winreg`, DLL loads from non-system
  paths). Every hit is removed or explicitly justified in the audit record. Substring matches
  (e.g. `literal_eval` inside NVDA itself) are reviewed manually, not auto-failed.
- **Manual tests (matrix in §13):** UAC pause/resume with both features active; clicking *through*
  an outline reaches the underlying control and the overlay never takes focus; corrupted config
  falls back to defaults without crash; portable NVDA without UIAccess degrades gracefully.
- **Acceptance:** the security audit is a v1 acceptance criterion (§13).

### 17.5 Patent / IP guardrail (added 2026-12-05)

Any new user-facing feature must avoid patented UX signatures and algorithms. Binding rules:

- Use platform primitives (NVDA `speech` index/mark callbacks, `textInfos`, OS Magnification API);
  do not implement novel synchronization/alignment algorithms.
- Do **not** implement RSVP/"optimal recognition point" reading, colour-gradient line guidance,
  generated polygon accessibility frames for text containers, media speech-mark read-along
  pipelines, cross-device sync, eye tracking, or OCR (OCR also conflicts with §17.2).
- Keep interactions to long-established patterns (play/pause, speed, line/paragraph jumps,
  read-from-here, reflow window, ticker, full-screen magnification).
- Perform a patent search before implementing a distinctive UI and record the result. The risk scan
  and safe/avoid lists are in `docs/ASSISTIVE_READING_MODE_RESEARCH.md` §9 (not legal advice; a
  formal FTO review is required before any commercial release).

### 17.6 Post-v1 reading surfaces (binding when M7–M9 are implemented)

The object-highlight overlay remains outline-only. The separate reading Ticker is a controlled exception
that displays application text by explicit user request. It must remain a bounded single-line,
click-through, no-activate, non-interactive strip with no dialog controls or application title. Read from
Here adds outlines only; Document Reader uses a normal framed wx window. All reading surfaces hide or
suspend on secure desktop/screen curtain and require explicit resume.

Password/protected text sources are refused before extraction. Other extracted document text is
untrusted, ephemeral process-memory data: bounded chunks/snapshots only, never clipboard, files, config,
network, telemetry, add-on logs, or source/speech exception tracebacks. Application text is never accepted
as markup/SSML, font paths, commands, gestures, or file paths. Reading stops before built-in
restore/termination. The shared render service never terminates NVDA's process-global GDI+ token; an
unrelated consumer can still do so, which is an M6 fault-injection gate with a non-`winGDI` fallback.
Native painting stays on the render thread; TextInfos stay on NVDA's main thread. Curtain monitoring is
tri-state/fail-closed with a stated 250 ms polling bound and explicit reading resume. The complete binding
rules are in `ASSISTIVE_READING_MODES_DESIGN.md` §4–§9; M10 adds a new static and live privacy audit.

## 18. Assistive reading integration (post-v1)

`ASSISTIVE_READING_MODES_DESIGN.md` is the authoritative detailed design. Its binding integration points
with this v1 design are:

- One Coordinator-owned reading session and one active presenter: **A Read from Here → C Ticker → B
  Document Reader**. Switching preserves position; no reading session auto-starts or persists.
- Reading is independent of the add-on magnifier and object highlighter and does not replace NVDA Say All.
  A/C never take focus; B is a standard accessible window.
- All add-on-owned settings share one top-level **Visual Tools** category: the magnifier section plus the
  post-v1 reading section. Reading config stays under `[nvdaVisualTools][reading]`; the highlighter
  remains the only Vision provider panel, with a pointer from Visual Tools. No second reading category,
  standalone dialog, or nested notebook is used.
- Direct, remappable `NVDA+control+shift+h/b/v` mode gestures plus Control+Shift+Enter pause/resume
  and Control+Shift+X stop (H = Here, B = Bar/Běžící řádek, V = Viewer). These replaced the original
  `r/t/d/space/x` set after the 2026-12-26 collision audit (`docs/SHORTCUT_AUDIT.md`). No global plain
  keys, Alt defaults, Say All/OCR/review/magnifier rebinding, or application-specific key capture.
  Native Shift speech-pause and Control stop-speech are observed, not rebound. The H/B/V/Enter/X chords
  are absent from stock NVDA 2026.3.3 core and the add-on own gesture map; third-party add-on and
  global-hook overlap is tracked in the audit, and M6-style manual Input Gestures validation applies.
- Public `textInfos` and `speech.speak` + `CallbackCommand` only; no direct Index/SSML path, OCR, private
  Say All/speech/magnifier imports, app-specific COM models, or patented UX signatures. CallbackCommand
  already runs on NVDA's main thread and defers heavy work with session/generation guards. Automatic A/B
  requires Talk/unpaused speech, an output-capable synth and completion callbacks; B otherwise uses a
  static Manual reader, while C remains speech-independent.
- A with visible reading outlines and C share the add-on render service and reason-based built-in-
  highlighter suppression leases with object highlighting. A with reading outline `none` and B do not
  require that suppression. Restoring built-ins first stops reading.
- Source positions use retained bounded TextInfo ranges and segment-local `moveToCodepointOffset`, never
  Python offsets as UNIT_CHARACTER counts. Reading leases never span profiles; per-profile built-in
  snapshots are memory-only, and reset/manual re-enable/uninstall are explicit lifecycle gates.
- A/C use an explicit MagnifierController reading source-rectangle lease overriding all automatic sources,
  including relative mouse tracking. Manual pan/overview latches until explicit re-enable; follow remains
  primary-display-only. Source caret following and return-to-source are explicit options.
- All settings are validated, all visible text is English/Czech, and M7–M10 rerun v1 regression, security,
  privacy, accessibility, performance, disable/uninstall, and packaging checks.

Implementation is sequenced as **M6 spike → M7 shared core + A → M8 C → M9 B → M10 combined release** in
`IMPLEMENTATION_PLAN.md`. M6 is a hard gate; this design addition does not authorize reading feature code
on the v1 release candidate.

---

**Next step:** finish the open v1 M5 manual matrix and release metadata on the release branch. The M6
reading compatibility spike was executed on 2026-12-21 on NVDA 2026.3.2 (`M6_READING_REPORT.md`);
after report acceptance, continue with M7 shared reading core + A under the v0.4 design.
