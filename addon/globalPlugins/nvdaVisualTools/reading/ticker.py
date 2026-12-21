# SPDX-License-Identifier: GPL-2.0-or-later
"""C (Ticker): bounded visible text run, monotonic visual clock, and presenter (M8-T2/T3/T4)."""

import bisect
import ctypes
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
	fontFamily = getattr(ticker, "fontFamily", None)
	try:
		wpm = int(getattr(ticker, "wordsPerMinute", 0))
		interval = int(getattr(ticker, "updateIntervalMs", 0))
		fontSizePt = int(getattr(ticker, "fontSizePt", 0))
	except Exception:
		raise TickerError("invalid_settings")
	if position not in _VALID_POSITIONS or monitor not in _VALID_MONITORS:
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
	"""Monotonic elapsed-time visual clock; timer ticks never determine distance."""

	def __init__(self, wordCount, wordsPerMinute=120, clock=time.monotonic, initialWord=0):
		self._wordCount = max(0, int(wordCount))
		self._wordsPerMinute = max(_WPM_MIN, min(_WPM_MAX, int(wordsPerMinute)))
		self._clock = clock
		initial = max(0, min(float(initialWord), float(self._wordCount)))
		self._originWord = initial
		self._pausedPosition = initial
		self._originTime = None
		self._playing = False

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
		return 60000.0 / self._wordsPerMinute

	def _now(self, now=None):
		return self._clock() if now is None else now

	def position(self, now=None):
		if self._wordCount <= 0:
			return 0.0
		if not self._playing or self._originTime is None:
			return self._pausedPosition
		elapsed = max(0.0, self._now(now) - self._originTime)
		return self._originWord + (elapsed * 1000.0) / self.wordDurationMs

	def finished(self, now=None):
		if self._wordCount <= 0:
			return True
		return self.position(now) >= self._wordCount

	def current(self, now=None):
		"""Return (wordIndex, progress, finished) from the elapsed monotonic clock."""
		if self._wordCount <= 0:
			return 0, 1.0, True
		pos = self.position(now)
		if pos >= self._wordCount:
			return self._wordCount - 1, 1.0, True
		index = int(math.floor(max(0.0, pos)))
		if index >= self._wordCount:
			index = self._wordCount - 1
		progress = max(0.0, min(1.0, pos - index))
		return index, progress, False

	def play(self, now=None):
		if self._playing:
			return True
		if self.finished(now):
			return False
		self._originWord = self._pausedPosition
		self._originTime = self._now(now)
		self._playing = True
		return True

	def pause(self, now=None):
		if not self._playing:
			return False
		current = self.position(now)
		self._pausedPosition = current
		self._originWord = current
		self._originTime = None
		self._playing = False
		return True

	def seek(self, wordIndex, now=None, *, playing=None):
		if self._wordCount <= 0:
			return False
		position = max(0.0, min(float(int(wordIndex)), float(self._wordCount)))
		self._originWord = position
		self._pausedPosition = position
		if playing is not None:
			self._playing = bool(playing)
		self._originTime = self._now(now) if self._playing else None
		return True

	def setWordsPerMinute(self, wordsPerMinute, now=None):
		value = max(_WPM_MIN, min(_WPM_MAX, int(wordsPerMinute)))
		if value == self._wordsPerMinute:
			return False
		position = self.position(now)
		self._wordsPerMinute = value
		if self._playing:
			self._originWord = position
			self._originTime = self._now(now)
		else:
			self._pausedPosition = position
			self._originWord = position
		return True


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


def _primaryMonitorInfo():
	info = _monitorInfoForHandle(None)
	if info is not None:
		return info
	return _workAreaFallback()


def _monitorInfoForHandle(hmon):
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
		work = monitorInfo.rcWork
		width = int(work.right - work.left)
		height = int(work.bottom - work.top)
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
		return int(work.left), int(work.top), width, height, dpi
	except Exception:
		return None


def _defaultMonitorInfo(monitorPreference, sourceObject=None):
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
		info = _monitorInfoForHandle(hmon)
		if info is not None:
			return info
	except Exception:
		pass
	if monitorPreference == "source":
		return _workAreaFallback()
	return _primaryMonitorInfo()


def computeTickerBounds(settings, sourceObject=None, monitorInfoProvider=None):
	"""Compute the fixed, work-area-clamped strip rectangle for the Ticker."""
	ticker = validateTickerSettings(settings)
	provider = monitorInfoProvider or _defaultMonitorInfo
	try:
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
	return ReadingRect(stripLeft, stripTop, stripWidth, stripHeight)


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
	):
		self._controller = controller
		self._renderService = renderService
		self._magnifier = magnifier
		self._callLater = call_later or _defaultCallLater
		self._clock = clock or time.monotonic
		self._layoutProvider = layout_provider
		self._monitorInfoProvider = monitorInfoProvider
		self._windowClass = windowClass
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
		self._bounds = self._computeBounds(settings)
		self._timer = None
		self._tickerClock = None
		return ticker

	def _computeBounds(self, settings):
		try:
			if self._layoutProvider is not None:
				rect = self._layoutProvider(settings, self._sourceObject)
			else:
				rect = computeTickerBounds(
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
		return (left, top, width, height)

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

	def stage(self, linearWord=0, *, now=None):
		"""Prepare the renderer hidden without ticking, showing, or touching the magnifier."""
		if self._document is None:
			raise TickerError("inactive")
		linearWord = max(0, min(int(linearWord), self._document.wordCount - 1))
		self._validateWord(linearWord)
		self._ensureLease()
		self._checkLeaseHealth()
		if self._tickerClock is None:
			self._tickerClock = TickerClock(
				self._document.wordCount,
				wordsPerMinute=self._settings.ticker.wordsPerMinute,
				clock=self._clock,
				initialWord=linearWord,
			)
		else:
			self._tickerClock.seek(linearWord, now, playing=False)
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

	def apply_settings(self, *, settings):
		if settings is None or self._document is None:
			return False
		ticker = validateTickerSettings(settings)
		newBounds = self._computeBounds(settings)
		oldSettings = self._settings
		oldBounds = self._bounds
		self._settings = settings
		self._bounds = newBounds
		if self._tickerClock is not None:
			now = self._clock()
			self._tickerClock.setWordsPerMinute(ticker.wordsPerMinute, now)
			wordIndex, progress, _finished = self._tickerClock.current(now)
			self._currentWord = wordIndex
			self._currentProgress = progress
		if self._active and self._lease is not None:
			try:
				self._updateRenderer(self._currentWord, self._currentProgress)
			except TickerError:
				self._settings = oldSettings
				self._bounds = oldBounds
				raise
			self._applyMagnifierTarget()
			if self._playing:
				self._scheduleTick()
		return True

	def on_display_change(self):
		if self._settings is None or self._document is None:
			return False
		try:
			self._bounds = self._computeBounds(self._settings)
			if self._active and self._lease is not None:
				now = self._clock()
				wordIndex, progress, _finished = (
					self._tickerClock.current(now) if self._tickerClock is not None else (self._currentWord, self._currentProgress, False)
				)
				self._currentWord = wordIndex
				self._currentProgress = progress
				self._updateRenderer(wordIndex, progress)
				self._applyMagnifierTarget()
			return True
		except TickerError as error:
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
