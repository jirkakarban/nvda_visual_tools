# Assistive reading modes in commercial screen magnifiers — research summary

> **Status:** completed research input. The post-v1 integration decision is now recorded in
> `ASSISTIVE_READING_MODES_DESIGN.md`, with ordered work packages in `IMPLEMENTATION_PLAN.md` M6–M10.
> This document remains the product/patent evidence, not the implementation specification.
> **Research date:** 2026-12-05; **integration design added:** 2026-12-06.
> **Scope:** Windows screen magnifiers with reading support (ZoomText/Fusion, SuperNova, MAGic,
> Windows Magnifier, legacy LunarPlus), plus a short note on adjacent reading tools.
> **Method:** vendor product pages, user guides/training material, and AFB *AccessWorld* reviews,
> checked on 2026-12-05. Statements that come from older material are marked with the version/date.

## 1. Executive summary

Commercial magnifiers solve "reading long text with low vision" with **three distinct patterns**,
often combined with speech:

1. **In-place continuous reading** — the application keeps its layout; the magnifier tracks the
   reading position and highlights words as they are spoken (ZoomText **AppReader**, SuperNova
   **Read from Here**). Editing remains possible.
2. **Reflow reader window** — text is copied into a separate window and re-laid-out for reading
   (large font, chosen colours, limited line length, optional auto-scroll), with optional speech and
   synchronized highlighting (ZoomText **DocReader**, SuperNova **Doc Reader**). This is the
   "continuous text scrolling in a separate window" pattern.
3. **Single-line ticker** — the text is reflowed into one continuously scrolling line (marquee) at a
   fixed screen position, usually without speech (SuperNova **Line View**, ZoomText DocReader
   *Ticker* mode, ZoomText **Live Text View**, legacy LunarPlus **Line View**).

Common properties:

- Speech is an **edition/option** (ZoomText Magnifier vs Magnifier/Reader; SuperNova Magnifier &
  Speech vs Magnifier & Screen Reader; MAGic with/without speech).
- When speech is present, the visual anchor is a **synchronized highlight** — word-level for
  in-place reading, word and/or sentence/line for reader windows.
- Reading modes are **separate from magnification views** (full screen, docked, lens, line strip):
  a reading mode reuses the current zoom/colour settings but changes *what* is displayed.
- Controls are consistently: start/stop, pause/resume, faster/slower, previous/next line or
  paragraph, click-to-read-from-here, and "return focus to the last word" on exit.
- **OCR** is the fallback when text is not exposed to accessibility APIs (scanned PDFs, images).
- Not every commercial magnifier has a reading mode: **MAGic** has speech but no reader window, and
  **Windows Magnifier** has none at all.

## 2. Taxonomy

| Pattern | Definition | Examples |
|---|---|---|
| In-place continuous reading | Reads the focused document/web page in its own layout; view follows the reading position; words highlighted as spoken | ZoomText AppReader; SuperNova Read from Here |
| Reflow reader window | Copies text into a dedicated window; reflows to chosen font/size/colours/line length; continuous scroll; optional speech | ZoomText DocReader; SuperNova Doc Reader |
| Single-line ticker / line view | Reflows text into one scrolling line at a fixed position; marquee-style; minimal screen clutter | SuperNova Line View; ZoomText DocReader Ticker; ZoomText Live Text View; LunarPlus Line View |
| Split "enhanced" reading | One part of the screen shows moving magnified text, another shows the unmagnified layout for context | SuperNova Enhanced Read from Here |
| Spot reading | Reads a clicked/dragged region or the text under the pointer, without starting a full reading session | ZoomText Speak It / spot reading; SuperNova Speak Keys |
| OCR reading | Recognizes text from images/scanned PDFs and feeds it to the reader | SuperNova Scan & Read; ZoomText OCR (2026 update) |
| Reading aids (not full modes) | Ruler/line strip, reading zones, text finder, item lists | ZoomText Line zoom window, Reading Zones, Text Finder; SuperNova Item Finder |

Note the terminology trap: a **"Line" zoom window** (a magnified strip that follows the mouse) is a
*magnification view*, while **Line View** (SuperNova/LunarPlus) is a *reading mode* that reflows the
document into one line. Both exist in the same products.

## 3. Product findings

### 3.1 ZoomText (Vispero; current release 2027, Nov 2026)

Two editions: **Magnifier** and **Magnifier/Reader** (speech). Reading features:

- **AppReader** (hotkey `ALT+SHIFT+A`): continuous reading of documents, e-mail and web pages *in
  place*. Each word is highlighted as it is read; the user can switch on the fly to a high-contrast
  text view for visual reading, spot-read blocks, and keep editing while reading.
- **DocReader** (hotkey `ALT+SHIFT+D`): "reformats a document into a clean reading view at your zoom
  level and reads it." Historically (ZoomText 9, 2006 review) DocReader offered two presentations:
  **Ticker** (a single line) and **Prompter** (wrapped lines), with selectable fonts, colours, word
  highlighting and magnification. Continuous reading is the core behaviour.
- **Live Text View** (added in the March 2025 update): displays a **continuous line of enhanced text
  at the top or bottom of the screen**, showing text near the editing cursor or mouse pointer; can be
  paired with AppReader. The 2026 update adds **OCR** so inaccessible PDFs/images can feed the
  reader.
- **Recorder**: converts text to an audio file for later listening.
- Adjacent reading aids: **Text Finder** (find and highlight/read occurrences), **Reading Zones**
  (up to 10 named screen regions per application), **Speak It** (read clicked/dragged screen areas).

### 3.2 Fusion (Vispero)

ZoomText and JAWS in one product: the same AppReader/DocReader/Live Text/Recorder features plus a
full screen reader. Relevant as evidence that the reading-mode UI is expected to coexist with a
screen reader's own speech and navigation.

### 3.3 SuperNova (Dolphin)

Editions: **Magnifier & Speech** and **Magnifier & Screen Reader** (speech, braille, Dolphin Cursor).

- **Read from Here**: continuous reading from the current focus to the end of the text; speech plus
  **current word and line highlight**. Controls: `NUMPAD PLUS` start, `SPACE` pause/resume,
  `ESC`/`CTRL` stop, speed up/down, `UP`/`DOWN` previous/next line, `SHIFT+P`/`P` previous/next
  paragraph; **middle mouse button** starts "Click and Read from here" at the pointer. On exit the
  focus is placed at the **last spoken word** (useful for proof-reading).
- **Enhanced Read from Here**: splits the screen — a magnified strip shows the spoken text as
  **moving text without line breaks**, while the rest of the screen keeps the unmagnified layout for
  context. Only available while magnification is active.
- **Doc Reader**: "reflows your documents and web pages in a dedicated window made for reading";
  selectable font, colours and line length; press play to speak the text, **highlighting each
  sentence** (vendor materials also describe word and line highlighting). OCR **Scan & Read** can
  open scanned paper, camera images and inaccessible PDFs in Doc Reader, with annotation support.
- **Line View**: smoothly scrolls documents/web pages **across a single line**; configurable font,
  colours, size and scrolling speed; `SPACE` pauses/resumes, arrows fast-forward/rewind.
- Adjacent: 8 magnification views (full screen, four split-screen positions, fixed window, movable
  lens), highlight schemes for mouse/cursor/word/line/focus/Dolphin Cursor, Speak Keys (speak
  character/word/line/control/window), Item Finder.

### 3.4 MAGic (Vispero)

Magnifier with an optional speech edition. Speech reads text under the mouse or typed text and can
read documents/e-mail/web pages, but MAGic does **not** provide AppReader/DocReader-style reading
modes (older compatibility notes state this explicitly). Useful contrast: speech support alone does
not imply a reading mode.

### 3.5 Windows Magnifier (NVDA's built-in reference, 2026.3.1)

No reading mode. It is a full-screen magnifier with zoom, three colour filters, four tracking
sources, two full-screen tracking modes, overview and spotlight. NVDA's built-in magnifier is the
baseline this add-on replaces; it offers no text reflow or read-aloud.

### 3.6 Legacy LunarPlus (Dolphin, reviewed 2006)

Predecessor of SuperNova. Had **Line View** (lines reformatted into one continuously scrolling
marquee line) and **Document Read / Enhanced Document Read** (a magnified reading line at the top of
the screen). In 6.5, Line View had **no speech**; Document Read required stopping reading to change
magnification. These limitations are a useful checklist of what a modern implementation must avoid.

### 3.7 Adjacent, non-magnifier readers

Tools such as Read&Write, ReadSpeaker docReader and DAISY players use the same pattern (reflowed
text, synchronized highlighting, TTS, speed control) without magnification. They confirm the UX
conventions but are out of scope for a magnifier add-on.

## 4. Feature comparison

| Feature | ZoomText | Fusion | SuperNova | MAGic | Win Magnifier | LunarPlus (6.5) |
|---|---|---|---|---|---|---|
| In-place continuous reading | AppReader | AppReader | Read from Here | – | – | Document Read |
| Reflow reader window | DocReader | DocReader | Doc Reader | – | – | Doc Read window |
| Single-line ticker | Ticker / Live Text View | same | Line View | – | – | Line View |
| Speech (edition/option) | Reader edition | yes (JAWS) | Speech/Reader editions | optional | – | Plus edition |
| Word highlight while speaking | yes (AppReader) | yes | yes (Read from Here) | n/a | – | limited |
| Sentence/line highlight | DocReader (word) | yes | Doc Reader (sentence); Read from Here (line) | n/a | – | n/a |
| Click/middle-click to read from here | spot read | yes | yes | – | – | – |
| Reading speed control during reading | yes | yes | yes | n/a | – | buggy in 6.5 |
| Jump by line/paragraph | yes | yes | yes | – | – | – |
| Return focus to last word | – | – | yes | – | – | – |
| OCR for inaccessible text | 2026 update | yes (JAWS OCR) | Scan & Read | – | – | – |
| Audio export | Recorder | Recorder | – | – | – | – |

"–" = not offered; "n/a" = speech/reader not applicable. Vendor wording varies; treat cell details
as indicative, not contractual.

## 5. Common UX patterns and design parameters

### 5.1 Where the text appears

- **In place** (AppReader/Read from Here): no new window; the magnifier follows the reading caret and
  the app keeps its layout. Best for editing and for users who need spatial memory of the page.
- **Separate window** (DocReader/Doc Reader): a dedicated, reflowed reading surface. Best for long
  text, busy layouts, and users who want a stable, uncluttered view.
- **Ticker strip** (Line View/Live Text View): one line at a fixed position (top/bottom/centre). Best
  for "sit back" reading and for keeping the rest of the screen usable.
- **Split** (Enhanced Read from Here): moving magnified text plus unmagnified context.

### 5.2 Reader-window parameters seen in products

| Parameter | Typical options |
|---|---|
| Font family / size | user-selected; size independent of zoom in some products |
| Colours | foreground/background presets and custom; high-contrast schemes |
| Line length / margins | limited measure for comfortable reading; adjustable window width |
| Layout | wrapped lines (Prompter) vs single line (Ticker) |
| Highlight | word, sentence, line, or none; distinct colours for current word vs current line |
| Scrolling | continuous auto-scroll; speed in words/min or pixels/sec; pause/resume; fast-forward/rewind |
| Controls | play/pause, stop, speed, previous/next line/paragraph, start position |
| Start position | current focus, caret, selection, pointer ("read from here") |
| Exit behaviour | return focus to the last spoken word (SuperNova); keep app focus (ZoomText) |
| Persistence | per-user settings; per-application settings (ZoomText Application Settings) |

### 5.3 Accessibility of the reading UI itself

ZoomText 9's DocReader toolbar could not be magnified and its spin-box arrows were too small — a
documented usability failure. A reader window must itself be magnifiable, keyboard-operable, and
screen-reader friendly; controls should not rely on tiny hit targets.

### 5.4 Edge behaviour to define

- Text not exposed by accessibility APIs (canvas, images, some PDFs) → OCR or "not available".
- Dynamic content (live regions, chat, auto-updating pages) → stop, re-read, or follow?
- Selections and multi-column layouts → reading order.
- End of document → stop and announce; do not loop silently.
- Application switch or focus change during reading → pause/stop policy.
- Paused state must keep the highlight on the last word (SuperNova does this explicitly).

## 6. Technical architecture patterns

### 6.1 Text acquisition

| Source | Used by | Trade-offs |
|---|---|---|
| UI Automation / MSAA / IAccessible2 | all commercial readers | correct reading order and word boundaries when the app exposes them; coverage varies by app |
| Application-specific models (Word, PDF, browser DOM) | ZoomText, SuperNova | best fidelity; high maintenance |
| Virtual buffer / off-screen model | screen readers | robust for web; complex to build |
| OCR | SuperNova Scan & Read, ZoomText 2026 OCR | works on any pixels; slower, error-prone, needs image capture |
| Clipboard | some simple readers | destructive to user clipboard; not continuous |

### 6.2 Reflow and rendering

- Extract text with structure (paragraphs, headings, list items) rather than raw lines.
- Re-break lines to the window width at the chosen font size; keep paragraph spacing.
- Render with a large-font-friendly control (e.g., a text view) or draw text directly; avoid
  inheriting the app's tiny fonts.
- Keep the reading surface independent of the magnifier transform (the reader window is already
  large), or let it be magnified like any other window — decide explicitly.

### 6.3 Speech synchronization

- Word-level synchronization requires word boundaries from the text source (textInfo word units) or
  TTS callbacks/marks (SSML `<mark>`); sentence-level is cheaper and adequate for many users.
- Highlight must be driven by the same clock as speech; on pause, freeze the highlight; on speed
  change, re-schedule from the current word.
- Speech should be interruptible and should not fight the screen reader's own announcements.
- Reading speed and voice are user settings; per-context voices are a common refinement.

### 6.4 Auto-scroll

- Timer-driven advance (e.g., 20–60 ms ticks) with speed in words/min or pixels/sec.
- Smooth pixel scrolling vs line stepping; products differ (SuperNova Line View is explicitly
  smooth).
- Pause on user input (key/mouse) is common; explicit pause/resume keys are universal.
- Keep the current word/line within a "comfort zone" of the window rather than always at the top.

### 6.5 Window technology

- Reader window: ordinary top-level window with its own controls; must not steal focus from the
  document unless the user asks.
- Ticker strip: a layered, click-through window (like a highlight overlay) so it does not intercept
  input.
- In-place highlight: an overlay synchronized with the caret/word rectangle (this add-on already has
  the overlay machinery).

## 7. Relevance to NVDA Visual Tools

### 7.1 What NVDA already provides

- **Say All** and review commands: continuous speech with caret movement and (with the highlighter)
  visual feedback; no reflowed window.
- **Speech Viewer**: a separate window showing spoken text — precedent for a non-modal text window,
  but it shows *speech*, not a reflowed document.
- **textInfos** (`UNIT_WORD`, `UNIT_LINE`, `UNIT_PARAGRAPH`), `api.getFocusObject`,
  `api.getReviewPosition`, `api.getCaretPosition`: public building blocks for text extraction and
  word boundaries.
- **speech.speak** with index callbacks: public API for synchronized highlighting.
- **Vision provider + overlay window** (already in this add-on): rendering highlights and strips.
- **Braille**: optional synchronized output, if ever desired.

### 7.2 Project constraints that shape a reading mode

- **Public APIs only** (D1): no private `_magnifier`/speech internals; `textInfos`/`speech`/`vision`
  are public.
- **No screen capture / OCR without a new security review**: the current guardrails forbid storing or
  sending screen content, and OCR implies capturing pixels. An OCR path would need an explicit
  privacy/security amendment; a text-API-only reader does not.
- **No content logging**: the log-privacy audit must be extended to any reading feature (never log
  document text).
- **Low maintenance**: app-specific extraction (Word/PDF models) is expensive; a generic
  textInfos-based reader is more maintainable but has uneven coverage.
- **Localization**: all UI strings English + Czech; the reader must handle Czech word boundaries and
  fonts.
- **Existing scope**: v1 is full-screen magnification only (D2); a reading mode is a post-1.0
  feature.

### 7.3 Candidate scopes

| Option | Description | Value | Effort | Risk |
|---|---|---|---|---|
| **A. Read from here (in place)** | Continuous speech from the caret/review position with word highlight via the existing overlay; pause/resume/speed; return focus to last word | High — closest to AppReader/Read from Here | Medium | Speech/highlight sync; app coverage |
| **B. Reflow reader window** | Separate window showing reflowed text (font/colours/line length), auto-scroll, optional speech + sentence/word highlight | High — the "separate window" the user asked about | Medium–high | Text extraction quality; window accessibility; dynamic content |
| **C. Ticker / Line View strip** | One-line click-through strip with smooth scroll; pause/arrows; no speech | Medium — simple, distinctive | Low–medium | Readability at high zoom; positioning |
| **D. OCR reading** | Capture and recognize inaccessible text into B | High for scanned PDFs/images | High | Privacy/security review; performance; accuracy |

A sensible sequence is **A → C → B**, deferring D until the security posture is revisited. A and C
reuse the overlay and textInfos; B adds the reflow/window surface.

### 7.4 Open questions

1. Speech ownership: use NVDA's own speech (consistent voices/braille) or an add-on TTS? NVDA speech
   is strongly preferred for consistency and maintenance.
2. Highlight granularity: word-only (cheap, proven) vs word+line (more context, more drawing).
3. In-place vs window default: which is the primary workflow for the target users?
4. Text extraction coverage: which apps must work at 1.0 (Notepad, Word, Chrome/Edge, PDF readers)?
5. Reader-window accessibility: NVDA must be able to read the reader window's own controls.
6. Focus policy: keep document focus while reading, or move focus to the reader window?
7. Persistence: per-user only, or per-application profiles?
8. Privacy: confirm that text extracted for reading stays in memory, is never logged, and is never
   sent anywhere; add a log-audit scenario for the reading feature.

**Resolution (2026-12-06):** the integration design chooses NVDA speech, word highlighting with a
chunk-level fallback, A→C→B delivery, generic textInfos extraction, A/C source focus and a normal B
reader window, profile-aware preferences with no persisted session, and memory-only text with extended
log audits. Remaining API/synth/renderer questions are explicit M6 compatibility probes rather than
unresolved product direction; see `ASSISTIVE_READING_MODES_DESIGN.md`.

## 8. Public-API feasibility (NVDA 2026.3.1)

Verified against the installed 2026.3.1 library. "Public" follows this project's definition: a
non-underscore NVDA module/attribute that add-ons may import (the same standard already used for
`windowUtils`, `winGDI`, `vision.providerBase`). No `_magnifier`, `_speech`, or other private
module is required for any of the reading features below.

### 8.1 Verified building blocks

| Area | Public API (2026.3.1) |
|---|---|
| Objects / positions | `api.getFocusObject`, `getCaretObject`, `getCaretPosition`, `getReviewPosition`, `setReviewPosition`, `getMouseObject`, `getDesktopObject`, `setFocusObject` |
| Text access | `NVDAObject.makeTextInfo`, `textInfos.POSITION_*`, `TextInfo.move/copy/collapse/expand/compareEndPoints/text`, `bookmark`, `moveToCodepointOffset`, `boundingRects`, `updateCaret`, `updateSelection` |
| Text units | `UNIT_CHARACTER`, `UNIT_WORD`, `UNIT_SENTENCE`, `UNIT_LINE`, `UNIT_PARAGRAPH`, `UNIT_READINGCHUNK`, `UNIT_PAGE`, `UNIT_STORY`, `UNIT_TABLE` |
| Structure | `TextInfo.getTextWithFields`, `getTextInChunks`, `textInfos.ControlField` (headings, links, lists, tables) |
| Point / mouse | `api.getMouseObject`, `NVDAObject.objectFromPoint`, `makeTextInfo(locationHelper.Point(x, y))` (same path NVDA's own mouse tracking uses) |
| Speech | `speech.speak(sequence, symbolLevel, priority)`, `speech.speakSsml(ssml, markCallback=...)`, `speech.cancelSpeech`, `speech.pauseSpeech(switch)`, `speech.speakTextInfo`, `speech.priorities` |
| Speech commands | `speech.commands.IndexCommand`, `CallbackCommand`, `RateCommand`, `LangChangeCommand`, `BreakCommand`, `CharacterModeCommand`, ... |
| Speech events | `speech.extensions.pre_speech`, `speechCanceled`, `post_speechPaused`; `synthDriverHandler.synthChanged`, `synthDoneSpeaking` |
| Rendering | `windowUtils.CustomWindow`, `winGDI`, `winUser` (overlay/strip, already used), `wx` (windows, text controls, timers, clipboard) |
| Magnification | Windows Magnification API via `winBindings.magnification` (already used) |
| Settings | `config.conf`, `config.conf.spec`, profiles; `ui.message` for announcements |
| OCR (policy-sensitive) | `contentRecog.uwpOcr`, `contentRecog.recogUi`; Windows `Windows.Media.Ocr` |

### 8.2 Feature verdicts

| Feature (from §2–§3) | Public-API path | Verdict |
|---|---|---|
| In-place continuous reading (AppReader / Read from Here) | `api.getReviewPosition`/`getCaretPosition` + `TextInfo.move` + `speech.speak`/`speakSsml` + `boundingRects` overlay | **Yes** |
| Reflow reader window (DocReader / Doc Reader) | textInfos + `getTextWithFields` + `wx` window/text control + `wx.Timer` + speech | **Yes** (structure fidelity varies by app) |
| Single-line ticker / Line View | textInfos + layered click-through `CustomWindow` + GDI+ + timer | **Yes** |
| Split "enhanced" reading | combination of the reader window/strip and unmagnified context | **Yes** |
| Word/sentence/line highlight during speech | `speech.speak` with `CallbackCommand` (preferred; already main-thread), or `speakSsml(markCallback=...)`; `TextInfo.boundingRects`; in-window styling | **Yes** (defer heavy callback work) |
| Pause / resume / stop / speed | `speech.pauseSpeech(True/False)`, `speech.cancelSpeech`, `RateCommand` + restart | **Yes** (synth-dependent) |
| Click/middle-click read-from-here, return to last word | `api.getMouseObject`/`objectFromPoint`/`makeTextInfo(Point)`; `TextInfo.updateCaret`/`api.setFocusObject`/`NVDAObject.setFocus` | **Yes** |
| Spot reading (Speak It) | mouse object + point textInfo + `speech.speakTextInfo` | **Yes** |
| Text finder, reading zones | textInfos search + overlay; Magnification API panning | **Yes** |
| OCR reading (Scan & Read) | `contentRecog.uwpOcr` / Windows.Media.Ocr (public) | **Technically yes, policy no** — requires screen capture, which the security guardrails forbid without a new review |
| Audio export (Recorder) | no public NVDA speech-recording API; SAPI-to-WAV possible | **No (NVDA API)**; SAPI path gives a different voice; loopback capture is content capture |
| App-specific document models (Word/PDF) | Word COM/PDF libraries (not NVDA APIs) | Not needed; heavy maintenance/security surface |

### 8.3 Caveats

- `CallbackCommand.run` executes on **NVDA's main thread** in 2026.3.1; it must return quickly, so defer
  heavy rectangle/source work with `core.callLater(0)`. Do not assume every speech-related extension has
  the same threading contract; verify it separately. The integration design uses CallbackCommand only.
- Callback support varies by synthesizer. Whole-chunk highlighting requires a reliable end
  `CallbackCommand` or session-associated `synthDoneSpeaking` notification; without one, disable
  automatic continuous reading rather than inventing timed highlights. `off`, `beeps`, `onDemand`, and
  the silence synth require an explicit availability policy (covered in design v0.3).
- `speech.pauseSpeech` delegates to the synth's `pause()`; some synths may not pause mid-utterance.
- Changing rate mid-sentence requires cancel + re-speak from the current word (all products accept
  this restart).
- `TextInfo.text` length is not guaranteed to equal the underlying range length. Map Python codepoint
  offsets within a retained bounded range using `moveToCodepointOffset`, not `UNIT_CHARACTER` arithmetic.
- Text quality is limited by the application's accessibility exposure. Canvas/custom-drawn text and
  unexposed PDFs need OCR; no public API can read painted pixels without capturing them.
- `getTextWithFields` structure (headings, lists, tables) is app-dependent; plan for graceful
  degradation to plain paragraphs.
- Focus return is best-effort: `updateCaret()` in editable text, `setFocus()` otherwise.

**Conclusion:** options A (in-place reading), C (ticker), and B (reader window) are implementable
entirely with public NVDA/Windows APIs; option D (OCR) is technically public but excluded by the
project's privacy/security policy; audio export has no public NVDA API.

## 9. Patent / IP considerations

> **Not legal advice.** This is a risk scan based on public patent databases (Google Patents,
> 2026-12-05), not a freedom-to-operate opinion. Patent status, claims, and territorial coverage
> change; a formal FTO review by a patent attorney is recommended before any commercial release.
> Patents are territorial: US software patents are the main exposure; in the EU, software "as such"
> is not patentable but technical effects can be. The NVDA Add-on Store distributes worldwide.

### 9.1 Risk map for the planned reading features

| Technique | Example patents / applications | Risk | Guidance |
|---|---|---|---|
| Generic word/sentence highlighting synchronized to TTS | Very old prior art: WO1999066493A1 (1999, character/bitmap highlighting), US6199042 (2001, reading machine), EP1205898A2 (2002, word highlight during narration); CA2417146C (multi-modal renderer with automatic scrolling + word-to-word highlighting, cited as prior art) | **Low** — the concept is decades old and the broad patents have expired | Implement with platform primitives (NVDA speech callback commands); do not invent or claim a novel alignment algorithm |
| Reflow text in a separate reading window | Long-established (word processors, Xerox PARC reflow readers, 1970s–80s) | **Low** | Conventional window + text layout; avoid patented decorative/UI signatures |
| Single-line scrolling ticker / Line View | Ticker displays date to the 19th century; LED marquees and scrolling text are ubiquitous | **Low** | Generic marquee; no novel motion/optics claims |
| Screen magnification with focus/caret tracking | Generic magnification predates the 1990s; OS Magnification API is public; e.g., GB2422082A (2005, text/non-text scaling), US9804727B2 (multi-display content) | **Low** for the existing approach | Keep using the OS API; avoid novel multi-display/zoom-region methods |
| RSVP / one-word-at-a-time at a fixed point, "optimal recognition point" letter emphasis | Spritz family, e.g., US9552596B2 ("Tracking content through serial presentation", Spritz Holding; status: expired – fee related) and related applications US2014/0016867, US2014/0189595; US8903174B2, US9483109B2 | **High** — distinctive, actively marketed, partially patented family | **Avoid RSVP/ORP entirely.** Use continuous scrolling/reflow instead |
| Colour-gradient text lines to guide the eye | BeeLine Reader, US2015/0234788A1 ("Indicators of Text Continuity"; vendor states foreign patents issued and more pending) | **High** | **Avoid gradient/colour-fade line guidance.** Plain highlight or ruler only |
| Screen-highlight ↔ voice-over synchronization via generated accessibility frames for text containers with links | US11803353B2 (PayPal, priority 2020, active to ~2041): computes per-line frames, converts them into a polygon "accessibility frame", replaces old frames | **Medium** — the claims target accessibility-frame generation for multi-line text with hyperlinks | Do not generate polygon accessibility frames; our overlay draws highlight rectangles from public `boundingRects` and does not modify app accessibility trees |
| Read-along synchronization with pre-generated speech marks for documents/media, including OCR'd images | US11537781B1 (Lumos Information Services, 2022, active to ~2041): speech marks, coordinate mapping, highlight by elapsed time, page auto-advance | **Medium** — claims a full read-along pipeline (speech marks + coordinates + resizing) | Avoid building a media read-along/speech-mark pipeline; in-place TTS highlight is a different mechanism |
| E-reader audio/highlight synchronization | US11657725B2 (e-reader with audio and highlighting synchronization) | **Medium** | Avoid e-book/audio sync features; out of scope |
| OCR preprocessing/recognition algorithms | Large historical patent estates (Xerox, Caere, Nuance, etc.) | **High** if implemented | Do not implement OCR; if ever needed, call the OS/NVDA OCR API and revisit policy |
| Eye-tracking / gaze-contingent reading aids | Active patent area | **High** | Out of scope |
| Cross-device reading-position/highlight sync | Active patent area (cloud sync, companion apps) | **Medium** | Out of scope; keep settings local |

### 9.2 Techniques that are safe by prior art

These are long-published, generic interactions; implementing them independently is low risk:

- Word/sentence/line highlight driven by the synthesizer's own index or SSML mark callbacks.
- Reflowed text in a window with font, size, colour, line-length and margin settings.
- Continuous auto-scroll with pause/resume and speed control.
- Single-line scrolling strip (ticker/marquee).
- Start/stop, previous/next line or paragraph, read-from-cursor/pointer.
- Returning focus/caret to the last spoken word.
- Full-screen magnification via the Windows Magnification API.
- Highlight overlays drawn from accessibility bounding rectangles.

### 9.3 Design rules to stay clear of patent risk

1. **Use platform primitives, not novel algorithms.** NVDA's `speech` index/mark callbacks and
   `textInfos` boundaries are generic; do not implement forced alignment or custom
   grapheme-to-phoneme timing.
2. **Avoid the patented UX signatures:** RSVP/ORP, colour-gradient line guidance, polygon
   accessibility frames, media speech-mark pipelines, cross-device sync, eye tracking.
3. **Keep the interaction conventional.** Play/pause, speed, line/paragraph jumps, read-from-here —
   all long-established.
4. **Independent implementation.** Do not copy vendor code, assets, strings, or distinctive visual
   designs; document the provenance of techniques in this file.
5. **Prefer the oldest, most generic form** of a feature when two designs are equally usable.
6. **No OCR** (also excluded by the security policy until reviewed).
7. **Record prior art.** This public document and the public repository help establish prior art
   for the generic techniques (defensive publication).
8. **Do an FTO search before implementing a distinctive UI** and re-check before store submission;
   monitor expiry (20 years from filing) and reassignments.

### 9.4 Licensing note

The project is distributed under GPL-2.0-or-later. GPLv2 contains no express patent grant (GPLv3
does); "or later" allows distributing under GPLv3 terms, which include a contributor patent grant.
That protects against contributors' patents, **not** against third-party patents. If the add-on is
ever commercialised or bundled with hardware, obtain legal review.

## 10. References

Accessed 2026-12-05.

- Vispero, *ZoomText — screen magnification* (product page; editions, AppReader/DocReader/Recorder):
  https://vispero.com/zoomtext-screen-magnifier-software/
- Vispero/Freedom Scientific, *ZoomText User Guide* (AppReader/DocReader, Live Text View):
  https://support.freedomscientific.com/content/documents/manuals/ZoomText/ZoomText_User_Guide_English_US.pdf
- ZoomText hotkeys (AppReader `ALT+SHIFT+A`, DocReader `ALT+SHIFT+D`):
  https://zoomtext.zendesk.com/hc/en-us/articles/201574423-Hotkeys
- New England Low Vision, *How to Use ZoomText AppReader and Live Text* (Live Text View, OCR):
  https://nelowvision.com/how-to-use-zoomtext-appreader-and-live-text-for-work-and-study-success/
- SAST, *ZoomText — Live Text View (new feature in 2025)*:
  https://sastltd.zohodesk.eu/portal/en/kb/articles/zoomtext-live-text-view
- Dolphin, *SuperNova Magnifier & Speech — Features* (Line View, Doc Reader, Read from Here, OCR):
  https://yourdolphin.com/product/features?id=2&pid=2
- Dolphin Learning, *Speak Keys and Read From Here* (controls, Enhanced Read from Here, alternative
  reading modes): https://learn.yourdolphin.com/supernova-magnifier-speech?lesson=speak-keys-and-read-from-here
- Dolphin, *SuperNova Magnifier & Screen Reader — Features*:
  https://yourdolphin.com/product/features?id=4&pid=4
- AFB *AccessWorld*, *Focus on Screen Magnification, Part 1: ZoomText 9.0 and LunarPlus 6.5*
  (DocReader Ticker/Prompter, LunarPlus Line View/Document Read):
  https://afb.org/aw/7/2/14524
- AFB *AccessWorld*, *Enlarging the View: ZoomText and MAGic, Part 2*:
  https://afb.org/aw/4/5/14820
- Vispero, *MAGic* product/support pages (speech without a reader window):
  https://support.freedomscientific.com/Products/LowVision/MAGic
- NVDA 2026.3.1 User Guide, Magnifier section (no reading mode):
  https://download.nvaccess.org/documentation/userGuide.html

### Patents and applications (risk scan)

- Spritz RSVP family, e.g. US9552596B2 (Spritz Holding; status: expired – fee related):
  https://patents.google.com/patent/US9552596B2/en
- Spritz applications: US2014/0016867, US2014/0189595 (RSVP display).
- BeeLine Reader, US2015/0234788A1 (colour-gradient text continuity):
  https://patents.google.com/patent/US20150234788A1/en
- PayPal, US11803353B2 (screen focus area / voice-over synchronization; active to ~2041):
  https://patents.google.com/patent/US11803353B2/en
- Lumos Information Services, US11537781B1 (read-along sync with speech marks; active to ~2041):
  https://patents.google.com/patent/US11537781B1/en
- E-reader audio/highlight synchronization, US11657725B2.
- Older prior art: WO1999066493A1 (1999), US6199042 (2001), EP1205898A2 (2002),
  CA2417146C (multi-modal renderer with auto-scroll and word highlighting).
- Magnification examples: GB2422082A (2005), US9804727B2 (multi-display content).

## Appendix A — observed key bindings

| Function | ZoomText | SuperNova |
|---|---|---|
| Start in-place reader | `ALT+SHIFT+A` (AppReader) | `NUMPAD PLUS` (Read from Here) |
| Reader window | `ALT+SHIFT+D` (DocReader) | `CAPS+NUMPAD PLUS` (Doc Reader) |
| Pause / resume | reader control | `SPACE` |
| Stop | reader control | `ESC` or `CTRL` |
| Faster / slower | reader control | `CTRL+SHIFT+=` / `CTRL+SHIFT+-` |
| Previous / next line | reader control | `UP` / `DOWN` |
| Previous / next paragraph | reader control | `SHIFT+P` / `P` |
| Read from pointer | spot read | middle mouse button |
| Line View / ticker | Ticker / Live Text View | Line View (magnifier control) |
