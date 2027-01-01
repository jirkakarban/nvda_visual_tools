# Security audit #1 (M2) — final audit #2 (M5)

- Date: 2026-11-30 (audit #1), M5 final audit 2026-11-30
- NVDA: 2026.3.1 installed
- Scope: all shipped source under `addon/` — `globalPlugins/nvdaVisualTools/**`,
  `visionEnhancementProviders/**`, `installTasks.py`. `tests/`, `tools/`, and `docs/` are
  repo-only and not bundled.
- Design: `DESIGN.md` §17 (binding rules).

## Forbidden-construct scan

Command pattern (ripgrep, case-sensitive word boundaries):

```text
\b(eval|exec|pickle|marshal|subprocess|socket|urllib|http|SendInput|keybd_event|mouse_event|
SetWindowsHookEx|OpenProcess|ReadProcessMemory|WriteProcessMemory|CreateRemoteThread|winreg|
LoadLibrary|ShellExecute)\b
```

Result: **no matches** in the shipped source. (The M0 spike's `re.compile` audit patterns are gone.)

Additional checks:

| Check | Result |
|---|---|
| Network imports (`requests`, `urllib`, `socket`, `http`, `smtplib`, …) | none |
| `open()` / `os.remove` / `os.system` / `shutil` / `tempfile` in shipped source | none |
| DLL loads | `ctypes.windll.gdiplus`, `ctypes.windll.user32`, `ctypes.windll.Magnification` (all system DLLs) only |
| Native binaries bundled | none |
| Screen capture to file / clipboard access | none |
| Input synthesis / Windows hooks | none |
| Cross-process memory access | none |
| Registry writes / services / scheduled tasks | none |
| Logging of control text, values, or caret content | none (rectangles, roles, error codes only) |

## Per-surface review

- **Highlight overlay (M3):** `WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW |
  WS_EX_NOACTIVATE`; outlines only, no text/fills; magenta color key + `SmoothingModeNone`. Runtime
  check: the overlay was visible in a screenshot (3,860 sampled red pixels) while `WindowFromPoint`
  at an outlined point returned the underlying `Chrome_RenderWidgetHostHWND`, proving click-through.
  Destroyed on provider terminate. A forced provider `__init__` failure (temporary test hook, removed)
  restored the built-in with one announcement.
- **Magnification API:** OS-level magnification; secure-desktop entry pauses the timer via the public
  `winAPI.secureDesktop.post_secureDesktopStateChange`. No workaround of the secure-desktop
  restriction. Input transform only with `systemUtils.hasUiAccess()`; `WinError 5` disables it for
  the session and continues.
- **Windows Magnifier detection:** read-only `EnumWindows` scan for `MagUIClass`/magnifier window
  class names; no manipulation of another process.
- **Config:** all reads go through `shared.readValue`, which now catches **every** exception,
  including NVDA's `VdtValueError`/`VdtTypeError`/`ValueError` for malformed user edits, and returns
  the caller's default. Values are cast with explicit parsers; no truthiness on raw strings.
- **Localization/config values:** `#RRGGBB` is not yet used by the magnifier; M3 adds a regex-validated
  color parser.
- **Supply chain:** standard library + NVDA public APIs only; no third-party runtime dependencies; no
  auto-update. Distribution remains the NVDA add-on store/manual install.

## Fuzzing (M2-T6)

Scenario `fuzz` wrote:

```ini
zoomLevel = not-a-number
colorFilter = bogus
trackingMode = sideways
updateIntervalMs = -5
```

without add-on changes. First run **failed**: `config.conf` validation raised
`configobj.validate.VdtValueError` / `ValueError` from `AggregatedSection._cacheLeaf`, which escaped
`readValue` and blocked the magnifier (no crash, but no fallback). Fixed by catching all exceptions in
`shared.readValue`. Re-run: the magnifier started with defaults (`zoom=200 mode=center
filter=normal`), no traceback attributable to the add-on. **Pass.**

## Open items for audit #2 (M5)

- Rule editor parsing (color/width/margin/role whitelist, rule-count cap) and settings panel input.
- `installTasks.onUninstall` file/config scope.
- High-DPI 150/200% overlay check.
- Re-run the forbidden-construct scan on the final tree.

## Final audit #2 (M5)

- Forbidden-construct scan on the final tree (add-on source, provider, `installTasks.py`): **no
  matches**. `installTasks.py` otherwise touches only `config.conf`; its uninstall cleanup uses
  feature-detected ConfigManager internals to delete the add-on's own section because there is no
  public section-deletion API (see §7.8 and the post-review delta below).
- Release bundle (`v1.0.0`) contains only `manifest.ini`, `globalPlugins`, `visionEnhancementProviders`,
  `installTasks.py`, `locale` (compiled `.mo` + cs manifest), and `doc`; no tests, tools, `.po`,
  `.pyc`, or `__pycache__`.
- Provider panel/rule editor validate colors (`#RRGGBB`), widths/margins (bounded), roles
  (`controlTypes.Role`), and cap loaded rules at 200 (`objectTypes.MAX_RULES`).
- Bundle load test in an isolated config: both magnifier and highlighter start; built-in settings
  are restored on exit (`magnifier=True`, `NVDAHighlighter=True` in `nvda.ini`).
- **Remaining manual:** real add-on-manager uninstall, DPI 150/200%, multi-monitor, secure desktop,
  portable NVDA, Office/Java/browse-mode apps.

## Audit #3 — log privacy (2026-12-05)

**Goal:** confirm the add-on never writes personal or secret information (window titles, document
text, control values, clipboard, speech) to NVDA's log or to its configuration.

**Method.** (1) Every logging call in the shipped tree (`addon/`) was inventoried and classified;
(2) `tools/logaudit/run.ps1` stages the add-on and a test-only probe in an isolated config, starts
NVDA at the most verbose level (`-l 10`, "debug, unredacted"), shows a dedicated WinForms text
fixture whose title and body contain unique markers (`SECRETMARK_*`) for Read from Here, Ticker, and
Document Reader, drives all three reading modes over those markers, changes focus, and then checks
the log and config for the markers. The probe report contains only booleans and numeric counts.

**Inventory (what the add-on logs).**

| Level | Content |
|---|---|
| info | feature start/stop, suppression/snapshot booleans, zoom/mode/filter values, repaint/restore state |
| debug | active context names (`FOCUS,REVIEW,...`), rectangles (`RectLTRB`), tracking source + point coordinates, transform ratio/source/size, HWND |
| warning/error | static failure identifiers and exception tracebacks (call stack + exception type/message; Python tracebacks contain no locals and the code never includes object reprs) |

No log statement passes an NVDA object, name, title, text, value, clipboard, path, or speech.

## Post-review delta (2026-12-14)

- Added `pre_handleWindowMessage` (public NVDA extension point) for display changes.
- Added a read-only `MagGetFullscreenTransform` prototype from the system Magnification DLL; it
  replaces the forbidden cross-process process check.
- Added explicit `gdiPlusTerminate` ownership handling so the add-on releases GDI+ only when it
  initialized the process-global token.
- Screen-curtain state read failures now fail closed; the highlight overlay is hidden/suspended on
  the screen curtain and secure desktop.
- Raw exception text is no longer persisted in `lastError`; only static translated messages are
  (including the repeated-tracking-error stop path in `MagnifierController._onTimer`).
- `installTasks._removeAddonConfig` uses feature-detected ConfigManager internals
  (`profiles`, `_dirtyProfiles`, `rootSection._cache`) solely to remove the add-on's own config
  section on uninstall; there is no public section-delete API. Missing internals are skipped safely
  and logged at debug level. This is the single documented private-config exception and must be
  re-checked on each NVDA annual release (M5 matrix).
- `shared.writeValue` is now fail-soft like `readValue`; the highlighter settings panel routes all
  writes through it and skips overwriting `rules` if loading failed. `MagnifierController` no
  longer persists raw exception strings.
- Viewport clipping now passes the clip rectangle to the overlay so the outline margin is applied
  before clip intersection; the 100 ms poll skips ancestor/window clip walks on stationary ticks
  and re-clips every 0.5 s (moving rectangles are re-clipped immediately).

**Result.**

- Add-on log lines during the run: 42. Marker occurrences in add-on lines: **0**.
- Marker occurrences in the add-on configuration: **0**.
- The focused window was verified by reading the foreground window title; the add-on logged
  `FOCUS` highlight contexts while it was active (positive control).
- Tracebacks observed (`NotImplementedError` from caret/review queries) contain only file/line
  frames and the exception type — no object content.
- **Pass.**

**Caveat (NVDA core, not the add-on).** NVDA itself logs speech output at IO/debug level
(`IO - speech.speech.speak: Speaking [... 'window title', ...]`), so a *verbose* NVDA log can
contain application titles/text from core, and NVDA 2026 exposes "debug (redacted)" vs
"debug (unredacted)" for exactly this reason. NVDA's default level is `INFO`
(`configSpec: loggingLevel = "INFO"`), which filters IO speech lines. The add-on does not add to
this exposure and logs nothing that would need redaction. Configuration stores only user-authored
rule filters (`appName`, `windowClassName`) and feature settings — never screen content.

**Reproduce:** `powershell -NoProfile -ExecutionPolicy Bypass -File tools\logaudit\run.ps1` (exits non-zero on failure).

## Post-review delta (2026-12-19)

- Highlighter teardown is cooperative and non-blocking: `terminate()` hides the overlay, stops
  polling, posts `WM_QUIT`, and returns without `thread.join()`. The window thread destroys its
  window, releases GDI+ if it owns the process-global token, and only then sets
  `isShutdownComplete`; the coordinator polls that flag with bounded `wx.CallLater` retries and
  starts the built-in highlighter only afterwards. GDI+ token ownership is handed off if a new
  add-on instance starts while the previous thread is still shutting down, preventing the old
  thread from shutting GDI+ down underneath the new provider. A generation counter cancels stale
  deferred built-in restores on profile switches, re-enables, reset, and termination.
- The overlay window is only updated with asynchronous invalidate (`RedrawWindow` without
  `RDW_UPDATENOW`) and never updates its items while suspended for the secure desktop or hidden
  for Screen Curtain; `resume()` renders when safe.
- Suppression state keeps per-profile snapshots keyed by the active profile object, falls back to
  stored snapshots when session memory has no entry, persists snapshot keys inside guarded saves
  (including manual built-in re-enable), clears keys on configuration reset, and registers the save
  guard before any built-in mutation. Manual re-enable of a built-in is suppressed again, announced
  once, and remembered for disable/restart.
- `installTasks.onUninstall` restores each loaded profile's built-in values from that profile's own
  snapshot before deleting the add-on section; missing/malformed snapshots preserve current values.
- Input-transform remapping requires the secure-desktop hook at both construction and after
  `MagInitialize`; a missing Screen Curtain module fails closed with a once-only warning instead of
  log flooding. Remaining config read/write/save and exception-isolation paths log at debug level
  instead of silently swallowing errors (except intentional per-item skip loops).
- Config input remains validated: `parseRules` sorts by priority before the 200-rule cap and reports
  overflow; the highlighter panel validates rules through `parseRule`, disables editing on
  invalid/oversize config, caps dialog text, and shows a visible color-key collision warning in
  addition to the load-time log and paint-time nudge. Diagnostics include conflict-check status;
  panel save/apply failures are announced. No forbidden constructs or new logging of application
  content were introduced; catalog, help, manifest API version format, and tests were updated.
- Live integration run (2026-12-19, NVDA 2026.3.2) passed `logaudit`, M1 magnifier scenarios, M3
  highlighter scenarios (including target movement follow), `uninstall-check`, and an enabled-state
  restart check. Log review found and fixed three issues: `VisionHandler.terminateProvider()`
  clears the provider's `enabled` config as a side effect, so coordinator-initiated teardown now
  restores the add-on highlighter's configured value (verified across shutdown and restart);
  absent optional keys such as `rules` no longer emit a misleading invalid-config warning; and
  restore under an active Screen Curtain skips the doomed built-in magnifier start without a
  warning while still restoring its config value.

## Audit #4 — reading feature release (M10, 2026-12-27)

**Scope:** all shipped Python under `addon/` after M7–M9 reading implementation, the full-screen
Ticker/Document Reader variants, shortcut audit changes, and post-review reliability fixes. This is
the M10-T2 release gate for `SECURITY_AUDIT.md`; tools/tests/docs are repo-only.

**Static checks (executed on NVDA 2026.3.3 workspace):**

- Forbidden-construct scan (`tests/test_release.py` + independent regex scan): **no matches** for
  dynamic execution/deserialization, network, subprocess, process-memory/remote-thread, registry,
  DLL-loading, input-synthesis, hooks, or HTTP constructs. No private `_magnifier` import exists in
  the shipped tree or reading modules.
- No clipboard, OCR/screen-capture-to-disk, file/network, or active-session persistence code in
  `addon/globalPlugins/nvdaVisualTools/reading/`; `tests/test_reading_core.py` and
  `tests/test_release.py` pass 350 tests covering protected-source refusal before extraction,
  malformed settings/font fallback, mapping failure rollback, stale callback/session gates,
  snapshot/retry/timer caps, and no document/session fields in config.
- Logging inventory for reading and panel code contains only static identifiers, state/mode/
  error IDs, numeric counts/rectangles, and guarded `debugWarning(..., exc_info=True)` diagnostics
  for local UI/GDI operations; source/speech exceptions are converted to static error IDs without
  logging exception text or tracebacks. Magnifier/highlighter provider logging retains the
  audit #3 rule (no object names, document text, speech, or paths).
- UI surface review: Read from Here is outline-only; Ticker is an opaque layered
  `WS_POPUP | WS_DISABLED` click-through/no-activate/no-focus tool window with no controls;
  Document Reader is an ordinary titled `wx.Frame` with labelled accessible read-only text and
  transport controls. All hide/suspend on secure desktop/Screen Curtain via existing fail-closed
  paths; no screen content is logged or persisted.
- Resource bounds rechecked: 250,000-character snapshot cap with non-mutating retained-endpoint
  Continue, bounded chunks/segments, ticker look-ahead ≤64 words/1024 characters, timer cadence
  20–60 ms, fonts 8–200 pt from installed wx families, output rules ≤200, cooperative size
  validation and bounded retry/recovery caps. The residual main-thread public-TextInfo provider
  hang/allocation risk remains documented per design §6.1/§9.6 and is not claimed as a hard
  timeout proof.

**Live privacy audit (`tools/logaudit/run.ps1`, NVDA 2026.3.3, IO-level `-l 10`):**

- Fixture focused: `True` (positive control); unique markers in title/body and A/C/B text.
- Add-on log lines: **55**; marker occurrences in add-on log lines: **0**; marker occurrences in
  add-on configuration: **0**.
- Positive control: NVDA core logged **5** marker-bearing speech lines at IO verbosity (core
  behavior outside the add-on; default INFO level excludes it).
- Probe drove Read from Here, Ticker, and Document Reader; each consumed all unique markers and
  produced its required boundaries/visual words/snapshot chunks; result JSON contains only
  booleans/counts/static IDs and no markers. Result: **logaudit PASS** (also included as
  `live-logaudit` in the full verification run).
- Live protected-source refusal (`tools/reading/run.ps1 -Scenario protected`) and full M7–M9
  reading harness suites are recorded in `M10_RELEASE_REPORT.md`; no add-on WARNING/ERROR/CRITICAL
  entries occurred in the passing scenarios.

**Result:** static, configuration/font validation, protected-source, UI-spoofing, resource-cap,
and live log/config privacy checks **pass** for the M10 automated scope. Manual environment rows
(real third-party apps, UAC/secure desktop, physical DPI/multi-monitor, real Add-on Manager
uninstall, native Czech proofreading) remain in `M10_RELEASE_REPORT.md`.

## Post-review delta (2027-01-01)

- Per-target highlighter switches (`highlightFocus`, `highlightNavigator`,
  `highlightBrowseMode`, `highlightReview`): typed boolean specs with fail-soft true defaults
  (`shared.HIGHLIGHTER_PROVIDER_SPEC` / `HIGHLIGHTER_TARGET_KEYS`); disabled targets are not
  queried and existing outlines are cleared. `highlightBrowseMode` also suppresses math outlines.
- Editable-field suppression applies only when focus is editable outside an active browse-mode
  tree interceptor (`_editableFocusRect` checks the tree interceptor); implicit review and
  navigator outlines otherwise follow caret/mouse/`Context.REVIEW` moves as documented.
- Built-in feature state lookup failures fail closed for the takeover confirmation
  (`Coordinator.isBuiltInMagnifierActive` / `isBuiltInHighlighterActive` return True on unknown
  state; the settings panel also treats lookup exceptions as active) so the user is still asked
  before NVDA's built-in feature is suppressed.
- No new forbidden constructs or logging of application content in shipped source; the static
  scan remains clean for `addon/`.
- **Test-tooling exceptions (repo-only under `tools/`, never bundled; outside the shipped-source
  scan scope but recorded per DESIGN.md §17.4):**
  - `tools/verify/magnifier-conflict.ps1` declares `keybd_event` only for the Windows Magnifier
    toggle hotkey (Windows logo key + Esc), used as a last resort after a graceful window close
    and only while a `magnify.exe` started by the script (new PID not in the baseline) is still
    running; it is never sent when no probe-started Magnifier exists.
  - `tools/verify/drift_probe/globalPlugins/vtDriftProbe.py` posts `WM_MOUSEWHEEL` to its own
    fixture `ListBox` window via `PostMessageW` to reproduce scroll drift without moving the real
    mouse; wheel messages are spaced with `wx.CallLater` (no main-thread sleep). The probe result
    captures only coordinates/booleans/exception type names, never window titles or source
    exception messages.
  - `tools/verify/browse_probe/globalPlugins/vtBrowseProbe.py` reports structural identifiers
    and exception type names only (no window titles, object names in failure text, or source
    exception messages); `browse-probe.ps1` and `magnifier-drift.ps1` clean up started Edge/NVDA
    processes and temporary profiles in `finally` blocks.
