# M1 implementation notes (tracking, transforms, OS integration)

> Working notes for M1. Behavior reference: NVDA 2026.3.1 `_magnifier` (read for understanding; **no
> code copied**, Option A). Public API only.

## Magnification transform

- `winBindings.magnification.MagSetFullscreenTransform(scale, xOffset, yOffset)`:
  `scale` is the zoom ratio (1.0–50.0); `xOffset`/`yOffset` are the **top-left of the source
  rectangle**, not the center.
- Source size at zoom `z`: `w = display.width / z`, `h = display.height / z`.
- Center mode: `left = round(x - w/2)`, `top = round(y - h/2)`, clamped so the source rect stays on
  screen (unless a future "true center" option is added).
- Relative mode: preserve the pointer's relative position inside the zoom window, clamp to screen;
  `margin = int(z * 10)` in the built-in — reimplement as a small documented margin, not a copy.
- Input transform: `MagSetInputTransform(True, sourceRect, destRect)` only when
  `systemUtils.hasUiAccess()`; on `WinError 5`, disable it for the session and continue. Never call on
  the secure desktop. `False` disables it.
- Neutral stop: `MagSetFullscreenTransform(1.0, 0, 0)`,
  `MagSetFullscreenColorEffect(NORMAL)`, `MagSetInputTransform(False, ...)`.
- Startup probe: the built-in does a dummy `MagInitialize`/`MagSetFullscreenColorEffect`/`MagUninitialize`
  cycle to clear stale state; reimplement as a tiny, documented helper.

## Tracking priority (conceptual)

Sources: mouse, system focus (caret/browse), review cursor, navigator. Each has a follow toggle.
The built-in's observed priority is: mouse drag/movement → special simultaneous
focus+navigator change → system focus → review → navigator; if nothing eligible changed, keep the
last position frozen. Implement the same **behavior** with original code.

Public APIs:
- `api.getFocusObject()`, `api.getCaretPosition()`, `api.getCaretObject()`
- `api.getReviewPosition()`, `api.getNavigatorObject()`
- `winUser.getCursorPos()`, `winUser.getAsyncKeyState(winUser.VK_LBUTTON)`
- Rect: `vision.util.getContextRect` (highlighter) / point-at-start via `textInfo.pointAtStart` for
  the magnifier; both public.

Caret policy (§5.3): prefer caret; collapsed at EOL → previous character's right edge; retrieval
failure → focus rect → last valid position; rate-limit logs and back off.

## Colors / filters

- `winBindings.magnification.MAGCOLOREFFECT` is a 5×5 float matrix. Standard matrices: identity
  (normal), grayscale (luminance weights), inverted (negative diagonal + offset). Keep them in
  `filterHandler.py` as data; no external code.
- Apply with `MagSetFullscreenColorEffect(matrix)`; debounce to avoid flashing.

## Screen curtain / secure desktop

- `winAPI.secureDesktop.post_secureDesktopStateChange` is a public `Action`; register a handler and
  pause the magnifier timer on `True`, resume on `False`. Never call `MagSetInputTransform` on the
  secure desktop.
- Screen curtain has **no public state-change action**; poll `screenCurtain.screenCurtain.enabled`
  (public instance/property) at the timer tick. When it turns on: stop the magnifier (curtain owns the
  color effect); when it turns off: restore only if the magnifier was active before.
- The curtain and magnifier both use the Magnification API; never run both color effects.

## Update loop

- Timer ~100 ms for position updates (built-in uses 12 ms in master but M0 design targets a lower
  cost; measure in M2).
- Wrap every callback; consecutive errors → recovery cap (1 attempt), then stop with one announcement.
- No auto-restart loops; respect the 3 Hz flash guidance for filters.

## GDI+ / highlighter (M3 prep)

- `winGDI.gdiPlusInitialize` is not refcounted; the add-on provider must not terminate GDI+ while the
  built-in or another consumer is alive. Strict terminate-before-start is the guard.
- M0 rendering: magenta key + `SmoothingModeNone` = exact pixels (fringe 0). Width/margin are
  DPI-scaled: `round(px × dpi/96)`.
- `GdipSetSmoothingMode` is not exported by `winBindings.gdiplus`; declare the ctypes prototype in
  `nvdaCompat.py` (documented OS API).

## Open M1 decisions

- Exact timer interval vs CPU budget (M2).
- Whether to expose "true center" vs clamped center (default clamped).
- Overview idle timeout value (default 5 s, configurable later).
