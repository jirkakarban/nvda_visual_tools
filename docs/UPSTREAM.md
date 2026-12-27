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
| NVDA version | 2026.1, 2026.2, 2026.3.2 runtime-tested (portable) and 2026.3.2 installed; M10 automated reading/v1 release checks on installed 2026.3.3; 2026.3.1 historical M0 baseline |
| Source reference | `nvaccess/nvda` `release-2026.3.2` tag for post-review checks; `release-2026.3.3` checked for the M10 automated reading verification (M0/highlighter v0.5 used `release-2026.3.1`) |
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
| `controlTypes.State.PROTECTED` / `controlTypes.Role.PASSWORDEDIT` | public | Reading pre-extraction protected/password refusal, combined with `isProtected`/`isPassword` and generic Edit `ES_PASSWORD` style (M6-T2/M7-T2) | Fail closed and announce the generic unavailable message |
| `api.getFocusObject` / `getForegroundObject` / `getCaretPosition` / `getReviewPosition` / `getNavigatorObject` | public | Reading start-position resolution and source-context validation (M6-T2/M7-T2) | Announce unavailable or fall back only to a validated source position |
| `textInfos` (`POSITION_*`, `UNIT_*`, `TextInfo` copy/collapse/expand/move/compareEndPoints/updateCaret/moveToCodepointOffset/boundingRects/bookmark/getTextWithFields) | public | Reading source adapter, mapping, visible rectangles, B structure (M6-T2/T7) | Chunk-level fallback; refuse mapping on inconsistency; visual tracking unavailable once |
| `speech` (`speak`, `getState`, `pauseSpeech`, `cancelSpeech`, `SpeechMode`, `Spri`) | public | Reading availability, queueing, pause/cancel ownership (M6-T3) | A refuses in unavailable modes; B Manual; C unaffected |
| `speech.commands.CallbackCommand` / `RateCommand` | public | Chunk boundaries and per-chunk rate (M6-T3) | Callback granularity depends on synth; use chunk-level fallback or refuse automatic reading |
| `speech.extensions` (`pre_speech`, `pre_speechCanceled`, `speechCanceled`, `post_speechPaused`, `pre_speechQueued`) | public | External-speech arbitration and state reconciliation (M6-T3) | Yield reading speech in `pre_speech`; never pause/cancel external speech |
| `synthDriverHandler` (`getSynth`, `getSynthList`, `synthChanged`, `synthDoneSpeaking`, `synthIndexReached`) | public | Synth availability, change and completion notifications (M6-T3/M7-T3) | Marshal background-thread notifications; Manual B fallback / A refusal |
| `winUser.peekMessage` / `getMessage` / `translateMessage` / `dispatchMessage` + Win32 `PostThreadMessageW`/`PostQuitMessage` | public NVDA helpers + documented OS API | One lazy add-on render thread message loop and cooperative window teardown (M6-T4/M7-T4) | Renderer leases fail closed; no painting on the main thread |
| `winGDI.gdiPlusInitialize` / `gdipToken` (guarded through `nvdaCompat`) | public | Shared renderer GDI+ initialization and one capped recovery after an independent token termination (M6-T4/M7-T4) | Paint fails closed without add-on GDI+ termination; never call `gdiPlusTerminate` |
| `config.post_configProfileSwitch(prevConf=...)`, `pre_configReset`, `post_configReset` | public | Reading pause and per-profile suppression; no pre-profile hook exists (M6-T1/T4) | Previous-profile snapshots remain memory-only; fail closed on reset |
| `wx.Frame` and `wx.TextCtrl` with `TE_MULTILINE \| TE_READONLY \| TE_RICH2` (wx.richtext is unavailable in NVDA 2026.3.2) | public | B reader window/surface, non-selection styling, geometry, auto-scroll, full-screen presentation and focus return (M6-T5/M9) | Use ordinary framed read-only text control with chunk navigation if styling/full-screen unavailable |
| Win32 `gdi32.GetTextExtentPoint32W`/`CreateFontW`/`TextOutW` local prototypes (GDI+ text functions also present) | documented OS API | Native Unicode measurement and visible-run rendering on the render thread (M6-T4) | Refuse C / preserve previous view if no readable measurement |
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
- The §17.4 forbidden-construct audit runs at M2, at M5 before add-on store submission, at M10
  (reading release audit #4), and at every NVDA release (§16.6). Record audit results alongside this
  file each release; see `M10_RELEASE_REPORT.md` and `SECURITY_AUDIT.md` audit #4. The manifest
  `lastTestedNVDAVersion` stays at `2026.2.0`, the newest published `nvdaAPIVersions.json` API
  value, while automated M10 verification ran on NVDA 2026.3.3.
