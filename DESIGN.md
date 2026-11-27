# NVDA Visual Tools — Design Document (draft)

> Status: design review before implementation. No code changes yet.

## 1. Goals

1. **Reimplement and fix NVDA's built-in magnifier** as an add-on:
   - Reliable tracking (focus, caret, review cursor, navigator, mouse) with graceful degradation.
   - Conflict detection with other magnifiers (including Windows Magnifier at 100% zoom).
   - No flicker/crash loops; exception isolation in tracking.
   - Smoother updates where feasible (within Windows Magnification API limits).
   - Better multi-monitor and secure-desktop handling.
2. **Enhanced highlighting** of the current object with **per-type styling**:
   - Border color, width, and style (dash) per object type.
   - No background fill for now.
3. **Mutual exclusivity**: when an add-on feature is enabled, the corresponding built-in NVDA feature (magnifier / Visual Highlight) is disabled; restored when disabled.

## 2. Non-goals (initial scope)

- No custom screen-capture/rendering pipeline (approach C) initially; rely on Windows Magnification API.
- No background fills (outlines only).
- No smooth-edge font enhancement or other patented rendering.
- No multi-monitor advanced beyond best-effort.

## 3. Architecture

```
nvdaVisualTools (addon)
├── globalPlugins/nvdaVisualTools.py        # lifecycle, conflict toggles, gestures
├── _magnifier/                             # magnifier reimplementation (hardened)
│   ├── magnifier.py                        # base tracking + timer
│   ├── fullscreenMagnifier.py              # Windows Mag API wrapper
│   ├── config.py
│   ├── commands.py
│   └── utils/ (focusManager, filterHandler, spotlightManager, errorHandling)
├── visionEnhancementProviders/
│   └── enhancedHighlighter.py              # per-type outline highlighter
├── settings/ (panels)
└── manifest.ini
```

- Magnifier: reuse NVDA's proven structure but harden (exception handling, conflict detection, caret separation).
- Highlighter: custom `VisionEnhancementProvider` with per-type profiles.

## 4. Magnifier design

### 4.1 Backend
- Use **Windows Magnification API** (`Magnification.dll`) via ctypes/winBindings (same as NVDA): `MagInitialize`, `MagSetFullscreenTransform`, `MagSetFullscreenColorEffect`, `MagSetInputTransform`, `MagUninitialize`.
- Conflict detection: check for `MagUIClass` window (Windows Magnifier) before starting; probe transform as fallback. Refuse to start with the existing message if another magnifier is running.

### 4.2 Tracking targets (independently toggleable)
- System focus, text caret, review cursor, navigator object, mouse.
- Treat caret separately from focus (fix #20360): attempt caret only when the focused control is editable; fall back to focus rectangle without spamming logs.

### 4.3 Tracking robustness
- Wrap each tracking update in try/except; on failure, keep last known position; log at debug; after >1s of continuous failure, announce "Magnifier tracking unavailable" once (per #21111).
- Never crash the magnifier loop; never auto-restart in a loop (avoid flicker/seizure risk, per #20860).

### 4.4 Update strategy
- Timer-driven updates with a configurable interval.
- Exception isolation: a failing source falls back to last position inside the focus manager.
- Smoothness: where feasible, interpolate between positions (optional, low priority; keep immediate updates as default to avoid lag).

### 4.5 Features
- Zoom 1.0–50.0 with configurable step (default 0.5, allow 0.1/0.25/0.5/1.0).
- Color filters: normal / grayscale / inverted (via `MagSetFullscreenColorEffect`).
- Tracking modes: center / relative (per target).
- Panning: manual pan commands with configurable step %.
- Screen overview (spotlight): zoom out to 1.0, monitor mouse, auto zoom back after idle; allow early termination on second invocation.
- Secure desktop: pause updates when secure desktop active; reinitialize on return.
- Multi-monitor: best-effort (primary display initially).

### 4.6 Input transform
- Use `MagSetInputTransform` when UIAccess is available; otherwise disable input remapping and document the limitation.

### 4.7 Recovery
- Capped recovery attempts (max 1) to avoid flicker; on failure, stop magnifier and announce "Magnifier stopped due to an error."

## 5. Enhanced highlighter design

### 5.1 Provider
- Custom `VisionEnhancementProvider` subscribing to focus/navigator/browse-mode events.
- Draws outline rectangles for the current object, styled by object type.

### 5.2 Object classification
- Map NVDAObject to a profile key using `role` / control type / window class (e.g. "button", "edit", "link", "list", "default").
- Allow user-defined profiles keyed by type.

### 5.3 Style profiles (per type)
- Border color (RGB), width (px), style (solid/dash/dot/dash-dot).
- No background fill (out of scope).

### 5.4 Rendering
- Layered topmost highlight window (outline only).
- Dirty-rect repaint: invalidate previous + current rectangles.
- Handle focus+navigator overlap (merge styles) as built-in does.

### 5.5 Settings
- Enable/disable per profile; default profile for unclassified objects.
- Color/width/style editors in a settings panel.

## 6. Mutual exclusivity with built-in features

- On enabling magnifier: disable NVDA's built-in magnifier (`config.conf["vision"]["..."]` or via `Magnifier.enableInConfig(False)` if available; otherwise set config and restart prompt). Show a notification.
- On enabling highlighter: disable built-in Visual Highlight provider.
- On disabling either: optionally re-enable the built-in (ask or default to previous state).
- Store previous state to restore correctly.
- Prevent both running simultaneously to avoid conflicts (Windows Magnification API / overlay conflicts).

## 7. Settings schema

### Magnifier
- enabled (bool)
- zoomLevel, zoomStep
- colorFilter (normal/grayscale/inverted)
- followMouse, followFocus, followCaret, followReview, followNavigator (bool)
- trackingMode (center/relative) per target or global
- panStepPercent
- updateIntervalMs
- announceTrackingFailure (bool)

### Highlighter
- enabled (bool)
- profiles: list of {type, color, width, style, enabled}
- defaultProfile

## 8. NVDA integration

- `manifest.ini` with minimumNVDAVersion/lastTestedNVDAVersion.
- Global plugin: lifecycle, input gestures, settings registration, conflict toggles.
- Settings panels under NVDA Settings → Vision (or a dedicated category).
- Use `addonHandler.initTranslation()` for i18n.
- Logging via `logHandler`.

## 9. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Fragile across NVDA versions | Target stable API; test on each NVDA release; keep code modular |
| Windows Mag API conflicts | Detect other magnifiers before start; refuse with message |
| Crashes/flicker | Exception isolation; capped recovery; no auto-restart loops |
| Performance (tracking) | Throttle updates; measure; fallback on failure |
| UIAccess requirements | Graceful degradation for input transform |
| Patent/IP | Use only public OS APIs and standard algorithms; clean-room code |

## 10. IP / patent notes

- Use only public Windows Magnification API and standard algorithms.
- No reverse engineering of proprietary magnifiers.
- Clean-room implementation; document provenance.
- License: GPL-2.0-or-later (NVDA-compatible).

## 11. Milestones

1. M1: Scaffold + magnifier core (tracking, zoom, filters) with conflict detection.
2. M2: Hardening (exception isolation, tracking-failure announce, capped recovery).
3. M3: Enhanced highlighter (per-type outlines + settings).
4. M4: Mutual-exclusivity toggles + settings panels + gestures.
5. M5: Testing, docs, packaging.

## 12. Open questions

- Should the magnifier default to replacing NVDA's built-in or be opt-in?
- Should we contribute fixes upstream to NVDA instead of duplicating?
- Multi-monitor support scope for v1?
- Caret tracking: how to detect editable controls reliably?

---

Please review this design. Once approved, I will start implementation (M1).