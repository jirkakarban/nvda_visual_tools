# Default shortcut audit

Audited 2026-12-26 against the repository at `683d57a`, installed NVDA 2026.3.3, official NVDA
and vendor documentation, public add-on sources/store listings, and the affected Windows test
machine. This document records where every default gesture came from, compares the reading
shortcuts with other assistive products, and lists known conflicts with NVDA add-ons and common
software.

**Decision (2026-12-26):** the lower-collision H/B/V/Enter/X set was approved and implemented
before the 1.0 release. Sections 1–7 preserve the audit evidence for the original
R/T/D/Space/X defaults; the current defaults are `NVDA+control+shift+h` (Read from Here),
`NVDA+control+shift+b` (Ticker), `NVDA+control+shift+v` (Document Reader),
`NVDA+control+shift+enter` (Pause/Resume), and `NVDA+control+shift+x` (Stop). Section 9 records
the implemented change and residual checks.

## 1. Inventory and origin of all default gestures

### 1.1 Magnifier gestures

All seven magnifier default chords are copied deliberately from NVDA's built-in magnifier
(available since NVDA 2026.2) so that existing user muscle memory works and so the add-on can
shadow the built-in magnifier when its own magnifier is off. This is documented in
`docs/DESIGN.md` §7.7 and was proved in M0-T4 (`docs/M0_REPORT.md`).

| Gesture | Add-on command | Origin |
|---|---|---|
| `NVDA+shift+w` | Toggle Visual Tools magnifier | NVDA built-in magnifier toggle |
| `NVDA+shift+=` | Increase zoom | NVDA built-in magnifier |
| `NVDA+shift+-` | Decrease zoom | NVDA built-in magnifier |
| `NVDA+shift+i` | Cycle color filter | NVDA built-in magnifier |
| `NVDA+alt+leftArrow/rightArrow/upArrow/downArrow` | Pan | NVDA built-in magnifier |
| `NVDA+shift+alt+leftArrow/rightArrow/upArrow/downArrow` | Pan to screen edge | NVDA built-in magnifier |
| `NVDA+shift+l` | Show entire screen overview | NVDA built-in magnifier |

The built-in NVDA 2026.3.3 Commands Quick Reference and NV Access's low-vision page list exactly
these keys for the built-in magnifier. When the add-on magnifier is off, the add-on delegates each
chord to `globalCommands.commands.script_*`; when it is on, it runs the add-on action. Follow and
tracking toggles and the view-cycle command intentionally have no default gesture.

### 1.2 Reading gestures (originally audited defaults; replaced by §9)

At audit time the five reading defaults were chosen by this project, not inherited from another
product. Their rationale is in `docs/ASSISTIVE_READING_MODES_DESIGN.md` §3.1: direct NVDA-modified
mode gestures, no plain global keys, no Alt defaults (Alt pan shortcuts can close menus, DESIGN
§5.9 / NVDA #20951), no reuse of NVDA navigation/Say All/OCR/review/numpad keys, and R/T/D for
Read from Here / Ticker / Document Reader plus Space for pause/resume and X for stop. The
2026-12-06 stock-core audit checked NVDA 2026.1–2026.3.2 and found none of these exact chords in
NVDA core. The other reading commands (sentence/paragraph navigation, rate, magnifier follow,
return to source, continue after snapshot) have no default gesture by design (§3.2).

| Gesture (pre-change) | Command | Origin / rationale |
|---|---|---|
| `NVDA+control+shift+r` | Start/switch/stop Read from Here | Project-chosen mnemonic (R = Read) |
| `NVDA+control+shift+t` | Start/switch/stop Ticker | Project-chosen mnemonic (T = Ticker) |
| `NVDA+control+shift+d` | Start/switch/stop Document Reader | Project-chosen mnemonic (D = Document) |
| `NVDA+control+shift+space` | Pause/resume reading | Project-chosen transport convention (Space = pause) |
| `NVDA+control+shift+x` | Stop reading | Project-chosen transport convention (X = stop/cancel) |

On 2026-12-26 these were replaced before release by `h/b/v/enter/x`; see §9.

### 1.3 Important audit limitation in M6-T6

The runtime gesture audit recorded in `docs/M6_READING_REPORT.md` (`M6-T6`) ran in an **isolated
configuration with only stock NVDA and this add-on installed**. Its finding that no add-on
binding existed therefore does not cover third-party add-ons installed in real user profiles.
NVDA's developer guide states that global-plugin scripts are looked up before app modules, tree
interpreters, NVDAObjects, and global commands, and that among global plugins the load order
decides which script receives a duplicate chord; only one of several commands bound to the same
gesture runs, and NVDA does not report duplicate default gestures at startup (nvda issue #15242;
the community add-on *Check Input Gestures* exists specifically to find such conflicts).

## 2. Comparison with stock NVDA 2026.3.3 core

Using the installed NVDA 2026.3.3 `keyCommands.html`:

- **`NVDA+control+shift` family in core:** `NVDA+control+shift+f1` (copy a fragment of the log to
  clipboard, added in 2026.2), `NVDA+control+shift+.` on the laptop layout (report shortcut key),
  and the laptop synth-settings ring bindings `NVDA+shift+control+arrows` and
  `NVDA+shift+control+PageUp/PageDown`. None of the five current reading chords is bound in core.
- **Math interactive navigation** uses unmodified `control+shift+space` (and
  `control+shift+arrows/1–0`) while inside a math expression; these are not NVDA-modifier chords
  and do not collide with `NVDA+control+shift+space`.
- **Built-in app modules** use several unmodified `control+shift+...` chords only in their own
  app (PowerPoint `control+shift+s`, foobar2000 `control+shift+r/e/t`, Poedit
  `control+shift+a/c/o/w`). These are not global NVDA chords either; they are listed in §5.2
  because they explain why users may associate those combinations with applications.
- **Magnifier:** every magnifier gesture in §1.1 is a stock core magnifier default. The add-on
  intentionally shadows and delegates them; this is not an accidental collision, and it requires
  the coordinator's mutual-exclusion/restore design so add-on and built-in magnifiers never run
  together.

## 3. Other magnifiers and screen readers

The reading features in this add-on are modelled conceptually after AppReader/DocReader,
Read from Here, and Line View/Ticker, but their default **chords do not overlap** with other
assistive products because those products use their own modifier schemes (CapsLock as a command
key, Numpad Plus, Ctrl+Alt, or their screen reader's own key). No competitor uses
`NVDA+control+shift+...`.

| Product (version checked) | Reading model | Default reading shortcuts | Exact overlap with our reading defaults? |
|---|---|---|---|
| NVDA 2026.3.3 built-in | Magnifier only; no reading modes | Magnifier keys in §2 | No; magnifier chords are intentional copies |
| Windows 11 Magnifier reading ("Read from here") | Single read-aloud mode from cursor; no Ticker/reflow reader | Reading modifier default `Ctrl+Alt`, configurable to `CapsLock`, `Insert`, or `CapsLock or Insert`: `Modifier+Enter` start/pause/resume, `Modifier+H/K` previous/next sentence, `Modifier+left-click` read from pointer, any key stops | No exact chord (different modifier/key). Note: if the user selects CapsLock/Insert as the Magnifier reading modifier, Windows owns `Modifier+Enter/H/K`, so avoid adding bare NVDA+Enter/H/K defaults |
| ZoomText / Fusion 2026 | AppReader in-place reading, Text View, SpeakIt spot reading, DocReader reflow (Ticker/Prompter), Live Text View | AppReader: `CapsLock+Alt+A` (App View), `CapsLock+Alt+T` (Text View), `CapsLock+Alt+S` (SpeakIt), `CapsLock+Alt+R` (selected mode), `CapsLock+Alt+LeftClick` pointer; layered `CapsLock+Space, A`. Older ZoomText 9/10 docs: `Alt+Shift+A` AppReader, `Alt+Shift+D` DocReader. Live Text View: `CapsLock+E` (desktop; laptop variant differs by guide version) or layered `CapsLock+Space, M, E` | No exact chord; only mnemonic similarity (R/T/D words) |
| SuperNova | Read from Here (speech+highlight), Line View (ticker), Doc Reader (reflow), Enhanced Read from Here | `Numpad Plus` start Read from Here, `Space` pause/resume, `Esc`/`Ctrl` stop; `CapsLock+Numpad Plus` Doc Reader; Line View `Space` start/stop, arrows/page/Home/End navigation, `Esc` exit; Enhanced Read from Here `Ctrl+CapsLock+1` | No exact chord |
| MAGic (with speech option) | Speech reading commands, Text Viewer; no separate AppReader/DocReader/Ticker modes | MAGic key defaults to CapsLock; Read All from Location `Insert+DownArrow` or `MAGic Key+A` or `MAGic Key+LeftClick`; read line/sentence/paragraph `MAGic Key+L/S/P`; Text Viewer `MAGic Key+Ctrl+V` | No exact chord |
| JAWS / Fusion | JAWS Say All and reading commands; Fusion adds ZoomText's AppReader/DocReader/Live Text | JAWS `Insert+DownArrow` Say All, `Ctrl` stop, Insert/numpad reading keys; Fusion uses ZoomText keys above | No exact chord |
| Narrator | Direct read-from-cursor/document commands; no separate Ticker/reflow reader | Narrator key (`CapsLock`/`Insert`): `Narrator+R` read from cursor, `Narrator+Ctrl+R` or `Narrator+DownArrow` start document, `Narrator+C` read document, `Ctrl` stop, `Narrator+Ctrl+...+/-` rate | No exact chord (Narrator key is not Ctrl+Shift) |

Takeaway: competitor research does **not** justify changing our chords to avoid other assistive
products; there is no shared chord. The actual conflicts are inside the NVDA add-on ecosystem and
with Windows-level keyboard hooks/registrations.

## 4. Conflicts with third-party NVDA add-ons (audited pre-change defaults)

The conflicts below are exact default-chord duplicates for the original R/T/D/Space/X defaults in
global plugins. Because only one script receives a duplicated gesture and which one depends on
plugin load order, a user with the other add-on installed can find one of the two commands
silently non-functional. The add-on's own test
`tests/test_release.py::test_global_plugin_gestures_are_unique` only checks uniqueness within this
add-on. Residual rare overlaps of the adopted H/B/V/Enter/X defaults are listed in §9.

| Visual Tools default | Conflicting add-on / default gesture | Evidence |
|---|---|---|
| `NVDA+control+shift+r` (Read from Here) | **NAO (NVDA Advanced OCR)**: `NVDA+Shift+Ctrl+R` takes a full-screen screenshot and OCRs it (also `NVDA+Shift+Ctrl+W` for current window) | `sharkboyto/nao`, `addon/globalPlugins/nao/__init__.py` (`gesture="kb:NVDA+shift+control+R"`) and README |
| `NVDA+control+shift+t` (Ticker) | **nvda-translate**: `nvda+shift+control+t` toggles translation; **LocalTranslateAccess** (ReaperAccessible): `NVDA+Ctrl+Shift+T` opens translation menu | `yplassiard/nvda-translate` raw `__init__.py` (`__gestures = {"kb:nvda+shift+control+t": "toggleTranslate", ...}`); `reaperaccessible/NVDA-AddonsAccess` README |
| `NVDA+control+shift+d` (Document Reader) | **ApplicationDictionary**: `NVDA+Control+Shift+d` opens the application-specific dictionary dialog | NVDA Add-on Store listing `addonId=applicationDictionary`; `jkinnunen/applicationDictionary-` README |
| `NVDA+control+shift+space` (Pause/Resume) | **Enhanced Object Navigation** (Emil-18): `NVDA+shift+control+space` toggles navigation mode in any application | `Emil-18/enhanced-object-navigation` README |
| `NVDA+control+shift+x` (Stop) | No default collision found in public add-on docs/store listings (not proof that none exists; could be an obscure add-on) | Public searches 2026-12-26 |

The `NVDA+control+shift+<letter>` space is a common add-on convention; other examples confirm how
crowded it is: NVDA Remote uses `NVDA+control+shift+c` (Push Clipboard; already noted in the
design), Empathetic/accessible bundles use `NVDA+Ctrl+Shift+P` (AudioManagerAccess),
`NVDA+Ctrl+Shift+A` (ToneTunerAccess), `NVDA+Ctrl+Shift+Enter` (AgendaAccess),
`NVDA+Ctrl+Shift+O/L/F/E` (SpeakWriteAccess), `NVDA+Control+Shift+H` (A11yVR),
`NVDA+CTRL+SHIFT+H/J/K/L` (YoutubePlay), and NAO also uses `NVDA+Shift+Control+W`.
No single letter in this family can be proven collision-free across an open add-on ecosystem.

## 5. Common software: global hooks versus app-local shortcuts

### 5.1 System-wide / global hooks and registrations

These are the conflicts that matter even while NVDA is running, because another component can
consume or claim the chord before NVDA's add-on scripts see it.

| Software | Default global shortcuts | Relation to our defaults |
|---|---|---|
| **AMD Radeon Software / ReLive** (Adrenalin; versions differ) | Must include Ctrl and/or Alt. ReLive/Recording defaults documented across official and vendor guides include `Ctrl+Shift+R` (toggle recording), `Ctrl+Shift+S` (instant replay), `Ctrl+Shift+G` (streaming), `Ctrl+Shift+E` (screenshot/record), `Ctrl+Shift+M` (microphone), `Ctrl+Shift+C` (camera), `Ctrl+Shift+L` (performance logging), plus `Ctrl+Shift+O/I/J/U` (overlay/screenshot/GIF/replay in newer guides), `Alt+R` (Radeon overlay), `Alt+Z` (toolbar), `Alt+L/K` (Anti-Lag/Boost). All are configurable or can be unbound. | **R is directly affected**: confirmed on the audit machine (`amdihk64.dll` hook loads into GUI applications; `NVDA+Ctrl+Shift+R` never reaches NVDA; `RegisterHotKey` probe shows Ctrl+Shift+R free, so this is a low-level hook, not a registered hotkey). Public reports show the same driver hook breaking Ctrl+Shift+C in Inventor, Ctrl+Shift+S in Photoshop, and Ctrl+Shift+I/J/M in Firefox when non-NVDA apps expect those chords. At audit time T/D/Space/X were not in AMD's default list (and the adopted H/B/V/Enter/X are outside it); any user can still remap AMD hotkeys onto any chord. |
| **Microsoft Teams desktop** (new/classic versions vary) | Official shortcut list: `Ctrl+Shift+R` open meeting chat from meeting notification, `Ctrl+Shift+D` decline call/decline screen share, `Ctrl+Shift+A/S` accept video/audio call, `Ctrl+Shift+J` join meeting toast, `Ctrl+Shift+Space` go to sharing toolbar, `Ctrl+Shift+M` mute, `Ctrl+Shift+E` share tray, `Ctrl+Shift+K/L/H/U/O/Y/P` other meeting/chat actions; notification calls use `Alt+R` answer / `Alt+Shift+R` decline on Windows desktop. An OST PR (#334) reports Teams desktop registers `Ctrl+Shift+Space` and `Ctrl+Shift+A/S/D/J/R` with the OS so call keys work while another app has focus; Superuser/Microsoft Q&A/Windhawk discussions document Teams' Ctrl+Shift+Space conflicting with Word/Visual Studio even when Teams is unfocused. | **R, D, and Space are potential conflicts** when Teams desktop is running; exact behavior is version-dependent and was not reproduced on the audit PC (Teams was not active in the failing log). Ctrl+Shift+X is documented in Teams' compose section as expand compose box (app-local compose context, not among the reported OS-wide call keys). |
| **Slack desktop** | `Ctrl+Shift+Space` toggles huddle mute, `Ctrl+Shift+H` starts/ends huddle, `Ctrl+Shift+J/E/Y/N/K` other shortcuts. Slack documentation does not make these system-wide; third-party mute guides confirm huddle mute only works while Slack is focused. | Low risk: only matches `NVDA+control+shift+space` if Slack has focus and NVDA does not consume the chord, or if another hook steals it first. |
| **NVIDIA App / GeForce overlay** | `Alt+Z` overlay, `Alt+F9` record, `Alt+F10`/`Alt+Shift+F10` instant replay/save, `Alt+F1` screenshot, `Alt+F2` photo mode, `Alt+R` stats overlay, `Alt+Shift+R` cycle stats | No `Ctrl+Shift+letter` defaults; our chords do not include Alt except the inherited magnifier pan chords (arrows, not these keys). No conflict found. |
| **Xbox Game Bar** | `Win+G` open, `Win+Alt+R` record, `Win+Alt+PrtSc` screenshot, `Win+Alt+T/M/B/G` etc. | No Win-key chords in our defaults. No conflict found. |
| **OBS Studio** | Record/stream/scene/mute/replay hotkeys are unassigned by default; users assign their own global hotkeys (community cheat sheets often suggest `Ctrl+Shift+R/P/L/B` as examples, not defaults) | No out-of-the-box conflict; user-assigned OBS hotkeys can conflict with any chord. |
| **Other common tools** | Zoom's default mute is `Alt+A` (usually focused); Discord mute `Ctrl+Shift+M` focused; Steam F12 screenshot / Shift+Tab overlay; Intel graphics legacy `Ctrl+Alt+arrow`; PowerToys defaults are Win-based; Windows 11 uses `Win+Plus/Esc` for Magnifier and `Win+Ctrl+M` settings. Custom AutoHotkey/Keyboard Manager/recorder rules can claim any chord. | No default global conflict found for our reading chords beyond AMD/Teams; absence is not proof for every third-party utility or user customization. |

### 5.2 App-local shortcuts (normal NVDA consumption prevents conflict)

These are listed for completeness and for diagnosis: they only fire when the application itself
has focus and no earlier hook consumes the keys. With NVDA's keyboard hook working normally, an
NVDA modifier chord is consumed by NVDA and never reaches the focused app. They become relevant
mainly when a low-level hook steals the chord first (as AMD does) or if the user remaps a command
to a non-NVDA chord.

| App | Overlapping app-local shortcuts |
|---|---|
| Browsers (Chrome/Edge/Firefox) | `Ctrl+Shift+R` hard reload (Firefox `Ctrl+F5`/`Ctrl+Shift+R`), `Ctrl+Shift+T` reopen closed tab, `Ctrl+Shift+D` bookmark all tabs (Chrome/Edge), `Ctrl+Shift+B` bookmarks bar (Chrome/Firefox) |
| VS Code | `Ctrl+Shift+X` Extensions view, `Ctrl+Shift+Space` parameter hints, `Ctrl+Shift+T` reopen closed editor, `Ctrl+Shift+B` run build task |
| Microsoft Word / Excel / PowerPoint | `Ctrl+Shift+Space` nonbreaking space (Word) / select entire worksheet (Excel), `Ctrl+Shift+D` double underline (Word), `Ctrl+Shift+S` apply styles (Word); PowerPoint uses unmodified `Ctrl+Shift+S` in running slideshow as an NVDA app-module command |
| Firefox/foobar/other app modules | NVDA's own app-module commands use unmodified `control+shift+r/e/t` (foobar2000), `control+shift+a/c/o/w` (Poedit), `control+shift+s` (PowerPoint) — not exact NVDA+control+shift reading chords |
| Teams/Slack (when focused) | Ctrl+Shift+R/D/Space etc. as listed in §5.1; Slack huddle mute etc. |

## 6. Root cause of the observed Read from Here failure

On the audit machine (NVDA 2026.3.3, default Insert NVDA key, no custom `gestures.ini`), physical
`NVDA+Ctrl+Shift+R` produced no `Visual Tools: reading command toggle_in_place` log line even
though `Ctrl+Shift+T` and `Ctrl+Shift+D` reached the add-on and worked in Notepad++ and Firefox.
The same add-on/config in an isolated test NVDA instance handled injected R correctly. AMD
Radeon Software processes were running and `amdihk64.dll` was loaded in GUI processes; a
`RegisterHotKey` probe confirmed `Ctrl+Shift+R` was not registered, pointing to AMD's low-level
keyboard hook consuming the physical chord before NVDA handled it. This is outside add-on code:
the add-on cannot restore a key event that never reaches NVDA. Mitigations are to change the
default chord, or to have the user clear/remap the AMD ReLive recording/streaming hotkeys (AMD
Software → Settings → Hotkeys / Record & Stream; unbind or change `Ctrl+Shift+R` and the other
ReLive combinations).

## 7. Risk assessment and recommendation

The table assesses the pre-change R/T/D/Space/X defaults; the adopted set is separately listed in
§9.

| Chord | Stock NVDA core | Known add-on conflict | Known global-hook risk | App-local overlaps | Assessment |
|---|---|---|---|---|---|
| `NVDA+control+shift+r` | Free | NAO | AMD ReLive (confirmed), Teams notification/chat key (reported global registration) | Browsers hard reload | High; confirmed failure |
| `NVDA+control+shift+t` | Free | nvda-translate, LocalTranslateAccess | None found in AMD/Teams/NVIDIA etc. defaults | Browsers reopen tab, VS Code reopen editor | Medium-high (popular add-ons) |
| `NVDA+control+shift+d` | Free | ApplicationDictionary | Teams decline-call key (reported OS-registered) | Chrome bookmark all tabs, Word double underline | Medium-high |
| `NVDA+control+shift+space` | Free (math's Ctrl+Shift+Space is not NVDA-modified) | Enhanced Object Navigation | Teams sharing-toolbar key (reported global registration and cross-app conflict) | Slack huddle mute (focused), Word/Excel | High |
| `NVDA+control+shift+x` | Free | None found | None found | Teams compose expand, VS Code Extensions | Low (keep) |
| Magnifier `NVDA+shift+...` and `NVDA+alt+arrows` | Built-in magnifier defaults | None found | Alt shortcuts can close menus (#20951); Windows Magnifier uses Ctrl+Alt pan / Shift+Alt resize-lens chords (add-on refuses to run alongside Windows Magnifier) | Alt+Shift+arrows lens resize in Windows Magnifier | Intentional inherited behavior; documented mitigation |

### Options

1. **Keep current defaults, add conflict guidance (minimum change).** Keep R/T/D/Space/X and
   document the AMD ReLive workaround, Teams risk, and add-on collisions/remapping in help pages.
   This preserves the existing mnemonics and tests, but R remains broken for any user with AMD
   ReLive defaults enabled and with NAO; T/D/Space remain silently conflicting for users with the
   add-ons or Teams registrations above.
2. **Adopted 2026-12-26: move to lower-collision defaults within the same NVDA+control+shift
   family.** This avoids the known AMD/Teams global chords and the popular add-on defaults while
   keeping direct, remappable NVDA gestures and no Alt/plain keys:

   | Command | Adopted default | Mnemonic | Known residual overlaps |
   |---|---|---|---|
   | Read from Here | `NVDA+control+shift+h` | H = Here | Rare add-ons A11yVR 0.2.0 and YoutubePlay use exact `NVDA+Control+Shift+H`; Windows Magnifier previous sentence uses `Modifier+H` only if its reading modifier is changed to CapsLock/Insert |
   | Ticker | `NVDA+control+shift+b` | B = Bar / Běžící řádek | No global-plugin add-on default found; Eclipse Enhance handles Ctrl+Shift+B in Eclipse without NVDA, and Enhanced Object Navigation uses Ctrl+Shift+B only inside its modal navigation mode; VS Code build / browser bookmarks bar are app-local |
   | Document Reader | `NVDA+control+shift+v` | V = Viewer | No `NVDA+control+shift+v` default found; Terminal Access and XPlorer use `NVDA+Shift+V` (different chord) |
   | Pause/resume | `NVDA+control+shift+enter` | transport Enter | Rare add-on AgendaAccess uses exact `NVDA+Ctrl+Shift+Enter`; Windows Magnifier reading start/pause/resume is `Modifier+Enter` only when configured to CapsLock/Insert |
   | Stop | `NVDA+control+shift+x` | unchanged | None found |

   None of H/B/V/Enter/X is in AMD ReLive's documented Ctrl+Shift+letter defaults or Teams'
   documented/global call keys. No set can be proven conflict-free against every third-party
   add-on or user-defined hotkey, so help pages must still explain remapping and conflicts.
3. **Non-letter fallback if maximum collision resistance matters more than mnemonics.** Use
   `NVDA+control+shift+F`-keys (e.g. F2–F8; core currently binds `NVDA+control+shift+F1` only
   and F12 is reserved by Windows debugger conventions) or `Enter`/`Home`/`End` combinations.
   Public searches found no known global-hook defaults on Ctrl+Shift+function keys, and few or no
   add-on defaults. Trade-off: no letter mnemonics and laptop Fn-row keys are less ergonomic for
   low-vision users. This is not recommended as the primary set unless the user prefers it.

Independent of the choice, the help pages should gain a troubleshooting item explaining that
NVDA gestures can be consumed by graphics/meeting utilities before NVDA sees them (with AMD
ReLive as the concrete example), how to check with Input Help, and how to remap the Visual Tools
command in NVDA → Preferences → Input Gestures → Visual Tools. That troubleshooting item is
included in the English and Czech help pages.

## 8. Sources

NVDA and NV Access:

- NVDA 2026.3.3 Commands Quick Reference (installed `documentation/en/keyCommands.html`; also
  https://download.nvaccess.org/documentation/en/keyCommands.html)
- NV Access, *Low Vision Users* (built-in magnifier keys):
  https://www.nvaccess.org/get-help/low-vision-users
- NVDA Add-on Development Guide, script lookup order and command conflicts:
  https://github.com/nvdaaddons/devGuide/wiki/NVDA%20Add-on%20Development%20Guide
- NVDA issue #15242 (report add-on gesture collisions at load time):
  https://github.com/nvaccess/nvda/issues/15242
- Check Input Gestures add-on: https://github.com/grisov/checkGestures

Third-party NVDA add-ons:

- NAO (NVDA Advanced OCR): https://github.com/sharkboyto/nao (README and
  `addon/globalPlugins/nao/__init__.py`)
- nvda-translate: https://github.com/yplassiard/nvda-translate
- ApplicationDictionary: NVDA Add-on Store `addonId=applicationDictionary` and
  https://github.com/jkinnunen/applicationDictionary-
- Enhanced Object Navigation: https://github.com/Emil-18/enhanced-object-navigation
- ReaperAccessible NVDA-AddonsAccess (LocalTranslateAccess, AudioManagerAccess,
  ToneTunerAccess, SpeakWriteAccess, AgendaAccess): https://github.com/reaperaccessible/NVDA-AddonsAccess
- A11yVR 0.2.0 release notes: https://github.com/Equal-Entry/A11yVR-official/releases/tag/nvda-addon-v0.2.0
- YoutubePlay: https://github.com/DalisonCPU/YoutubePlay
- keyRemapper: https://github.com/audioses/keyRemapper

Other assistive products:

- Microsoft, *How to use Magnifier reading*:
  https://support.microsoft.com/en-us/windows/how-to-use-magnifier-reading-59d049ba-8434-9d04-34f2-2e00f11c5cb8
- Microsoft, *Keyboard shortcuts for Magnifier*:
  https://support.microsoft.com/en-us/accessibility/windows/magnifier/keyboard-shortcuts-for-magnifier
- Freedom Scientific, *ZoomText Hotkeys*:
  https://www.freedomscientific.com/training/zoomtext/zoomtext-hotkeys
- ZoomText User Guide (English US, 2026):
  https://support.freedomscientific.com/content/documents/manuals/ZoomText/ZoomText_User_Guide_English_US.pdf
- SAST, *ZoomText - Command hotkey shortcuts*:
  https://sastltd.zohodesk.eu/portal/en/kb/articles/zoomtext-command-hotkey-shortcuts
- ZoomText 10 hotkeys handout (legacy Alt+Shift+A/D):
  https://accessinghigherground.org/handouts/zoomtext/ZoomText%20Hotkeys.pdf
- Dolphin, *SuperNova Hotkeys*: https://yourdolphin.com/page?id=198
- Freedom Scientific, *MAGic Keystroke Cards*:
  https://www.freedomscientific.com/content/documents/manuals/MAGic/MAGic-Keystroke-Cards.pdf
- Freedom Scientific, *MAGic Quick Start Guide*:
  https://support.freedomscientific.com/content/documents/manuals/MAGic/MAGic-Quick-Start-Guide.pdf
- Freedom Scientific, *JAWS Quick Start Guide*:
  https://support.freedomscientific.com/Content/Documents/Manuals/JAWS/JAWS-Quick-Start-Guide.pdf
- Microsoft, *Appendix B: Narrator keyboard commands and touch gestures*:
  https://support.microsoft.com/en-us/accessibility/windows/narrator/appendix-b-narrator-keyboard-commands-and-touch-gestures

Common software:

- AMD, *Capture and Stream Gameplay Using AMD Radeon ReLive*:
  https://www.amd.com/en/resources/support-articles/faqs/DH-023.html
- AMD, *Using Radeon Overlay*:
  https://www.amd.com/en/resources/support-articles/faqs/DH-026.html
- AMD Radeon ReLive shortcut reference (defaults by version):
  https://defkey.com/amd-radeon-relive-shortcuts and
  https://manuals.plus/m/0729e46994f0258b47557e6bbfab83310e7edc4b11194d55ae9b085ef1dfe70f
- AMD ReLive conflict reports:
  https://www.bdgroup-lab.com/article/amd-relive-and-inventor-shortcut-conflict ,
  https://discourse.mozilla.org/t/do-something-with-conflicting-keybinds-on-windows-in-firefox/108853
- Microsoft, *Keyboard shortcuts for Microsoft Teams*:
  https://support.microsoft.com/en-us/accessibility/teams/keyboard-shortcuts-for-microsoft-teams
- Microsoft, *Answer a call with the keyboard in Microsoft Teams*:
  https://support.microsoft.com/en-us/teams/notifications-settings/answer-a-call-with-the-keyboard-in-microsoft-teams
- OST PR #334 describing Teams OS-wide call keys:
  https://github.com/RandyNorthrup/ost/pull/334
- Teams Ctrl+Shift+Space conflict reports:
  https://superuser.com/questions/1804763 ,
  https://learn.microsoft.com/en-us/answers/questions/5227799 ,
  https://github.com/ramensoftware/windhawk-mods/discussions/1503
- Slack keyboard shortcuts: https://slack.com/help/articles/201374536-Slack-keyboard-shortcuts
- Slack huddle mute behavior: https://mutedeck.com/fix/slack-huddle-mute-shortcut
- NVIDIA App performance/latency overlay shortcuts:
  https://nvidia.custhelp.com/app/answers/detail/a_id/5084/~/nvidia-app-in-game-performance-and-latency-overlay
- Microsoft, *Windows keyboard shortcuts for accessibility* (Magnifier, Game Bar):
  https://support.microsoft.com/en-us/accessibility/windows/windows-keyboard-shortcuts-for-accessibility
- OBS Studio keyboard shortcuts (no default record/stream hotkeys):
  https://obsproject.com/kb/keyboard-shortcuts
- Firefox keyboard shortcuts (hard reload): https://support.mozilla.org/en-US/kb/keyboard-shortcuts-perform-firefox-tasks-quickly

## 9. Decision and implementation (2026-12-26)

The user approved option 2. The reading defaults are now:

| Command | Final default gesture | Mnemonic |
|---|---|---|
| Start/switch/stop Read from Here | `NVDA+control+shift+h` | H = Here |
| Start/switch/stop Ticker | `NVDA+control+shift+b` | B = Bar / Běžící řádek |
| Start/switch/stop Document Reader | `NVDA+control+shift+v` | V = Viewer |
| Pause or resume reading | `NVDA+control+shift+enter` | transport Enter |
| Stop reading | `NVDA+control+shift+x` | unchanged |

Updated in the same change: `addon/globalPlugins/nvdaVisualTools/__init__.py`, English and Czech
`addon/doc/<lang>/readme.html` command tables and troubleshooting, `tests/test_release.py`,
`docs/ASSISTIVE_READING_MODES_DESIGN.md` §3.1, `docs/DESIGN.md`, `docs/M6_READING_REPORT.md`
(historical note), `docs/M7_READING_REPORT.md`, `docs/M8_TICKER_REPORT.md`,
`docs/M9_READER_REPORT.md`, `docs/IMPLEMENTATION_PLAN.md`, and `CHANGELOG.md`. No user-facing
source strings were added, so the localization catalogs did not change.

Residual risk of the final set: H has rare exact overlaps with A11yVR 0.2.0 and YoutubePlay
(`NVDA+Control+Shift+H`), and Windows Magnifier previous-sentence uses `Modifier+H` if the user
sets its reading modifier to CapsLock/Insert; B has no global-plugin default found (Eclipse Enhance
recognizes non-NVDA Ctrl+Shift+B in Eclipse and Enhanced Object Navigation reserves Ctrl+Shift+B
inside its modal navigation mode); V has no `NVDA+control+shift+v` default found (Terminal Access
and XPlorer use `NVDA+Shift+V`); Enter has a rare exact overlap with AgendaAccess
(`NVDA+Ctrl+Shift+Enter`) and Windows Magnifier start/pause/resume uses `Modifier+Enter` when its
reading modifier is changed to CapsLock/Insert; X has no default collision found. None of
H/B/V/Enter/X is among AMD ReLive's documented defaults or Teams' documented call/sharing keys,
and AMD ReLive hotkeys remain user-configurable. Because external low-level hooks and arbitrary
add-ons cannot be globally proven absent, the help troubleshooting item and remapping guidance
remain part of the release.

Verification for this change: `python -m unittest discover -s tests` passes all 323 tests;
`tools\verify\run.ps1 -SkipLive` passes unit/static/release tests and `py_compile`; the bundle is
rebuilt and installed into the local NVDA add-on directory. An isolated live NVDA 2026.3.3
gesture probe confirmed that all five new chords are listed in Input Gestures mappings and
resolve to the expected Visual Tools scripts, and that the old R/T/D/Space chords no longer
resolve to this add-on. The full live regression (`tools\verify\run.ps1 -SkipUnit`, 21 steps)
passed 20/21; the single failure was `m3-follow`, where the fixture window was not focused
(`follow SKIPPED: target window is not focused`), reproduced standalone and unrelated to reading
gestures or this change; all other live checks including both panel probes passed. Live physical
key verification of all five new chords (including Input Gestures remapping/desktop/laptop
layouts) and the third-party add-on matrix remain manual release-matrix items.
