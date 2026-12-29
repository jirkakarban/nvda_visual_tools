# M6 — Reading compatibility spike report

> Status: **executed 2026-12-21 on NVDA 2026.3.2.** This is a throwaway compatibility spike, not
> shippable reading code. M7 begins only after this report is accepted and the v0.4 design updates
> in `ASSISTIVE_READING_MODES_DESIGN.md` are incorporated.

## Environment

| Item | Value |
|---|---|
| Windows | Windows 11 Pro 25H2 (10.0.26200) |
| NVDA | 2026.3.2 installed at `C:\Program Files\NVDA` (launched with isolated `-c` configs) |
| Python | 3.13.17 |
| Display | 125% scaling, single 1920×1080 display (same machine limits as M5) |
| Probe tooling | `tools/m6/run.ps1`, `tools/m6/check_result.py`, `tools/m6/reading_probe/`, `tools/m6/gesture_probe/` |
| Logging | isolated config `nvda.log`; safe markers `M6PROBE\|`; probe JSON under `%TEMP%\opencode\nvda-m6\config-<scenario>\` |
| Production changes | none of the reading modes; only accepted public imports were added to `nvdaCompat.py` and documented in `UPSTREAM.md` |

## Automated probe results

Each scenario passed `tools/m6/run.ps1 -Scenario <scenario> -Fresh` (which runs the test-only probe
inside the real NVDA process and validates the JSON result plus add-on log warnings/errors).

| Scenario | Result | Key evidence |
|---|---|---|
| `imports` (M6-T1) | PASS | 24 public modules imported; all target symbols/signatures, event register/unregister, profile identity, handler order, wx and native function availability recorded |
| `text` (M6-T2) | PASS | standard Edit fixture: 266 chars; selection 4 chars; all 267 codepoint offsets mapped correctly; Unicode/combining/RTL/bullet coverage; bookmark and field structure; virtual vs `updateCaret` behavior |
| `password` (M6-T2) | PASS | WinForms `UseSystemPasswordChar`: NVDA `isProtected` false, role `EDITABLETEXT`, but `windowStyle` has `ES_PASSWORD`; refused before extraction |
| `password-native` (M6-T2) | PASS | native Win32 `ES_PASSWORD`: `isProtected` true, `State.PROTECTED` true; refused before extraction |
| `speech-espeak` (M6-T3) | PASS | `CallbackCommand` main thread; direct synth notifications background thread; audio callbacks observed (see eSpeak finding) |
| `speech-oneCore` (M6-T3) | PASS | separate mid/end callbacks on main thread (3.36 s / 6.11 s); `synthDoneSpeaking` background thread |
| `speech-sapi5` (M6-T3) | PASS | separate mid/end callbacks on main thread (3.27 s / 6.31 s); `synthDoneSpeaking` background thread |
| `speech-silence` (M6-T3) | PASS | no `CallbackCommand` or completion notification; `supportedNotifications` empty |
| `speech-modes` (M6-T3) | PASS | Talk invokes callback; off/beeps/onDemand emit `pre_speech` but no callback; restored to Talk |
| `speech-pause` (M6-T3) | PASS | pre-existing pause works; `speech.speak` while paused clears pause and speaks; `post_speechPaused` observed main thread |
| `speech-cancel` (M6-T3) | PASS | `pre_speechCanceled`/`speechCanceled` main thread; no callbacks after cancel; `beenCanceled=true`, `isSpeaking=false` |
| `speech-external` (M6-T3) | PASS | synchronous `cancelSpeech()` inside `pre_speech` yields reading utterance before external queue; external callback main thread; cancelled reading callback absent |
| `speech-rate` (M6-T3) | PASS | `RateCommand(multiplier=1.5)` chunk speaks; configured synth rate unchanged (50→50); callback main thread |
| `speech-synth-change` (M6-T3) | PASS | `setSynth(espeak→oneCore)` true; `synthChanged` event main thread; old callback absent; synth restored |
| `speech-input` (M6-T3) | PASS | native Shift pause/resume and Control cancel effects dispatched; paused/resumed/canceled states and `post_speechPaused` observed |
| `render` (M6-T4) | PASS | window + 4 paints on one render thread; immutable primitive snapshots (3/4 queued coalesced to 4); independent GDI+ termination detected; exactly one re-init recovery; no service `gdiPlusTerminate`; native GDI measurement/render on render thread |
| `wx` (M6-T5) | PASS | `wx.richtext` unavailable; `wx.TextCtrl(TE_MULTILINE\|TE_READONLY\|TE_RICH2)` works: styles without selection change, geometry, auto-scroll, read-only NVDA focus, Manual disabled controls, focus return, magnifier start/stop |
| `gestures` (M6-T6) | PASS | 22 categories / 403 commands scanned; all five `NVDA+control+shift+r/t/d/space/x` chords have no core/add-on bindings and no resolved script; 18 Visual Tools scripts listed |
| `gestures-binding` (M6-T6) | PASS | five test scripts listed in Input Gestures mappings; runtime dispatch fired once each; user-map alternate remap works and removes cleanly; Input Help suppresses script; desktop/laptop layouts dispatch |
| `measure` (M6-T7) | PASS | 300,000-char edit: full extraction 3.28 ms; 3,750 line chunks total 300,000 in 2128.9 ms; midpoint mapping 0.81 ms; cooperative 50 ms budget stopped after 82 iterations with 0.28 ms overshoot |
| `soak` (M6-T7) | PASS | 600.6 s render-thread/window soak; 19 heartbeats, 601 paints, 0 failures; see soak evidence below |

## M6-T1 — Public API/import findings

- All 24 probed public modules imported successfully: `api`, `textInfos`, `speech`,
  `speech.commands`, `speech.extensions`, `synthDriverHandler`, `config`, `ui`, `core`, `wx`,
  `extensionPoints`, `winGDI`, `winBindings.gdi32`, `winBindings.gdiplus`, `winAPI.secureDesktop`,
  `screenCurtain`, `windowUtils`, `vision`, `vision.visionHandler`, `vision.util`, `inputCore`,
  `globalCommands`, `addonHandler`, `versionInfo`.
- Required public symbols are present with the expected signatures: `api.getCaretPosition()`,
  `api.getReviewPosition()`, `textInfos.TextInfo.moveToCodepointOffset(codepointOffset)`,
  `speech.speak(speechSequence, symbolLevel=None, priority=...)`,
  `speech.commands.CallbackCommand(callback, name=None)`,
  `speech.commands.RateCommand(offset=0, multiplier=1)`, `config.post_configProfileSwitch`,
  `config.pre_configReset`, `config.post_configReset`, `synthDriverHandler.synthChanged`,
  `synthDriverHandler.synthDoneSpeaking`.
- Event `register`/`unregister` succeeded for every probed action; `pre_configProfileSwitch` does
  **not** exist (no invented pre-profile hook).
- **Profile identity:** base profile has `profile.name is None`; activating a manual profile pushes
  `m6probe` and the base object identity is preserved on return (`[None, 'm6probe']`). Reset replaces
  profile objects; snapshots must remain memory-only and keyed by the active tuple including `None`.
- **Handler order:** for `post_configProfileSwitch`, coordinator `_onProfileSwitch` is registered
  before `VisionHandler.handleConfigProfileSwitch` (observed order after startup:
  `characterProcessing`, `synthDriverHandler`, braille input, braille handler, coordinator,
  `audioDucking`, vision handler). This confirms the early registration contract needed before vision
  resynchronizes providers.
- `winGDI.gdiPlusTokenActive` was false initially; GDI+ functions and the local native text APIs
  (`user32.DrawTextW`, `user32.DrawTextExW`, `gdi32.GetTextExtentPoint32W`, `gdi32.CreateFontW`,
  `gdi32.TextOutW`, `gdiplus.GdipMeasureString`, `gdiplus.GdipDrawString`,
  `gdiplus.GdipCreateFont`) are all available on 2026.3.2.
- `wx.richtext` raises `ModuleNotFoundError`; `wx.TextCtrl` is available with rich-edit styles.

## M6-T2 — Text-source findings

- Synthetic WinForms multiline Edit fixture (`266` Python characters, `267` UTF-16 units, Czech,
  emoji surrogate pair, combining mark, Hebrew RTL, bullet/tab lines, wrapped paragraph):
  - `POSITION_SELECTION` returned a non-collapsed 4-char range; `POSITION_ALL` returned all 266 chars;
    `caretPosition` and `reviewPosition` were collapsed and related to the focus object.
  - All unit expansions (`UNIT_CHARACTER`, `WORD`, `LINE`, `SENTENCE`, `PARAGRAPH`,
    `READINGCHUNK`) succeeded.
  - `moveToCodepointOffset` succeeded for all `267` offsets including surrogate/combining/RTL/bullet
    positions with zero mismatches; 81 bounded `UNIT_CHARACTER` comparisons matched Python offsets in
    this EditTextInfo fixture. Do not generalize this to Word/UIA (R11 still applies).
  - `moveToCodepointOffset` on this `OffsetsTextInfo` **accepted negative, past-end and huge offsets
    without raising** (negative `-1` and past-end were accepted; huge `10^9` also accepted in the
    measurement probe). Production must validate bounds before calling and validate the returned
    endpoints/text after calling; map exceptions to static IDs without logging exception text.
  - `boundingRects` returned 7 line rectangles for all text and 1 word rectangle, but **every height
    was 0** (7/7 and 1/1). Left/top/width were correct. This is an M6 design finding (see v0.4 design
    update): derive a generic line-height fallback or refuse zero-height visual tracking once rather
    than drawing zero-height outlines.
  - Bookmark type was `Offsets`; `focus.makeTextInfo(bookmark)` reconstructed the same 266-char range.
  - `getTextWithFields()` returned 1 `formatChange` field command and 1 string (no control fields in
    the plain Edit fixture); `getTextInChunks(UNIT_WORD)` returned 43 word chunks.
  - Virtual private `TextInfo` movement did not move the application caret; `updateCaret()` moved it;
    original selection (4 chars) was restored afterwards.
  - `isProtected`/protected state refusal: native `ES_PASSWORD` edit had `isProtected=true` and
    `State.PROTECTED`; WinForms `UseSystemPasswordChar` had `isProtected=false`, no protected state,
    role `EDITABLETEXT`, but `windowStyle & ES_PASSWORD` true. `EM_GETPASSWORDCHAR` via
    `SendMessageTimeoutW` returned 0 for the WinForms fixture, so it is not a sufficient fallback by
    itself. The probe refused both without calling `makeTextInfo`/`text`; no synthetic password value
    was extracted or logged.
- Not covered by this fixture: Word bullet prefixes, UIA text providers, Edge/Chrome virtual buffers,
  VS Code/Java/Notepad++ and other real apps; those remain in the manual matrix for M7/M10.

## M6-T3 — Speech findings

| Synth | Callback main thread | Mid/end callback timing | `synthDoneSpeaking` handler thread | `supportedNotifications` |
|---|---|---|---|---|
| eSpeak NG | yes | mid and end both fired at ~5.09 s; only one `synthIndexReached` observed (intermediate boundary coalesced/skipped) | background | index + done |
| Windows OneCore | yes | 3.36 s / 6.11 s | background | index + done |
| SAPI 5 | yes | 3.27 s / 6.31 s | background | index + done |
| silence | no callbacks | none | none | none |

- All direct `synthIndexReached`/`synthDoneSpeaking` handlers ran on the synth's background thread;
  `CallbackCommand` itself ran on the main thread. Reading code must marshal direct notification work.
- Speech modes: `pre_speech` fired in `off`, `beeps`, `onDemand` and `talk`, but callbacks only ran in
  `talk`. Restoring `talk` worked.
- Pre-existing pause: `pauseSpeech(True)` produced `isPaused=true` and one `post_speechPaused` event;
  `speech.speak` while paused cleared `isPaused` and produced its callback. Refusal/error feedback must
  not call `speech.speak` while paused (use static dialog / non-modal Manual status as designed).
- Cancel: `pre_speechCanceled` and `speechCanceled` fired on the main thread; no callbacks after
  cancel; state became `beenCanceled=true`, `isSpeaking=false`.
- External speech handoff: event order was `pre_speech(external)` → `yieldInPreSpeech` →
  `pre_speechCanceled` → `speechCanceled` → `pre_speechQueued(external)`; the external callback ran on
  the main thread and the cancelled reading callback did not run. Synchronous cancel inside `pre_speech`
  is viable.
- Rate: `RateCommand(offset=0, multiplier=1.5)` left the configured synth rate at 50 before/after;
  callback ran on the main thread.
- Synth change: `setSynth("oneCore")` returned true from eSpeak; `synthChanged` fired on the main
  thread; no old-synth callback was observed; restoring eSpeak succeeded.
- Native Shift/Control via `KeyboardInputGesture.fromName` + `inputCore.manager.executeGesture` queued
  pause/resume/cancel speech effects and raised `NoInputGestureAction` after queueing for modifier
  keys; Shift paused (`isPaused=true`), Shift resumed (`false`), Control canceled
  (`speechCanceled=1`), and `post_speechPaused` events ran on the main thread.
- **eSpeak action:** the coalescing of an intermediate mark/callback requires per-utterance chunk
  boundary validation in M7 before claiming word-level eSpeak synchronization; chunk-level or
  completion-based fallback is required where intermediate boundaries are skipped.

## M6-T4 — Renderer findings

- Throwaway shared service created an off-screen/visible native layered window on one render thread;
  all 4 paints and `WM_PAINT` handling ran on that render thread; main thread never painted or called
  `TextInfo`; snapshots were immutable `RenderSnapshot` tuples containing only primitives.
- GDI+ was inactive initially; the render thread initialized it (`gdiPlusInitCount=2` total after one
  recovery). An independent consumer termination (`winGDI.gdiPlusTerminate()` injected by the probe)
  was detected as inactive token; the next paint re-initialized once, recovered, and completed 2
  successful paints after the fault with 0 failures. The service itself made **0**
  `gdiPlusTerminate` calls; token remained active after thread stop.
- Snapshot coalescing: sequences submitted `[1,2,3,4]`, painted `[1,2,4]`; latest immutable snapshot
  painted; no synchronous cross-thread redraw (`RedrawWindow` async invalidation only).
- Native GDI text measurement on the render thread (`Segoe UI`, 32 px height, `GetTextExtentPoint32W`
  with UTF-16 unit lengths): Czech 552×45, emoji 194×45 (13 UTF-16 units vs 12 Python chars),
  combining 42×45, RTL 150×45, long word 920×45, empty 0×0; `TextOutW` visible-run rendering succeeded
  on the render thread.
- **Decision:** keep the shared render-service design with no add-on `gdiPlusTerminate()` and one
  capped recovery; native GDI measurement/rendering is viable for the ticker/reader; no non-`winGDI`
  fallback is required by this evidence. The v1 highlighter still has its own token termination until
  M7-T4 migrates it to the shared service; M7 must preserve M3 swap ordering and add the conditional
  object/reading lease/profile/reset/manual-re-enable tests.

## M6-T5 — wx reader findings

- `wx.richtext` is unavailable on NVDA 2026.3.2. `wx.TextCtrl` with
  `TE_MULTILINE | TE_READONLY | TE_RICH2` (style integer `32944`) is a usable ordinary framed reader
  text surface.
- 2,893-char synthetic Czech/emoji/RTL/long text round-tripped (CRLF normalized to LF by the control);
  read-only style and `SetEditable(False)` worked; NVDA focused it as
  `Dynamic_IAccessibleRichEdit50WindowNVDAObject` with role `EDITABLETEXT`, read-only state, focused
  state and `makeTextInfo` available.
- `SetStyle` applied red foreground `[200,0,0]` and yellow background `[255,255,0]` without changing
  selection `[0,0]` or insertion point `0`; 20 multi-word styles applied without selection changes.
  `GetStyle(position, outAttr)` is the working two-argument form (one-argument form raises
  `TypeError`); `GetTextExtent(position)` raises `TypeError`, while `GetTextExtent(text)` returns
  `wx.Size(93,15)`; `PositionToXY`/`XYToPosition` round-trips; `ShowPosition` autoscrolled scroll
  position 0→58 over 28 lines; insertion point moved to 40 in the read-only control.
- Manual simulation: status label `Manual` (`Reading status`), all seven buttons have matching label
  and accessible name, Play/Slower/Faster/highlight disabled while Stop/Previous/Next/Close remain
  enabled, explicit insertion navigation works.
- Focus return from reader frame to source frame succeeded (`wx.Window.FindFocus` and actual focus);
  the add-on magnifier started and stopped while the reader window remained open; speech state was
  Talk/oneCore with automatic availability true.
- M9 should use this ordinary framed `wx.TextCtrl` choice unless a later check disproves it; speech
  mode fallbacks are otherwise governed by the T3 matrix.

## M6-T6 — Gesture findings

> **Historical note (2026-12-26):** these findings were recorded for the original stock-core
> candidate set `NVDA+control+shift+r/t/d/space/x` in an isolated configuration without third-party
> add-ons. The broader audit in `docs/SHORTCUT_AUDIT.md` later found add-on and AMD ReLive/Teams
> collisions and the final reading defaults were changed to
> `NVDA+control+shift+h/b/v/enter/x`; this M6 evidence remains the stock-core/runtime baseline.

- Runtime gesture audit (`inputCore.manager.getAllGestureMappings()`): 22 categories, 403 commands,
  no user/locale overrides in the isolated config. None of the five candidates
  `NVDA+control+shift+r`, `NVDA+control+shift+t`, `NVDA+control+shift+d`,
  `NVDA+control+shift+space`, `NVDA+control+shift+x` has a core or add-on binding (generic or
  desktop/laptop identifiers), and `scriptHandler.findScript()` found no script for any of them.
- All 18 v1 Visual Tools scripts are discoverable in the category `Visual Tools` (including
  `toggleMagnifier`, zoom/filter/tracking commands); the gesture editor mapping interface and
  `userGestureMap.add/remove` are available.
- Test-only bound scripts for all five chords were listed in Input Gestures mappings with category,
  description and normalized gestures; runtime dispatch fired each script exactly once.
- User-map remapping to an alternate chord dispatched correctly, removed cleanly, and the default
  binding could be unbound and restored.
- Input Help mode suppressed script execution (0 fires) and turned off again; desktop and laptop NVDA
  keyboard layouts both resolved and dispatched the gesture.
- **Default rule remains:** NVDA+Control+Shift chords only; no Alt or plain-key fallback. Real Input
  Gestures dialog UI, physical keyboard/remap, menus, representative apps and third-party add-ons
  remain manual matrix items.

## M6-T7 — Measurement, privacy and soak

- Large-range fixture (`300,000` chars, Win32 Edit): full `allInfo.text` extraction 3.283 ms;
  memory counters before/after were essentially unchanged (working set 171.03 MB, private usage
  126.72 MB; after release 172.11 MB / 127.62 MB); 250,000-char cap validation reported `overCap=true`
  and `cappedLength=250000`.
- Bounded `getTextInChunks(UNIT_LINE)`: 3,750 chunks, total length exactly 300,000, max chunk 80
  chars, 2,128.9 ms. Whole-document line-chunk iteration is much slower than one full extraction;
  M7 must read incrementally with explicit bounds rather than iterating a hostile document eagerly.
- Midpoint `moveToCodepointOffset(150000)` on the 300k range succeeded in 0.81 ms with the expected
  150,000-char remainder. Invalid `-1`, `length+1`, and `10^9` offsets were accepted without exception
  by `EditTextInfo` (0.46–0.51 ms), confirming that the client must bounds-check inputs.
- Cooperative deadline test with a 50 ms budget ran 82 small line-move iterations, max single call
  2.038 ms, elapsed 50.282 ms (0.282 ms overshoot). This supports cooperative checks between small
  calls, not a hard timeout claim: a hung COM/provider call can still block NVDA's main thread; that
  residual risk remains release-blocking for pathological providers.
- Privacy: probe logs contained only `M6PROBE|` scenario/status/count markers; JSON results contained
  only booleans, numeric offsets/rectangles/timings and static labels; synthetic document/password
  values were never logged. Speech manager debug logging is not enabled in the final runner config.
  Users must still avoid IO-level NVDA logging for sensitive document content (core `speech.speak`
  logs sequences at IO verbosity).
- Soak (`-Scenario soak -SoakSeconds 600`): **PASS** — 600.6 s, 19 heartbeat log lines
  (`M6PROBE|soak heartbeat=...`), 600 snapshots submitted, 601 successful paints, 0 paint failures,
  0 thread errors; all paints stayed on the render thread; thread stopped and window destroyed; GDI+
  token active after stop (service never terminated it). Memory start/end: working set
  170.75→183.62 MB, private usage 126.13→128.20 MB (NVDA process baseline plus probe, no failure or
  crash); no add-on warnings/errors in the log.

## Design updates applied before M7

`docs/ASSISTIVE_READING_MODES_DESIGN.md` was updated to **v0.4** with:
- base profile `profile.name is None` and profile-stack identity/reset behavior;
- client-side bounds validation for `moveToCodepointOffset` because `OffsetsTextInfo` accepts invalid
  offsets;
- zero-height `boundingRects` fallback/refusal rule for A outlines;
- password refusal combination (`isProtected`/state/role plus generic `ES_PASSWORD` window style,
  never extract first);
- speech callback/thread, per-synth coalescing, speech-mode/pause/cancel/external-handoff and native
  gesture findings;
- wx reader control choice (`wx.TextCtrl` with read-only RichEdit style; `wx.richtext` unavailable);
- shared renderer/GDI+ fault recovery conclusions and M7 highlighter migration requirement.

## Gate assessment and remaining manual items

- Automated M6-T1…T7 probes: **PASS** on installed NVDA 2026.3.2 with isolated configs.
- v1 regression suite after the accepted-import additions (`tools\verify\run.ps1` with live checks):
  **23/23 PASS** on 2026-12-21 (log audit, 8 M1 scenarios, 6 M3 scenarios, restart/stale-repair
  lifecycle, uninstall simulation, Windows Magnifier conflict, English/Czech panel probes; log
  directory `vt-verify-run-20261221-010444`).
- Static verification (`-SkipLive`): unit/release tests and `py_compile` pass; bundle rebuilt
  (`nvdaVisualTools-1.0.0.nvda-addon`, 87,648 bytes).
- Manual-only items not claimed as proven by this spike: Word bullet/UIA/real-app text matrices,
  physical high-DPI (150/200%) and multi-monitor layouts, real Input Gestures dialog/menus/third-party
  add-ons, actual B automatic vs Manual speech-mode UI walkthrough, and the full profile/reset/provider-
  termination matrix on the future shared render service (M7/M10). M10 still needs the full 30-minute
  per-mode reading soaks after reading sessions exist.
- No automated probe failure remains; the GDI+ independent-termination recovery assumption passed,
  so M7 may proceed with the shared render service design after report acceptance.
