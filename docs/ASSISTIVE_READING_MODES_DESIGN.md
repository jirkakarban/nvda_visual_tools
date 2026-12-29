# Assistive reading modes — integration design (v0.4, post-M6 compatibility update)

> **Status:** implemented for M7–M9 (Read from Here, Ticker, Document Reader) on
> `feature/assistive_reading`; M10 automated hardening/verification is recorded in
> `M10_RELEASE_REPORT.md`, while the manual environment matrix and Add-on Store release remain
> pending. Task-level work is in `IMPLEMENTATION_PLAN.md` M6–M10; executed evidence is in
> `M6_READING_REPORT.md`, `M7_READING_REPORT.md`, `M8_TICKER_REPORT.md`, and `M9_READER_REPORT.md`.
> **Basis:** `ASSISTIVE_READING_MODE_RESEARCH.md` options **A → C → B**, NVDA 2026.3.2 public APIs
> (automated re-verification on NVDA 2026.3.3), `DESIGN.md` D1–D7 and §17. No OCR, audio export,
> private NVDA imports, or patented UX signatures.
> **Date:** 2026-12-12; **v0.2:** corrected after API/lifecycle feasibility review.
> **v0.3:** magnifier and reading share one **Visual Tools** settings category.
> **v0.4:** M6 findings incorporated (profile identity, zero-height rectangles, password-capability
> gap, speech callback/thread behavior, wx reader control choice and shared renderer evidence).
> **v0.4 post-implementation note:** the pre-release shortcut audit changed the default reading
> gestures to H/B/V/Enter/X (see §3.1 and `SHORTCUT_AUDIT.md`), and full-screen Ticker/Document
> Reader variants were added before release (§7.2–§7.3).

## 1. Product decisions

| ID | Decision | Consequence |
|---|---|---|
| R1 | Implement **A (Read from Here) → C (Ticker) → B (Document Reader)** | Each milestone is independently testable; shared infrastructure lands with A and M10 is the combined release gate |
| R2 | One reading session, exactly one active view | A, C, and B never run simultaneously; switching preserves the logical reading position |
| R3 | Reading is independent of magnification and object highlighting | Users can run reading with either, both, or neither existing feature; no built-in feature is replaced |
| R4 | Reading is session-only | Never auto-start after NVDA restart, profile switch, add-on reload, or secure-desktop exit; only preferences persist |
| R5 | Use `textInfos` and NVDA speech, not app-specific document models | Generic coverage and bounded maintenance; inaccessible pixels are reported as unavailable rather than sent to OCR |
| R6 | Direct, NVDA-modified gestures for each mode | No global plain keys, no Alt-based defaults, no application-specific shortcut interception; every command is remappable |
| R7 | A and C do not take focus; B is a normal accessible window | Source editing/navigation remains possible in A/C; B can be explored with normal NVDA and keyboard commands |
| R8 | Source mutation is opt-in | Virtual reading is the default; caret following and return-to-source are explicit settings, never a side effect of B/C extraction |
| R9 | Platform synchronization only | Use `speech.speak` + `CallbackCommand` and `textInfos`; no direct `IndexCommand`, SSML pipeline, forced alignment, RSVP/ORP, gradient guides, accessibility-frame generation, or media speech-mark pipeline |
| R10 | Speech availability is explicit | A requires Talk, an output-capable synth and usable callbacks; off/beeps/on-demand/silence/already-paused speech refuses A without changing global state. B falls back to a static manual reader; C is unaffected |
| R11 | Source positions are range-based | Retain bounded live `TextInfo` endpoints and use `moveToCodepointOffset` only within those ranges; never treat Python offsets as `UNIT_CHARACTER` offsets |

Reading modes do **not** replace or rebind NVDA Say All. Say All remains available for users who
prefer NVDA's native behavior.

## 2. User experience

### 2.1 The three views

| Research option | User-facing name | Presentation | Speech | Focus policy |
|---|---|---|---|---|
| **A** | **Read from Here** | Original application layout; current word or sentence outlined in place; magnifier can follow the reading rectangle | Required | Application keeps focus |
| **C** | **Ticker** | One reflowed, horizontally scrolling line in a fixed, click-through strip | No in the initial version | Application keeps focus; the strip never activates |
| **B** | **Document Reader** | Ordinary resizable reflow window. With speech: word/line styling and auto-scroll. Without speech: static manual reading and explicit navigation only | Optional, default on; manual fallback | Reader takes focus on open; closing returns focus to the source when safe |

B uses a standard framed window, not a topmost transparent overlay. C is deliberately limited to a
single non-interactive strip; it has no buttons, icons, links, dialog appearance, or application title.

### 2.2 Starting a session

The start position is resolved on NVDA's main thread in this order:

1. A non-collapsed selection exposed through `POSITION_SELECTION`; reading stops at its end.
2. `api.getCaretPosition()` when it yields usable text.
3. `api.getReviewPosition()` only after validating that its object belongs to the current focus/caret or
   foreground document context. A non-null but stale/unrelated review position is not a valid fallback.
4. Otherwise announce "No readable text is available at the current position." and remain stopped.

Password/protected text is refused before extraction, even when a `TextInfo` exposes it. Check the
source object's public password/protected capability (for example `isPassword` where provided) and
announce the same generic unavailable message; never speak, display, snapshot, or log that content.
M6 verifies the capability on supported edit controls.

Read-from-pointer, reading zones, and OCR are not initial commands. A failed start must not cancel
current speech, change the application caret/review, suppress a built-in feature, or leave an empty
reading window. A static standard NVDA error dialog may temporarily take/return focus when speech is
unavailable; it contains no document/application content.

A uses live source ranges incrementally. C and B use a bounded, memory-only snapshot with retained
source endpoints and range mappings so a later switch or explicit return can find the original position.
Text is never copied to the clipboard.

When a C/B snapshot reaches its character cap, stop at the retained endpoint and offer a separate
**Continue after snapshot** command. That command creates a new source generation starting at the
retained endpoint; it does not rely on the unchanged application caret and therefore cannot accidentally
restart at the original position. The operation is non-mutating, transactional, and unavailable if the
endpoint is stale. A has no whole-document snapshot cap.

### 2.3 Activation, switching, pause, and stop

- A mode gesture starts that mode when no session is active.
- The same mode gesture stops that mode, including when paused.
- A different mode gesture switches views from the current logical position; it does not restart the
  document. Use the current speech word/acknowledged chunk for speech-enabled A/B, the current visual
  word for C, and the explicit reader caret/current paragraph for manual B.
- Switching is transactional: prepare the new view hidden, then commit the switch. If preparation or
  source-range mapping fails, keep the old session paused at the same position and announce a static
  localized error. Switching manual B to A also requires usable speech; otherwise B stays open unchanged.
  Switching speech-enabled B to manual mode due to a speech-mode change preserves the last acknowledged
  range and requires explicit Play before speech can resume.
- Pause freezes speech highlighting or ticker scrolling and retains the current position. Resume
  continues from that position, not from the original start.
- End of selection/document stops normally and announces completion once; there is no silent loop.
- Stop discards extracted text, overlays, callbacks, timers, and source references. Preferences remain.
  Stop/switch cancels speech only when the session still owns the active reading utterance; tearing
  down a visually paused session after external speech must not cancel that external announcement.

### 2.4 Source caret and focus behavior

A supports two source modes:

- **Virtual (default):** a private `TextInfo` copy advances; application caret and NVDA review cursor
  are unchanged. The source adapter uses a non-mutating public scroll-into-view capability when one
  exists. If the next range has no visible rectangle, speech can continue but visual tracking reports
  its limitation once instead of synthesizing input.
- **Follow source caret (opt-in):** call `TextInfo.updateCaret()` at chunk boundaries to obtain normal
  application scrolling. This follows NVDA Say All conventions but can generate application caret
  events; M6 must verify that these events do not fight reading speech. If a source emits competing
  caret speech, disable follow for that session and return to virtual mode rather than repeatedly
  pausing/restarting.

B and C never move the source caret while reading. A separate **Return to the reading position when
stopping** setting, default off, can best-effort update the original caret or review position after
a normal user stop. It never runs after an error, secure-desktop suspension, source invalidation, or foreground
change to another application. B's ordinary focus restoration is independent of this setting.

## 3. Keyboard commands

### 3.1 Defaults (collision-audited 2026-12-26)

| Gesture | Input Gestures command | Behavior |
|---|---|---|
| `NVDA+control+shift+h` | Start/switch to Read from Here, or stop it | Direct activation/toggle for A (H = Here) |
| `NVDA+control+shift+b` | Start/switch to Ticker, or stop it | Direct activation/toggle for C (B = Bar / Běžící řádek) |
| `NVDA+control+shift+v` | Start/switch to Document Reader, or stop it | Direct activation/toggle for B (V = Viewer) |
| `NVDA+control+shift+enter` | Pause or resume reading | A/B pause speech; C pauses scrolling (transport Enter) |
| `NVDA+control+shift+x` | Stop reading | Stops whichever mode is active (X = stop/cancel) |

These are **NVDA gestures**, not application hotkeys: NVDA consumes the complete chord in its normal
script dispatch. `control+shift` avoids the add-on's existing magnifier assignments and avoids Alt,
which can close menus (DESIGN §5.9, #20951). No arrow, zoom, Say All, OCR, review-cursor, or numpad
binding is reused. Desktop and laptop layouts share the same `kb:` identifiers; NVDA's configured
NVDA key supplies Insert/CapsLock behavior.

A read-only literal-gesture audit on 2026-12-06 originally found `NVDA+control+shift+r/t/d/space/x`
unassigned in official NVDA 2026.1, 2026.2, 2026.3.1, and 2026.3.2 sources (global commands, built-in
app/object modules, locale `gestures.ini`); R/T/D was chosen for mnemonic value and to avoid legacy
NVDA Remote's `NVDA+control+shift+c` Push Clipboard convention. That audit and the M6-T6 runtime check
covered stock core only and ran without third-party add-ons installed. The broader 2026-12-26 audit
(`docs/SHORTCUT_AUDIT.md`) found exact default collisions with NAO (R), nvda-translate /
LocalTranslateAccess (T), ApplicationDictionary (D), and Enhanced Object Navigation (Space), plus
Windows-level interception risks (AMD ReLive Ctrl+Shift+R confirmed; Teams call/sharing chords reported
OS-registered). Before 1.0 the defaults were therefore changed to the collision-audited
H/B/V/Enter/X set above. It avoids the documented AMD ReLive and Teams global chords and popular add-on
defaults while keeping direct NVDA+control+shift chords; residual rare third-party overlap and
global-hook caveats are recorded in `docs/SHORTCUT_AUDIT.md` §7 and §9. Teams and other application
hooks can consume a chord before NVDA dispatch, so even a core-free add-on gesture is not a guarantee
against external interception; discoverability and remapping remain mandatory.

M6-T6 reconfirmed the original identifiers against the pinned NVDA `globalCommands` map and this
add-on, and manually verified Input Help, Input Gestures remapping, desktop/laptop NVDA keys, open
menus, and representative applications; the post-audit H/B/V/Enter/X identifiers are checked by release
tests and still require the same manual Input Gestures/third-party walkthrough before release.
Never shadow a built-in command deliberately. Collisions with arbitrary third-party add-ons or system
hooks cannot be globally proven, so discoverability and remapping are mandatory.

Direct chords are intentional. NVDA's public `kb:` script model binds one chord (with optional
layout-specific bindings); it has no general native `prefix, second-key` layer syntax. A custom dynamic
layer would add timeout, cancellation, Input Help, focus-loss, cleanup, and accidental application-key
capture risks for no necessary benefit. Do not add one for these modes. Relevant public convention:
NVDA Developer Guide, “Scripts and Gesture Bindings”; NVDA issue #3687 tracks the separate native-layer
feature request.

### 3.2 Commands intentionally without default gestures

Previous/next sentence or paragraph, faster/slower, follow reading with the magnifier, and return to
reading position are registered scripts with translatable descriptions but **no default chord**.
Users can assign them in NVDA → Preferences → Input Gestures → Visual Tools. B also exposes labelled
buttons for these operations. This keeps the global keyboard surface small rather than consuming a
large family of application-adjacent shortcuts.

Existing NVDA speech commands are preserved: `shift` remains synthesizer pause/resume and `control`
remains stop speech. They are not rebound by this add-on. M6/M7 must synchronize A/B's logical state
and frozen highlight through public speech state/`post_speechPaused` notifications; native speech
cancellation must never leave the controller advancing as though speech were still playing. `control`
need not destroy the reading session—`NVDA+control+shift+x` does that—but its resulting paused/stopped
state must be explicit and recoverable. C is visual-only and is unaffected by those speech keys.

Only B captures ordinary window keys while its own window or controls have focus: Escape closes that
reader window, Space activates the focused button, and standard text-navigation keys behave normally. A and
C never globally capture Space, Escape, arrows, letter keys, or mouse buttons.

## 4. Architecture and ownership

```text
globalPlugins/nvdaVisualTools/
├── __init__.py                 # lifecycle and statically declared reading scripts
├── coordinator.py              # owns reading lifecycle and built-in suppression leases
├── readingSettingsPanel.py     # Reading section in the Visual Tools category; preferences/diagnostics
├── renderService.py            # one add-on GDI+/native-window owner; shared by object/reading views
├── highlightWindow.py          # existing object-outline presentation
├── magnifier/
│   └── focusManager.py         # temporary external reading-target lease
└── reading/
    ├── controller.py           # session state machine, activation/switch/stop, stale-callback gate
    ├── model.py                # in-memory segments, positions, source mapping; no UI or logging
    ├── source.py               # public textInfos acquisition, bounded loading, visibility capability
    ├── speech.py               # NVDA speech queue, callbacks, pause/rate, external-speech arbitration
    ├── settings.py             # schema, defaults, validation, migration
    ├── inPlace.py              # A presenter and source rectangles
    ├── ticker.py               # C presenter and visual clock
    ├── readerWindow.py         # B wx window, styling, auto-scroll, controls
    └── readingOverlay.py       # A/C native presentation through renderService
```

The GlobalPlugin delegates reading scripts to `coordinator.reading`. The Coordinator stops reading
before restoring built-ins or terminating the add-on. The existing vision provider remains responsible
only for object contexts; it does not own reading sessions or document text.

`shared.py` remains constants/state only. Reading modules must not import the provider or plugin
`__init__`, and provider discovery must remain side-effect-free. Refactor-prone public imports are
added to `nvdaCompat.py` and recorded in `UPSTREAM.md`.

### 4.1 Shared render service, profiles, and built-in highlighter safety

NVDA 2026.3.1's public `winGDI` has one process-global token. `gdiPlusInitialize()` is guarded by
`if gdipToken: return`, but **any** consumer calling `gdiPlusTerminate()` shuts down GDI+ for every
consumer. Add-on leases alone cannot account for unrelated vision providers.

Introduce one add-on `renderService` with this exact lifecycle:

1. On the first object/reading presentation lease, the Coordinator fully terminates the built-in
   highlighter **before** creating any add-on window. The service lazily starts one native render thread
   and calls `gdiPlusInitialize()` before window creation. A with visible reading highlights and C use
   reading leases; A with `highlightGranularity = none` and B use none.
2. The render thread remains alive, waiting when unused, until GlobalPlugin termination. All windows,
   HDCs, `WM_PAINT`, and synchronous redraw calls stay on that owning thread. Last-lease release destroys
   the relevant windows on that thread **before** restoring the built-in highlighter.
3. The add-on **never calls `gdiPlusTerminate()`**. It cannot prove token ownership, and termination
   would break unrelated consumers. GDI+ is cleaned up by NVDA/process shutdown. If another consumer
   terminates the token while the add-on has no lease, the next first lease calls the guarded initializer
   again. Terminating the add-on stops its thread/windows but still does not terminate GDI+.
4. Releasing one reason never restores the built-in while another reason remains. Provider termination
   while reading stays active releases only `object`; stopping reading while object highlighting remains
   releases only `reading`. Changing A's granularity applies the same conditional lease transitions.
5. A third-party provider terminating GDI+ during an active lease is a fault, not a supported overlap.
   M6 must inject this case and prove bounded paint-failure detection, one capped recovery at most, no
   crash/loop, and safe visual shutdown/restoration. If that cannot be demonstrated, A/C must use a
   non-`winGDI` renderer; independently initializing/terminating tokens is not an acceptable fallback.
   **M6-T4 result:** the spike window, paint and GDI+ use stayed on one render thread; an injected
   independent `gdiPlusTerminate()` was detected on the next paint, one reinitialization recovered it,
   and the service never called `gdiPlusTerminate()`. Native GDI measurement/rendering on the render
   thread succeeded for Czech, combining, RTL, emoji/surrogate and long-word synthetic runs. The
   shared-service design remains preferred; M7 must move the existing v1 highlighter onto this service
   (the v1 provider still owns its own token termination until M7-T4 lands).

The service accepts immutable render snapshots through a thread-safe queue. Snapshots contain only plain
rectangles/styles or the bounded visible ticker text run—never `TextInfo`, NVDAObject, HDC, or callback
references. Window procedures and painting never query source objects. Controller notifications are
posted back to NVDA's main thread; native paint events are **not** marshalled there.

#### Profile and reset ownership

- NVDA 2026.3.1 has **no public pre-profile-switch event**. The Coordinator uses its verified early
  registration for `post_configProfileSwitch(prevConf=...)`: before the vision handler resynchronizes
  providers, it pauses reading, releases presentation/focus leases, and preserves only the ephemeral
  logical position. New visual preferences apply but reading remains paused until explicit resume.
  M6 re-proves this handler order and the synth-change ordering.
- Object-highlighting and magnifier suppression use **per-profile, memory-only snapshots** keyed by the
  tuple of active public `config.conf.profiles` identities (`profile.name` values only in memory, covering
  stacked manual/triggered profiles). **M6-T1 finding:** the base profile object has `profile.name is
  None` on NVDA 2026.3.2 while overlay profiles have string names; the tuple therefore includes `None`
  as the base entry, and `config.reset` replaces profile objects. The previous key is cached before
  transition; `prevConf` is used only as data and never logged. A snapshot from one profile stack is
  never restored into another.
- `pre_configReset` performs the same reading suspension before reset; `post_configReset` re-evaluates
  object intent/snapshots and leaves reading paused. Manual built-in re-enable uses existing gesture
  routing plus the public provider/config state mechanism proven in M6 (bounded watcher only if NVDA
  exposes no notification). Both add-on and built-in providers must never remain active together.
- Leases and per-profile snapshots are runtime-only. Crash-repair metadata may contain built-in snapshot
  booleans, timestamps, and configured feature intent, but no active reading lease/session, source data,
  or profile identity. Startup rebuilds object intent and discards reading intent because R4 forbids
  automatic reading resume.

Visible A/C reading visuals are the matching add-on visual feature while active, so built-in Visual
Highlight is suppressed for that interval and restored afterward. A with no reading outline and B alone
do not trigger suppression. M6-T4 proves concurrent consumers, independent-token faults, startup/reload,
and every conditional lease transition before this refactor ships.

## 5. Reading model and state machine

A `ReadingSession` contains only ephemeral data:

- monotonically increasing `sessionId` and source generation;
- active mode (`inPlace`, `ticker`, `reader`) and presenter;
- source adapter and current logical position: retained bounded `TextInfo` start/end ranges, with a
  Python codepoint offset meaningful only inside one retained segment;
- bounded forward segments and structure needed by the current view;
- speech ownership flag (A: yes when available; B: configurable; C: no) and B presentation substate
  (`automatic` or `manual`);
- settings snapshot and last acknowledged visual/manual position.

No session, document text, source bookmark, application title, or reading position is serialized.

```text
stopped ──start──► starting ──ready──► playing ⇄ paused
   ▲                 │                  │  │       │
   │                 └─failure──────────┘  │       │
   │                                       │       │
   ├──────────── stop / normal end ◄────────┴───────┘
   │
   └── switching: prepare hidden → commit; failure → old view paused

playing/paused ──secure desktop, curtain, add-on terminate──► suspended/stopped
```

All state transitions and `textInfos`/NVDAObject access occur on NVDA's main thread. Public
`CallbackCommand.run` already executes on NVDA's main thread; it only records a numeric boundary and
schedules heavier controller work with `core.callLater(0)` so it returns quickly. Any callback from a
non-main extension is marshalled explicitly. Every scheduled action carries `sessionId` + generation and
is ignored before touching a source object. Only one speech chunk and one visual clock are owned per
session. Start/stop/switch are idempotent.

Native window procedures, HDCs, text measurement, and painting remain on the render thread. They consume
immutable queued snapshots and never call `TextInfo` or controller code. Main-thread code never issues a
synchronous redraw to a window owned by the render thread; it posts a snapshot and returns.

Public foreground/focus/caret/document-reload events are routed to the reading controller, with an
own-`updateCaret` guard. A foreground application change pauses A; B recognizes its own reader window;
C may continue only while its retained source generation remains valid. Source close/invalid ranges hide
visuals and pause or stop without selecting an unrelated object. A dynamic-content generation mismatch
invalidates mapped anchors and makes switch/return fail closed.

Profile switches and config resets pause the session, release reading leases, and apply the new profile's
visual preferences only after explicit resume. No source or reading lease is restored across profiles.

## 6. Text acquisition and speech

### 6.1 Source adapter and position mapping

- Use `makeTextInfo`, `POSITION_SELECTION/CARET/ALL`, `copy`, `collapse`, `expand`, `move`,
  `compareEndPoints`, `text`, `boundingRects`, `bookmark`, `moveToCodepointOffset`, and
  `UNIT_WORD/SENTENCE/LINE/PARAGRAPH`.
- `TextInfo.text` length is not guaranteed to equal the underlying range length, and
  `move(UNIT_CHARACTER, n)` is not a Python-codepoint operation. Each snapshot segment therefore retains
  its bounded live start/end `TextInfo` (or public bookmark + reconstruction capability). Rendered
  codepoint offsets are interpreted only within that segment.
- Resolve a word/chunk back to the source with `moveToCodepointOffset` on the retained non-collapsed
  segment, then set the opposite endpoint from the retained range. Cache the resolved live word/chunk
  range for the current position. If this capability fails or returns an inconsistent range, switch and
  return-to-source fail closed; never substitute character-unit arithmetic or an approximate position.
  **M6-T2/T7 finding:** `OffsetsTextInfo.moveToCodepointOffset` (used by standard Edit controls) does
  not reject negative, past-end or huge offsets; it clips/accepts them without raising. Always validate
  `0 <= offset <= len(segmentText)` before the call and validate the returned text/endpoints after it;
  base `TextInfo` implementations may raise `ValueError`. Exceptions from mapping can contain text and
  must still be converted to static error IDs without logging exception text.
- M6 tests surrogate pairs, combining characters, Word bullet prefixes, UIA text, and mapping failures.
  Codepoint mapping runs only on small bounded segments because the public implementation can iterate
  and re-read text. Per-word ranges need not all be retained: paragraph/chunk anchors plus the current
  resolved range are sufficient, with chunk-granularity switching when word mapping is unavailable.
- Read bounded chunks incrementally; never expand an entire hostile document in one call. C/B cap a
  materialized snapshot (proposed default 250,000 characters, finalized from M6 measurements) and expose
  **Continue after snapshot** using the retained endpoint and a new generation. Per-call and total caps
  are validated settings or constants, not values trusted from an application.
- Validate review fallback against the current document context. Foreground/focus/caret/document-reload
  events advance or invalidate a source generation; own caret updates are tagged and do not invalidate it.
- Feature-detect text units. If sentence/word movement or rectangles are unsupported, use the
  M6-proven line/reading-chunk boundary and chunk highlight; never repeatedly call a failing unit.
- Preserve only whitelisted structure for B (paragraph, heading level, list item, table row/cell
  boundaries). Do not activate links, load embedded objects, evaluate fields, or interpret app text as
  markup. Unsupported structure degrades to paragraphs.
- Never touch the clipboard, files, network, screen pixels, or application-specific COM models. Refuse
  password/protected sources before reading their text; generic unavailable feedback must not reveal
  whether hidden characters exist or how many there are.
  **M6-T2 finding:** a native Win32 `ES_PASSWORD` edit control exposed `NVDAObject.isProtected == True`
  and `State.PROTECTED`, but a WinForms `UseSystemPasswordChar` edit control exposed
  `isProtected == False`, no `PROTECTED` state and role `EDITABLETEXT`, although its public
  `windowStyle` retained `ES_PASSWORD` (`0x20`). M7's pre-extraction refusal must combine the public
  NVDA protected capability (`isProtected`, `State.PROTECTED`, role `PASSWORDEDIT`) with the generic
  Edit password-style check (`windowStyle & ES_PASSWORD`) and fail closed if the capability query is
  inconclusive; never extract first and mask later. M6 did not extract the synthetic password value.
- TextInfos and NVDAObjects are not used on worker threads. Deadlines are **cooperative checks between
  small calls**, not hard timeouts: Python cannot preempt a COM/property call hung on NVDA's main thread.
  Validate sizes immediately after return, cap retries, and release oversized results. A hostile provider
  can allocate a huge result or block before validation; this residual NVDA-provider risk is documented,
  and a pathological M6 app/provider is a release blocker rather than a claim of a hard hang/memory proof.
- Text extraction/mapping exceptions are converted to static error IDs without logging the exception text
  or traceback. In particular, public `moveToCodepointOffset` errors can embed inner/outer document text.

### 6.2 Speech availability, synchronization, and ownership

#### Availability and global state

Before starting and before **every** chunk, inspect `speech.getState()` (`speechMode`, `isPaused`,
`beenCanceled`) and the current synth generation:

- Automatic A/B speech is available only in `SpeechMode.talk`, with no pre-existing global pause and an
  output-capable synth/callback path proven by M6. `off`, `beeps`, `onDemand`, and the `silence` synth
  are not automatic-reading modes.
  In particular, `speakOnDemand=True` on the activation script can permit a localized explanation but
  cannot authorize later callback-queued chunks.
- If unavailable at start, A refuses without changing speech mode, pause state, focus, or source. B opens
  in **manual** mode with a visible localized Manual status; C starts normally. B with
  `speechEnabled=false` uses the same manual behavior even in Talk mode.
- A pre-existing `isPaused` state is never cleared to start reading. A/speech-automatic B asks the user to
  resume NVDA speech first; manual B/C remain available. Reading never restores or clears another
  owner's pause on stop. Error feedback itself must not bypass this rule: `speech.speak`/`ui.message`
  can clear a paused state. For A refused in off/beeps/paused state, use a static standard NVDA error
  dialog, and restore `isPaused=True` after dismissal only if no external speech has taken ownership.
  B instead shows its non-modal Manual status. M6 tests this pause-restoration path.
- If mode/synth availability changes mid-session, A cancels only its owned utterance, freezes its last
  highlight, and becomes paused; B enters manual mode at the last acknowledged range. Returning to Talk
  does not auto-resume. Explicit resume/Play revalidates availability. M6 verifies the public
  synth-change notification (`synthChanged`) and a bounded speech-state recheck for mode changes.
- Pause/resume uses `speech.pauseSpeech(True/False)` only when the session owns speech and M6 proves the
  synth path. Native Shift/Control remain unbound; `post_speechPaused`, `speechCanceled`, and state
  rechecks reconcile the controller. A pause/cancel owned by reading may be cleared only by explicit
  reading resume/stop, never while another announcement owns the synth.

#### Synchronization and external speech

A and speech-enabled B queue one sentence/reading chunk at a time with `speech.speak` and public
`CallbackCommand` boundaries. Do not use bare `IndexCommand` (its own contract directs callers to
callback subclasses), and do not implement SSML in the initial version. This avoids both callback
ambiguity and SSML parser/log content exposure.

`CallbackCommand.run` already executes on NVDA's main thread. It records only a numeric boundary and
schedules rectangle/source work with `core.callLater(0)`. M6 tests eSpeak, Windows OneCore, and SAPI 5.
**M6-T3 findings:** `CallbackCommand` ran on the main thread for all three output synths, but direct
`synthIndexReached`/`synthDoneSpeaking` handlers ran on each synth's background notification thread
(so reading code must marshal them); OneCore and SAPI 5 delivered separate mid/end callbacks, while
eSpeak coalesced an intermediate mark/callback to the final index in the probe utterance (verify or use
chunk-level boundaries per synth); `silence` never invokes callbacks or completion. In `off`, `beeps`,
and `onDemand`, `pre_speech` still fires but callbacks do not; `speak` while pre-paused clears
`isPaused` and speaks (so refusal/error feedback must not use it); a synchronous `cancelSpeech()` inside
`pre_speech` yields reading speech before the external sequence is queued; `setSynth` emits
`synthChanged` on the main thread; native Shift/Control keyboard gestures queue pause/resume/cancel
speech effects through `inputCore.manager.executeGesture` (which raises `NoInputGestureAction` after
queuing for modifier keys). Where word callbacks are unavailable, use whole-chunk highlighting only if
chunk completion is available from an end `CallbackCommand` or public
`synthDriverHandler.synthDoneSpeaking` with M6-proven utterance/session association. Without a reliable
completion signal, automatic continuous reading is unsupported on that synth: A reports the limitation
and B stays manual. **Never invent speech timing.**

- Starting or resuming owned reading speech cancels conflicting speech deliberately. Stop/switch calls
  the global cancellation API only while this session owns the active utterance; visual cleanup alone
  never cancels another announcement.
- Faster/slower applies bounded `RateCommand` values to new reading chunks. It never changes NVDA's
  configured synth, voice, rate, volume, speech mode, or Say All state.
- `speech.extensions.pre_speech` identifies non-reading speech through synchronous enqueue/status
  re-entrancy and session identity, never by comparing or recording spoken text. During `playing`,
  external speech logically pauses A/B and freezes the last acknowledged highlight **without pausing or
  cancelling the external announcement**. If the reading utterance is still active, yield it
  synchronously inside `pre_speech` before the external sequence is queued, transfer synth ownership,
  and only then update visual state; M6 must prove this ordering and cancellation-extension re-entrancy.
  Explicit resume takes speech ownership again. Add-on status announcements use a re-entrancy guard.
- Arbitration does not pause a session still in `starting`/`switching`. B's expected window/control focus
  announcement is allowed to finish or be deliberately replaced by the first reading chunk; opening B
  must not pause itself. M6/M9 test this transition.
- C owns no speech and is not interrupted by unrelated NVDA announcements or speech-mode changes.

## 7. View-specific integration

### 7.1 A — Read from Here

- Re-query `boundingRects` for the acknowledged word/sentence; draw every rectangle of a multi-line
  range, deduplicated, with a solid configurable outline. Do not add a background fill to object
  outlines.
  **M6-T2 finding:** standard Edit `EditTextInfo.boundingRects` returned correct left/top/width but
  `height == 0` for every line/word rectangle (7 of 7 multi-line rects and 1 of 1 word rect) on NVDA
  2026.3.2. Validate positive width and height; when height is zero, derive a generic line-height
  fallback from measured neighboring line-rect spacing/control line metrics where possible, otherwise
  continue speech without a visual outline and report the visual limitation once instead of drawing a
  zero-height or invented rectangle.
- Supply a temporary reading lease to `MagnifierController`, not merely another `FocusManager` point.
  While active, `_applyTransform` uses an explicit reading source-rectangle path **before** ordinary
  focus/review/mouse sources, including relative-mode mouse tracking. Persisted follow/tracking settings
  are unchanged. Stop/switch/suspend releases the lease and restores ordinary arbitration.
- Manual pan or screen overview latches `readingOverrideSuspended = true`; ordinary tracked-point changes
  cannot clear it and `_manualSource` is not reset by the next spoken word. Only the explicit **Follow
  reading position** command or a new reading session clears the latch. This prevents per-word fights.
- Starting/stopping the magnifier during reading re-evaluates the current lease and latch; a stale lease
  is never reacquired after secure desktop/curtain suspension. Reading and outlines continue when the
  magnifier is off, and the reading outline is drawn after object outlines. Reading-follow integrates
  only with the add-on magnifier: an active built-in magnifier keeps its normal tracking unchanged.
- v1 magnification remains primary-display-only. If an A source rectangle is on another monitor, reading
  continues without magnifier-follow and announces the localized limitation once; no secondary-display
  transform or cross-monitor tracking is implied.

### 7.2 C — Ticker

- Render plain text in one horizontal line with a conventional font and solid foreground/background;
  no gradient, per-letter emphasis, RSVP fixed recognition point, or interactive decoration.
- The source model supplies ordered word boundaries and retained source anchors. Native text measurement
  for the current font/DPI provides each word's pixel width (on the render thread for painting and
  through a matching bounded main-thread cache for clock timing). Words-per-minute is converted to a
  constant horizontal scroll velocity using the font's measured average word width (five average
  characters plus the following space); each word's display duration is proportional to its measured
  width plus space, so short and long words scroll at the same speed. A `time.monotonic()` elapsed-time
  clock maps elapsed time to the current word and within-word progress at that constant velocity. Timer
  ticks (20–60 ms) never determine distance by tick count, and pause freezes the elapsed origin. This
  visual timing is unrelated to forbidden speech estimation.
- The current published word is the word whose measured interval contains the elapsed position.
  Previous/next navigation resets that origin at the selected source range. Cache only a bounded look-
  ahead region, render the visible strip plus a small margin, and never measure/paint a 250,000-character
  line. Long words are clipped/continued conventionally rather than scaled to an unreadable size.
- M6 proves native measurement/rendering for Czech/Unicode, surrogate pairs, RTL text, long words, and
  empty/invalid ranges. Unsupported shaping/direction may use chunk-based scrolling only with chunk-level
  position publication. If no readable run can be measured, refuse C and preserve the previous view;
  never use incorrect glyph slicing, an unpositioned static/pretend Ticker, or unbounded full-line layout.
- Position (top/bottom/centre), monitor, font, size, colours, speed, and the optional full-screen
  presentation (`ticker.fullscreen`) are validated preferences. Recompute measurements on
  DPI/display/font changes and clamp the normal strip to the selected monitor's work area. In the
  full-screen variant, cover the selected monitor's full bounds (`rcMonitor`) with the configured
  background colour and vertically centre the single scrolling line; Ticker position is ignored.
  The full-screen overlay remains click-through/no-activate with no controls, and the magnifier
  follow target is its full-monitor rectangle.
- When **Follow the reading position with the magnifier** is enabled, pin the primary-display
  magnifier to the fixed strip (or full-screen Ticker) rectangle through the same reading
  lease/source-rectangle arbiter as A, not to each moving glyph.
  Manual pan/overview latches suspension until explicit re-enable. A strip on a secondary monitor may be
  displayed, but follow is unavailable with the same one-time localized primary-display limitation.

### 7.3 B — Document Reader

- Use an ordinary `wx.Frame` and an accessible read-only text surface with static localized title and
  labelled Play/Pause, Stop, Previous, Next, Slower, Faster, and Close controls. No tiny custom hit
  targets or custom-drawn-only controls.
- Optional full-screen variant (`reader.fullscreen`): the same accessible window, controls, status,
  Escape handling, and focus rules fill the display in native full-screen mode to reduce surrounding
  visual noise. Presentation-safe setting changes toggle full-screen live, preserve reader focus,
  and fall back to maximize if native full-screen is unavailable.
- **Automatic mode (speech available and enabled):** use text attributes for word/line highlighting, not
  a moving selection that would echo selection events. Speech callbacks drive auto-scroll and the shared
  acknowledged position without forcing the reader text caret to follow speech.
- **Manual mode (`speechEnabled=false`, or speech unavailable):** the document is static. Disable
  Play/Pause, speed, automatic highlight, and auto-scroll; show a localized Manual status. Previous/Next
  and ordinary reader text navigation explicitly move the reader caret/current paragraph, which is the
  only shared position. There is no visual clock, pretend playback, or estimated progression.
- Every A↔B and C↔B switch is tested with B in both modes. Manual B→C starts at the explicit reader
  position; manual B→A additionally requires Talk/usable callbacks or leaves B unchanged. Entering manual
  mode mid-speech preserves the last acknowledged range, and returning to Talk never auto-starts speech.
- M9 chooses the text control only after the M6 wx probe proves styling, range geometry, keyboard
  navigation, NVDA accessibility, Czech text, and magnifier behavior. Public Windows edit-control
  measurements may be used if wx does not expose range geometry.
  **M6-T5 result:** `wx.richtext` is not importable in NVDA 2026.3.2; an ordinary `wx.TextCtrl` with
  `TE_MULTILINE | TE_READONLY | TE_RICH2` is exposed to NVDA as a focused read-only
  `EDITABLETEXT` RichEdit control. `SetStyle` applies foreground/background attributes without
  changing selection/insertion point; `GetStyle(position, outAttr)` requires the two-argument
  (output-attribute) form; `GetTextExtent(position)` is unsupported but `GetTextExtent(text)` works;
  `PositionToXY`/`XYToPosition` and `ShowPosition` auto-scroll work; normal framed windows keep caption,
  resize and non-topmost behavior, return focus to the source window, and coexist with the add-on
  magnifier. Use this control choice for M9 unless a later compatibility check disproves it.
- The reader is already font-scaled but remains subject to active full-screen magnification like any
  other window; v1 does not promise a per-window exclusion from the OS full-screen transform.
- Closing destroys the window and releases the snapshot. If the reader had focus, restore the previous
  source focus only when that object is still valid and in the expected foreground application.

## 8. Settings and GUI

Add the reading controls to the existing **Settings → Visual Tools** category; do not create a second
top-level category and do not put reading under Settings → Vision. `VisualToolsSettingsPanel` remains
the only class registered in `NVDASettingsDialog.categoryClasses`; it builds the Magnifier section and
embeds a Reading section supplied by `readingSettingsPanel.py` (common/A in M7, C in M8, B in M9). The
framework-mandated highlighter panel stays under Vision, with a pointer from the Visual Tools category.

The category scrolls, so a long panel is acceptable. Do not use a nested notebook: NVDA's
`MultiCategorySettingsDialog` handles Ctrl+Tab for category switching. Use static-box sections and a
sensible tab order (Magnifier, Reading, Vision pointer, diagnostics). All controls are standard wx
controls with labels and English/Czech help. Reading diagnostics report only mode/state/error IDs and
counts, never text or application names.

Config placement is independent of panel placement: reading preferences remain under
`[nvdaVisualTools][reading]` even though reading shares the Visual Tools panel. Splitting or merging
panels later therefore needs no configuration migration.

Keep the category title **Visual Tools** and update its `panelDescription` to cover magnifier and
reading. `VisualToolsSettingsPanel` delegates `onSave`, `isValid`, and activation refresh to the Reading
section, so the category has one validation/save path. The reading save path applies presentation-safe
changes (rate, colors, fonts, widths, ticker position/full-screen Ticker, and full-screen Document
Reader) live through the controller; source-affecting options (`sourceCaretMode`,
`maxSnapshotCharacters`, `returnToSourceOnStop`) take effect only when the next session starts.

```ini
[nvdaVisualTools]
  [[reading]]
    schemaVersion = 1
    followMagnifier = true
    sourceCaretMode = "virtual"   # "virtual" or "follow"
    returnToSourceOnStop = false
    maxSnapshotCharacters = 250000
    speechRatePercent = 100
    [[[inPlace]]]
      highlightGranularity = "word" # "word", "sentence", or "none"
      highlightColor = "#FFFF00"
      highlightWidth = 3
    [[[ticker]]]
      position = "bottom"
      monitor = "source"            # "source" or "primary"
      wordsPerMinute = 120
      updateIntervalMs = 33
      fontFamily = "Segoe UI"
      fontSizePt = 36
      foregroundColor = "#FFFFFF"
      backgroundColor = "#000000"
    [[[reader]]]
      speechEnabled = true            # false selects static Manual mode
      autoScroll = true               # automatic speech mode only
      fontFamily = "Segoe UI"
      fontSizePt = 28
      foregroundColor = "#000000"
      backgroundColor = "#FFFFFF"
      highlightColor = "#FFFF00"
```

All values are validated on load: enums, booleans, bounded integers, `#RRGGBB`, bounded font-name
length, and schema version. Font names select installed wx fonts only; they are never paths or font
files to load. Invalid values fall back per field with one rate-limited static warning. No active mode,
document data, or per-session position is stored in config. Automatic/Manual availability is runtime
state: falling back to Manual does not rewrite `speechEnabled`, and `autoScroll` has no effect in Manual.

Every new script description, announcement, panel label, diagnostics state, button, help page, and
relevant manifest description ships in English and Czech in the same milestone. Stored enum values and
log identifiers remain English.

## 9. Safety, privacy, and failure policy

1. **No content disclosure.** Password/protected sources are refused before extraction. Other
   extracted/spoken/rendered text stays in process memory and is released on stop. Never log text,
   speech sequences, object reprs, source bookmarks, application titles, exception objects/tracebacks,
   or exception locals from source/speech operations. Log only session ID, mode, state, counts, numeric
   offsets/rects, and static error IDs. Extend `tools/logaudit/run.ps1` with unique markers for A/C/B.
   NVDA core itself logs `Speaking %r` at **IO** verbosity when public `speech.speak` is used; audits
   distinguish add-on-origin lines from core behavior, require zero add-on-origin/config markers, and
   document that users must not enable IO logging for sensitive content.
2. **No injection.** Application text is data, never markup, speech/SSML commands, gesture names, file
   paths, font paths, shell commands, or format strings. The initial speech path does not parse SSML.
   No `eval`, `exec`, unsafe deserialization, network, subprocess, hooks, or input synthesis.
3. **No UI spoofing/input capture.** A is outline-only. C is a bounded one-line click-through,
   no-activate tool window with no controls. B is a clearly titled ordinary framed window. None can
   appear on the secure desktop.
4. **Secure desktop and screen curtain.** The public secure-desktop event suspends immediately. NVDA
   2026.3.1 exposes curtain state but no public state-change event, so a shared `core.callLater` watcher
   polls at most every **250 ms** while reading is active. A tri-state query treats errors as
   curtain-active (fail closed); `screenCurtainEnabled() == False` on exception is not acceptable.
   Suspend reading, hide visuals, cancel only reading-owned speech, and release its focus/render lease
   before ordinary magnifier resume. On secure-desktop exit, re-check curtain and clear stale reading
   targets before `magnifier.resume()`. Curtain detection has a stated 250 ms + scheduler-latency bound,
   not a false instantaneous guarantee. Reading always requires explicit resume afterward.
5. **Lifecycle.** Stop reading before `restoreBuiltInFeatures`, add-on termination, and renderer
   teardown. `installTasks.onUninstall` first makes an idempotent best-effort call through
   `shared.getCoordinator()` to stop reading, release speech/render/focus resources, destroy windows and
   clear text. When available, the same idempotent `shutdownForRemoval()` then stops object highlighting/
   magnification and the render thread before any built-in restart. If the controller is unavailable,
   restore config only and defer active provider changes to NVDA restart; no reading session persists.
   Failure to tear down a live renderer blocks built-in activation and requests restart rather than
   creating an overlap. Real tests must show no window/timer/callback/session or stale suppression.
6. **Resource limits.** Bound extraction requests, retained segments, visible text runs, timer rates,
   font sizes, retries, and queued speech; validate result sizes after every call. These controls prevent
   unbounded growth from well-behaved providers but cannot preempt a hung call or undo an allocation a
   hostile provider already returned. Record that residual NVDA main-thread provider risk and treat
   pathological M6 results as release blockers rather than claiming an absolute anti-DoS guarantee.
7. **Patent/IP.** Follow `ASSISTIVE_READING_MODE_RESEARCH.md` §9 and DESIGN §17.5. Re-check before a
   distinctive UI or commercial distribution; this design is not legal advice.

## 10. Verification and acceptance

In addition to pure-logic tests for settings, source mapping, state transitions, gesture routing,
suppression leases, and stale callbacks, each milestone runs its mode-specific manual matrix.

Combined M10 acceptance:

- Direct activation, same-mode stop, all six A↔C↔B switch directions with B in **both automatic and
  Manual modes**, pause/resume, speed/navigation, selection/document end, Continue after snapshot, and
  mapping/presenter/speech-unavailable rollback preserve the expected position.
- No default gesture reaches the application or shadows a verified NVDA/add-on command; Input Help and
  remapping work with desktop and laptop NVDA keys and in English/Czech. Native Shift/Control speech
  commands leave A/B in a consistent, recoverable state without tearing down C.
- Talk/off/beeps/onDemand/silence, pre-existing pause, native Shift/Control, and mid-session mode/`synthChanged`
  never leave a false playing state or mutate another owner's global state. Unsupported completion
  callbacks disable automatic A and select Manual B. External speech is never paused/cancelled by handoff
  or visual cleanup.
- Reading works with magnifier/object highlighting on and off. Built-in suppression/restoration survives
  conditional object/reading leases, provider termination in both orders, per-profile switches, reset,
  manual re-enable, startup/reload, independent GDI+ termination, and real disable/uninstall.
- Source mapping passes Word bullets, UIA text, surrogate pairs, combining characters, Czech and RTL
  cases; stale review positions and failed mappings never select an approximate/unrelated source.
  Notepad, Word, Edge/Chrome, VS Code, a UIA app, and a Java app are covered where text is exposed;
  unsupported canvas/images produce the unavailable message with no OCR path.
- Native painting stays on its owning thread with immutable snapshots. Ticker measurement/rendering is
  visible-run-only and monotonic; primary-only follow, relative mode, manual pan/overview, and magnifier
  toggling do not fight reading. Curtain polling is tri-state/fail-closed within its stated latency bound.
- DPI 100/150/200%, multi-monitor/negative coordinates, installed/portable NVDA, secure desktop/UAC,
  screen curtain, source close, foreground change, dynamic content, reload, and uninstall are safe.
- A 30-minute soak per mode plus repeated mode switching has no crash, orphan window, speech/timer
  duplication, recovery loop, or unbounded memory/CPU growth. Performance is compared with the same
  v1 baseline, not only an idle system.
- The single **Visual Tools** category exposes magnifier and reading controls; no second add-on category
  is registered, the Vision pointer is accurate, and keyboard-only navigation reaches every section.
- The static audit and live privacy audit pass with zero add-on-origin/config content markers and
  documented core-IO attribution. Corrupted config and oversized results degrade safely after return;
  any pathological main-thread provider blocks release rather than being covered by a hard-timeout claim.
  All visible UI/help/announcements/manifest metadata are translated.

## 11. Delivery plan

The binding work packages are **M6 compatibility spike → M7 shared core + A → M8 C → M9 B → M10
combined hardening/release** in `IMPLEMENTATION_PLAN.md`. No reading feature ships from the M6 spike.
M7 adds the Reading section to the existing Visual Tools panel; M8 and M9 extend that same section.
Each of M7–M9 must pass its own gate before the next presenter starts, and M10 repeats the complete
v1 regression/security/localization checks before store submission.

## 12. v0.2 API review evidence

The feasibility corrections were checked against official NVDA `release-2026.3.1` source, not assumed
from commercial products:

- `source/speech/commands.py`: `CallbackCommand.run` executes on NVDA's main thread; bare
  `IndexCommand` directs callers to callback subclasses.
- `source/speech/speech.py` and `speech/__init__.py`: `SpeechMode`, `getState`, pre-speech mode checks,
  `speechCanceled`, `post_speechPaused`, and core IO speech logging.
- `source/synthDriverHandler.py`: public `synthChanged` and `synthDoneSpeaking` notifications.
- `source/textInfos/__init__.py`: `text` length warning, bookmarks, and `moveToCodepointOffset` semantics
  (including its potential text-bearing exceptions).
- `source/winGDI.py`: guarded `gdiPlusInitialize` and process-global `gdiPlusTerminate`.
- `source/config/__init__.py`: `post_configProfileSwitch(prevConf=...)`, `pre/post_configReset`, and no
  public pre-profile-switch event; public active `config.conf.profiles` identities.
- `source/screenCurtain/__init__.py`: public curtain instance/state only; no state-change extension point.

These are compatibility facts; M6 still verifies runtime behavior on supported synths/apps/providers.

## 13. v0.3 settings placement

Magnifier and reading share one top-level **Visual Tools** category. This is a UI-only decision:
`VisualToolsSettingsPanel` remains the single `categoryClasses` registration; `readingSettingsPanel.py`
provides an embedded section, not a second `SettingsPanel`. The highlighter remains the only Vision
provider panel and keeps its framework-owned config section. Reading config stays under
`[nvdaVisualTools][reading]`, so the panel layout can change later without migration. The rationale is
discoverability: one place for every add-on-owned setting, with the native category list and no nested
notebook/Ctrl+Tab conflict.
