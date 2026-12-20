# M5 — Release report (v1.0.0)

> **Post-review update (2026-12-14):** `url`, `author`, `changelog`, and `COPYING.txt` were added;
> suppression/GDI+/startup-exclusivity/malformed-rule/screen-curtain/accessibility fixes and new
> automated tests were applied. This report remains the historical M5 evidence; the later
> integration pass is recorded below.

## Second post-review fix pass (2026-12-19)

Environment: Windows 11 Pro 25H2 (10.0.26200), 125% scaling, single 1920×1080 display, installed
NVDA 2026.3.2. This pass fixed the OpenCode standards/spec/threading review findings and then ran
the repository's live integration scripts (`tools/logaudit`, `tools/m1`, `tools/m3`,
`tools/m0/uninstall-check.ps1`) plus a restart persistence check. Those uncovered and fixed two
additional defects: `vision.handler.terminateProvider()` unconditionally disables the active
provider in config, so coordinator-initiated shutdown was erasing the add-on highlighter's enabled
setting; the helper now preserves that user setting across coordinator teardown. Optional absent
config keys (for example `rules`) no longer emit a false "invalid or missing config value" warning,
while malformed sections/values still log. A Screen Curtain restore no longer attempts a doomed
built-in magnifier start (or warns) while the curtain owns the shared API. The 2026-12-14
integration evidence below predates these edits; the changed automated/integration paths were
re-run on 2026-12-19, while the remaining environment-specific manual matrix still needs a live
walkthrough before Store submission.

| Area | Result |
|---|---|
| Automated tests | 144 pass (`python -m unittest discover -s tests`) |
| Static checks | pass: `py_compile` all add-on sources, `msgfmt --check` (133 translated messages), `git diff --check`, release forbidden-construct scan |
| Final bundle | pass: `nvdaVisualTools-1.0.0.nvda-addon`, 86,432 bytes, 35 entries; manifest `minimumNVDAVersion = 2026.1.0`, `lastTestedNVDAVersion = 2026.2.0` (store API format; manual pass covered 2026.3.2); no `.po`/`.pot`/`.pyc`/backup files |
| Live integration (2026-12-19) | pass: `logaudit` PASS (46 add-on log lines, 0 markers in add-on log/config); M1 `start`, `start-relative`, `start-filter`, `start-250`, `off`, `fuzz`, `idle`, `curtain` clean (only the expected curtain start refusal warning); M3 `suppress`, `off`, `rules`, `contexts`, `follow` (dx=150/dy=100 PASS), `none` clean with 0 add-on warnings/errors; `uninstall-check` PASS (`magnifier=True`, `NVDAHighlighter=True`, add-on unloaded, NVDA initialized); restart persistence confirmed add-on highlighter stays enabled and starts again after shut down |
| Async highlighter lifecycle | terminate is cooperative/non-blocking (posts `WM_QUIT`, hides overlay, no `join`); `isShutdownComplete` is published only after window destruction and GDI+ release; coordinator polls bounded 10 ms retries (~2 s max) before initializing the built-in; GDI+ token ownership transfers on fast disable/re-enable; stale deferred restore callbacks are invalidated by a generation counter; overlay updates use async `RedrawWindow` without `RDW_UPDATENOW`, skip painting while suspended/curtain-hidden, and post-construction termination is checked before the message loop |
| Coordinator state machine | save guard registered before built-in mutations and config set before stop; snapshot keys persisted during guarded saves (manual built-in re-enable remembered); per-profile snapshot dictionaries plus stored-snapshot fallback when session memory lacks the new profile; `post_configReset` clears snapshot keys and reconciles; runtime highlighter start schedules the post-start thread-failure check; manual re-enable of either built-in is suppressed, announced once, and remembered; unexpected stop/shutdown/conflict-status paths covered; add-on highlighter config value preserved across `terminateProvider()` side effects on shutdown/profile switch/failure recovery; missing optional config keys read silently while malformed values warn |
| Uninstall safety | `onUninstall` restores each loaded profile's built-in values from that profile's own snapshot before deleting the add-on section (non-active profiles too); missing/malformed snapshots preserve current values; legacy single flag still supported |
| Fail-closed / diagnostics | input transform stays disabled when the secure-desktop hook is unavailable (both construction and post-initialize); missing Screen Curtain module fails closed with a once-only warning; config read/write/save and remaining exception-isolation paths log instead of silently passing; diagnostics show conflict-check status; color-key collision warning shown under both color fields and logged at load; panel save failures announced |
| Rules / localization / docs | `parseRules` sorts by priority before the 200-rule cap and reports overflow; panel validates rules, disables editing on invalid/oversize config, clamps dialog fields, and uses `Role.displayString`; Czech catalog covers new strings/plural forms/`pgettext` contexts; English/Czech help, README, DESIGN, AGENTS, and build tooling updated |
| Still manual-only | Full live environment matrix on the changed lifecycle paths (150/200% DPI, dual monitor/negative coordinates, secure desktop/UAC, portable NVDA, profile-switch GUI walkthrough, Office/Java/OCR/browse/math, keyboard panel walkthrough, real add-on-manager uninstall), then Store submission and translator review |

> Status: **release candidate**. Code and bundle are complete; the remaining items are manual
> environment tests that cannot be automated on this single machine (see the matrix).

## Automated verification suite (2026-12-20)

Environment: Windows 11 Pro 25H2, 125% scaling, single 1920×1080 display, installed NVDA 2026.3.2.
Added automated coverage and a single entry point for regression runs when new features are added:

- `tests/test_bundle.py` builds the real bundle into a temp directory and checks required runtime
  files, license/help files, compiled Czech catalog, manifest metadata, excluded development files,
  and version-mismatch rejection.
- Negative-coordinate/multi-monitor geometry tests cover the highlighter overlay bounds, mapping,
  clipping, virtual-origin crossing, off-screen rects and display removal; magnifier geometry tests
  cover high-DPI resolutions, zoom extremes, off-screen tracking and primary-display clamping;
  `MagApi` tests cover display-size refresh and transform reapplication.
- `tools/verify/run.ps1` runs unit/static/release checks plus live NVDA checks with an isolated
  config: log privacy audit (now uses a dedicated WinForms fixture instead of Notepad so an
  existing Notepad window cannot break it), M1 scenarios, M3 scenarios with pixel color checks,
  default red outline, click-through, follow, restart persistence, stale-snapshot repair,
  simulated uninstall restore, Windows Magnifier conflict refusal, and live English/Czech
  settings panel + rule dialog construction (`panel-probe.ps1`). `-NvdaExe` selects installed,
  portable or older NVDA; `-IncludeSoak` adds the optional soak/CPU check.
- All 164 unit tests pass (`python -m unittest discover -s tests`); the live suite passed 21/21 on
  2026-12-20 and the complete `tools/verify/run.ps1` run passed 23/23 steps (unit/static plus
  live; see `-SkipUnit` and `-SkipLive` for partial runs).
  Remaining non-automated items are unchanged: physical dual-monitor/mixed-DPI rendering,
  150/200% DPI live rendering, real UAC/secure-desktop interaction, real Add-on Manager GUI
  install/uninstall, unavailable third-party apps, and native Czech proofreading.

## Post-review integration re-test (2026-12-14)

Environment: Windows 11 Pro 25H2 (10.0.26200), 125% scaling, single 1920×1080 display, NVDA
2026.1 / 2026.2 / 2026.3.2 portable copies plus installed 2026.3.2.

| Area | Result |
|---|---|
| NVDA 2026.1 / 2026.2 / 2026.3.2 | pass: highlighter, magnifier, combined; built-in coexistence; clean exit |
| Compatibility fixes found and applied | optional `post_mathNavigation` registration (2026.1/2); local `magnification.dll` transform bindings (2026.1) |
| Screen Curtain (on all three versions) | pass: highlighter overlay hidden, magnifier stopped without touching shared API, overlay and magnifier restored after disable |
| Portable NVDA default `userConfig` | pass: loads provider and renders outlines |
| Czech locale | pass: localized speech and live construction of both settings panels and rule dialog |
| Settings panels | pass on all three NVDA versions, English and Czech |
| Real apps | pass: Notepad++ edit (caret suppression), Calculator UIA, Edge and Firefox browse mode, Firefox MathCAT math navigation (`math` outline rects) |
| Add-on Store removal path | pass: `AddonStoreVM.removeAddon` marks pending removal; next start restores built-in values, removes add-on config section, and removes the add-on from available add-ons; NVDA leaves only its ignored `.delete` cleanup directory |
| Uninstall config cleanup bug found and fixed | `config.conf` is NVDA's `ConfigManager` (no `pop`/`__delitem__`); now removes the section from underlying profile ConfigObj objects, spec, and cache. **Known private-config exception:** deletion uses feature-detected ConfigManager internals (`profiles`, `_dirtyProfiles`, `rootSection._cache`) because no public section-delete API exists; guarded fallback avoids corruption/crash if internals change. Re-verify on each NVDA `.1` release (startup repair still recovers stale suppression if cleanup is incomplete). |
| Follow-up scroll/dropdown bugs (found in manual use) | fixed: review outlines are position-polled outside edit fields (no stale outline left behind on mouse-wheel scroll); focus falling back after a mouse-selected drop-down item resolves the actual OS focus control instead of keeping the hidden popup item's rectangle. Reproduced and re-verified in the WinForms fixture on portable 2026.3.2. |
| Color swatch accessibility (found in manual use) | fixed: the preview swatch next to both color fields in the highlighter panel and the rule dialog has the accessible name “Selected color” (“Vybraná barva” in Czech) instead of an unlabeled “Panel”; verified in live panel construction on 2026.1/2026.2/2026.3.2 in English and Czech. |
| Help / user documentation | pass: `addon/manifest.ini` declares `docFileName = readme.html`; NVDA layout `addon/doc/en/readme.html` and `addon/doc/cs/readme.html` (exact language, base language, then English fallback). Both guides are self-contained configuration manuals covering commands, every setting with defaults/ranges, rule fields/evaluation/examples, built-in takeover/restore, troubleshooting, limitations, privacy, uninstall, localization and license; structural/UI-label/navigation checks added to release tests. Live NVDA check on 2026.1/2026.2/2026.3.2 in English and Czech: `Addon.getDocFilePath()` resolved the matching localized help file (6/6). |
| Upstream-research hardening (2026-12-14) | fixed: overview is cancelled silently when the magnifier stops, zooms, pans, or applies settings (so it cannot touch the shared API while Screen Curtain is active, upstream #21148/#21150/#21109); zoom during overview ends the overview and applies the new zoom immediately; color-filter changes are limited to one per 200 ms (NVDA's `PREVENT_THREE_HZ_FLASH_MS`, three-flash protection); `MagApi.setTransform` commits its cache only after a successful call so transient failures retry instead of freezing the view (upstream #20488 class); `FocusManager.reset` clears stale review/navigator points and backoff timers; "Magnifier tracking unavailable" is announced once after all enabled tracking sources stay unavailable for ~1 s when "Announce tracking failures" is checked (upstream #21111), localized in Czech; highlighter keeps the previous rectangle on a transient context-rectangle exception instead of clearing/redrawing it (blinking risk, focusHighlight #25 class). |
| Automated tests | 144 pass (current suite; see the 2026-12-19 section above) |
| Final bundle | pass: `nvdaVisualTools-1.0.0.nvda-addon`, 73,687 bytes, 35 entries (25 files), `COPYING.txt` included, both help files included, `magnifier/trackingHealth.py` included, no `.po`/`.pot`/backup files (at that stage; current bundle is in the 2026-12-19 section above) |
| Live magnifier controller checks (fake API/tracker inside NVDA, EN + CS) | pass on 2026.1 / 2026.2 / 2026.3.2 (6/6): zoom during overview, silent stop during overview, overview round trip, filter rate limit, tracking-unavailable announcement and localization, transient transform retry |
| Live real magnifier overview + zoom + Screen Curtain (portable 2026.3.2) | pass: 200% → overview transform 1.0 → zoom-in during overview immediately applied 250% (ratio 2.5); overview + Screen Curtain stopped the magnifier without any transform call while the curtain owned the API, and restarting after curtain disable restored 250% with no errors |
| Still manual-only | 150/200% DPI, dual monitor/negative coordinates, secure desktop/UAC, Office/Java/OCR, full keyboard panel walkthrough, Store submission, translator review |

## Environment

| Item | Value |
|---|---|
| Windows | 10 Pro 22H2, 10.0.19045 |
| NVDA | 2026.3.1 installed (2026.3.1.58288) |
| DPI / monitors | 96 DPI / 100%, single 1920×1080 |
| Bundle | `nvdaVisualTools-1.0.0.nvda-addon`, 42,294 bytes, 33 entries |
| Build | `powershell -File tools\build.ps1 -Version 1.0.0` |

## Automated / executed evidence

| Area | Result | Evidence |
|---|---|---|
| M0 compatibility | pass | `M0_REPORT.md` |
| Unit tests | 18 pass | `python -m unittest discover -s tests` |
| Config fuzzing | pass | invalid values → defaults; `SECURITY_AUDIT.md` |
| 30-minute magnifier soak | pass | clean stop; 0 add-on errors (`soak30b.out`) |
| CPU (info logging) | 2.73% total vs 0.39% baseline at 30 ms | `DESIGN.md` #59 |
| Magnifier start/stop/zoom/filter/pan/overview | pass | `M1` self-test, transform logs |
| Gesture shadowing/delegation | pass | `route target=addon/builtin`, `routing-post` |
| Highlighter provider + default red outline | pass | 3,860 sampled red pixels |
| Per-role rule (Button → green) | pass | 644 sampled green pixels |
| Click-through overlay | pass | `WindowFromPoint` saw the underlying Chrome window |
| Provider failure recovery | pass | built-in restored + one announcement |
| Czech interface | pass | Czech speech/announcement in log |
| Czech catalog encoding | pass | UTF-8 without BOM; no double-encoded strings; build guard added |
| Bundle load (magnifier + highlighter) | pass | isolated config; both start/stop; built-in restored |
| Security audit #2 | pass | no forbidden constructs; clean bundle; `SECURITY_AUDIT.md` |

## Manual matrix status

| Item | Status |
|---|---|
| Windows 10 / 11 | Windows 10 pass; Windows 11 not tested |
| NVDA 2026.1 / 2026.2 / 2026.3.1 | 2026.3.1 pass; 2026.1/2026.2 not tested |
| DPI 100 / 150 / 200% | 100% pass; 150/200% **not tested** (single-DPI machine) |
| Single / dual monitor, negative coordinates | single pass; dual/negative **not tested** |
| Installed / portable NVDA | installed pass; portable **not tested** |
| Windows Magnifier off / on | pass (detection refuses/restores) |
| Screen curtain | pass (magnifier refuses while active) |
| Secure desktop (UAC/lock) | **not tested** (requires interactive UAC) |
| Click through outline | pass |
| Corrupted config | pass |
| Reload Plugins / profile switch | profile hooks implemented; basic profile swap evidenced in M0; full GUI matrix **not tested** |
| Add-on enable/disable/uninstall | enable/disable + session restore pass; real add-on-manager uninstall **not tested** |
| Uninstall config internals compatibility | `_removeAddonConfig` uses feature-detected ConfigManager internals (`profiles`, `_dirtyProfiles`, `rootSection._cache`); re-check with real uninstall on every NVDA `.1` release |
| Apps: Notepad, Explorer, Chrome, Office, Java, UIA | Notepad + Chrome pass; others **not tested** |
| Browse mode / focus mode / OCR / math | **not tested** |
| English / Czech UI | catalog complete (102/102 source strings); English/Czech speech pass; full panel walkthrough in Czech **not tested** |
| Add-on Store submission | **not submitted** |

## Known gaps before store submission

1. Manual 150/200% DPI and multi-monitor checks (outline mapping/pen scaling).
2. Secure desktop pause/resume with UAC.
3. Real uninstall through the Add-on Store/manager (exercises `installTasks.onUninstall`, including
   the documented feature-detected ConfigManager-internals cleanup path).
4. Portable NVDA input-transform degradation.
5. Office/Java/UIA apps and browse-mode/math contexts.
6. Full keyboard walkthrough of both settings panels in English and Czech.
7. Add-on Store metadata/review; update `url`/author fields from placeholders.

## Upstream research review (2026-12-14)

Reviewed NVDA magnifier/highlighter issues and the legacy Focus Highlight add-on issue tracker;
the actionable gaps were fixed and covered by tests (see the hardening row in the table above):

- NVDA #21148 / PR #21150 (screen overview robustness; real magnifier tested on 2026.3.2):
  overview is now cancelled silently on stop/zoom/pan/edge/settings; zoom during overview ends it
  and applies the new zoom. This also closes a Screen Curtain race where `stop()` used to restore
  the overview zoom by calling `MagSetFullscreenTransform` after the curtain owned the shared API.
- NVDA #21109 / #21110 (deferred colour filter vs Screen Curtain) and three-flash guidance:
  filter cycling is synchronous but rate-limited to 200 ms; `_applyFilter` and `_applyTransform`
  refuse to write while Screen Curtain is active. No deferred filter callback exists.
- NVDA #20860 / #20488 (flicker recovery, frozen transform): no auto-restart loop (already present);
  `MagApi.setTransform` no longer caches a failed parameter set, so a transient API failure is
  retried on the next tick and counted by the consecutive-error policy.
- NVDA #21111 (tracking unavailable announcement): announces once per continuous failure period
  after all enabled sources are unavailable for 1 s; optional and localized.
- NVDA #21152 (Windows Magnifier at 100%): already covered by the default `MagUIClass` window check
  plus transform probe; documented as best-effort.
- NVDA #21156 (portable input remapping), #20951 (Alt pan gestures close menus), #20360/#20821
  (caret policy): already implemented/documented; mixed-DPI multi-monitor outline mapping remains
  a documented limitation and manual test item.
- Focus Highlight #25 (blinking outlines): transient context-rectangle exceptions keep the last
  rectangle instead of clearing it until the next event; polling still clears really gone objects.
- Focus Highlight #21/#24: per-context outlines and the color preview swatch with accessible
  name were already present.

The exported Google conversation (`nvda-focus-highlight-conversation.pdf`, 2026-12-14) was also
reviewed. Its recommendations are already reflected in the project: the highlighter is a
`VisionEnhancementProvider` using public extension points (no raw hook-based overlay), the magnifier
is built on public Windows/NVDA APIs, legacy Focus Highlight's `NVDA+Alt+P` gesture was not copied
to avoid shortcut conflicts, no third-party libraries or copied code are bundled, the add-on is
GPL-2.0-or-later with `COPYING.txt`, and patent/licensing guardrails are in `DESIGN.md` §11/§17.5
and `ASSISTIVE_READING_MODE_RESEARCH.md`. Help pages now explicitly state that magnifier motion is
not animated smoothly, that other magnifier add-ons are not specifically coordinated, and that the
add-on is original code with no bundled third-party libraries.

## Post-RC fixes (2026-12-01, 2026-12-05)

| Item | Result | Evidence |
|---|---|---|
| Outlines follow mouse-wheel scrolling / content movement | pass | `tools/m3/run.ps1 -Scenario follow`: window moved +150/+100 px, outline moved +150/+100 px; 100 ms `core.callLater` polling |
| CPU with position polling | pass | 0.25% total vs 0.09–0.18% built-in-only baseline over 30 s (4 CPUs) |
| Per-target rule styles (focus/navigator/review/browse/math) | pass | unit tests + `-Scenario contexts` (blue focus rule, 2,752 blue px, 0 red) |
| Color picker + swatch for default and rule colors | pass | in-process probe: `#12AB34` round-trip, `wx.ColourDialog` present, panel and rule dialog build |
| "Restore built-in" persists the add-on features as disabled | fixed | `restoreBuiltInFeatures` now writes `enabled=False` for both features; previously a restart re-took over while the checkbox showed unchecked |
| M3 harness focus reliability | fixed | `tools/m3/button.ps1` uses `AttachThreadInput`+`SetForegroundWindow`; `follow` re-verified PASS after the host app started holding the foreground |

## Release decision

The add-on is **code-complete and passes all automated checks**. It is not yet submitted to the
NVDA add-on store pending the manual matrix above (especially DPI, secure desktop, portable, and
uninstall).
