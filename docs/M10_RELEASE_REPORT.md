# M10 — Combined reading hardening and feature release report

> **Status (2026-12-27):** M10 automated hardening, audits, and packaging are complete on
> `feature/assistive_reading`; the manual environment matrix, Add-on Store submission, tag/push,
> and release review remain pending. This report records the automated M10 scope; historical
> M7–M9 evidence remains in `M7_READING_REPORT.md`, `M8_TICKER_REPORT.md`, and
> `M9_READER_REPORT.md`.
>
> **Post-review hardening (2026-12-28):** a four-part code review (reading, magnifier, core/UI,
> test coverage) drove a follow-up hardening pass — event-driven magnifier tracking (200 ms
> safety poll + slow-query backoff), adaptive highlighter polling (100→400 ms idle decay),
> debounced keystroke settings saves, off-primary-display announcement, magnifier reset-failure
> escalation, mid-session highlighter render-fault recovery, input-transform degradation, a
> WM_PAINT-storm guard, and a full swallowed-exception logging sweep (no content in any log
> message). Product decisions applied: Document Reader keeps reading its saved copy when the
> source changes but announces it once; the dead transform conflict probe was removed (it
> requires `MagInitialize`, which would disturb the shared magnification session) and conflict
> detection now always uses the Windows Magnifier window check, re-scanned about every five
> seconds while running and skipping the Magnification API's own in-process host window;
> uninstall preserves suppression snapshots of profiles whose restore failed. Final tree
> evidence (2026-12-28, NVDA 2026.3.3): **423 unit/static/release tests pass**;
> `tools\verify\run.ps1` **27/27 PASS** including the four new live scenarios (synth switch
> mid-utterance, removal while reading, live Ticker/Reader settings; logs:
> `%TEMP%\opencode\vt-verify-run-20261228-014427\`); all **32 reading/ticker/reader scenarios
> pass** (logs: `%TEMP%\opencode\vt-final-verification-3\`); 279 translated messages
> (`msgfmt --check` pass); bundle rebuilt `nvdaVisualTools-1.0.0.nvda-addon` (193,616 bytes,
> 38 entries, SHA-256 `1fbc78cfc636c96b21a9513aa31465680dc4fd871d4de5a5bdddc490b120c802`).

> **Highlighter settings relocation (2026-12-29, user feedback):** the outline highlighting
> settings moved from the separate panel under Settings → Vision into the main Visual Tools
> settings panel (embedded "Outline Highlighting" section, same flat pattern as the Reading
> section). The Vision entry remains as a redirect stub pointing to the new location.
> **Configuration compatibility:** the storage keys (`vision/nvdaVisualToolsHighlighter`,
> including per-profile overrides and the framework-managed `enabled` key) are unchanged, so
> updates from older versions — and reverts to them — require no migration and lose nothing.
> The embedded section drives the provider through a minimal `VisionProviderStateControl`
> adapter over NVDA's public `vision.handler` API (fails closed when vision is unavailable).
> Unit coverage grew to 429 tests (embedded section, adapter fail-closed/routing, redirect
> stub, single-save semantics, validation propagation); the live panel probes verify the
> embedded controls and the redirect in both EN and CS. Full re-verification (2026-12-29,
> NVDA 2026.3.3): `tools\verify\run.ps1` **27/27 PASS** (logs:
> `%TEMP%\opencode\vt-verify-run-20261229-202522\`); 280 translated messages
> (`msgfmt --check` pass); bundle rebuilt `nvdaVisualTools-1.0.0.nvda-addon` (194,826 bytes,
> 38 entries, SHA-256 `91aeec55de923fb5580c8b0b6a4e69c2c44b2167d0331a384aca456fc001034c`).

> **Built-in exclusivity confirmation (2026-12-29, user feedback):** enabling the add-on
> magnifier or outline highlighter in the Visual Tools settings panel while NVDA's corresponding
> built-in feature is active now asks for confirmation before the built-in feature is turned off
> for the session (declining keeps the built-in running and the add-on feature off; a failed
> dialog fails closed). The add-on highlighter suppression is also enforced by a recurring 2 s
> runtime guard while suppression is active (closing the window where NVDA's Vision settings
> dialog starts the built-in provider before OK); a manual built-in re-enable is stopped,
> announced, and remembered as the new snapshot via the save guard. Coordination uses new
> `isBuiltInMagnifierActive()` / `isBuiltInHighlighterActive()` helpers that account for config,
> active provider/API state, and suppression snapshots. Unit coverage is now **443 tests**;
> catalogs have **284 translated messages** (`msgfmt --check` pass); the live panel probes pass
> in EN and CS; `tools\verify\run.ps1` **27/27 PASS** (logs:
> `%TEMP%\opencode\vt-verify-run-20261229-211458\`); bundle rebuilt
> `nvdaVisualTools-1.0.0.nvda-addon` (196,627 bytes, 38 entries, SHA-256
> `27fdd2c50b0d136c91bd1f177d2ca28fbb9196e90e37d323529c88d52889dc1d`). Live-scenario note:
> the 32-scenario batch passed 31/32 (`reader/switch` hit a Document Reader READER→InPlace
> source-focus-restore timing flake: two `focus_changed` events where the expected-event window
> consumes one); the same flake reproduces on the pre-change commit (3/4 runs of
> `reader/manual-switch`) and passes on repeated isolation runs, so it is a pre-existing live
> probe fragility, not a regression from this change.

> **Settings ordering, localization verification, and test cleanup (2026-12-29, user feedback):**
> the Outline Highlighting section now appears before the Reading section in the Visual Tools
> settings panel (verified by unit test, static release test, EN/CS help, and the live panel
> probe's section-order check). Czech localization was audited: `tools\update-translations.ps1`
> regenerates `nvda.pot`/`nvda.po` with identical entries and translations (284/284, no fuzzy or
> untranslated entries), every source string resolves to its Czech translation in the compiled
> `.mo` (0 missing, 0 mismatched), and the positional-help, manifest, and readme resources match
> the English structure. All live test harnesses now compile `nvda.po → nvda.mo` when staging
> the add-on (`Update-StagedAddonCatalog` in `tools\verify\common.ps1`), so a stale or missing
> gitignored `.mo` can no longer surface English strings in tests; the panel probe also verifies
> runtime translation of the new built-in warning strings in both EN and CS. The Windows
> Magnifier conflict check now switches the magnifier it starts off via its toggle hotkey
> (with a graceful/force fallback) and verifies exit, leaving no `magnify.exe` process and
> `ScreenMagnifier\RunningState = 0` after the suite. Final verification: **445 unit tests
> pass**; `tools\verify\run.ps1` **27/27 PASS** (logs:
> `%TEMP%\opencode\vt-verify-run-20261229-225500\`); bundle rebuilt
> `nvdaVisualTools-1.0.0.nvda-addon` (196,655 bytes, 38 entries, SHA-256
> `21c16afcae9ebfee52fdef2b3b9c636e63df4600d8a824e4799ca279efe42016`).

> **Scroll-aware magnifier tracking (2026-12-30, user feedback):** mouse-wheel scrolling in a
> scrollable area (for example the settings category list in NVDA's own settings window) moved the
> magnified view along with the focused item, cancelling the user's scroll. Root cause: wheel
> scrolling fires no NVDA event, so the change was discovered only by the 200 ms safety poll, which
> re-centered the view on the focused item's new on-screen position. Tracking now distinguishes
> event-announced changes (focus/caret/review/navigator moves reported by NVDA events: still
> re-center immediately, unchanged behavior) from poll-only scroll drift: while the drifted
> position stays inside the magnified view the drift is absorbed and the view stays still; once it
> reaches the edge of the view, the view pans minimally (`geometry.includeSourceRect`) to keep it
> visible instead of re-centering (Windows Magnifier/ZoomText-style edge tracking). Mouse tracking
> is unaffected, an unknown viewport fails safe to the pre-existing follow behavior, and the
> reading-follow lease bypasses tracking entirely. No settings, configuration keys, or translatable
> strings changed. Verified by **458 unit tests** (+13: geometry minimal pan; drift
> absorption/follow for focus, review, and navigator; event-driven changes still re-centering;
> fail-safe paths; controller minimal-pan and viewport wiring) and a new live probe
> (`tools\verify\magnifier-drift.ps1`, suite step 28): inside a real NVDA it wheel-scrolls a
> focused list without moving the mouse (wheel messages posted straight to the list) and verifies
> the view stays exactly still while the item remains inside it (live log line "absorbed … scroll
> drift inside the view"), plus injected poll-only review drift in and out of the view verifying
> absorption and the exact minimal pan; the probe pins the navigator to the list item and re-centers
> via `applySettings()` for a clean baseline, with one recorded retry if desktop interference
> breaks an attempt's preconditions. `tools\verify\run.ps1` **28/28 PASS** (logs:
> `%TEMP%\opencode\vt-verify-run-20261229-235358\`; the drift step passed cleanly with no retry;
> 8 additional consecutive standalone probe passes). Bundle rebuilt
> `nvdaVisualTools-1.0.0.nvda-addon` (198,695 bytes, 38 entries, SHA-256
> `1e427b93b4d79b50987287a88cd1f90be6fda9d95e05418ee692190c93e687dd`). EN/CS help and the
> changelog describe the refined behavior. Not yet verified: the exact mouse-wheel scenario in the
> user's Czech NVDA session and other real applications (Word, browsers) - pending manual
> retesting with the rebuilt bundle.

> **Browse-mode outline of whole elements (2026-12-31, user feedback):** in browse mode the
> add-on outlined only the first character when quick navigation moved to a heading (for example
> with `h` on a web page), while NVDA's built-in Visual Highlight outlines the whole heading.
> Investigation against installed NVDA 2026.3.3 (bytecode of `vision/util.pyc`,
> `NVDAHighlighter.pyc`, `visionHandler.pyc`, `browseMode.pyc` plus live baseline
> `browse-probe.ps1 -Mode builtin` in Edge) showed that NVDA's browse mode uses two contexts:
> `NAVIGATOR` is the element at the virtual caret (`getObjectRect(api.getNavigatorObject())` —
> for a heading the whole heading rectangle) and `BROWSEMODE` is the virtual caret character
> (`getCaretRect` expands the collapsed caret by one character). The built-in updates
> `NAVIGATOR` on every `post_reviewMove`, including `Context.CARET` (which NVDA 2026.3 sends when
> the browse-mode caret moves through `api.setReviewPosition(isCaret=True)`), so quick navigation
> gets a whole-heading outline next to the first-character outline. The add-on's
> `handleReviewMove` had treated every non-`Context.REVIEW` review move as edit-field
> review-following and cleared both `REVIEW` and `NAVIGATOR` whenever
> `suppressCaretOutlineInEditableFields` was enabled (the default), wiping the whole-element
> navigator outline in browse mode; only the `BROWSEMODE` character outline remained.
> Fix: `handleReviewMove` now keeps the `NAVIGATOR` outline updated on `CARET`/`MOUSE`
> review-follow moves just like the built-in, hides the implicit review/navigator outlines only
> when focus is editable and not in an active browse mode tree interceptor (so Chromium's UIA
> document, which reports editable-text capabilities, still highlights headings), and leaves
> explicit review moves unchanged. No settings, configuration keys, or translatable strings
> changed. Verified by **464 unit tests** (+6 `ReviewMoveContextTests`: browse-mode caret move
> keeps element and caret outlines, editable-state browse documents are not suppressed,
> non-browse caret move updates navigator, editable-field caret/mouse moves hide implicit
> outlines, suppression-off updates review+navigator, explicit review updates both). New live
> probe `tools\verify\browse-probe.ps1` (test-only add-on `tools\verify\browse_probe`, checker
> `tools\verify\check_browse_probe.py`; optional suite steps via `run.ps1 -IncludeBrowseProbe`,
> opening a local heading fixture in Edge's isolated incognito profile and invoking
> `treeInterceptor.script_nextHeading(None)`) passes in both `addon` and `builtin` modes across
> both Chromium browse backends seen on this machine (`ChromiumUIATreeInterceptor` and
> `ChromeVBuf`); live results match exactly: `NAVIGATOR` 78,222→817,266 (whole heading) and
> `BROWSEMODE` 78,222→102,266 (first character) for the first heading, moving to the second
> heading on the next move, with the debug log showing `contexts=NAVIGATOR,FOCUS,BROWSEMODE`.
> Built-in rendering cross-check (same probe, `-Mode builtin`, extended with `paintedRects`,
> `contextStyles` and `-ScreenshotPath`): installed NVDA 2026.3.3 `NVDAHighlighter._getDrawRects`
> iterates all enabled contexts and only merges FOCUS with NAVIGATOR when their rectangles are
> equal (`FOCUS_NAVIGATOR`); `_paint` draws a rectangle for every returned context. Live
> built-in state after `h`: enabledContexts `FOCUS,NAVIGATOR,BROWSEMODE`; paintedRects `FOCUS`
> 0,0→1920,1080, `NAVIGATOR` 78,222→817,266 (whole heading), `BROWSEMODE` 78,222→102,266 (first
> character); styles: NAVIGATOR solid pink RGB(255,2,102) width 5 margin 5, BROWSEMODE solid
> yellow RGB(255,222,3) width 2 margin 2, FOCUS dashed blue RGB(3,54,255) width 5 margin 5.
> Screenshots of heading 1 in both modes (`%TEMP%\opencode\vt-browse-shots\builtin-heading1.png`
> and `addon-heading1.png`) confirm the built-in shows the pink whole-heading outline and the
> yellow first-character outline at the same time (plus the dashed focus outline); the add-on
> draws the same two rectangles (nested red under its single default style, styleable separately
> with Target = Navigator object / Browse mode rules). The character outline is expected
> built-in behavior, not an add-on artifact.
> EN/CS help and changelog updated. Full verification: `tools\verify\run.ps1` **28/28 PASS**
> (logs: `%TEMP%\opencode\vt-verify-run-20270101-212251\`); bundle
> rebuilt `nvdaVisualTools-1.0.0.nvda-addon` (199,392 bytes, 38 entries, SHA-256
> `cb81b2540a7634b6ba8e655eb6190e7c6a7e515635360e10552cd62daaeba014`). Probe cleanup note: the
> isolated Edge profile directory is deleted best-effort; endpoint protection can keep individual
> browser data-store files locked under `%TEMP%\opencode\vt-verify\edge-profile-*`. Not yet
> verified manually in the user's own browser/NVDA session or in Firefox/other browsers.

> **Per-target highlighter switches (2027-01-01, user feedback):** NVDA's built-in Visual
> Highlight has checkboxes to switch individual highlight types off completely; the add-on only
> had rules that changed outline style. Added a **Highlighted targets** group to Settings →
> Visual Tools → Outline Highlighting with four checkboxes: *Highlight system focus*,
> *Highlight navigator object*, *Highlight browse mode cursor* (also covers math navigation,
> which is drawn in the browse-mode context), and *Highlight review cursor*. Config keys added
> to the existing `vision/nvdaVisualToolsHighlighter` section: `highlightFocus`,
> `highlightNavigator`, `highlightBrowseMode`, `highlightReview` (booleans in
> `shared.HIGHLIGHTER_PROVIDER_SPEC`, default `True`; existing configs keep every target
> enabled after updating with no migration). A disabled target is no longer queried by events
> or the position poll, its existing outline is removed immediately, and neither the default
> outline nor rules apply to it; changes are applied live on OK/Apply via `refreshSettings`
> (disabled outlines cleared, newly re-enabled targets re-queried immediately, implicit
> navigator/review outlines still respecting editable-field suppression). Five new localized
> strings (group label and four checkbox labels) added to `nvda.pot`/`nvda.po` with Czech
> translations (`Zvýrazňované cíle`, `Zvýraznit systémový fokus`, `Zvýraznit prohlížený
> objekt`, `Zvýraznit kurzor v režimu prohlížení`, `Zvýraznit čtecí kurzor`), aligned with
> NVDA's built-in Czech Visual Highlight wording (`Highlight system fo&cus` →
> `Zvýraznit &systémový fokus`, etc.) and re-rendered in a live Czech NVDA preview; catalog
> now has **289 translated messages** (`msgfmt --check` pass). EN/CS help, `docs/DESIGN.md` and
> `CHANGELOG.md` updated. Verification: **472 unit tests pass** (+8: `ContextTargetToggleTests`
> covering config defaults/load, disabled focus not queried/cleared, disabled navigator keeping
> the browse caret outline, disabled review keeping the navigator outline, disabled browse mode
> removing math too, `_setItem` refusal, and `refreshSettings` clearing/re-enabling; plus
> `HighlighterPanelTests` target switch read/save persistence); live panel probes EN and CS
> PASS (new controls, labels, default enabled states and runtime translations); a live
> NVDA+Edge run with `highlightFocus=False`, `highlightNavigator=False`,
> `highlightBrowseMode=True`, `highlightReview=False` drew only the `BROWSEMODE` outline at the
> heading character (no focus/navigator items; debug log shows only `contexts=BROWSEMODE`).
> Full suite `tools\verify\run.ps1 -IncludeBrowseProbe` **30/30 PASS** (logs:
> `%TEMP%\opencode\vt-verify-run-20270101-215251\`, includes `browse-probe-addon` and
> `browse-probe-builtin` both PASS; run before the wording-only Czech translation update).
> After the wording update, unit tests (472) and panel probes EN/CS were re-run and pass.
> Bundle rebuilt `nvdaVisualTools-1.0.0.nvda-addon`
> (200,777 bytes, 38 entries, SHA-256
> `dfdb1441f7ba1c6edb9209e536b9720994f264e31afb0a90fa80cbfa25727b37`). Not yet manually
> verified in the user's own NVDA session.

> **Branch review fixes (2027-01-01):** a two-axis review of the branch against `master` drove
> these fixes:
> - **Highlighter:** caret/mouse-follow moves outside editable fields now keep the implicit
>   review outline updated (previously hidden whenever `suppressCaretOutlineInEditableFields`
>   was on); editable-field suppression no longer applies inside an active browse-mode tree
>   interceptor (`_editableFocusRect` checks the interceptor). In browse mode the coinciding
>   review/browse caret rectangle is still drawn once. Target switches share
>   `shared.HIGHLIGHTER_TARGET_KEYS` and `settingsPanels.HIGHLIGHTER_TARGET_OPTIONS` instead of
>   repeated key lists.
> - **Built-in takeover confirmation fails closed:** `Coordinator.isBuiltInMagnifierActive` /
>   `isBuiltInHighlighterActive` return True when the state cannot be determined (including a
>   failed provider query, which now bypasses the fail-soft `_activeHighlighterIds` helper), and
>   the settings panel treats lookup exceptions as active so the confirmation is shown instead of
>   skipped. Magnifier controller now calls the required `FocusManager` interface directly (the
>   test fakes implement the full interface).
> - **Test-tooling hardening:** `browse-probe.ps1` and `magnifier-drift.ps1` clean up started
>   Edge/NVDA processes and temp profiles in `try/finally`; `vtDriftProbe.py` spaces wheel notches
>   with `wx.CallLater` (no main-thread sleep); `magnifier-conflict.ps1` tries a graceful window
>   close before the bounded toggle-hotkey fallback; both probes report exception type names only
>   and expose capability flags if built-in highlighter internals change; probe manifests carry
>   `lastTestedNVDAVersion = 2026.3.3`; new `nvda.po`/`nvda.pot` translator comments use `#.`.
>   The `keybd_event` and `PostMessageW` test-tooling exceptions are recorded in
>   `docs/SECURITY_AUDIT.md`; no forbidden construct was added to shipped `addon/` code.
> Verification: **476 unit tests pass** (+4: fail-closed coordinator/panel confirmation tests,
> updated review-move context tests); full suite `tools\verify\run.ps1 -IncludeBrowseProbe`
> **30/30 PASS** (logs: `%TEMP%\opencode\vt-verify-run-20270101-225038\`); bundle rebuilt
> `nvdaVisualTools-1.0.0.nvda-addon` (201,185 bytes, 38 entries, SHA-256
> `c03ec9f9e6dd94a5c67243032914751ba71ff339968feb6937f4c2fb83fbfe98`).

## 1. Environment

| Item | Value |
|---|---|
| Windows | Windows 11 26H2 (10.0.26300.10251) AMD64 |
| NVDA | 2026.3.3 installed (`C:\Program Files\NVDA`, build 58941) |
| Python | 3.13.17 |
| Display | 1920×1080 primary display at 125% scaling (single monitor) |
| Bundle | `addon/manifest.ini` version `1.0.0`; `minimumNVDAVersion = 2026.1.0`, `lastTestedNVDAVersion = 2026.2.0` (newest published `nvdaAPIVersions.json` API value; full automated verification ran on 2026.3.3) |

## 2. Automated M10 tasks

| Task | Status | Evidence |
|---|---|---|
| M10-T1 combined matrix (automated slice) | **pass** | `tools\verify\run.ps1` (unit/static/release + live v1/panel/logaudit checks) plus all isolated M7 Read from Here, M8 Ticker, and M9 Document Reader live scenarios below (12 + 7 + 9 scenarios); combined switches include B automatic and Manual, rollback, speech fallback/events, Continue, source close, curtain, magnifier, leases, and privacy. Manual environment rows remain in §4. |
| M10-T2 security/privacy audit | **pass** | `docs/SECURITY_AUDIT.md` audit #4: forbidden-construct scan, protected-source refusal, static identifier logging, UI/resource review, and live A/C/B log audit with zero add-on/config markers. |
| M10-T3 performance/reliability | **pass (automated scope)** | Final-code functional regression results in §3; historical per-mode 30-minute soak evidence and CPU/memory metrics in §3.3 and M7–M9 reports; fault-injection/no-retry-loop unit suites pass. Manual/long-duration environment gate remains in §4. |
| M10-T4 en/cs catalogs and help | **pass** | Catalog parity/coverage tests, `msgfmt --check --statistics` (278 translated messages, 0 fuzzy entries), hardcoded-UI-string scan, EN/CS help structure+required-content/catalog tests, live EN/CS panel probes. |
| M10-T5 packaging/maintenance | **pass (automated scope)** | `UPSTREAM.md` updated, catalog/build checks pass, clean bundle rebuilt and inspected with `tools\build.ps1`, `tests/test_bundle.py` content/exclusion checks, and isolated uninstall/restore check pass. Real Add-on Manager GUI uninstall and Store metadata remain manual. |
| M10-T6 release review/tag/store | **pending** | Requires explicit user approval and external Add-on Store submission. |

## 3. Executed automated verification (2026-12-27, NVDA 2026.3.3)

### 3.1 Unit/static/release tests and full v1 live verification

- `python -m unittest discover -s tests`: **351 tests pass** (`unit/static/release tests`,
  including the new live-fixture DPI-awareness release check).
- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\verify\run.ps1`: **23/23 PASS,
  0 failed** on the final tree (logs: `%TEMP%\opencode\vt-verify-run-20261227-231551\`). This
  includes the live log audit, all M1/M3/lifecycle/uninstall/conflict scenarios, and EN/CS panel
  probes. The `m3-follow` fixture needed the DPI-awareness fix described in §3.4; after that fix
  the complete suite was re-run clean and `m3-follow` reports `dx=150 dy=100`.
- `live-logaudit`: PASS — 55 add-on log lines, 0 document markers in add-on log lines, 0 markers in
  add-on config, 5 positive-control marker lines in NVDA core IO speech; A/C/B all consumed the
  unique markers.

### 3.2 M7/M8/M9 functional reading harnesses

All functional scenarios were re-run with isolated NVDA configurations on installed NVDA
2026.3.3 (logs under `%TEMP%\opencode\m10-reading-functional\`):

- **Read from Here (`tools\reading\run.ps1`) — 12/12 PASS:** `smoke`, `finish`,
  `follow-caret`, `protected`, `speech-unavailable`, `curtain`, `magnifier`, `leases`,
  `privacy`, `espeak`, `sapi5`, `speech-events`.
- **Ticker (`tools\ticker\run.ps1`) — 7/7 PASS:** `smoke`, `continue`, `curtain`, `magnifier`,
  `leases`, `privacy`, `source-close`. (`curtain` passed on re-run after the test-only frozen
  position timing fix described in §3.4; the other six passed in the main run.)
- **Document Reader (`tools\reader\run.ps1`) — 9/9 PASS:** `auto`, `manual`, `fallback`,
  `events`, `switch`, `manual-switch`, `magnifier`, `source-close`, `privacy`.

No add-on WARNING/ERROR/CRITICAL entries occurred in these passing scenarios; privacy scenarios
also verified zero unique marker leakage and a core IO positive control.

### 3.3 Historical 30-minute per-mode soak evidence (M7–M9)

The full 30-minute per-mode soaks were executed on NVDA 2026.3.2 in the milestone reports;
the final M10 code was additionally exercised by the complete functional harness suite above.

| Mode | Run | Result highlights |
|---|---|---|
| A Read from Here | M7 1800 s soak | 1801.1 s, 58 heartbeats, 114 sessions/starts, 1023 chunks, 4436 word boundaries, 0 errors, 0 interruptions; private usage 126.35→129.50 MB (+3.15 MB), clean leases/windows/GDI+/suppression teardown. |
| C Ticker | M8 1800 s visual soak | 1800.6 s, 59 heartbeats, 59 sessions, 16,562 visual word anchors, 59 pauses/58 resumes, 57 C↔A↔C round trips, 2 allowed source/focus interruptions, 0 unexpected errors; private +3.88 MB; ≈7.4% of one core average including NVDA baseline; clean teardown/focus. |
| B Document Reader | M9 1800 s speech/window soak | 1800.7 s, 59 heartbeats, 92 sessions (69 Automatic, 23 Manual), 69 pauses/resumes, 30 B↔C↔B switches, 2662 word boundaries, 0 errors/interruptions; private +43.61 MB (below the 50 MB guard), ≈16.3% of one core average including NVDA baseline; 0 live `ReaderWindow` objects after GC, clean teardown. |

Fault-injection/no-retry-loop behavior is covered by the accumulated unit suites
(`tests/test_renderService.py`, `tests/test_magnifierController.py`, `tests/test_reading_core.py`,
`tests/test_reading_presenter.py`, `tests/test_ticker.py`, `tests/test_reader.py`) and the live
lease/curtain/fallback/source-close scenarios.

### 3.4 Live fixture DPI awareness and probe timing fixes

On the 125% scaling test machine, PowerShell/WinForms test fixtures were DPI-virtualized while
NVDA's `EditTextInfo` point queries and screenshot coordinates are physical. This made the M7
`boundingRects` outline path raise `LookupError` (`Point with client coordinates x=-1, y=-1 ...`)
and made `m3-follow` compare logical button coordinates against physical outline pixels, even
though the add-on's production code was correct. Added `SetProcessDPIAware()` before form creation
to the shared test fixtures (`tools/reading`, `tools/ticker`, `tools/reader`, `tools/logaudit`,
and `tools/m3/button.ps1`) and to `tools/m3/run.ps1`; the log-audit fixture was also widened so
its three unique markers remain on one physical line after DPI/font scaling for Read from Here
marker-consumption checks. M7 Read from Here outline scenarios and `m3-follow` then passed on
NVDA 2026.3.3. Production source code was unchanged by this fix.

A test-only timing race in `tools/ticker/ticker_probe` was also fixed during M10 re-verification:
the curtain scenario captured the ticker word before the 250 ms Screen Curtain poll, so the
visual clock could legitimately cross one word before suspension at 240 WPM. The probe now
captures the frozen word/chunk after suspension; `ticker/curtain` passes on re-run.

### 3.5 Packaging inspection

- `powershell -NoProfile -ExecutionPolicy Bypass -File tools\build.ps1 -Version 1.0.0`:
  **PASS** — built `nvdaVisualTools-1.0.0.nvda-addon`, **184,314 bytes**, **38 entries**
  (SHA-256 `7d8d1d2b8f6323923dc902b3d629d3986274841f13f122940b4ff52645a60ca0`).
- Bundle inspection: contains `manifest.ini`, `installTasks.py`, `COPYING.txt`,
  `globalPlugins/`, `visionEnhancementProviders/`, `locale/cs/manifest.ini`,
  `locale/cs/LC_MESSAGES/nvda.mo`, and both `doc/en/readme.html` + `doc/cs/readme.html`; no
  `.po`, `.pot`, `.pyc`, backup, tests, tools, or docs-repo artifacts.
- `tests/test_bundle.py` (inside the 351-test suite) builds into a temporary path and verifies
  required runtime files, excludes development/generated files, manifest/compiled-catalog match,
  and version-mismatch rejection; `tools\m0\uninstall-check.ps1` passes in the live suite.
- `msgfmt --check --statistics addon\locale\cs\LC_MESSAGES\nvda.po`: **PASS** — 278 translated
  messages, 0 fuzzy entries; POT/PO have 278 matching entries covering all extracted source
  strings; EN/CS help pages have identical section IDs (17) and required content.

## 4. Remaining manual/release gates (not automatable here)

- **M10-T1 manual environment matrix:** real Microsoft Word/UIA/Edge/Chrome/VS Code/Java
  structured-document applications; physical 150/200% DPI and mixed-DPI dual-monitor/negative
  coordinates; portable NVDA input-transform degradation; real UAC/secure-desktop interaction;
  Add-on Store/manager GUI uninstall; real Input Gestures dialog remapping and third-party
  conflict walkthrough; native Czech proofreading.
- **M10-T2/M10-T3 release confirmation:** review of the automated audit evidence and any
  physical-environment privacy/performance observations.
- **M10-T5 final compatibility metadata / release version:** confirm whether a new feature-release
  version number is desired (manifest currently `1.0.0` release candidate) and only raise
  `lastTestedNVDAVersion` when the published API-version list supports it and the manual matrix
  evidence is complete.
- **M10-T6:** explicit user approval before commit/tag/push and Add-on Store submission/review
  follow-up.

## 5. Automated scope conclusion

All M10 tasks that can be executed and verified automatically on the available Windows/NVDA test
machine passed. The release remains a **release candidate** pending the manual environment matrix,
translator/store review, and explicit user approval to tag/push/submit.
