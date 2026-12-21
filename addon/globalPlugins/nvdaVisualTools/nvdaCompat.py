# SPDX-License-Identifier: GPL-2.0-or-later
"""Isolated imports of the public NVDA/OS surface used by the add-on.

Every symbol here is public (no leading underscore) on NVDA 2026.1-2026.3.2. Import failures are recorded
and handled gracefully so a missing API never crashes NVDA at startup (DESIGN.md 16.2, 17).
"""

import ctypes

from logHandler import log

magnification = None
winGDI = None
winUser = None
windowUtils = None
visionUtil = None
systemUtils = None
secureDesktop = None
screenCurtainModule = None
preHandleWindowMessage = None
WindowMessage = None
CustomWindow = None
api = None
textInfos = None
controlTypes = None
speech = None
speechCommands = None
speechExtensions = None
synthDriverHandler = None
_screenCurtainUnavailableWarned = False

try:
	from winBindings import magnification  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winBindings.magnification unavailable", exc_info=True)

try:
	import winGDI  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winGDI unavailable", exc_info=True)

try:
	import winUser  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: winUser unavailable", exc_info=True)

try:
	import windowUtils  # noqa: PLC0415

	CustomWindow = getattr(windowUtils, "CustomWindow", None)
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

try:
	from winAPI.messageWindow import (  # noqa: PLC0415
		WindowMessage,
		pre_handleWindowMessage as preHandleWindowMessage,
	)
except Exception:
	log.debugWarning("Visual Tools: winAPI.messageWindow unavailable", exc_info=True)

# Accepted reading-layer public imports (M6-T1). Reading modules consume these module
# references through nvdaCompat so refactor-prone NVDA APIs stay isolated.
try:
	import api  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: api unavailable", exc_info=True)

try:
	import textInfos  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: textInfos unavailable", exc_info=True)

try:
	import controlTypes  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: controlTypes unavailable", exc_info=True)

try:
	import speech  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: speech unavailable", exc_info=True)

try:
	import speech.commands as speechCommands  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: speech.commands unavailable", exc_info=True)

try:
	import speech.extensions as speechExtensions  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: speech.extensions unavailable", exc_info=True)

try:
	import synthDriverHandler  # noqa: PLC0415
except Exception:
	log.debugWarning("Visual Tools: synthDriverHandler unavailable", exc_info=True)


#: NVDA 2026.1's winBindings.magnification only wraps the color-effect functions.
#: Windows has exposed the full-screen transform APIs since Vista, so bind the missing
#: functions directly from magnification.dll on older NVDA builds.
_magnificationDll = None
try:
	_magnificationDll = ctypes.WinDLL("Magnification", use_last_error=True)
except Exception:
	_magnificationDll = None

_dllMagGetFullscreenTransform = None
_dllMagSetFullscreenTransform = None
_dllMagSetInputTransform = None
if _magnificationDll is not None:
	try:
		_dllMagGetFullscreenTransform = _magnificationDll.MagGetFullscreenTransform
		_dllMagGetFullscreenTransform.argtypes = [
			ctypes.POINTER(ctypes.c_float),
			ctypes.POINTER(ctypes.c_int),
			ctypes.POINTER(ctypes.c_int),
		]
		_dllMagGetFullscreenTransform.restype = ctypes.c_int
	except Exception:
		_dllMagGetFullscreenTransform = None
	try:
		_dllMagSetFullscreenTransform = _magnificationDll.MagSetFullscreenTransform
		_dllMagSetFullscreenTransform.argtypes = [ctypes.c_float, ctypes.c_int, ctypes.c_int]
		_dllMagSetFullscreenTransform.restype = ctypes.c_int
	except Exception:
		_dllMagSetFullscreenTransform = None
	try:
		from ctypes.wintypes import RECT  # noqa: PLC0415

		_dllMagSetInputTransform = _magnificationDll.MagSetInputTransform
		_dllMagSetInputTransform.argtypes = [
			ctypes.c_int,
			ctypes.POINTER(RECT),
			ctypes.POINTER(RECT),
		]
		_dllMagSetInputTransform.restype = ctypes.c_int
	except Exception:
		_dllMagSetInputTransform = None


def _requireMagnificationFunction(moduleFunction, dllFunction, name):
	if moduleFunction is not None:
		return moduleFunction
	if dllFunction is None:
		raise OSError(f"{name} is unavailable")
	return dllFunction


def magnificationAvailable():
	if magnification is None:
		return False
	for name in (
		"MagInitialize",
		"MagUninitialize",
		"MagSetFullscreenColorEffect",
		"MagGetFullscreenColorEffect",
		"MAGCOLOREFFECT",
	):
		if not hasattr(magnification, name):
			return False
	if getattr(magnification, "MagSetFullscreenTransform", None) is None and _dllMagSetFullscreenTransform is None:
		return False
	return True


def magSetFullscreenTransform(magLevel, xOffset, yOffset):
	moduleFunction = getattr(magnification, "MagSetFullscreenTransform", None) if magnification is not None else None
	if moduleFunction is not None:
		result = moduleFunction(magLevel, xOffset, yOffset)
		if result is False or result == 0:
			raise ctypes.WinError(ctypes.get_last_error())
		return result
	function = _requireMagnificationFunction(None, _dllMagSetFullscreenTransform, "MagSetFullscreenTransform")
	if not function(float(magLevel), int(xOffset), int(yOffset)):
		raise ctypes.WinError(ctypes.get_last_error())
	return True


def magSetInputTransform(enabled, source, destination):
	moduleFunction = getattr(magnification, "MagSetInputTransform", None) if magnification is not None else None
	if moduleFunction is not None:
		result = moduleFunction(enabled, source, destination)
		if result is False or result == 0:
			raise ctypes.WinError(ctypes.get_last_error())
		return result
	function = _requireMagnificationFunction(None, _dllMagSetInputTransform, "MagSetInputTransform")
	if not function(int(bool(enabled)), source, destination):
		raise ctypes.WinError(ctypes.get_last_error())
	return True


def hasUiAccess():
	try:
		return bool(systemUtils.hasUiAccess())
	except Exception:
		return False


def gdiPlusAvailable():
	return winGDI is not None and hasattr(winGDI, "gdiPlusInitialize")


def gdiPlusTokenActive():
	return winGDI is not None and bool(getattr(winGDI, "gdipToken", None))


def gdiPlusInitialize():
	if not gdiPlusAvailable():
		raise RuntimeError("GDI+ bindings are unavailable")
	return winGDI.gdiPlusInitialize()


def gdiPlusTerminate():
	if not gdiPlusAvailable():
		return
	return winGDI.gdiPlusTerminate()


def screenCurtainEnabled():
	# Fail closed if the privacy module itself cannot be imported or its state cannot be read:
	# never let the magnifier/overlay run over an unknown Screen Curtain state.
	global _screenCurtainUnavailableWarned
	if screenCurtainModule is None:
		if not _screenCurtainUnavailableWarned:
			_screenCurtainUnavailableWarned = True
			log.warning("Visual Tools: screenCurtain module unavailable; treating Screen Curtain as active")
		return True
	try:
		curtain = screenCurtainModule.screenCurtain
		if curtain is None:
			# Module loaded but no controller instance exists (feature not initialized), so it
			# cannot currently be active; access errors on an instance still fail closed below.
			return False
		return bool(curtain.enabled)
	except Exception:
		log.debugWarning("Visual Tools: could not read the screen curtain state", exc_info=True)
		return True


def objectFromFocusedWindow(hwnd):
	"""Resolve the NVDA object for an OS focus window.

	Used only when NVDA's cached focus object belongs to a popup window that has
	already been hidden (for example a collapsed combo-box drop-down list).
	"""
	if not hwnd:
		return None
	try:
		import winUser  # noqa: PLC0415

		from NVDAObjects.IAccessible import getNVDAObjectFromEvent  # noqa: PLC0415

		return getNVDAObjectFromEvent(hwnd, winUser.OBJID_CLIENT, 0)
	except Exception:
		log.debugWarning("Visual Tools: could not resolve the system focus object", exc_info=True)
		return None


#: Optional read-only transform probe. A non-neutral result is a best-effort conflict
#: signal. A failure is inconclusive.
def magnifierTransform():
	"""Return (level, xOffset, yOffset) for an active full-screen magnifier, or None."""
	if _dllMagGetFullscreenTransform is None:
		return None
	try:
		level = ctypes.c_float()
		xOffset = ctypes.c_int()
		yOffset = ctypes.c_int()
		if not _dllMagGetFullscreenTransform(
			ctypes.byref(level),
			ctypes.byref(xOffset),
			ctypes.byref(yOffset),
		):
			return None
		return level.value, xOffset.value, yOffset.value
	except Exception:
		return None


#: GDI+ SmoothingModeNone. Not exported by winBindings.gdiplus on 2026.3.1; declare the documented
#: OS prototype locally (DESIGN.md 6.5, 17).
_gdiplus = None
try:
	_gdiplus = ctypes.windll.gdiplus
	_gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
	_gdiplus.GdipSetSmoothingMode.restype = ctypes.c_int
	_gdiplus.GdipGraphicsClear.argtypes = [ctypes.c_void_p, ctypes.c_uint]
	_gdiplus.GdipGraphicsClear.restype = ctypes.c_int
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
		return _gdiplus.GdipGraphicsClear(
			ctypes.cast(graphicsPointer, ctypes.c_void_p),
			ctypes.c_uint(argbColor),
		)
	except Exception:
		return None
