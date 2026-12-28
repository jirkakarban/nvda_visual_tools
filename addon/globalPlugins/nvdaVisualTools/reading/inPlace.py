# SPDX-License-Identifier: GPL-2.0-or-later
"""A (Read from Here) presenter: live rectangles, reading overlay lease and magnifier lease."""

import ctypes
from ctypes import wintypes

import addonHandler

addonHandler.initTranslation()

from logHandler import log  # noqa: E402

from .model import ReadingRect, ReadingSnapshot  # noqa: E402
from .readingOverlay import ReadingOverlayWindow  # noqa: E402

DEFAULT_MARGIN = 2


class _LOGFONTW(ctypes.Structure):
	_fields_ = [
		("lfHeight", ctypes.c_long),
		("lfWidth", ctypes.c_long),
		("lfEscapement", ctypes.c_long),
		("lfOrientation", ctypes.c_long),
		("lfWeight", ctypes.c_long),
		("lfItalic", ctypes.c_byte),
		("lfUnderline", ctypes.c_byte),
		("lfStrikeOut", ctypes.c_byte),
		("lfCharSet", ctypes.c_byte),
		("lfOutPrecision", ctypes.c_byte),
		("lfClipPrecision", ctypes.c_byte),
		("lfQuality", ctypes.c_byte),
		("lfPitchAndFamily", ctypes.c_byte),
		("lfFaceName", ctypes.c_wchar * 32),
	]


def _rectFromRaw(raw):
	try:
		if hasattr(raw, "width") and hasattr(raw, "height"):
			return (
				int(round(float(raw.left))),
				int(round(float(raw.top))),
				int(round(float(raw.width))),
				int(round(float(raw.height))),
			)
		if hasattr(raw, "right") and hasattr(raw, "bottom"):
			left = int(round(float(raw.left)))
			top = int(round(float(raw.top)))
			right = int(round(float(raw.right)))
			bottom = int(round(float(raw.bottom)))
			return left, top, right - left, bottom - top
		if isinstance(raw, (tuple, list)) and len(raw) >= 4:
			return (
				int(round(float(raw[0]))),
				int(round(float(raw[1]))),
				int(round(float(raw[2]))),
				int(round(float(raw[3]))),
			)
	except Exception:
		return None
	return None


def _fontLineHeight(obj):
	hwnd = getattr(obj, "windowHandle", None) if obj is not None else None
	if not hwnd:
		return None
	try:
		user32 = ctypes.WinDLL("user32", use_last_error=True)
		gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
		sendMessageTimeout = user32.SendMessageTimeoutW
		sendMessageTimeout.argtypes = [
			ctypes.c_void_p,
			ctypes.c_uint,
			ctypes.c_size_t,
			ctypes.c_ssize_t,
			ctypes.c_uint,
			ctypes.c_uint,
			ctypes.POINTER(ctypes.c_size_t),
		]
		sendMessageTimeout.restype = ctypes.c_ssize_t
		output = ctypes.c_size_t(0)
		# WM_GETFONT; SMTO_BLOCK | SMTO_ABORTIFHUNG, 50 ms cap.
		if not sendMessageTimeout(
			ctypes.c_void_p(hwnd),
			0x0031,
			0,
			0,
			0x0001 | 0x0002,
			50,
			ctypes.byref(output),
		):
			return None
		hfont = output.value
		if not hfont:
			return None
		getObject = gdi32.GetObjectW
		getObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
		getObject.restype = ctypes.c_int
		logfont = _LOGFONTW()
		if getObject(ctypes.c_void_p(hfont), ctypes.sizeof(logfont), ctypes.byref(logfont)) <= 0:
			return None
		height = abs(int(logfont.lfHeight))
		return height if height > 0 else None
	except Exception:
		return None


class InPlacePresenter:
	def __init__(self, controller, renderService, magnifier=None):
		self._controller = controller
		self._renderService = renderService
		self._magnifier = magnifier
		self._lease = None
		self._snapshotSeq = 0
		self._lineHeight = None
		self._visualLimitAnnounced = False
		self._secondaryLimitAnnounced = False
		self._settings = None
		self._lastShow = None
		self._lastRect = None
		self._followMagnifier = True
		self._source = None

	def _announce(self, message):
		announce = getattr(self._controller, "_announce", None)
		if callable(announce):
			try:
				announce(message)
			except Exception:
				log.debugWarning(
					"Visual Tools: _announce failed",
					exc_info=True,
				)

	def prepare(self, *, settings, source=None):
		self._settings = settings
		self._source = source
		self._lineHeight = None
		self._visualLimitAnnounced = False
		self._secondaryLimitAnnounced = False
		self._lastShow = None
		self._lastRect = None
		if self._magnifier is not None:
			begin = getattr(self._magnifier, "beginReadingSession", None)
			if callable(begin):
				try:
					begin()
				except Exception:
					log.debugWarning(
						"Visual Tools: prepare failed",
						exc_info=True,
					)

	def _ensureLease(self):
		if self._lease is not None:
			return self._lease
		if self._renderService is None:
			return None
		try:
			self._lease = self._renderService.acquireLease("reading", ReadingOverlayWindow)
		except Exception:
			self._lease = None
		return self._lease

	def _inferLineHeight(self, rawRects, chunk=None):
		if self._lineHeight:
			return self._lineHeight
		heights = [height for _left, _top, _width, height in rawRects if height > 0]
		if heights:
			heights.sort()
			self._lineHeight = heights[len(heights) // 2]
			return self._lineHeight
		for rects in (rawRects, self._rawRectsFromInfo(getattr(chunk, "rangeInfo", None))):
			tops = sorted({top for _left, top, _width, height in rects if height <= 0})
			deltas = [second - first for first, second in zip(tops, tops[1:]) if second > first]
			if deltas:
				deltas.sort()
				self._lineHeight = deltas[len(deltas) // 2]
				return self._lineHeight
		obj = None
		try:
			obj = getattr(chunk, "rangeInfo", None)
			obj = getattr(obj, "obj", obj)
		except Exception:
			obj = None
		height = _fontLineHeight(obj)
		if height:
			self._lineHeight = height
			return height
		return None

	def _rawRectsFromInfo(self, info):
		if info is None:
			return []
		try:
			boundingRects = info.boundingRects
		except Exception:
			return []
		rawRects = []
		try:
			for raw in boundingRects:
				rect = _rectFromRaw(raw)
				if rect is not None:
					rawRects.append(rect)
		except Exception:
			return []
		return rawRects

	def _rectsForInfo(self, info, chunk=None):
		rawRects = self._rawRectsFromInfo(info)
		if not rawRects:
			return []
		lineHeight = self._inferLineHeight(rawRects, chunk)
		result = []
		seen = set()
		for left, top, width, height in rawRects:
			if width <= 0:
				continue
			if height <= 0:
				if not lineHeight:
					continue
				height = lineHeight
			key = (left, top, width, height)
			if key in seen:
				continue
			seen.add(key)
			result.append(ReadingRect(left, top, width, height))
		return result

	def _showVisualLimitationOnce(self):
		if self._visualLimitAnnounced:
			return
		self._visualLimitAnnounced = True
		self._announce(_("Reading outline is unavailable for this text."))

	def _showSecondaryLimitOnce(self):
		if self._secondaryLimitAnnounced:
			return
		self._secondaryLimitAnnounced = True
		self._announce(_("Magnifier reading follow is available on the primary display only."))

	def _applyMagnifierTarget(self, rect):
		if self._magnifier is None:
			return
		if not self._followMagnifier or rect is None:
			try:
				self._magnifier.clearReadingTarget()
			except Exception:
				log.debugWarning(
					"Visual Tools: _applyMagnifierTarget failed",
					exc_info=True,
				)
			return
		try:
			result = self._magnifier.setReadingTarget(rect)
		except Exception:
			result = False
		if result is False:
			self._showSecondaryLimitOnce()

	def show(self, *, chunk, wordIndex, rangeInfo, settings, followMagnifier):
		self._settings = settings
		self._followMagnifier = bool(followMagnifier)
		self._lastShow = {
			"chunk": chunk,
			"wordIndex": wordIndex,
			"rangeInfo": rangeInfo,
			"settings": settings,
			"followMagnifier": self._followMagnifier,
		}
		granularity = settings.inPlace.highlightGranularity
		highlightInfo = rangeInfo
		if granularity == "none":
			highlightInfo = None
		rects = self._rectsForInfo(highlightInfo, chunk) if highlightInfo is not None else []
		if (
			granularity != "none"
			and highlightInfo is not None
			and not rects
			and settings.sourceCaretMode == "virtual"
			and self._source is not None
			and chunk is not None
		):
			scroll = getattr(self._source, "scroll_range_into_view", None)
			if callable(scroll):
				try:
					if scroll(chunk):
						rects = self._rectsForInfo(highlightInfo, chunk)
				except Exception:
					log.debugWarning(
						"Visual Tools: show failed",
						exc_info=True,
					)
		if granularity != "none" and highlightInfo is not None and not rects:
			self._showVisualLimitationOnce()
		if granularity == "none":
			# No reading outline: release the reading lease so the built-in highlighter is
			# restored when no other render lease remains.
			self._releaseLease()
		elif rects:
			lease = self._ensureLease()
			if lease is not None:
				if lease.errorType is not None:
					self._releaseLease()
					self._showVisualLimitationOnce()
				else:
					self._snapshotSeq += 1
					snapshot = ReadingSnapshot(
						sequence=self._snapshotSeq,
						rects=tuple(rects),
						color=settings.inPlace.highlightColor,
						width=settings.inPlace.highlightWidth,
						style="solid",
						margin=DEFAULT_MARGIN,
					)
					lease.update(snapshot)
					lease.show()
		elif self._lease is not None:
			self._lease.hide()
		# Magnifier follow uses the acknowledged reading rectangle; when granularity is none use
		# the chunk rectangle for a stable anchor without creating an overlay lease.
		targetRects = rects
		if granularity == "none" and chunk is not None and getattr(chunk, "rangeInfo", None) is not None:
			targetRects = self._rectsForInfo(chunk.rangeInfo, chunk)
			if not targetRects:
				self._showVisualLimitationOnce()
		self._lastRect = targetRects[0] if targetRects else None
		self._applyMagnifierTarget(self._lastRect)
		return True

	def hide(self):
		if self._lease is not None:
			try:
				self._lease.hide()
			except Exception:
				log.debugWarning(
					"Visual Tools: hide failed",
					exc_info=True,
				)
		if self._magnifier is not None:
			try:
				self._magnifier.clearReadingTarget()
			except Exception:
				log.debugWarning(
					"Visual Tools: hide failed",
					exc_info=True,
				)

	def _releaseLease(self):
		lease = self._lease
		self._lease = None
		if lease is not None:
			try:
				lease.release()
			except Exception:
				log.debugWarning(
					"Visual Tools: _releaseLease failed",
					exc_info=True,
				)

	def release(self):
		self.hide()
		self._releaseLease()
		self._lastShow = None
		self._lastRect = None

	def apply_settings(self, *, settings):
		self._settings = settings
		if self._lastShow is not None:
			try:
				self.show(
					chunk=self._lastShow["chunk"],
					wordIndex=self._lastShow["wordIndex"],
					rangeInfo=self._lastShow["rangeInfo"],
					settings=settings,
					followMagnifier=self._followMagnifier,
				)
			except Exception:
				log.debugWarning("Visual Tools: reading presenter settings update failed", exc_info=True)

	def ownsWindowObject(self, obj):
		lease = self._lease
		handle = getattr(lease, "handle", None) if lease is not None else None
		if not handle or obj is None:
			return False
		current = obj
		for _ in range(8):
			if current is None:
				break
			try:
				candidate = getattr(current, "windowHandle", None)
			except Exception:
				candidate = None
			if candidate and int(candidate) == int(handle):
				return True
			try:
				current = getattr(current, "parent", None)
			except Exception:
				break
		return False

	def set_follow_magnifier(self, enabled):
		self._followMagnifier = bool(enabled)
		if not self._followMagnifier:
			self._applyMagnifierTarget(None)
		else:
			self._applyMagnifierTarget(self._lastRect)

	def follow_reading_position(self):
		if self._magnifier is not None:
			method = getattr(self._magnifier, "followReadingPosition", None)
			if callable(method):
				try:
					method()
				except Exception:
					log.debugWarning(
						"Visual Tools: follow_reading_position failed",
						exc_info=True,
					)
		self._followMagnifier = True
		self._applyMagnifierTarget(self._lastRect)
