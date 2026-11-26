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

## 2. Built-in: Magnifier

NVDA's full-screen magnifier can track and follow several positions (Settings → Magnifier, or `NVDA+shift+w`):

- Mouse pointer
- System focus
- Review cursor
- Navigator object

Tracking modes: Center (keep tracked element centred) and Relative (keep relative screen position). Zoom 1.0–50.0x, colour filters, panning step size.

Note: The magnifier follows positions but does not draw persistent highlight rectangles; it zooms the screen around the tracked target.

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
