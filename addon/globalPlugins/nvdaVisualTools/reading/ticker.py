# SPDX-License-Identifier: GPL-2.0-or-later
"""C (Ticker): bounded visible text run, monotonic visual clock, and presenter (M8-T2/T3/T4)."""

import bisect
from collections import OrderedDict
import ctypes
from ctypes import wintypes
import math
import re
import time

import addonHandler

addonHandler.initTranslation()

from .model import ReadingRect, SourceSnapshot, TickerSnapshot  # noqa: E402

MAX_LOOKAHEAD_WORDS = 64
MAX_LOOKAHEAD_CHARACTERS = 1024
DEFAULT_PADDING = 16
DEFAULT_MARGIN = 2

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_VALID_POSITIONS = ("top", "bottom", "center")
_VALID_MONITORS = ("source", "primary")
_WPM_MIN = 20
_WPM_MAX = 1000
_INTERVAL_MIN = 20
_INTERVAL_MAX = 60
_FONT_SIZE_MIN = 8
_FONT_SIZE_MAX = 200
TICKER_WIDTH_CACHE_LIMIT = 4096


class TickerError(Exception):
	"""Static failure reason for refusing or pausing Ticker without content leakage."""

	def __init__(self, reason):
		super().__init__(reason)
		self.reason = reason


def _defaultCallLater(delay, callback):
	import wx

	return wx.CallLater(delay, callback)


def displayWordText(text):
	"""Return a safe single-line display token or fail closed on unrenderable input."""
	if not isinstance(text, str) or not text:
		raise TickerError("unrenderable")
	chars = []
	for char in text:
		code = ord(char)
		if 0xD800 <= code <= 0xDFFF:
			raise TickerError("unrenderable")
		if code < 0x20 or 0x7F <= code <= 0x9F:
			chars.append(" ")
		else:
			chars.append(char)
	result = "".join(chars).strip()
	if not result:
		raise TickerError("unrenderable")
	try:
		result.encode("utf-16-le")
	except Exception:
		raise TickerError("unrenderable")
	return result


def _isValidColor(value):
	return isinstance(value, str) and bool(_COLOR_RE.match(value))


def validateTickerSettings(settings):
	"""Validate presentation settings without mutating persisted configuration."""
	ticker = getattr(settings, "ticker", None)
	if ticker is None:
		raise TickerError("invalid_settings")
	position = getattr(ticker, "position", None)
	monitor = getattr(ticker, "monitor", None)
	fullscreen = getattr(ticker, "fullscreen", False)
	fontFamily = getattr(ticker, "fontFamily", None)
	try:
		wpm = int(getattr(ticker, "wordsPerMinute", 0))
		interval = int(getattr(ticker, "updateIntervalMs", 0))
		fontSizePt = int(getattr(ticker, "fontSizePt", 0))
	except Exception:
		raise TickerError("invalid_settings")
	if position not in _VALID_POSITIONS or monitor not in _VALID_MONITORS:
		raise TickerError("invalid_settings")
	if not isinstance(fullscreen, bool):
		raise TickerError("invalid_settings")
	if not (_WPM_MIN <= wpm <= _WPM_MAX):
		raise TickerError("invalid_settings")
	if not (_INTERVAL_MIN <= interval <= _INTERVAL_MAX):
		raise TickerError("invalid_settings")
	if not (_FONT_SIZE_MIN <= fontSizePt <= _FONT_SIZE_MAX):
		raise TickerError("invalid_settings")
	if not isinstance(fontFamily, str) or not fontFamily.strip():
		raise TickerError("invalid_settings")
	if (
		len(fontFamily) > 100
		or "/" in fontFamily
		or "\\" in fontFamily
		or "\0" in fontFamily
		or any(ord(char) < 32 for char in fontFamily)
	):
		raise TickerError("invalid_settings")
	if not _isValidColor(getattr(ticker, "foregroundColor", None)):
		raise TickerError("invalid_settings")
	if not _isValidColor(getattr(ticker, "backgroundColor", None)):
		raise TickerError("invalid_settings")
	return ticker


class TickerDocument:
	"""Bounded word view over a SourceSnapshot without flattening the full text."""

	def __init__(self, snapshot):
		if not isinstance(snapshot, SourceSnapshot):
			raise TickerError("invalid_snapshot")
		self._chunks = tuple(snapshot.chunks)
		self._wordEnds = []
		total = 0
		for chunk in self._chunks:
			total += len(getattr(chunk, "words", ()) or ())
			self._wordEnds.append(total)
		self._totalWords = total

	@property
	def wordCount(self):
		return self._totalWords

	@property
	def chunkCount(self):
		return len(self._chunks)

	def chunkAt(self, chunkIndex):
		if not isinstance(chunkIndex, int) or chunkIndex < 0 or chunkIndex >= len(self._chunks):
			return None
		return self._chunks[chunkIndex]

	def locate(self, linearIndex):
		"""Return (chunkIndex, localWordIndex, displayText) or None."""
		if (
			not isinstance(linearIndex, int)
			or self._totalWords <= 0
			or linearIndex < 0
			or linearIndex >= self._totalWords
		):
			return None
		chunkIndex = bisect.bisect_right(self._wordEnds, linearIndex)
		if chunkIndex >= len(self._chunks):
			chunkIndex = len(self._chunks) - 1
		chunk = self._chunks[chunkIndex]
		start = self._wordEnds[chunkIndex - 1] if chunkIndex > 0 else 0
		local = linearIndex - start
		span = chunk.words[local]
		raw = chunk.text[span.start : span.end]
		return chunkIndex, local, displayWordText(raw)

	def linearFor(self, chunkIndex, localWordIndex):
		if not isinstance(chunkIndex, int) or chunkIndex < 0 or chunkIndex >= len(self._chunks):
			return None
		chunk = self._chunks[chunkIndex]
		if not isinstance(localWordIndex, int):
			return None
		if localWordIndex < 0 or localWordIndex >= len(chunk.words):
			return None
		start = self._wordEnds[chunkIndex - 1] if chunkIndex > 0 else 0
		return start + localWordIndex

	def chunkStartLinear(self, chunkIndex):
		if not isinstance(chunkIndex, int) or chunkIndex < 0 or chunkIndex >= len(self._chunks):
			return None
		return self._wordEnds[chunkIndex - 1] if chunkIndex > 0 else 0

	def wordsFrom(self, linearIndex, maxWords=MAX_LOOKAHEAD_WORDS, maxChars=MAX_LOOKAHEAD_CHARACTERS):
		"""Return the current word plus a bounded look-ahead run of display words."""
		if self._totalWords <= 0:
			return ()
		linearIndex = max(0, min(int(linearIndex), self._totalWords - 1))
		maxWords = max(1, int(maxWords))
		maxChars = max(1, int(maxChars))
		words = []
		chars = 0
		index = linearIndex
		while index < self._totalWords and len(words) < maxWords:
			located = self.locate(index)
			if located is None:
				break
			text = located[2]
			if words and chars + len(text) > maxChars:
				break
			words.append(text)
			chars += len(text)
			if chars >= maxChars:
				break
			index += 1
		return tuple(words)


class TickerClock:
	"""Monotonic elapsed-time clock at a constant pixel scroll velocity.

	Timer ticks never determine distance. ``unitWidthProvider(wordIndex)`` returns the measured
	pixel width of that word plus its following space; ``referenceUnitWidth`` is the average
	measured word-plus-space width that converts words per minute into pixels per second. A word
	therefore stays visible in proportion to its measured width, so short and long words scroll
	at the same speed. With the default uniform unit width and reference width of 1.0, every
	word lasts exactly 60000 / wordsPerMinute milliseconds.
	"""

	def __init__(
		self,
		wordCount,
		wordsPerMinute=120,
		clock=time.monotonic,
		initialWord=0,
		unitWidthProvider=None,
		referenceUnitWidth=1.0,
	):
		self._wordCount = max(0, int(wordCount))
		self._wordsPerMinute = max(_WPM_MIN, min(_WPM_MAX, int(wordsPerMinute)))
		self._clock = clock
		self._unitWidthProvider = unitWidthProvider
		try:
			reference = float(referenceUnitWidth)
		except Exception:
			reference = 1.0
		self._referenceUnitWidth = reference if math.isfinite(reference) and reference > 0 else 1.0
		if self._wordCount <= 0:
			self._word = 0
			self._progress = 1.0
		else:
			self._word = max(0, min(int(initialWord), self._wordCount - 1))
			self._progress = 0.0
		self._playing = False
		self._originTime = None

	@property
	def wordCount(self):
		return self._wordCount

	@property
	def wordsPerMinute(self):
		return self._wordsPerMinute

	@property
	def playing(self):
		return self._playing

	@property
	def wordDurationMs(self):
		"""Average word duration at the words-per-minute setting and reference width."""
		return 60000.0 / self._wordsPerMinute

	@property
	def referenceUnitWidth(self):
		return self._referenceUnitWidth

	@property
	def pixelsPerSecond(self):
		return self._referenceUnitWidth * self._wordsPerMinute / 60.0

	def _now(self, now=None):
		return self._clock() if now is None else now

	def _unitWidth(self, wordIndex):
		if self._unitWidthProvider is None:
			return 1.0
		width = self._unitWidthProvider(wordIndex)
		try:
			width = float(width)
		except Exception:
			raise TickerError("visual_unavailable")
		if not math.isfinite(width) or width <= 0:
			raise TickerError("visual_unavailable")
		return width

	def _isFinished(self, word, progress):
		if self._wordCount <= 0:
			return True
		return word >= self._wordCount - 1 and progress >= 1.0

	def _advance(self, word, progress, elapsed):
		"""Map elapsed seconds from (word, progress) at constant pixel velocity."""
		if self._wordCount <= 0:
			return 0, 1.0, True
		word = max(0, min(int(word), self._wordCount - 1))
		progress = max(0.0, min(1.0, float(progress)))
		if self._isFinished(word, progress):
			return self._wordCount - 1, 1.0, True
		distance = elapsed * self.pixelsPerSecond
		if distance <= 0:
			return word, progress, False
		width = self._unitWidth(word)
		remaining = (1.0 - progress) * width
		if distance < remaining:
			return word, progress + distance / width, False
		distance -= remaining
		word += 1
		while word < self._wordCount:
			width = self._unitWidth(word)
			if distance < width:
				return word, distance / width, False
			distance -= width
			word += 1
		return self._wordCount - 1, 1.0, True

	def position(self, now=None):
		if self._wordCount <= 0:
			return 0.0
		word, progress, _finished = self.current(now)
		return float(word) + float(progress)

	def finished(self, now=None):
		if self._wordCount <= 0:
			return True
		_word, _progress, finished = self.current(now)
		return finished

	def current(self, now=None):
		"""Return (wordIndex, progress, finished) from the elapsed monotonic clock."""
		if self._wordCount <= 0:
			return 0, 1.0, True
		if not self._playing or self._originTime is None:
			return self._word, self._progress, self._isFinished(self._word, self._progress)
		nowValue = self._now(now)
		elapsed = max(0.0, nowValue - self._originTime)
		word, progress, finished = self._advance(self._word, self._progress, elapsed)
		# Rebase to the current position so each query only measures newly crossed words.
		self._word = word
		self._progress = progress
		self._originTime = nowValue
		return word, progress, finished

	def play(self, now=None):
		if self._playing:
			return True
		if self._wordCount <= 0 or self._isFinished(self._word, self._progress):
			return False
		self._originTime = self._now(now)
		self._playing = True
		return True

	def pause(self, now=None):
		if not self._playing:
			return False
		word, progress, _finished = self.current(now)
		self._word = word
		self._progress = progress
		self._originTime = None
		self._playing = False
		return True

	def seek(self, wordIndex, now=None, *, playing=None):
		if self._wordCount <= 0:
			return False
		target = int(wordIndex)
		if target >= self._wordCount:
			self._word = self._wordCount - 1
			self._progress = 1.0
		else:
			self._word = max(0, target)
			self._progress = 0.0
		if playing is not None:
			self._playing = bool(playing)
		self._originTime = self._now(now) if self._playing else None
		return True

	def _repin(self, now=None):
		nowValue = self._now(now) if self._playing and self._originTime is not None else None
		if nowValue is not None:
			word, progress, _finished = self.current(nowValue)
			self._word = word
			self._progress = progress
			self._originTime = nowValue
		return nowValue

	def setWordsPerMinute(self, wordsPerMinute, now=None):
		value = max(_WPM_MIN, min(_WPM_MAX, int(wordsPerMinute)))
		if value == self._wordsPerMinute:
			return False
		self._repin(now)
		self._wordsPerMinute = value
		return True

	def setReferenceUnitWidth(self, referenceUnitWidth, now=None):
		try:
			reference = float(referenceUnitWidth)
		except Exception:
			return False
		if not math.isfinite(reference) or reference <= 0:
			return False
		if reference == self._referenceUnitWidth:
			return False
		self._repin(now)
		self._referenceUnitWidth = reference
		return True


class _TextMetricW(ctypes.Structure):
	_fields_ = [
		("tmHeight", wintypes.LONG),
		("tmAscent", wintypes.LONG),
		("tmDescent", wintypes.LONG),
		("tmInternalLeading", wintypes.LONG),
		("tmExternalLeading", wintypes.LONG),
		("tmAveCharWidth", wintypes.LONG),
		("tmMaxCharWidth", wintypes.LONG),
		("tmWeight", wintypes.LONG),
		("tmOverhang", wintypes.LONG),
		("tmDigitizedAspectX", wintypes.LONG),
		("tmDigitizedAspectY", wintypes.LONG),
		("tmFirstChar", wintypes.WCHAR),
		("tmLastChar", wintypes.WCHAR),
		("tmDefaultChar", wintypes.WCHAR),
		("tmBreakChar", wintypes.WCHAR),
		("tmItalic", wintypes.BYTE),
		("tmUnderlined", wintypes.BYTE),
		("tmStruckOut", wintypes.BYTE),
		("tmPitchAndFamily", wintypes.BYTE),
		("tmCharSet", wintypes.BYTE),
	]


class TickerMetrics:
	"""Main-thread bounded GDI word-width measurement for the Ticker visual clock.

	The render thread owns its own GDI measurement/font for drawing
	(``readingOverlay.TickerTextRenderer``). This helper measures the same words with the same
	font/DPI parameters so the elapsed-time clock can give each word a duration proportional to
	its measured width plus the following space.
	"""

	def __init__(self):
		self._gdi32 = None
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache = OrderedDict()
		self._spaceWidth = 0
		self._fontHeight = 0
		self._referenceUnitWidth = 0.0
		self._measureCalls = 0

	@property
	def fontKey(self):
		return self._fontKey

	@property
	def widthCacheSize(self):
		return len(self._widthCache)

	@property
	def measureCalls(self):
		return self._measureCalls

	@property
	def spaceWidth(self):
		return self._spaceWidth

	@property
	def fontHeight(self):
		return self._fontHeight

	@property
	def referenceUnitWidth(self):
		return self._referenceUnitWidth

	def _load(self):
		if self._gdi32 is not None:
			return self._gdi32
		gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
		gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
		gdi32.CreateCompatibleDC.restype = wintypes.HDC
		gdi32.CreateFontW.argtypes = [
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.LPCWSTR,
		]
		gdi32.CreateFontW.restype = wintypes.HFONT
		gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
		gdi32.SelectObject.restype = wintypes.HGDIOBJ
		gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
		gdi32.DeleteObject.restype = wintypes.BOOL
		gdi32.DeleteDC.argtypes = [wintypes.HDC]
		gdi32.DeleteDC.restype = wintypes.BOOL
		gdi32.GetTextExtentPoint32W.argtypes = [
			wintypes.HDC,
			wintypes.LPCWSTR,
			ctypes.c_int,
			ctypes.POINTER(wintypes.SIZE),
		]
		gdi32.GetTextExtentPoint32W.restype = wintypes.BOOL
		gdi32.GetTextMetricsW.argtypes = [wintypes.HDC, ctypes.POINTER(_TextMetricW)]
		gdi32.GetTextMetricsW.restype = wintypes.BOOL
		self._gdi32 = gdi32
		return gdi32

	def _ensureDc(self):
		gdi32 = self._load()
		if self._hDc:
			return True
		self._hDc = gdi32.CreateCompatibleDC(None)
		return bool(self._hDc)

	def _utf16Length(self, text):
		try:
			return len(text.encode("utf-16-le")) // 2
		except Exception:
			return None

	def _measureUncached(self, text):
		gdi32 = self._gdi32
		if gdi32 is None or not self._hDc or not self._hFont:
			return None
		length = self._utf16Length(text)
		if length is None:
			return None
		size = wintypes.SIZE()
		try:
			if not gdi32.GetTextExtentPoint32W(self._hDc, text, length, ctypes.byref(size)):
				return None
		except Exception:
			return None
		width = int(size.cx)
		height = int(size.cy)
		if width < 0 or height < 0:
			return None
		return width, height

	def _reflectFont(self):
		probe = self._measureUncached(" ")
		if probe is None:
			return False
		spaceWidth, textHeight = probe
		spaceWidth = int(spaceWidth)
		textHeight = int(textHeight)
		if textHeight <= 0:
			# Match TickerTextRenderer's fallback for degenerate font metrics.
			try:
				keyFamily = self._fontKey[0]
				keySize = int(self._fontKey[1])
				keyDpi = int(self._fontKey[2])
				textHeight = max(1, int(round(float(keySize) * float(keyDpi) / 72.0)))
			except Exception:
				textHeight = max(1, self._spaceWidth)
		if spaceWidth <= 0:
			spaceWidth = max(1, textHeight // 4)
		self._spaceWidth = max(0, spaceWidth)
		self._fontHeight = textHeight
		average = 0
		try:
			metrics = _TextMetricW()
			if self._gdi32.GetTextMetricsW(self._hDc, ctypes.byref(metrics)):
				average = int(metrics.tmAveCharWidth)
		except Exception:
			average = 0
		if average <= 0:
			fallback = self._measureUncached("n")
			if fallback is not None:
				average = int(fallback[0])
		if average <= 0:
			average = max(1, self._spaceWidth)
		self._referenceUnitWidth = float(5 * max(1, average) + self._spaceWidth)
		return True

	def setFont(self, fontFamily, fontSizePt, dpi):
		key = (str(fontFamily), int(fontSizePt), int(dpi))
		if key == self._fontKey and self._hFont:
			return True
		if not self._ensureDc():
			return False
		gdi32 = self._gdi32
		height = -max(1, int(round(float(fontSizePt) * float(dpi) / 72.0)))
		hFont = gdi32.CreateFontW(
			height,
			0,
			0,
			0,
			400,
			0,
			0,
			0,
			1,
			0,
			0,
			5,
			0,
			str(fontFamily),
		)
		if not hFont:
			return False
		oldFont = gdi32.SelectObject(self._hDc, hFont)
		if oldFont == 0 or oldFont == -1:
			gdi32.DeleteObject(hFont)
			return False
		previousFont = self._hFont
		previousKey = self._fontKey
		self._hFont = hFont
		self._fontKey = key
		if not self._reflectFont():
			try:
				gdi32.SelectObject(self._hDc, oldFont)
				gdi32.DeleteObject(hFont)
			except Exception:
				pass
			self._hFont = previousFont
			self._fontKey = previousKey
			return False
		if previousFont:
			try:
				gdi32.DeleteObject(previousFont)
			except Exception:
				pass
		self._widthCache.clear()
		return True

	def width(self, text):
		if not isinstance(text, str) or not text:
			return None
		if self._gdi32 is None or not self._hDc or not self._hFont:
			return None
		if text in self._widthCache:
			value = self._widthCache.pop(text)
			self._widthCache[text] = value
			return value
		self._measureCalls += 1
		measured = self._measureUncached(text)
		if measured is None:
			return None
		value = int(measured[0])
		if value < 0:
			return None
		self._widthCache[text] = value
		while len(self._widthCache) > TICKER_WIDTH_CACHE_LIMIT:
			self._widthCache.popitem(last=False)
		return value

	def invalidateFont(self):
		if self._fontKey is None and self._hFont is None and self._hDc is None:
			return
		gdi32 = self._gdi32
		if gdi32 is not None:
			if self._hDc:
				try:
					gdi32.DeleteDC(self._hDc)
				except Exception:
					pass
			if self._hFont:
				try:
					gdi32.DeleteObject(self._hFont)
				except Exception:
					pass
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache.clear()
		self._spaceWidth = 0
		self._fontHeight = 0
		self._referenceUnitWidth = 0.0

	def close(self):
		self.invalidateFont()
		self._widthCache.clear()


def _workAreaFallback():
	try:
		from ctypes import wintypes

		user32 = ctypes.WinDLL("user32", use_last_error=True)
		rect = wintypes.RECT()
		# SPI_GETWORKAREA
		if user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
			width = int(rect.right - rect.left)
			height = int(rect.bottom - rect.top)
			if width > 0 and height > 0:
				return int(rect.left), int(rect.top), width, height, 96
	except Exception:
		pass
	return 0, 0, 1024, 768, 96


def _fullscreenFallback():
	try:
		user32 = ctypes.WinDLL("user32", use_last_error=True)
		width = int(user32.GetSystemMetrics(0))
		height = int(user32.GetSystemMetrics(1))
		if width > 0 and height > 0:
			return 0, 0, width, height, 96
	except Exception:
		pass
	return 0, 0, 1024, 768, 96


def _primaryMonitorInfo(fullscreen=False):
	info = _monitorInfoForHandle(None, fullscreen=fullscreen)
	if info is not None:
		return info
	if fullscreen:
		return _fullscreenFallback()
	return _workAreaFallback()


def _monitorInfoForHandle(hmon, fullscreen=False):
	try:
		from ctypes import wintypes

		class MONITORINFO(ctypes.Structure):
			_fields_ = [
				("cbSize", wintypes.DWORD),
				("rcMonitor", wintypes.RECT),
				("rcWork", wintypes.RECT),
				("dwFlags", wintypes.DWORD),
			]

		user32 = ctypes.WinDLL("user32", use_last_error=True)
		user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MONITORINFO)]
		user32.GetMonitorInfoW.restype = wintypes.BOOL
		monitorInfo = MONITORINFO()
		monitorInfo.cbSize = ctypes.sizeof(monitorInfo)
		if not user32.GetMonitorInfoW(hmon, ctypes.byref(monitorInfo)):
			return None
		rect = monitorInfo.rcMonitor if fullscreen else monitorInfo.rcWork
		width = int(rect.right - rect.left)
		height = int(rect.bottom - rect.top)
		if width <= 0 or height <= 0:
			if fullscreen:
				rect = monitorInfo.rcWork
				width = int(rect.right - rect.left)
				height = int(rect.bottom - rect.top)
			if width <= 0 or height <= 0:
				return None
		dpi = 96
		try:
			shcore = ctypes.WinDLL("shcore", use_last_error=True)
			dpiX = wintypes.UINT()
			dpiY = wintypes.UINT()
			if shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpiX), ctypes.byref(dpiY)) == 0:
				if dpiX.value > 0:
					dpi = int(dpiX.value)
		except Exception:
			try:
				dpi = int(user32.GetDpiForSystem())
			except Exception:
				dpi = 96
		return int(rect.left), int(rect.top), width, height, dpi
	except Exception:
		return None


def _defaultMonitorInfo(monitorPreference, sourceObject=None, fullscreen=False):
	try:
		from ctypes import wintypes

		user32 = ctypes.WinDLL("user32", use_last_error=True)
		user32.MonitorFromWindow.argtypes = [ctypes.c_void_p, wintypes.DWORD]
		user32.MonitorFromWindow.restype = ctypes.c_void_p
		user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
		user32.MonitorFromPoint.restype = ctypes.c_void_p
		hmon = None
		if monitorPreference == "source" and sourceObject is not None:
			hwnd = getattr(sourceObject, "windowHandle", None)
			if hwnd:
				try:
					hmon = user32.MonitorFromWindow(int(hwnd), 2)
				except Exception:
					hmon = None
			if not hmon:
				location = getattr(sourceObject, "location", None)
				if location is not None:
					try:
						center = getattr(location, "center", location)
						x = int(getattr(center, "x", 0))
						y = int(getattr(center, "y", 0))
						hmon = user32.MonitorFromPoint(wintypes.POINT(x, y), 2)
					except Exception:
						hmon = None
		if not hmon:
			hmon = user32.MonitorFromPoint(wintypes.POINT(0, 0), 1)
		info = _monitorInfoForHandle(hmon, fullscreen=fullscreen)
		if info is not None:
			return info
	except Exception:
		pass
	if fullscreen:
		return _fullscreenFallback()
	if monitorPreference == "source":
		return _workAreaFallback()
	return _primaryMonitorInfo()


def _computeTickerLayout(settings, sourceObject=None, monitorInfoProvider=None):
	"""Compute the fixed, work-area-clamped strip rectangle and its monitor DPI.

	In full-screen Ticker mode the rectangle is the entire selected monitor; the
	renderer paints it with the configured background color and centers the single
	scrolling line vertically over the whole screen.
	"""
	ticker = validateTickerSettings(settings)
	try:
		if ticker.fullscreen:
			if monitorInfoProvider is not None:
				info = monitorInfoProvider(ticker.monitor, sourceObject)
			else:
				info = _defaultMonitorInfo(ticker.monitor, sourceObject, fullscreen=True)
		else:
			provider = monitorInfoProvider or _defaultMonitorInfo
			info = provider(ticker.monitor, sourceObject)
		left, top, width, height, dpi = info
		left = int(left)
		top = int(top)
		width = int(width)
		height = int(height)
		dpi = int(dpi) if int(dpi) > 0 else 96
	except Exception:
		raise TickerError("layout")
	if width <= 0 or height <= 0:
		raise TickerError("layout")
	if ticker.fullscreen:
		return ReadingRect(left, top, width, height), dpi
	fontPx = max(1, int(round(float(ticker.fontSizePt) * dpi / 72.0)))
	verticalPadding = max(8, fontPx // 6)
	stripHeight = max(fontPx + 2 * verticalPadding, int(round(fontPx * 1.45)) + 2 * verticalPadding)
	stripHeight = min(stripHeight, height)
	stripWidth = width
	stripLeft = left
	if ticker.position == "top":
		stripTop = top
	elif ticker.position == "center":
		stripTop = top + max(0, (height - stripHeight) // 2)
	else:
		stripTop = top + max(0, height - stripHeight)
	# Clamp defensively to the selected monitor work area.
	stripLeft = max(left, min(stripLeft, left + width - stripWidth))
	stripTop = max(top, min(stripTop, top + height - stripHeight))
	return ReadingRect(stripLeft, stripTop, stripWidth, stripHeight), dpi


def computeTickerBounds(settings, sourceObject=None, monitorInfoProvider=None):
	"""Compute the fixed, work-area-clamped strip rectangle for the Ticker."""
	rect, _dpi = _computeTickerLayout(settings, sourceObject, monitorInfoProvider)
	return rect


class TickerPresenter:
	"""C presenter: visual clock, bounded rendering snapshots, and fixed-strip magnifier lease."""

	_windowClassCounter = 0

	def __init__(
		self,
		controller,
		renderService,
		magnifier=None,
		call_later=None,
		clock=None,
		layout_provider=None,
		monitorInfoProvider=None,
		windowClass=None,
		metrics_factory=None,
	):
		self._controller = controller
		self._renderService = renderService
		self._magnifier = magnifier
		self._callLater = call_later or _defaultCallLater
		self._clock = clock or time.monotonic
		self._layoutProvider = layout_provider
		self._monitorInfoProvider = monitorInfoProvider
		self._windowClass = windowClass
		self._metricsFactory = metrics_factory or TickerMetrics
		self._metrics = None
		self._dpi = 96
		self._settings = None
		self._source = None
		self._snapshot = None
		self._document = None
		self._lease = None
		self._timer = None
		self._tickerClock = None
		self._bounds = None
		self._sequence = 0
		self._active = False
		self._visible = False
		self._playing = False
		self._failed = False
		self._followMagnifier = True
		self._secondaryLimitAnnounced = False
		self._currentWord = 0
		self._currentProgress = 0.0
		self._publishedLinear = None
		self._sourceObject = None

	@property
	def bounds(self):
		return self._bounds

	@property
	def lease(self):
		return self._lease

	@property
	def document(self):
		return self._document

	@property
	def clock(self):
		return self._tickerClock

	@property
	def timer(self):
		return self._timer

	@property
	def playing(self):
		return self._playing

	@property
	def currentWord(self):
		return self._currentWord

	@property
	def currentProgress(self):
		return self._currentProgress

	def _announce(self, message):
		announce = getattr(self._controller, "_announce", None)
		if callable(announce):
			try:
				announce(message)
			except Exception:
				pass

	def _showSecondaryLimitOnce(self):
		if self._secondaryLimitAnnounced:
			return
		self._secondaryLimitAnnounced = True
		# Translators: Ticker magnifier follow limitation on a secondary display.
		self._announce(_("Magnifier reading follow is available on the primary display only."))

	def prepare(self, *, settings, source=None, snapshot=None):
		ticker = validateTickerSettings(settings)
		if snapshot is None:
			raise TickerError("invalid_snapshot")
		document = TickerDocument(snapshot)
		if document.wordCount <= 0:
			raise TickerError("empty")
		if document.chunkCount <= 0:
			raise TickerError("empty")
		# Validate the initial bounded run early; never measure the whole snapshot.
		firstRun = document.wordsFrom(0)
		if not firstRun:
			raise TickerError("unrenderable")
		self._settings = settings
		self._source = source
		self._snapshot = snapshot
		self._document = document
		self._sourceObject = getattr(source, "object", None) or getattr(snapshot, "object", None)
		self._followMagnifier = bool(getattr(settings, "followMagnifier", True))
		self._failed = False
		self._secondaryLimitAnnounced = False
		self._active = False
		self._visible = False
		self._playing = False
		self._currentWord = 0
		self._currentProgress = 0.0
		self._publishedLinear = None
		self._closeMetrics()
		self._timer = None
		self._tickerClock = None
		try:
			self._bounds, self._dpi = self._computeLayout(settings)
			self._configureMetrics(settings, self._dpi)
			self._unitWidthFor(0)
		except Exception:
			self._closeMetrics()
			raise
		return ticker

	def _computeLayout(self, settings):
		try:
			if self._layoutProvider is not None:
				rect = self._layoutProvider(settings, self._sourceObject)
				dpi = 96
				if self._monitorInfoProvider is not None:
					try:
						ticker = validateTickerSettings(settings)
						info = self._monitorInfoProvider(ticker.monitor, self._sourceObject)
						value = int(info[4])
						if value > 0:
							dpi = value
					except Exception:
						dpi = 96
			else:
				rect, dpi = _computeTickerLayout(
					settings,
					self._sourceObject,
					monitorInfoProvider=self._monitorInfoProvider,
				)
			left, top, width, height = rect.left, rect.top, rect.width, rect.height
			left = int(left)
			top = int(top)
			width = int(width)
			height = int(height)
		except TickerError:
			raise
		except Exception:
			raise TickerError("layout")
		if width <= 0 or height <= 0:
			raise TickerError("layout")
		return (left, top, width, height), dpi

	def _closeMetrics(self):
		metrics = self._metrics
		self._metrics = None
		if metrics is not None:
			try:
				close = getattr(metrics, "close", None)
				if callable(close):
					close()
			except Exception:
				pass

	def _configureMetrics(self, settings, dpi):
		ticker = validateTickerSettings(settings)
		metrics = self._metrics
		if metrics is None:
			try:
				metrics = self._metricsFactory()
			except Exception:
				raise TickerError("visual_unavailable")
			if metrics is None:
				raise TickerError("visual_unavailable")
			self._metrics = metrics
		try:
			ok = bool(metrics.setFont(ticker.fontFamily, int(ticker.fontSizePt), int(dpi)))
		except Exception:
			ok = False
		if not ok:
			raise TickerError("visual_unavailable")
		return metrics

	def _referenceUnitWidth(self):
		metrics = self._metrics
		if metrics is None:
			raise TickerError("visual_unavailable")
		try:
			value = float(getattr(metrics, "referenceUnitWidth", 0.0))
		except Exception:
			value = 0.0
		if not math.isfinite(value) or value <= 0:
			raise TickerError("visual_unavailable")
		return value

	def _spaceWidth(self):
		metrics = self._metrics
		if metrics is None:
			raise TickerError("visual_unavailable")
		try:
			value = int(getattr(metrics, "spaceWidth", 0) or 0)
		except Exception:
			value = 0
		return max(0, value)

	def _unitWidthFor(self, linearWord):
		metrics = self._metrics
		if metrics is None or self._document is None:
			raise TickerError("visual_unavailable")
		located = self._validateWord(linearWord)
		if located is None:
			raise TickerError("mapping_failed")
		text = located[2]
		try:
			width = metrics.width(text)
		except Exception:
			width = None
		if width is None:
			raise TickerError("visual_unavailable")
		try:
			widthValue = int(width)
		except Exception:
			raise TickerError("visual_unavailable")
		if widthValue <= 0:
			raise TickerError("visual_unavailable")
		return float(widthValue + self._spaceWidth())

	def _ensureLease(self):
		if self._lease is not None:
			return self._lease
		if self._renderService is None:
			raise TickerError("visual_unavailable")
		windowClass = self._windowClass
		if windowClass is None:
			try:
				from .readingOverlay import TickerWindow

				# Transactional prepare/commit (switch, Continue) can briefly hold the old and
				# new hidden/visible windows at once. Each lease gets its own window-class
				# registration so CustomWindow's single-instance-per-class rule never blocks
				# the replacement; release destroys and unregisters each class on the render thread.
				TickerPresenter._windowClassCounter += 1
				windowClass = type(
					"TickerWindowInstance%d" % TickerPresenter._windowClassCounter,
					(TickerWindow,),
					{
						"className": "%s%d"
						% (TickerWindow.className, TickerPresenter._windowClassCounter),
						"__module__": TickerWindow.__module__,
					},
				)
			except Exception:
				raise TickerError("visual_unavailable")
		try:
			lease = self._renderService.acquireLease("reading", windowClass)
		except Exception:
			raise TickerError("visual_unavailable")
		if lease is None:
			raise TickerError("visual_unavailable")
		self._lease = lease
		if getattr(lease, "errorType", None) is not None:
			reason = str(getattr(lease, "errorType", "") or "visual_unavailable")
			self._releaseLease()
			raise TickerError(reason)
		return lease

	def _releaseLease(self):
		lease = self._lease
		self._lease = None
		if lease is not None:
			try:
				lease.release()
			except Exception:
				pass

	def _checkLeaseHealth(self):
		lease = self._lease
		if lease is None:
			raise TickerError("visual_unavailable")
		errorType = getattr(lease, "errorType", None)
		if errorType is not None:
			raise TickerError(str(errorType or "visual_unavailable"))

	def _stopTimer(self):
		timer = self._timer
		self._timer = None
		if timer is not None:
			try:
				timer.Stop()
			except Exception:
				pass

	def _scheduleTick(self):
		self._stopTimer()
		if not self._active or not self._playing or self._document is None or self._settings is None:
			return
		try:
			delay = max(_INTERVAL_MIN, min(_INTERVAL_MAX, int(self._settings.ticker.updateIntervalMs)))
		except Exception:
			delay = 33
		try:
			self._timer = self._callLater(delay, self._onTick)
		except Exception:
			self._timer = None

	def _validateWord(self, linearWord):
		if self._document is None:
			raise TickerError("inactive")
		if self._document.wordCount <= 0:
			raise TickerError("empty")
		located = self._document.locate(linearWord)
		if located is None:
			raise TickerError("mapping_failed")
		return located

	def _buildSnapshot(self, wordIndex, progress):
		if self._document is None or self._settings is None or self._bounds is None:
			raise TickerError("inactive")
		ticker = validateTickerSettings(self._settings)
		words = self._document.wordsFrom(wordIndex)
		if not words:
			raise TickerError("unrenderable")
		self._sequence += 1
		return TickerSnapshot(
			sequence=self._sequence,
			bounds=self._bounds,
			words=words,
			progress=progress,
			fontFamily=ticker.fontFamily,
			fontSizePt=int(ticker.fontSizePt),
			foregroundColor=ticker.foregroundColor,
			backgroundColor=ticker.backgroundColor,
			padding=DEFAULT_PADDING,
		)

	def _updateRenderer(self, wordIndex, progress):
		lease = self._lease
		if lease is None:
			raise TickerError("visual_unavailable")
		self._checkLeaseHealth()
		snapshot = self._buildSnapshot(wordIndex, progress)
		result = lease.update(snapshot)
		if result is False and getattr(lease, "releaseRequested", False):
			raise TickerError("visual_unavailable")
		self._checkLeaseHealth()

	def _publishAnchor(self, wordIndex, *, force=False):
		if not self._active or self._document is None:
			return
		if not force and self._publishedLinear == wordIndex:
			return
		located = self._validateWord(wordIndex)
		if located is None:
			raise TickerError("mapping_failed")
		chunkIndex, localWordIndex, _text = located
		self._publishedLinear = wordIndex
		callback = getattr(self._controller, "_onTickerAnchor", None)
		if callable(callback):
			try:
				callback(self, wordIndex, chunkIndex, localWordIndex)
			except Exception:
				pass

	def _applyMagnifierTarget(self):
		magnifier = self._magnifier
		if magnifier is None:
			return
		if not self._followMagnifier or self._bounds is None or not self._active:
			try:
				magnifier.clearReadingTarget()
			except Exception:
				pass
			return
		if not self._visible:
			return
		left, top, width, height = self._bounds
		try:
			result = magnifier.setReadingTarget(ReadingRect(left, top, width, height))
		except Exception:
			result = False
		if result is False:
			self._showSecondaryLimitOnce()

	def _beginMagnifierSession(self):
		magnifier = self._magnifier
		if magnifier is None:
			return
		begin = getattr(magnifier, "beginReadingSession", None)
		if callable(begin):
			try:
				begin()
			except Exception:
				pass

	def _createTickerClock(self, linearWord):
		if self._settings is None or self._document is None:
			raise TickerError("inactive")
		return TickerClock(
			self._document.wordCount,
			wordsPerMinute=self._settings.ticker.wordsPerMinute,
			clock=self._clock,
			initialWord=linearWord,
			unitWidthProvider=self._unitWidthFor,
			referenceUnitWidth=self._referenceUnitWidth(),
		)

	def stage(self, linearWord=0, *, now=None):
		"""Prepare the renderer hidden without ticking, showing, or touching the magnifier."""
		if self._document is None:
			raise TickerError("inactive")
		linearWord = max(0, min(int(linearWord), self._document.wordCount - 1))
		self._validateWord(linearWord)
		self._ensureLease()
		self._checkLeaseHealth()
		if self._tickerClock is None:
			self._tickerClock = self._createTickerClock(linearWord)
		else:
			self._tickerClock.seek(linearWord, now, playing=False)
			self._tickerClock.setReferenceUnitWidth(self._referenceUnitWidth(), now)
			self._tickerClock.setWordsPerMinute(self._settings.ticker.wordsPerMinute, now)
		self._currentWord = linearWord
		self._currentProgress = 0.0
		self._publishedLinear = None
		self._updateRenderer(linearWord, 0.0)
		self._active = False
		self._visible = False
		self._playing = False
		return True

	def commit(self, *, playing=True, visible=True, now=None):
		"""Commit a staged view visible and (optionally) start the visual clock."""
		if self._document is None or self._lease is None or self._tickerClock is None:
			raise TickerError("inactive")
		self._checkLeaseHealth()
		lease = self._lease
		if visible:
			try:
				lease.show()
			except Exception:
				raise TickerError("visual_unavailable")
		self._checkLeaseHealth()
		self._active = True
		self._visible = bool(visible)
		self._failed = False
		self._beginMagnifierSession()
		self._applyMagnifierTarget()
		self._currentWord, self._currentProgress, finished = self._tickerClock.current(now)
		if playing and not finished:
			self._tickerClock.play(now)
			self._playing = True
		else:
			self._playing = False
		# Update the frame with the exact paused/playing position and publish the anchor.
		self._updateRenderer(self._currentWord, self._currentProgress)
		self._publishAnchor(self._currentWord, force=True)
		if self._playing:
			self._scheduleTick()
		return True

	def open(self, linearWord=0, *, visible=True, playing=True, now=None):
		self.stage(linearWord, now=now)
		return self.commit(playing=playing, visible=visible, now=now)

	def _onTick(self):
		self._timer = None
		if not self._active or not self._playing or self._document is None or self._tickerClock is None:
			return
		try:
			self._checkLeaseHealth()
			now = self._clock()
			wordIndex, progress, finished = self._tickerClock.current(now)
			if finished:
				self._playing = False
				callback = getattr(self._controller, "_onTickerEnd", None)
				if callable(callback):
					try:
						callback(self)
					except Exception:
						pass
				return
			wordChanged = wordIndex != self._currentWord
			self._currentWord = wordIndex
			self._currentProgress = progress
			if wordChanged:
				self._publishAnchor(wordIndex)
				if not self._active or self._lease is None:
					return
			self._updateRenderer(wordIndex, progress)
		except TickerError as error:
			self._fail(error.reason)
			return
		except Exception:
			self._fail("visual_unavailable")
			return
		if self._active and self._playing:
			self._scheduleTick()

	def _fail(self, reason):
		if not self._active and self._failed:
			return
		self._playing = False
		self._stopTimer()
		self._failed = True
		callback = getattr(self._controller, "_onTickerFailed", None)
		if callable(callback):
			try:
				callback(self, reason or "visual_unavailable")
			except Exception:
				pass
		else:
			# Translators: Ticker cannot render readable text for this position.
			self._announce(_("Ticker is unavailable for this text."))

	def pause_clock(self, *, now=None):
		if self._tickerClock is not None:
			self._tickerClock.pause(now)
			wordIndex, progress, finished = self._tickerClock.current(now)
			self._currentWord = wordIndex
			self._currentProgress = progress
		self._playing = False
		self._stopTimer()
		if self._active and self._lease is not None and self._document is not None:
			try:
				self._updateRenderer(self._currentWord, self._currentProgress)
			except TickerError:
				pass
		return True

	def resume_clock(self, *, now=None):
		if self._tickerClock is None or not self._active or self._failed:
			return False
		try:
			self._checkLeaseHealth()
		except TickerError as error:
			self._fail(error.reason)
			return False
		if not self._tickerClock.play(now):
			return False
		self._playing = True
		wordIndex, progress, finished = self._tickerClock.current(now)
		self._currentWord = wordIndex
		self._currentProgress = progress
		try:
			self._updateRenderer(wordIndex, progress)
		except TickerError as error:
			self._fail(error.reason)
			return False
		if self._publishedLinear != wordIndex:
			try:
				self._publishAnchor(wordIndex)
			except TickerError as error:
				self._fail(error.reason)
				return False
		self._scheduleTick()
		return True

	def seek(self, linearWord, *, playing=None, now=None):
		if self._document is None or self._tickerClock is None or self._lease is None:
			raise TickerError("inactive")
		linearWord = max(0, min(int(linearWord), self._document.wordCount - 1))
		self._validateWord(linearWord)
		self._checkLeaseHealth()
		if playing is not None:
			self._playing = bool(playing)
		self._tickerClock.seek(linearWord, now, playing=self._playing)
		self._stopTimer()
		self._currentWord = linearWord
		self._currentProgress = 0.0
		self._currentLinear = linearWord
		self._publishedLinear = None
		self._updateRenderer(linearWord, 0.0)
		self._publishAnchor(linearWord, force=True)
		if self._playing:
			self._scheduleTick()
		return True

	def _restoreLayoutState(self, oldSettings, oldBounds, oldDpi, clock, now, pinned):
		self._settings = oldSettings
		self._bounds = oldBounds
		self._dpi = oldDpi
		try:
			if oldSettings is not None:
				self._configureMetrics(oldSettings, oldDpi)
		except TickerError:
			pass
		try:
			if clock is not None:
				clock.setReferenceUnitWidth(self._referenceUnitWidth(), now)
				if oldSettings is not None:
					clock.setWordsPerMinute(oldSettings.ticker.wordsPerMinute, now)
		except TickerError:
			pass
		if pinned is not None:
			self._currentWord, self._currentProgress = pinned

	def apply_settings(self, *, settings):
		if settings is None or self._document is None:
			return False
		ticker = validateTickerSettings(settings)
		newBounds, newDpi = self._computeLayout(settings)
		oldSettings = self._settings
		oldBounds = self._bounds
		oldDpi = self._dpi
		now = self._clock()
		clock = self._tickerClock
		pinned = clock.current(now)[:2] if clock is not None else None
		try:
			self._configureMetrics(settings, newDpi)
			reference = self._referenceUnitWidth()
		except TickerError:
			self._restoreLayoutState(oldSettings, oldBounds, oldDpi, clock, now, pinned)
			raise
		self._settings = settings
		self._bounds = newBounds
		self._dpi = newDpi
		if clock is not None:
			try:
				clock.setReferenceUnitWidth(reference, now)
				clock.setWordsPerMinute(ticker.wordsPerMinute, now)
				wordIndex, progress, _finished = clock.current(now)
			except TickerError:
				self._restoreLayoutState(oldSettings, oldBounds, oldDpi, clock, now, pinned)
				raise
			self._currentWord = wordIndex
			self._currentProgress = progress
		if self._active and self._lease is not None:
			try:
				self._updateRenderer(self._currentWord, self._currentProgress)
			except TickerError:
				self._restoreLayoutState(oldSettings, oldBounds, oldDpi, clock, now, pinned)
				raise
			self._applyMagnifierTarget()
			if self._playing:
				self._scheduleTick()
		return True

	def on_display_change(self):
		if self._settings is None or self._document is None:
			return False
		oldSettings = self._settings
		oldBounds = self._bounds
		oldDpi = self._dpi
		now = self._clock()
		clock = self._tickerClock
		pinned = None
		try:
			newBounds, newDpi = self._computeLayout(self._settings)
			if clock is not None:
				pinned = clock.current(now)[:2]
			self._configureMetrics(self._settings, newDpi)
			reference = self._referenceUnitWidth()
			self._bounds = newBounds
			self._dpi = newDpi
			if clock is not None:
				clock.setReferenceUnitWidth(reference, now)
				if pinned is not None:
					self._currentWord, self._currentProgress = pinned
			if self._active and self._lease is not None:
				self._updateRenderer(self._currentWord, self._currentProgress)
				self._applyMagnifierTarget()
			return True
		except TickerError as error:
			self._restoreLayoutState(oldSettings, oldBounds, oldDpi, clock, now, pinned)
			if self._active:
				self._fail(error.reason)
			return False

	def set_follow_magnifier(self, enabled):
		self._followMagnifier = bool(enabled)
		if not self._followMagnifier:
			if self._magnifier is not None:
				try:
					self._magnifier.clearReadingTarget()
				except Exception:
					pass
		else:
			self._applyMagnifierTarget()
		return True

	def follow_reading_position(self):
		magnifier = self._magnifier
		if magnifier is not None:
			method = getattr(magnifier, "followReadingPosition", None)
			if callable(method):
				try:
					method()
				except Exception:
					pass
		self._followMagnifier = True
		self._applyMagnifierTarget()
		return True

	def show_strip(self):
		if self._document is None or self._lease is None or not self._active:
			return False
		try:
			self._lease.show()
		except Exception:
			return False
		self._visible = True
		self._applyMagnifierTarget()
		return True

	def hide(self):
		self._stopTimer()
		self._playing = False
		if self._tickerClock is not None:
			now = self._clock()
			self._tickerClock.pause(now)
			wordIndex, progress, _finished = self._tickerClock.current(now)
			self._currentWord = wordIndex
			self._currentProgress = progress
		self._visible = False
		if self._lease is not None:
			try:
				self._lease.hide()
			except Exception:
				pass
		if self._magnifier is not None:
			try:
				self._magnifier.clearReadingTarget()
			except Exception:
				pass

	def release(self):
		self._stopTimer()
		self._playing = False
		self._active = False
		self._visible = False
		if self._magnifier is not None:
			try:
				self._magnifier.clearReadingTarget()
			except Exception:
				pass
		self._releaseLease()
		self._closeMetrics()
		self._dpi = 96
		self._settings = None
		self._source = None
		self._snapshot = None
		self._document = None
		self._tickerClock = None
		self._bounds = None
		self._sourceObject = None
		self._publishedLinear = None
		self._currentWord = 0
		self._currentProgress = 0.0
		self._sequence = 0
