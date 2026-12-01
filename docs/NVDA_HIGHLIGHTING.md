# NVDA — Supported Text/Object Highlighting

Summary of what NVDA (2026.3.1) and its ecosystem can highlight on screen: focus, navigator object, browse-mode cursor, caret, mouse, review cursor, OCR/math results, and spoken text.

## 1. Built-in: Visual Highlight (Vision Highlighter)

NVDA's inbuilt visual aid (Settings → Vision → Visual Highlight) draws coloured rectangle outlines.

Supported highlight targets (contexts):

| Target | Colour / Style | When it updates |
|---|---|---|
| System focus | Dashed blue | Focus changes (`post_focusChange`) |
| Navigator object | Solid pink | Review/navigator moves (`post_reviewMove`) |
| Focus + Navigator (overlap) | Solid blue | When focus and navigator coincide |
| Browse-mode cursor | Solid yellow | Virtual caret moves (`post_browseModeMove`), incl. OCR recognition results and the current sub-part while navigating math on the web |

- Toggle: Settings → Vision → “Enable Highlighting” (tri-state; checking it enables all three sub-options).
- Sub-options: “Highlight system focus”, “Highlight navigator object”, “Highlight browse mode cursor”.
- Incompatible with the legacy “Focus Highlight” add-on (the add-on can disable itself).

Source: `source/visionEnhancementProviders/NVDAHighlighter.py` (contexts `FOCUS`, `NAVIGATOR`, `BROWSEMODE`; styles `DASH_BLUE`, `SOLID_PINK`, `SOLID_BLUE`, `SOLID_YELLOW`).

**Not highlighted by the built-in Visual Highlight:** physical caret position, mouse pointer, foreground window, review cursor as a separate target (it reuses the navigator highlight), and text currently being spoken/read.

## 2. Built-in: Magnifier (detailed)

NVDA includes a full-screen magnifier (Settings → Magnifier, `NVDA+shift+w`) that enlarges the whole screen while following tracked targets. It does not draw persistent highlight rectangles; it zooms/pan the view around the tracked target.

### Commands

| Action | Key | Notes |
|---|---|---|
| Toggle magnifier | `NVDA+shift+w` | Starts/stops; state persists across sessions |
| Increase zoom (starts magnifier if off) | `NVDA+shift+equals` | |
| Decrease zoom | `NVDA+shift+minus` | |
| Cycle color filters | `NVDA+shift+i` | Normal / Grayscale / Inverted |
| Cycle tracking mode | (unassigned) | Assign via Input Gestures dialog |
| Show entire screen overview | `NVDA+shift+l` | Zooms out to 1.0x, monitors mouse, auto zooms back after ~2s stillness |
| Pan left/right/up/down | `NVDA+alt+arrows` | By configured panning step size |
| Pan to edge | `NVDA+shift+alt+arrows` | Jumps to screen edge |
| Move mouse to view | (unassigned) | Moves mouse to centre of magnified view |

### Zoom levels
- Range 1.0 (100%, no magnification) to 50.0 (5000% max). Default 200%.
- Adjustable on the fly with zoom in/out commands.

### Color filters
- Normal (default), Grayscale (reduce eye strain / improve contrast), Inverted (light text on dark / photophobia).

### Tracking targets (each independently toggleable, all enabled by default)
- Follow mouse
- Follow system focus
- Follow review cursor
- Follow navigator object

### Tracking modes
- **Center**: magnified area centred on tracked position; clamps to screen edge.
- **Relative**: magnified area keeps the tracked element's relative position on screen.

### Panning
- Manual pan commands move the magnified view independent of tracking mode.
- Panning step size 1–100% (default 10%) of the visible magnified window; auto-adjusts with zoom level.

### Screen overview
- Temporarily shows the whole screen (zoom 1.0x), useful for presentations/context; auto returns to prior zoom after ~2s of mouse stillness; moving the mouse extends the overview.

### Limitations / notes
- Magnifier follows positions but draws no highlight rectangles (use Visual Highlight for rectangles).
- Mouse and touch input may be inaccurate while the NVDA magnifier is enabled.
- Incompatible/overlapping concerns with Windows Magnifier inverted colours + Screen Curtain.

## 2a. How NVDA's magnifier works (implementation)

NVDA's magnifier is a **wrapper around the Windows Magnification API**, not a custom renderer. It does not draw or rasterise screen content itself; the OS compositor performs the actual magnification.

- Full-screen magnification uses `MagInitialize` / `MagSetFullscreenTransform` (zoom + origin) and `MagSetFullscreenColorEffect` (color filters) from `Magnification.dll`.
- NVDA computes the target coordinates (from focus/caret/review/navigator/mouse) and calls these APIs; the OS magnifies the screen accordingly.
- `MagSetInputTransform` is used (when UIAccess is available) to map mouse/pointer input back to the unmagnified coordinate space, so clicks land correctly.
- Color filters (normal/grayscale/inverted) are applied via `MagSetFullscreenColorEffect` with filter matrices.
- NVDA adds tracking logic (focus manager, mouse hook), panning, zoom steps, screen overview ("spotlight") animation, and recovery/retry logic on top of the API.
- Because it depends on the Windows Magnification API, it conflicts with other magnifiers (e.g. Windows Magnifier) that also hold the full-screen transform, and inherits API limitations (e.g. detection only when a transform call fails).

## 2b. Known problems / limitations of NVDA's built-in magnifier (why some users still use Windows Magnifier)

NVDA's magnifier is relatively new (introduced ~2026.1) and has documented rough edges. Reported issues include:

- **Conflict with Windows Magnifier at 100% zoom**: NVDA detects another magnifier only when its first full-screen transform call fails; at 100% Windows Magnifier does not hold the transform, so NVDA starts and the two compete (issue #21152; fix PR #21153 in progress).
- **Tracking freezes**: focus-manager errors (e.g. UIA `COMError`/`Could not clone range`) can stop position updates until the magnifier is toggled off/on (#20488).
- **Flicker / crash & self-reactivation**: on virtual-buffer errors the magnifier can crash and re-activate several times (seizure risk), sometimes ending disabled (#20860); exception-filtering fix (#20992) in progress.
- **Caret tracking**: focus and caret are treated as one target; caret at end-of-line (e.g. VS Code) may not be followed, jumping to a different position (#20821); separate caret tracking requested (#20360).
- **Mouse/touch input inaccuracy in portable or temporary copies** of NVDA (#21156, documented under portable restrictions).
- **Non-smooth updates**: view jumps instantly instead of animating like Windows Magnifier (#20060).
- **Screen overview**: cannot be ended early; can get stuck if reading the focus fails (#21148, #21111).
- **Browseable messages**: browse-mode cursor not highlighted or followed by the magnifier (#20410).
- **Alt-key pan commands close open menus** (#20951).
- **Fixed zoom increment** (0.5× steps) with no user-configurable step (#19492).
- **No smooth edges** for text/images (#20774), and **no reporting of Windows Magnifier actions** (#15243).
- Detection/conflict and feature gaps mean many low-vision users still rely on Windows Magnifier (or ZoomIt) for reliability and smoothness.

## 4. Possible solutions / approaches for an add-on (replace or enhance the magnifier)

If you want to build an add-on that fixes or enhances magnification, these are the main approaches:

### A. Enhance integration with Windows Magnifier (winMag-style)
- Keep using Windows Magnifier (mature, smooth, reliable) and make NVDA report/track its actions better.
- Add tracking helpers, conflict handling, and extra shortcuts (as `CyrilleB79/winMag` does).
- Pros: low risk, smooth rendering, maintained by OS. Cons: cannot fix OS limitations; depends on Windows version.

### B. Reimplement/patch NVDA's built-in magnifier
- Provide a hardened copy of NVDA's `_magnifier` (exception handling, separate caret tracking, smoother updates, conflict detection via `MagUIClass`).
- Pros: stays in NVDA architecture; fixes known crashes/flicker. Cons: fragile across NVDA versions; still limited by Windows Magnification API.

### C. Fully custom magnifier (screen capture + rendering)
- Capture the screen (Desktop Duplication API / DXGI) and render a magnified view in a topmost window with bilinear/bicubic interpolation and custom tracking.
- Pros: smooth animation, independent of Windows Magnification API, can add reading-text highlighting, color filters, multi-monitor support. Cons: high complexity, GPU/CPU load, input-transform mapping, UIAccess for topmost-above-everything, potential flicker/seizure risk.

### D. Hybrid
- Use Windows Magnification API for base magnification (reliability) plus a custom overlay for smooth animation/highlights.

### Recommendations
- For reliability and low maintenance: Approach A (enhance Windows Magnifier integration).
- For fixing NVDA built-in magnifier bugs: Approach B (hardened reimplementation), contributing fixes upstream where possible.
- For advanced visual features (smooth zoom, reading highlight): Approach C, but start small and profile performance.
- Always handle exceptions in tracking (avoid crashes/flicker), measure delays, and consider UIAccess, multi-monitor, and secure-desktop scenarios.

## 3. Other built-in visual aids

- **Screen Curtain** (`NVDA+control+escape`): blacks out the screen (privacy).
- No built-in “highlight text as it is spoken” (speech tracking) in NVDA core.

## 4. Vision framework extension points (for add-on developers)

Providers can subscribe to events via `vision.visionHandlerExtensionPoints.EventExtensionPoints`:

- `post_focusChange` — focused NVDAObject changed
- `post_foregroundChange` — foreground NVDAObject changed
- `post_caretMove` — physical caret moved
- `post_browseModeMove` — virtual caret moved
- `post_mathNavigation` — math navigation position changed
- `post_reviewMove` — review cursor moved
- `post_mouseMove` — mouse moved
- `post_objectUpdate` — object property changed
- `post_coreCycle` — end of each core cycle

These allow add-ons to highlight additional targets (caret, mouse, foreground, spoken text) that the built-in highlighter does not cover.

## 5. Third-party add-ons

- **Focus Highlight** (nvdajp/focusHighlight): legacy add-on highlighting focus and navigator object with configurable colours/styles; adds a settings panel. Older; incompatible with the built-in highlighter.
- **NVDA Highlighter Plus** (BabbageCom): proof-of-concept improving the built-in highlighter (regular position re-checks to reduce flicker).
- Add-ons can implement custom vision enhancement providers (see `source/visionEnhancementProviders/` and `vision.providerBase.VisionEnhancementProvider`).

## 6. Document “highlighted/marked” text (not screen highlighting)

Separate from screen highlighting, NVDA reports text that is marked/highlighted in documents:
- Document Formatting option for “Highlighting” (speech + braille).
- `highlight-color` is a format field attribute; announced as “highlight”/“hlght”.
- Search highlights announced (e.g. Start menu).

## Enhanced per-object highlighting (feasibility)

Yes — an add-on can implement enhanced highlighting of individual objects with per-type styling (border color/width/style and optional background color). Feasible approach:

- **Provider type**: Create a custom `VisionEnhancementProvider` (like `NVDAHighlighter`) that subscribes to `post_focusChange`, `post_reviewMove`, `post_browseModeMove`, etc.
- **Object classification**: In each handler, inspect the target NVDAObject (e.g. `obj.role`, `obj.controlTypes`, window class) and map it to a configured style profile.
- **Drawing**: Reuse the layered highlight-window pattern (topmost, transparent). Draw outlines with GDI+ pens (color/width/dash). For background fills, use GDI+ brushes; **semi-transparent fills require per-pixel alpha** (via `UpdateLayeredWindow` with an alpha bitmap) because the built-in window uses `SetLayeredWindowAttributes` (color-key + uniform alpha), which does not support per-pixel alpha blending. Solid fills would obscure underlying content.
- **Settings**: Store per-type profiles (e.g. in `config.conf` or a JSON file) and expose a settings panel (custom `SettingsPanel` or auto-generated from `DriverSetting`s). Dynamic/arbitrary types need a custom editor.
- **Scope**: Typically highlight only the current focus/navigator/browse-mode object (as the built-in does) but style it by type. Highlighting *all* objects on screen is possible but expensive and usually unnecessary.
- **Caveats**: Handle overlapping highlights, dirty-rect repaint, multi-monitor, and avoid conflicts with the built-in Visual Highlight (disable one or coordinate).

### Practical recommendation
- Start with **per-focus-type outline styles** (straightforward, matches built-in architecture).
- Add **optional background fill** only after implementing per-pixel alpha rendering (or accept solid fills with a toggle).
- Provide a settings UI for defining profiles by object type (role/control type).

## IP / patent considerations (avoiding patented technology)

When building a magnifier add-on, prefer approaches that rely on **public, documented OS APIs and standard algorithms** rather than reverse-engineering or copying proprietary implementations from commercial magnifiers (e.g. ZoomText, JAWS MAGic, SuperNova).

- **Safe to use**: Windows Magnification API (`Magnification.dll`), standard interpolation (nearest-neighbour, bilinear, bicubic), GDI/Direct2D/DirectX rendering of your own overlays, standard tracking of focus/caret/mouse, color matrices, and OS-provided color filters.
- **Avoid**: decompiling or copying code/behaviour from proprietary magnifiers; reusing patented features such as vendor-specific "smart invert", proprietary font smoothing/enhancement, patented tracking heuristics, or trademarked UI. Implement equivalent functionality independently using documented techniques.
- **Prefer OS-provided functionality** where possible (Windows Magnifier, Windows color filters) and wrap/enhance it rather than reimplementing patented rendering.
- **Document provenance**: note that the add-on uses only public Windows APIs and original code; keep a clean-room implementation; consult legal counsel if unsure about a specific technique.
- **Licensing**: choose an open-source license compatible with NVDA (GPL-2.0-or-later is typical); ensure any third-party libraries (e.g. WinMagnification) have compatible licenses (MIT is compatible).

## Implications for an add-on project (e.g. nvda_visual_tools)

- To highlight focus/navigator/browse-mode cursor, use or extend the built-in Vision Highlighter (no custom drawing needed).
- To highlight caret, mouse, foreground, or text being read, implement a custom vision enhancement provider using the event extension points above (draw your own overlay, like `NVDAHighlighter`/`HighlightWindow`).
- For magnification-style following, reuse the Magnifier tracking concepts.
- Avoid conflicting with the built-in highlighter; disable or coordinate when both are active.

## References

- NVDA User Guide: “Visual Highlight”, “Magnifier”, Vision settings (installed docs `documentation/en/userGuide.html`).
- NVDA Developer Guide: `vision.visionHandlerExtensionPoints.EventExtensionPoints`.
- Source: `source/vision/constants.py`, `source/visionEnhancementProviders/NVDAHighlighter.py`, `source/visionEnhancementProviders/readme.md`.
- Third-party: https://github.com/nvdajp/focusHighlight, https://github.com/BabbageCom/NVDA_HighlighterPlus.
