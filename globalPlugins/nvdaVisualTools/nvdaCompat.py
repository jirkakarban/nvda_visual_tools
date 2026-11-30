"""Isolated imports of the public NVDA/OS surface used by the add-on.

Every symbol here is public (no leading underscore) on NVDA 2026.3.1. Import failures are recorded
and handled gracefully so a missing API never crashes NVDA at startup (DESIGN.md 16.2, 17).
"""

import ctypes

from logHandler import log

magnification = None
winGDI = None
windowUtils = None
visionUtil = None
systemUtils = None
secureDesktop = None
screenCurtainModule = None

try:
	from winBindings import magnification  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winBindings.magnification unavailable", exc_info=True)

try:
	import winGDI  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winGDI unavailable", exc_info=True)

try:
	import windowUtils  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: windowUtils unavailable", exc_info=True)

try:
	from vision import util as visionUtil  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: vision.util unavailable", exc_info=True)

try:
	import systemUtils  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: systemUtils unavailable", exc_info=True)

try:
	from winAPI import secureDesktop  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winAPI.secureDesktop unavailable", exc_info=True)

try:
	import screenCurtain as screenCurtainModule  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: screenCurtain unavailable", exc_info=True)


def magnificationAvailable():
	return magnification is not None


def hasUiAccess():
	try:
		return bool(systemUtils.hasUiAccess())
	except Exception:
		return False


def screenCurtainEnabled():
	try:
		curtain = screenCurtainModule.screenCurtain
		return bool(curtain and curtain.enabled)
	except Exception:
		return False


#: GDI+ SmoothingModeNone. Not exported by winBindings.gdiplus on 2026.3.1; declare the documented
#: OS prototype locally (DESIGN.md 6.5, 17).
_gdiplus = None
try:
	_gdiplus = ctypes.windll.gdiplus
	_gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
	_gdiplus.GdipSetSmoothingMode.restype = ctypes.c_int
except Exception:
	_gdiplus = None


def gdipSetSmoothingModeNone(graphicsPointer):
	if _gdiplus is None:
		return None
	try:
		return _gdiplus.GdipSetSmoothingMode(ctypes.cast(graphicsPointer, ctypes.c_void_p), 3)
	except Exception:
		return None


def gdipClear(graphicsPointer, argbColor):
	if _gdiplus is None:
		return None
	try:
		_gdiplus.GdipGraphicsClear.argtypes = [ctypes.c_void_p, ctypes.c_uint]
		_gdiplus.GdipGraphicsClear.restype = ctypes.c_int
		return _gdiplus.GdipGraphicsClear(
			ctypes.cast(graphicsPointer, ctypes.c_void_p),
			ctypes.c_uint(argbColor),
		)
	except Exception:
		return None
