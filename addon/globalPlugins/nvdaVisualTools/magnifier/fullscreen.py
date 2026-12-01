"""Thin wrapper over the public Windows Magnification API (no NVDA `_magnifier` import)."""

import ctypes
from ctypes import byref
from ctypes.wintypes import RECT

import addonHandler

addonHandler.initTranslation()

from logHandler import log  # noqa: E402

from .. import nvdaCompat  # noqa: E402
from . import filterHandler  # noqa: E402
from .errorHandling import MagnifierStartError  # noqa: E402


def _detectWindowsMagnifierWindows():
	"""Read-only scan for the Windows Magnifier UI (M0 verified class names)."""
	try:
		user32 = ctypes.windll.user32
		buffer = ctypes.create_unicode_buffer(256)
		matches = []

		WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

		def callback(hwnd, _lparam):
			user32.GetClassNameW(hwnd, buffer, 256)
			name = buffer.value
			if name == "MagUIClass" or "Magnifier" in name:
				matches.append(name)
			return True

		user32.EnumWindows(WNDENUMPROC(callback), 0)
		return matches
	except Exception:
		return []


class MagApi:
	"""Owns the full-screen magnification session. All failures are surfaced as MagnifierStartError
	or OSError for the caller's recovery policy."""

	def __init__(self):
		self._initialized = False
		self._inputTransformSupported = nvdaCompat.hasUiAccess()
		self._displayWidth = 0
		self._displayHeight = 0

	@property
	def initialized(self):
		return self._initialized

	@property
	def displaySize(self):
		return self._displayWidth, self._displayHeight

	def detectsWindowsMagnifier(self):
		return bool(_detectWindowsMagnifierWindows())

	def _readDisplaySize(self):
		try:
			import wx

			rect = wx.Display(0).GetGeometry()
			return int(rect.width), int(rect.height)
		except Exception:
			try:
				user32 = ctypes.windll.user32
				return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
			except Exception:
				return 1920, 1080

	def initialize(self):
		if self._initialized:
			return
		if not nvdaCompat.magnificationAvailable():
			raise MagnifierStartError(
				# Translators: The Windows magnification API is unavailable.
				_("The magnification API is not available on this system."),
			)
		try:
			nvdaCompat.magnification.MagInitialize()
		except OSError as error:
			log.debugWarning("Visual Tools: MagInitialize failed", exc_info=True)
			raise MagnifierStartError(
				# Translators: The magnifier could not start because another magnifier may be running.
				_("Cannot start the magnifier. Another magnifier application may already be running."),
			) from error
		self._displayWidth, self._displayHeight = self._readDisplaySize()
		self._initialized = True
		self._lastTransform = None
		self._inputTransformSupported = nvdaCompat.hasUiAccess()
		log.info(
			"Visual Tools: MagInitialize OK display=%sx%s uiaccess=%s",
			self._displayWidth,
			self._displayHeight,
			self._inputTransformSupported,
		)
		# Clear stale Windows API state, as the built-in does (neutral transform + normal filter).
		try:
			nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect("normal"))
			nvdaCompat.magnification.MagSetFullscreenTransform(1.0, 0, 0)
		except OSError:
			pass

	def _colorEffect(self, filterName):
		matrix = filterHandler.matrixFor(filterName)
		effect = nvdaCompat.magnification.MAGCOLOREFFECT()
		for row in range(5):
			for column in range(5):
				effect.transform[row][column] = float(matrix[row * 5 + column])
		return effect

	def setColorEffect(self, filterName):
		if not self._initialized:
			return
		try:
			nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect(filterName))
		except OSError:
			log.debugWarning("Visual Tools: MagSetFullscreenColorEffect failed", exc_info=True)

	def setTransform(self, zoomPercent, left, top, width, height):
		if not self._initialized:
			return
		ratio = max(1.0, zoomPercent / 100.0)
		parameters = (round(ratio, 3), int(left), int(top), int(width), int(height))
		if parameters == self._lastTransform:
			return
		self._lastTransform = parameters
		log.debug(
			"Visual Tools: transform ratio=%s source=(%s,%s) size=%sx%s",
			*parameters,
		)
		nvdaCompat.magnification.MagSetFullscreenTransform(ratio, int(left), int(top))
		if self._inputTransformSupported:
			source = RECT(int(left), int(top), int(left + width), int(top + height))
			destination = RECT(0, 0, self._displayWidth, self._displayHeight)
			try:
				nvdaCompat.magnification.MagSetInputTransform(True, byref(source), byref(destination))
			except OSError as error:
				if getattr(error, "winerror", None) == 5:
					self._inputTransformSupported = False
					log.debugWarning(
						"Visual Tools: MagSetInputTransform unavailable (UIAccess required); "
						"continuing without input transform.",
					)
				else:
					raise

	def reset(self):
		if not self._initialized:
			return
		try:
			if self._inputTransformSupported:
				neutral = RECT(0, 0, self._displayWidth, self._displayHeight)
				nvdaCompat.magnification.MagSetInputTransform(False, byref(neutral), byref(neutral))
		except OSError:
			pass
		try:
			nvdaCompat.magnification.MagSetFullscreenTransform(1.0, 0, 0)
			nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect("normal"))
		except OSError:
			pass
		try:
			nvdaCompat.magnification.MagUninitialize()
		except OSError:
			pass
		self._initialized = False
