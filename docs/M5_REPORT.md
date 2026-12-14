# M5 — Release report (v1.0.0)

> **Post-review update (2026-12-14):** `url`, `author`, `changelog`, and `COPYING.txt` were added;
> suppression/GDI+/startup-exclusivity/malformed-rule/screen-curtain/accessibility fixes and new
> automated tests were applied. This report remains the historical M5 evidence; the later
> integration pass is recorded below.

> Status: **release candidate**. Code and bundle are complete; the remaining items are manual
> environment tests that cannot be automated on this single machine (see the matrix).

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
| Uninstall config cleanup bug found and fixed | `config.conf` is NVDA's `ConfigManager` (no `pop`/`__delitem__`); now removes the section from underlying profile ConfigObj objects, spec, and cache |
| Follow-up scroll/dropdown bugs (found in manual use) | fixed: review outlines are position-polled outside edit fields (no stale outline left behind on mouse-wheel scroll); focus falling back after a mouse-selected drop-down item resolves the actual OS focus control instead of keeping the hidden popup item's rectangle. Reproduced and re-verified in the WinForms fixture on portable 2026.3.2. |
| Color swatch accessibility (found in manual use) | fixed: the preview swatch next to both color fields in the highlighter panel and the rule dialog has the accessible name “Selected color” (“Vybraná barva” in Czech) instead of an unlabeled “Panel”; verified in live panel construction on 2026.1/2026.2/2026.3.2 in English and Czech. |
| Help / user documentation | pass: `addon/manifest.ini` declares `docFileName = readme.html`; NVDA layout `addon/doc/en/readme.html` and `addon/doc/cs/readme.html` (exact language, base language, then English fallback). Both guides are self-contained configuration manuals covering commands, every setting with defaults/ranges, rule fields/evaluation/examples, built-in takeover/restore, troubleshooting, limitations, privacy, uninstall, localization and license; structural/UI-label/navigation checks added to release tests. Live NVDA check on 2026.1/2026.2/2026.3.2 in English and Czech: `Addon.getDocFilePath()` resolved the matching localized help file (6/6). |
| Automated tests | 46 pass |
| Final bundle | pass: `nvdaVisualTools-1.0.0.nvda-addon`, 70,422 bytes, 34 entries, `COPYING.txt` included, both help files included, no `.po`/`.pot`/backup files |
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
| Apps: Notepad, Explorer, Chrome, Office, Java, UIA | Notepad + Chrome pass; others **not tested** |
| Browse mode / focus mode / OCR / math | **not tested** |
| English / Czech UI | catalog complete (102/102 source strings); English/Czech speech pass; full panel walkthrough in Czech **not tested** |
| Add-on Store submission | **not submitted** |

## Known gaps before store submission

1. Manual 150/200% DPI and multi-monitor checks (outline mapping/pen scaling).
2. Secure desktop pause/resume with UAC.
3. Real uninstall through the Add-on Store/manager (exercises `installTasks.onUninstall`).
4. Portable NVDA input-transform degradation.
5. Office/Java/UIA apps and browse-mode/math contexts.
6. Full keyboard walkthrough of both settings panels in English and Czech.
7. Add-on Store metadata/review; update `url`/author fields from placeholders.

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
