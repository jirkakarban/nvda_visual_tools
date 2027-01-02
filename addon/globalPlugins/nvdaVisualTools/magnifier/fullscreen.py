# SPDX-License-Identifier: GPL-2.0-or-later
"""Thin wrapper over the public Windows Magnification API (no NVDA `_magnifier` import)."""

import ctypes
from ctypes import byref
from ctypes.wintypes import BOOL, DWORD, RECT

import wx

import addonHandler

addonHandler.initTranslation()

from logHandler import log  # noqa: E402

from .. import nvdaCompat  # noqa: E402
from . import filterHandler  # noqa: E402
from .errorHandling import MagnifierStartError  # noqa: E402


_WINDOWS_MAGNIFIER_CLASSES = frozenset({"MagUIClass", "ScreenMagnifierUIWnd"})


def _secureDesktopHookReady():
	if getattr(nvdaCompat, "secureDesktop", None) is None:
		return False
	checker = getattr(nvdaCompat, "secureDesktopHookReady", None)
	if callable(checker):
		return bool(checker())
	return True


def _detectWindowsMagnifierWindows():
	"""Read-only scan for the Windows Magnifier UI (M0 verified class names).

	Windows belonging to this process are skipped: the add-on's own magnification session
	and overlay windows must never trigger self-detection while the magnifier runs.
	"""
	try:
		user32 = ctypes.windll.user32
		kernel32 = ctypes.windll.kernel32
		buffer = ctypes.create_unicode_buffer(256)
		currentProcessId = kernel32.GetCurrentProcessId()
		processId = DWORD()
		matches = []

		WNDENUMPROC = ctypes.WINFUNCTYPE(BOOL, ctypes.c_void_p, ctypes.c_void_p)

		def callback(hwnd, _lparam):
			# Clear the shared buffer so a failed GetClassNameW cannot report the previous
			# window's class name (a stale match would falsely block the magnifier start).
			buffer.value = ""
			user32.GetClassNameW(hwnd, buffer, 256)
			name = buffer.value
			if name in _WINDOWS_MAGNIFIER_CLASSES:
				user32.GetWindowThreadProcessId(hwnd, ctypes.byref(processId))
				if processId.value == currentProcessId:
					return True
				matches.append(name)
			return True

		user32.EnumWindows(WNDENUMPROC(callback), 0)
		if matches:
			log.debug(
				"Visual Tools: Windows-Magnifier-like window classes: %s",
				",".join(sorted(set(matches))),
			)
		return matches
	except Exception:
		# Best-effort probe only; the caller treats an unavailable scan as no conflict.
		log.debugWarning("Visual Tools: Windows Magnifier window scan failed", exc_info=True)
		return []


class MagApi:
	"""Owns the full-screen magnification session. All failures are surfaced as MagnifierStartError
	or OSError for the caller's recovery policy."""

	def __init__(self):
		self._initialized = False
		self._needsUninitialize = False
		self._needsCleanup = False
		self._inputTransformActive = False
		# Never call MagSetInputTransform when the secure-desktop hook is unavailable or
		# failed to register: without notifications we cannot know whether the secure
		# desktop is active.
		self._inputTransformSupported = bool(nvdaCompat.hasUiAccess()) and _secureDesktopHookReady()
		self._displayWidth = 0
		self._displayHeight = 0
		self._lastTransform = None
		self._lastFilter = None

	@property
	def initialized(self):
		return self._initialized

	@property
	def displaySize(self):
		return self._displayWidth, self._displayHeight

	def primaryDisplaySize(self):
		"""Return primary display geometry without requiring MagInitialize()."""
		if self._displayWidth > 0 and self._displayHeight > 0:
			return self._displayWidth, self._displayHeight
		return self._readDisplaySize()

	def detectsWindowsMagnifier(self):
		return bool(_detectWindowsMagnifierWindows())

	def refreshDisplay(self):
		"""Re-read the primary display size after a WM_DISPLAYCHANGE notification."""
		if not self._initialized:
			return
		self._displayWidth, self._displayHeight = self._readDisplaySize()
		self._lastTransform = None

	def _readDisplaySize(self):
		try:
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
		if self._inputTransformActive and not self._disableInputTransform():
			raise MagnifierStartError(
				# Translators: The magnifier could not start.
				_("The magnifier could not start."),
			)
		if self._needsUninitialize:
			try:
				nvdaCompat.magnification.MagUninitialize()
			except OSError as error:
				log.debugWarning(
					"Visual Tools: could not balance an earlier MagInitialize before restart",
					exc_info=True,
				)
				raise MagnifierStartError(
					# Translators: The magnifier could not start.
					_("The magnifier could not start."),
				) from error
			self._needsUninitialize = False
		try:
			nvdaCompat.magnification.MagInitialize()
		except OSError as error:
			log.debugWarning("Visual Tools: MagInitialize failed", exc_info=True)
			raise MagnifierStartError(
				# Translators: The magnifier could not start because another magnifier may be running.
				_("Cannot start the magnifier. Another magnifier application may already be running."),
			) from error
		self._needsUninitialize = True
		self._needsCleanup = True
		self._inputTransformActive = False
		self._displayWidth, self._displayHeight = self._readDisplaySize()
		self._initialized = True
		self._lastTransform = None
		self._lastFilter = None
		# Keep the secure-desktop hook guard from __init__: without a registered hook we
		# cannot know the secure desktop state, so input remapping must stay disabled.
		self._inputTransformSupported = bool(nvdaCompat.hasUiAccess()) and _secureDesktopHookReady()
		log.info(
			"Visual Tools: MagInitialize OK display=%sx%s uiaccess=%s",
			self._displayWidth,
			self._displayHeight,
			self._inputTransformSupported,
		)
		# Clear stale Windows API state, as the built-in does (neutral transform + normal filter).
		try:
			nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect("normal"))
			self._lastFilter = "normal"
		except OSError:
			log.debugWarning("Visual Tools: could not reset fullscreen color effect", exc_info=True)
		try:
			nvdaCompat.magSetFullscreenTransform(1.0, 0, 0)
		except OSError:
			log.debugWarning("Visual Tools: could not reset fullscreen transform", exc_info=True)

	def _colorEffect(self, filterName):
		matrix = filterHandler.matrixFor(filterName)
		effect = nvdaCompat.magnification.MAGCOLOREFFECT()
		for row in range(5):
			for column in range(5):
				effect.transform[row][column] = float(matrix[row * 5 + column])
		return effect

	def setColorEffect(self, filterName):
		"""Apply a full-screen color effect. Returns True when it is (already) applied."""
		if not self._initialized:
			return False
		if filterName == self._lastFilter:
			return True
		try:
			nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect(filterName))
		except OSError:
			log.debugWarning("Visual Tools: MagSetFullscreenColorEffect failed", exc_info=True)
			return False
		self._lastFilter = filterName
		return True

	def _disableInputTransform(self):
		if not self._inputTransformActive and not self._inputTransformSupported:
			return True
		neutral = RECT(0, 0, self._displayWidth, self._displayHeight)
		try:
			nvdaCompat.magSetInputTransform(False, byref(neutral), byref(neutral))
		except OSError:
			log.debugWarning("Visual Tools: could not disable input transform", exc_info=True)
			return False
		self._inputTransformActive = False
		return True

	def setTransform(self, zoomPercent, left, top, width, height):
		if not self._initialized:
			return
		ratio = max(1.0, zoomPercent / 100.0)
		parameters = (round(ratio, 3), int(left), int(top), int(width), int(height))
		if parameters == self._lastTransform:
			return
		log.debug(
			"Visual Tools: transform ratio=%s source=(%s,%s) size=%sx%s",
			*parameters,
		)
		previousParameters = self._lastTransform
		nvdaCompat.magSetFullscreenTransform(ratio, int(left), int(top))
		if self._inputTransformSupported:
			source = RECT(int(left), int(top), int(left + width), int(top + height))
			destination = RECT(0, 0, self._displayWidth, self._displayHeight)
			try:
				nvdaCompat.magSetInputTransform(True, byref(source), byref(destination))
				self._inputTransformActive = True
			except OSError as error:
				if self._inputTransformActive:
					# A previous mapping is still active. Never leave it pointing at an old
					# source rectangle while the visual view moves; disable it or roll back.
					if not self._disableInputTransform():
						try:
							if previousParameters is not None:
								nvdaCompat.magSetFullscreenTransform(
									previousParameters[0],
									previousParameters[1],
									previousParameters[2],
								)
							else:
								nvdaCompat.magSetFullscreenTransform(1.0, 0, 0)
						except OSError:
							log.debugWarning(
								"Visual Tools: could not roll back visual transform after input failure",
								exc_info=True,
							)
						raise
				self._inputTransformActive = False
				if getattr(error, "winerror", None) == 5:
					self._inputTransformSupported = False
					log.debugWarning(
						"Visual Tools: MagSetInputTransform unavailable (UIAccess required); "
						"continuing without input transform.",
					)
				else:
					self._inputTransformSupported = False
					log.warning(
						"Visual Tools: MagSetInputTransform failed; continuing without input transform",
						exc_info=True,
					)
		# Commit only after every API call succeeded so a transient failure is retried on the
		# next timer tick instead of being treated as already applied.
		self._lastTransform = parameters

	def reset(self):
		"""Restore neutral magnification state and uninitialize the API.

		Returns True when every step succeeded. A False return means the screen may still
		be magnified or the input transform may still redirect input; callers must announce
		and persist the failure so the user is not left with a silently stuck view.
		"""
		if (
			not self._initialized
			and not self._needsCleanup
			and not self._needsUninitialize
			and not self._inputTransformActive
		):
			return True
		failures = []
		if self._inputTransformSupported or self._inputTransformActive:
			if not self._disableInputTransform():
				failures.append("input_transform")
		apiReady = self._initialized or self._needsUninitialize
		if apiReady:
			try:
				nvdaCompat.magSetFullscreenTransform(1.0, 0, 0)
			except OSError:
				failures.append("transform")
				log.debugWarning("Visual Tools: could not reset the magnification transform", exc_info=True)
			try:
				nvdaCompat.magnification.MagSetFullscreenColorEffect(self._colorEffect("normal"))
			except OSError:
				failures.append("color_effect")
				log.debugWarning("Visual Tools: could not reset the fullscreen color effect", exc_info=True)
			try:
				nvdaCompat.magnification.MagUninitialize()
				self._needsUninitialize = False
			except OSError:
				self._needsUninitialize = True
				failures.append("uninitialize")
				log.debugWarning("Visual Tools: could not uninitialize the magnification API", exc_info=True)
		self._initialized = False
		self._lastTransform = None
		self._lastFilter = None
		if failures:
			self._needsCleanup = True
			log.error("Visual Tools: magnifier reset incomplete: %s", ", ".join(failures))
			return False
		self._needsCleanup = False
		return True

	def releasePreservedInitialization(self):
		"""Balance a MagInitialize call that was left alive while Screen Curtain was active.

		Screen Curtain also uses the full-screen magnification API and calls MagUninitialize
		when it is disabled. Magnification API initialize/uninitialize calls must be balanced;
		leaving our initialization unbalanced prevents the next MagInitialize from working.
		Call this only after Screen Curtain has been disabled.
		"""
		if not self._initialized and not self._needsUninitialize:
			if (self._inputTransformSupported or self._inputTransformActive) and not self._disableInputTransform():
				return False
			self._inputTransformActive = False
			self._needsCleanup = False
			self._lastTransform = None
			self._lastFilter = None
			return True
		if (self._inputTransformSupported or self._inputTransformActive) and not self._disableInputTransform():
			return False
		try:
			nvdaCompat.magnification.MagUninitialize()
		except Exception:
			log.debugWarning("Visual Tools: MagUninitialize failed during preserved release", exc_info=True)
			self._initialized = False
			self._needsUninitialize = True
			return False
		self._initialized = False
		self._needsUninitialize = False
		self._needsCleanup = False
		self._inputTransformActive = False
		self._lastTransform = None
		self._lastFilter = None
		return True
