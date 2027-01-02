# SPDX-License-Identifier: GPL-2.0-or-later
"""B (Document Reader): ordinary accessible wx window and presenter (M9-T2/T3/T4)."""

import ctypes
from ctypes import wintypes
import re

import addonHandler

addonHandler.initTranslation()

import wx  # noqa: E402
from logHandler import log  # noqa: E402

from .model import (  # noqa: E402
	ReaderDocument,
	ReaderMode,
	readerOffsetForUtf16Offset,
	utf16OffsetForReaderOffset,
)

_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _user32():
	user32 = ctypes.WinDLL("user32", use_last_error=True)
	user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
	user32.GetWindowThreadProcessId.restype = wintypes.DWORD
	user32.GetForegroundWindow.argtypes = []
	user32.GetForegroundWindow.restype = wintypes.HWND
	user32.IsWindow.argtypes = [wintypes.HWND]
	user32.IsWindow.restype = wintypes.BOOL
	user32.SetForegroundWindow.argtypes = [wintypes.HWND]
	user32.SetForegroundWindow.restype = wintypes.BOOL
	return user32


def _kernel32():
	kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
	kernel32.GetCurrentProcessId.argtypes = []
	kernel32.GetCurrentProcessId.restype = wintypes.DWORD
	return kernel32


class ReaderError(Exception):
	"""Static failure reason for the Document Reader without content leakage."""

	def __init__(self, reason):
		super().__init__(reason)
		self.reason = reason


def _isValidColor(value):
	return isinstance(value, str) and bool(_COLOR_RE.match(value))


def _validateReaderSettings(settings):
	reader = getattr(settings, "reader", None)
	if reader is None:
		raise ReaderError("invalid_settings")
	family = getattr(reader, "fontFamily", None)
	if (
		not isinstance(family, str)
		or not family.strip()
		or len(family) > 100
		or "/" in family
		or "\\" in family
		or "\0" in family
		or any(ord(char) < 32 for char in family)
	):
		raise ReaderError("invalid_settings")
	try:
		size = int(getattr(reader, "fontSizePt", 0))
	except Exception:
		raise ReaderError("invalid_settings")
	if not (8 <= size <= 200):
		raise ReaderError("invalid_settings")
	if not _isValidColor(getattr(reader, "foregroundColor", None)):
		raise ReaderError("invalid_settings")
	if not _isValidColor(getattr(reader, "backgroundColor", None)):
		raise ReaderError("invalid_settings")
	if not _isValidColor(getattr(reader, "highlightColor", None)):
		raise ReaderError("invalid_settings")
	if not isinstance(getattr(reader, "speechEnabled", None), bool):
		raise ReaderError("invalid_settings")
	if not isinstance(getattr(reader, "autoScroll", None), bool):
		raise ReaderError("invalid_settings")
	if not isinstance(getattr(reader, "fullscreen", False), bool):
		raise ReaderError("invalid_settings")
	return reader


def _wxColour(value):
	parsed = int(value[1:], 16)
	return wx.Colour((parsed >> 16) & 0xFF, (parsed >> 8) & 0xFF, parsed & 0xFF)


def _makeFont(family, sizePt):
	try:
		return wx.Font(
			int(sizePt),
			getattr(wx, "FONTFAMILY_DEFAULT", 70),
			getattr(wx, "FONTSTYLE_NORMAL", 90),
			getattr(wx, "FONTWEIGHT_NORMAL", 400),
			False,
			str(family),
		)
	except Exception:
		try:
			return wx.Font(int(sizePt))
		except Exception:
			return None


class ReaderWindow(wx.Frame if getattr(wx, "Frame", None) is not None else object):
	"""Ordinary framed, resizable, non-topmost reader with labelled transport controls.

	The optional full-screen variant uses the same accessible window and controls
	filling the current monitor to reduce surrounding visual noise.
	"""

	def __init__(self, presenter, *, title, text, settings):
		self._presenter = presenter
		self._settings = settings
		self._mode = ReaderMode.MANUAL
		self._closing = False
		self._destroyed = False
		self._settingCaret = False
		self._baseAttr = None
		self._highlightRange = None
		self._highlightAttr = None
		self._fullscreenActive = False
		self._initialized = False
		super().__init__(None, title=title, size=(760, 560))
		panel = wx.Panel(self)
		self._panel = panel
		sizer = wx.BoxSizer(wx.VERTICAL)
		style = (
			getattr(wx, "TE_MULTILINE", 0)
			| getattr(wx, "TE_READONLY", 0)
			| getattr(wx, "TE_RICH2", 0)
		)
		self.textCtrl = wx.TextCtrl(panel, value=text, style=style)
		self.textCtrl.SetName(_("Reader text"))
		try:
			self.textCtrl.SetEditable(False)
		except Exception:
			log.debugWarning(
				"Visual Tools: __init__ failed",
				exc_info=True,
			)
		try:
			self.textCtrl.SetMinSize((560, 320))
		except Exception:
			log.debugWarning(
				"Visual Tools: __init__ failed",
				exc_info=True,
			)
		sizer.Add(self.textCtrl, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)
		self.statusLabel = wx.StaticText(panel, label=_("Manual"))
		self.statusLabel.SetName(_("Reading status"))
		sizer.Add(self.statusLabel, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM, border=8)
		buttonRow = wx.BoxSizer(wx.HORIZONTAL)
		self._buttonLabels = {
			"playPause": _("Play/Pause"),
			"stop": _("Stop"),
			"previous": _("Previous"),
			"next": _("Next"),
			"slower": _("Slower"),
			"faster": _("Faster"),
			"close": _("Close"),
		}
		self.buttons = {}
		self._buttonHandlers = {}
		for key, label in self._buttonLabels.items():
			button = wx.Button(panel, label=label)
			button.SetName(label)
			handler = lambda event, buttonKey=key: self._onButton(buttonKey)
			self._buttonHandlers[key] = handler
			button.Bind(wx.EVT_BUTTON, handler)
			self.buttons[key] = button
			buttonRow.Add(button, flag=wx.ALL, border=4)
		sizer.Add(buttonRow, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM, border=8)
		panel.SetSizer(sizer)
		try:
			self.Bind(wx.EVT_CLOSE, self._onClose)
			self.Bind(wx.EVT_CHAR_HOOK, self._onCharHook)
			self.textCtrl.Bind(wx.EVT_KEY_UP, self._onTextNavigation)
			self.textCtrl.Bind(wx.EVT_LEFT_UP, self._onTextNavigation)
		except Exception:
			log.debugWarning(
				"Visual Tools: __init__ failed",
				exc_info=True,
			)
		self.applySettings(settings)
		self.setReaderMode(ReaderMode.MANUAL)
		try:
			self.Hide()
		except Exception:
			log.debugWarning(
				"Visual Tools: __init__ failed",
				exc_info=True,
			)
		self._initialized = True

	def _onButton(self, key):
		presenter = self._presenter
		if presenter is None:
			return
		if key == "playPause":
			presenter.toggle_playback()
		elif key == "stop":
			presenter.stop()
		elif key == "previous":
			presenter.navigate(-1)
		elif key == "next":
			presenter.navigate(1)
		elif key == "slower":
			presenter.change_rate(-10)
		elif key == "faster":
			presenter.change_rate(10)
		elif key == "close":
			presenter.request_close()

	def _onClose(self, event):
		if self._closing:
			return
		self._closing = True
		try:
			event.Veto()
		except Exception:
			log.debugWarning(
				"Visual Tools: _onClose failed",
				exc_info=True,
			)
		self._closing = False
		presenter = self._presenter
		if presenter is not None:
			presenter.request_close()

	def _onCharHook(self, event):
		try:
			if event.GetKeyCode() == getattr(wx, "WXK_ESCAPE", 27):
				presenter = self._presenter
				if presenter is not None:
					presenter.request_close()
				return
			event.Skip()
		except Exception:
			try:
				event.Skip()
			except Exception:
				log.debugWarning(
					"Visual Tools: _onCharHook failed",
					exc_info=True,
				)

	def _onTextNavigation(self, event):
		try:
			event.Skip()
		except Exception:
			log.debugWarning(
				"Visual Tools: _onTextNavigation failed",
				exc_info=True,
			)
		presenter = self._presenter
		if presenter is not None and presenter.mode == ReaderMode.MANUAL:
			try:
				wx.CallAfter(presenter.notify_manual_caret)
			except Exception:
				presenter.notify_manual_caret()

	def applySettings(self, settings):
		self._settings = settings
		reader = settings.reader
		fg = _wxColour(reader.foregroundColor)
		bg = _wxColour(reader.backgroundColor)
		font = _makeFont(reader.fontFamily, reader.fontSizePt)
		try:
			if font is not None:
				self.textCtrl.SetFont(font)
			self.textCtrl.SetForegroundColour(fg)
			self.textCtrl.SetBackgroundColour(bg)
			self._panel.SetBackgroundColour(bg)
			self.statusLabel.SetForegroundColour(fg)
			self._panel.Layout()
		except Exception:
			log.debugWarning("Visual Tools: could not apply reader appearance", exc_info=True)
		try:
			baseAttr = wx.TextAttr()
			baseAttr.SetTextColour(fg)
			baseAttr.SetBackgroundColour(bg)
			self._baseAttr = baseAttr
			highlightAttr = wx.TextAttr()
			highlightAttr.SetTextColour(fg)
			highlightAttr.SetBackgroundColour(_wxColour(reader.highlightColor))
			self._highlightAttr = highlightAttr
			length = len(self.textCtrl.GetValue())
			if length > 0:
				self.textCtrl.SetStyle(0, length, baseAttr)
			if self._highlightRange is not None:
				start, end = self._highlightRange
				self.textCtrl.SetStyle(start, end, highlightAttr)
		except Exception:
			log.debugWarning("Visual Tools: could not apply reader text colors", exc_info=True)
		self._syncFullscreen()

	def _applyFullscreen(self, desired):
		desired = bool(desired)
		if desired == self._fullscreenActive:
			return True
		try:
			showFullScreen = getattr(self, "ShowFullScreen", None)
			if callable(showFullScreen):
				result = showFullScreen(desired)
				if result is not False:
					self._fullscreenActive = desired
					return True
		except Exception:
			log.debugWarning("Visual Tools: could not toggle Document Reader full screen", exc_info=True)
		try:
			maximize = getattr(self, "Maximize", None)
			if callable(maximize):
				result = maximize(desired)
				if result is not False:
					self._fullscreenActive = desired
					return True
		except Exception:
			log.debugWarning("Visual Tools: could not change Document Reader window size", exc_info=True)
		return False

	def _syncFullscreen(self):
		if not getattr(self, "_initialized", False):
			return
		try:
			shown = bool(self.IsShown())
		except Exception:
			shown = True
		if not shown:
			return
		reader = getattr(self._settings, "reader", None)
		desired = bool(getattr(reader, "fullscreen", False))
		if desired == self._fullscreenActive:
			return
		try:
			hadFocus = bool(self.HasFocus() or self.textCtrl.HasFocus())
		except Exception:
			hadFocus = False
		if self._applyFullscreen(desired) and hadFocus:
			try:
				self.textCtrl.SetFocus()
			except Exception:
				log.debugWarning(
					"Visual Tools: _syncFullscreen failed",
					exc_info=True,
				)

	def setReaderMode(self, mode):
		self._mode = mode
		automatic = mode == ReaderMode.AUTOMATIC
		try:
			self.statusLabel.SetLabel(_("Automatic") if automatic else _("Manual"))
		except Exception:
			log.debugWarning(
				"Visual Tools: setReaderMode failed",
				exc_info=True,
			)
		for key in ("playPause", "slower", "faster"):
			button = self.buttons.get(key)
			if button is not None:
				try:
					button.Enable(automatic)
				except Exception:
					log.debugWarning(
						"Visual Tools: setReaderMode failed",
						exc_info=True,
					)
		for key in ("stop", "previous", "next", "close"):
			button = self.buttons.get(key)
			if button is not None:
				try:
					button.Enable(True)
				except Exception:
					log.debugWarning(
						"Visual Tools: setReaderMode failed",
						exc_info=True,
					)
		if not automatic:
			self.clearHighlight()

	def setHighlight(self, start, end, attr=None):
		textCtrl = self.textCtrl
		text = textCtrl.GetValue()
		length = len(text)
		start = max(0, min(int(start), length))
		end = max(0, min(int(end), length))
		if end <= start:
			return False
		nativeStart = utf16OffsetForReaderOffset(text, start)
		nativeEnd = utf16OffsetForReaderOffset(text, end)
		if nativeEnd <= nativeStart:
			return False
		try:
			if self._highlightRange is not None and self._baseAttr is not None:
				oldStart, oldEnd = self._highlightRange
				textCtrl.SetStyle(oldStart, oldEnd, self._baseAttr)
			textCtrl.SetStyle(nativeStart, nativeEnd, attr or self._highlightAttr)
			self._highlightRange = (nativeStart, nativeEnd)
			return True
		except Exception:
			log.debugWarning("Visual Tools: could not highlight reader word", exc_info=True)
			return False

	def clearHighlight(self):
		if self._highlightRange is None:
			return
		try:
			start, end = self._highlightRange
			if self._baseAttr is not None:
				self.textCtrl.SetStyle(start, end, self._baseAttr)
		except Exception:
			log.debugWarning(
				"Visual Tools: clearHighlight failed",
				exc_info=True,
			)
		self._highlightRange = None

	def setManualCaret(self, offset):
		text = self.textCtrl.GetValue()
		length = len(text)
		offset = max(0, min(int(offset), length))
		nativeOffset = utf16OffsetForReaderOffset(text, offset)
		self._settingCaret = True
		try:
			self.textCtrl.SetInsertionPoint(nativeOffset)
		except Exception:
			log.debugWarning(
				"Visual Tools: setManualCaret failed",
				exc_info=True,
			)
		finally:
			self._settingCaret = False

	def insertionPoint(self):
		try:
			text = self.textCtrl.GetValue()
			return readerOffsetForUtf16Offset(text, int(self.textCtrl.GetInsertionPoint()))
		except Exception:
			return 0

	def showPosition(self, offset):
		try:
			text = self.textCtrl.GetValue()
			length = len(text)
			offset = max(0, min(int(offset), length))
			nativeOffset = utf16OffsetForReaderOffset(text, offset)
			nativeLength = utf16OffsetForReaderOffset(text, length)
			self.textCtrl.ShowPosition(max(0, min(nativeOffset, max(0, nativeLength - 1))))
		except Exception:
			log.debugWarning(
				"Visual Tools: showPosition failed",
				exc_info=True,
			)

	def focusReader(self):
		try:
			self.Show()
			self._syncFullscreen()
			self.Raise()
			self.textCtrl.SetFocus()
		except Exception:
			raise ReaderError("window_unavailable")
		return True

	def hideWindow(self):
		try:
			if self._fullscreenActive:
				self._applyFullscreen(False)
			self.Hide()
		except Exception:
			log.debugWarning(
				"Visual Tools: hideWindow failed",
				exc_info=True,
			)

	def hasFocus(self):
		try:
			focused = wx.Window.FindFocus()
		except Exception:
			focused = None
		current = focused
		for _ in range(8):
			if current is None:
				break
			try:
				if current is self or current is self.textCtrl:
					return True
			except Exception:
				log.debugWarning(
					"Visual Tools: hasFocus failed",
					exc_info=True,
				)
			try:
				current = current.GetParent()
			except Exception:
				break
		try:
			return bool(self.HasFocus() or self.textCtrl.HasFocus())
		except Exception:
			return False

	def _handles(self):
		handles = set()
		for widget in [self, self._panel, self.textCtrl, self.statusLabel, *self.buttons.values()]:
			try:
				handle = getattr(widget, "GetHandle", lambda: None)()
				if handle:
					handles.add(int(handle))
			except Exception:
				continue
		return handles

	def ownsWindowHandle(self, hwnd):
		if not hwnd:
			return False
		try:
			hwnd = int(hwnd)
		except Exception:
			return False
		if hwnd in self._handles():
			return True
		try:
			frameHandle = int(self.GetHandle())
			if frameHandle and ctypes.windll.user32.IsChild(frameHandle, hwnd):
				return True
		except Exception:
			log.debugWarning(
				"Visual Tools: ownsWindowHandle failed",
				exc_info=True,
			)
		return False

	def destroy(self):
		if self._destroyed:
			return
		self._destroyed = True
		self._presenter = None
		# Break the window/child event-handler reference cycles explicitly so repeated
		# Document Reader sessions do not retain Python/wx wrappers until a late GC.
		try:
			self.Unbind(wx.EVT_CLOSE, handler=self._onClose)
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		try:
			self.Unbind(wx.EVT_CHAR_HOOK, handler=self._onCharHook)
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		for key, button in getattr(self, "buttons", {}).items():
			try:
				button.Unbind(wx.EVT_BUTTON, handler=self._buttonHandlers.get(key))
			except Exception:
				log.debugWarning(
					"Visual Tools: destroy failed",
					exc_info=True,
				)
		try:
			self.textCtrl.Unbind(wx.EVT_KEY_UP, handler=self._onTextNavigation)
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		try:
			self.textCtrl.Unbind(wx.EVT_LEFT_UP, handler=self._onTextNavigation)
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		try:
			self.Destroy()
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		try:
			self.buttons.clear()
			self._buttonHandlers.clear()
		except Exception:
			log.debugWarning(
				"Visual Tools: destroy failed",
				exc_info=True,
			)
		self._highlightRange = None
		self._baseAttr = None
		self._highlightAttr = None
		self._settings = None
		self._presenter = None


class ReaderPresenter:
	"""B presenter: reader document, wx window, styling/auto-scroll, manual navigation."""

	def __init__(self, controller):
		self._controller = controller
		self._settings = None
		self._source = None
		self._snapshot = None
		self._document = None
		self._window = None
		self._mode = ReaderMode.MANUAL
		self._releasing = False
		self._lastHighlight = None
		self._lastHighlightChunk = None
		self._lastHighlightWord = 0
		self._sourceObject = None
		self._sourceWindowHandle = None

	@property
	def mode(self):
		return self._mode

	@property
	def window(self):
		return self._window

	@property
	def document(self):
		return self._document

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

	def prepare(self, *, settings, source=None, snapshot=None):
		_validateReaderSettings(settings)
		if snapshot is None or not getattr(snapshot, "chunks", ()):
			raise ReaderError("empty")
		document = ReaderDocument(snapshot)
		if not document.text or not document.text.strip():
			raise ReaderError("empty")
		self._settings = settings
		self._source = source
		self._snapshot = snapshot
		self._document = document
		self._sourceObject = getattr(source, "object", None) or getattr(snapshot, "object", None)
		self._sourceWindowHandle = getattr(self._sourceObject, "windowHandle", None)
		self._sourceWindowIdentity = self._windowIdentity(self._sourceWindowHandle)
		self._releasing = False
		self._lastHighlight = None
		self._lastHighlightChunk = None
		self._lastHighlightWord = 0
		self._mode = ReaderMode.MANUAL
		try:
			self._window = ReaderWindow(
				self,
				title=_("Visual Tools Document Reader"),
				text=document.text,
				settings=settings,
			)
		except Exception:
			self._window = None
			raise ReaderError("window_unavailable")
		return True

	def stage(self, readerMode=ReaderMode.MANUAL, offset=0):
		if self._window is None:
			raise ReaderError("window_unavailable")
		mode = readerMode if isinstance(readerMode, ReaderMode) else ReaderMode(readerMode)
		offset = max(0, min(int(offset), len(self._document.text)))
		self._mode = mode
		self._window.setReaderMode(mode)
		if mode == ReaderMode.MANUAL:
			self._window.clearHighlight()
			self._window.setManualCaret(offset)
		else:
			self._window.clearHighlight()
		return True

	def commit(self, *, focus=True):
		if self._window is None:
			raise ReaderError("window_unavailable")
		try:
			self._window.focusReader()
		except ReaderError:
			raise
		except Exception:
			raise ReaderError("window_unavailable")
		return True

	def open(self, readerMode=ReaderMode.MANUAL, *, offset=0, focus=True):
		self.stage(readerMode, offset)
		return self.commit(focus=focus)

	def show_position(self, chunk, wordIndex):
		if self._window is None or self._document is None or self._mode != ReaderMode.AUTOMATIC:
			return False
		if wordIndex is None:
			wordRange = self._document.chunkRange(chunk)
		else:
			wordRange = self._document.wordRange(chunk, wordIndex)
			if wordRange is None:
				wordRange = self._document.chunkRange(chunk)
		if wordRange is None:
			return False
		start, end = wordRange
		if not self._window.setHighlight(start, end):
			return False
		self._lastHighlight = wordRange
		self._lastHighlightChunk = chunk
		self._lastHighlightWord = wordIndex
		if self._settings is not None and getattr(self._settings.reader, "autoScroll", True):
			self._window.showPosition(start)
		return True

	def clear_highlight(self):
		self._lastHighlight = None
		self._lastHighlightChunk = None
		if self._window is not None:
			self._window.clearHighlight()

	def set_reader_mode(self, readerMode, *, offset=None):
		mode = readerMode if isinstance(readerMode, ReaderMode) else ReaderMode(readerMode)
		self._mode = mode
		if self._window is None:
			return False
		self._window.setReaderMode(mode)
		if mode == ReaderMode.MANUAL:
			self._lastHighlight = None
			if offset is None and self._lastHighlightChunk is not None:
				offset = self._document.offsetForChunkWord(
					self._lastHighlightChunk,
					self._lastHighlightWord,
				)
			if offset is not None:
				self._window.setManualCaret(offset)
		return True

	def apply_settings(self, *, settings):
		_validateReaderSettings(settings)
		self._settings = settings
		if self._window is not None:
			self._window.applySettings(settings)
			if self._mode == ReaderMode.AUTOMATIC and self._lastHighlightChunk is not None:
				self.show_position(self._lastHighlightChunk, self._lastHighlightWord)
		return True

	def manual_offset(self):
		if self._window is None:
			return 0
		return self._window.insertionPoint()

	def set_manual_offset(self, offset, *, focus=False):
		if self._window is None:
			return False
		self._window.setManualCaret(offset)
		if focus:
			try:
				self._window.textCtrl.SetFocus()
			except Exception:
				log.debugWarning(
					"Visual Tools: set_manual_offset failed",
					exc_info=True,
				)
		return True

	def navigation_target(self, direction, chunk=None, wordIndex=None):
		if self._document is None:
			return None
		if self._mode == ReaderMode.MANUAL and self._window is not None:
			currentOffset = self._window.insertionPoint()
		elif chunk is not None:
			currentOffset = self._document.offsetForChunkWord(chunk, wordIndex or 0)
		else:
			currentOffset = 0
		target = self._document.nextBlockOffset(direction, currentOffset)
		if target is None:
			return None
		located = self._document.locateOffset(target)
		if located is None:
			return None
		chunkIndex, localWordIndex = located
		return chunkIndex, localWordIndex, target

	def notify_manual_caret(self):
		if (
			self._window is None
			or self._document is None
			or self._mode != ReaderMode.MANUAL
			or self._releasing
		):
			return
		if getattr(self._window, "_settingCaret", False):
			return
		offset = self._window.insertionPoint()
		located = self._document.locateOffset(offset)
		if located is None:
			return
		chunkIndex, localWordIndex = located
		callback = getattr(self._controller, "_onReaderManualPosition", None)
		if callable(callback):
			try:
				callback(self, chunkIndex, localWordIndex, offset)
			except Exception:
				log.debugWarning(
					"Visual Tools: reader manual caret publication failed",
					exc_info=True,
				)

	def _windowIdentity(self, handle):
		"""Return (threadId, processId) for a window handle, or None when unavailable."""
		try:
			handle = int(handle or 0)
			if handle <= 0:
				return None
			user32 = _user32()
			processId = wintypes.DWORD(0)
			threadId = int(
				user32.GetWindowThreadProcessId(wintypes.HWND(handle), ctypes.byref(processId)),
			)
			if threadId <= 0 and processId.value == 0:
				return None
			return threadId, int(processId.value)
		except Exception:
			return None

	def _foregroundProcessId(self):
		try:
			handle = int(_user32().GetForegroundWindow() or 0)
		except Exception:
			return None
		if handle <= 0:
			return 0
		identity = self._windowIdentity(handle)
		return identity[1] if identity is not None else None

	def _currentProcessId(self):
		try:
			return int(_kernel32().GetCurrentProcessId())
		except Exception:
			return None

	def _isWindowHandle(self, handle):
		try:
			return bool(_user32().IsWindow(wintypes.HWND(int(handle))))
		except Exception:
			return False

	def _sourceRestoreStillValid(self, source, snapshot, sourceObject, sourceHandle):
		if not sourceHandle or self._sourceWindowIdentity is None:
			return False
		if source is not None:
			if getattr(source, "_invalidated", False):
				return False
			generation = getattr(snapshot, "generation", None) if snapshot is not None else None
			validator = getattr(source, "isValidFor", None)
			if generation is not None and callable(validator):
				try:
					if not bool(validator(generation)):
						return False
				except Exception:
					return False
			elif generation is not None:
				sourceGeneration = getattr(source, "generation", None)
				if sourceGeneration is not None:
					try:
						if int(sourceGeneration) != int(generation):
							return False
					except Exception:
						return False
		if sourceObject is not None:
			objectHandle = getattr(sourceObject, "windowHandle", None)
			if objectHandle:
				try:
					if int(objectHandle) != int(sourceHandle):
						return False
				except Exception:
					return False
		if not self._isWindowHandle(sourceHandle):
			return False
		identity = self._windowIdentity(sourceHandle)
		if identity is None or identity != self._sourceWindowIdentity:
			return False
		foregroundPid = self._foregroundProcessId()
		if not foregroundPid:
			return False
		allowed = {identity[1]}
		currentPid = self._currentProcessId()
		if currentPid is not None:
			allowed.add(currentPid)
		if foregroundPid not in allowed:
			return False
		return True

	def _restoreSourceFocus(self, sourceObject, sourceHandle):
		if not sourceHandle or not self._isWindowHandle(sourceHandle):
			return False
		setFocus = getattr(sourceObject, "setFocus", None) if sourceObject is not None else None
		if callable(setFocus):
			try:
				setFocus()
				return True
			except Exception:
				log.debugWarning(
					"Visual Tools: _restoreSourceFocus failed",
					exc_info=True,
				)
		try:
			return bool(_user32().SetForegroundWindow(wintypes.HWND(int(sourceHandle))))
		except Exception:
			return False

	def hide(self):
		if self._window is not None:
			self._window.hideWindow()

	def release(self):
		if self._releasing and self._window is None:
			return
		self._releasing = True
		window = self._window
		hadFocus = False
		if window is not None:
			try:
				hadFocus = bool(window.hasFocus())
			except Exception:
				hadFocus = False
			try:
				window.clearHighlight()
			except Exception:
				log.debugWarning(
					"Visual Tools: release failed",
					exc_info=True,
				)
			try:
				window.destroy()
			except Exception:
				log.debugWarning(
					"Visual Tools: release failed",
					exc_info=True,
				)
		self._window = None
		sourceObject = self._sourceObject
		sourceHandle = self._sourceWindowHandle
		canRestore = False
		if hadFocus and sourceHandle:
			canRestore = self._sourceRestoreStillValid(
				self._source,
				self._snapshot,
				sourceObject,
				sourceHandle,
			)
		self._settings = None
		self._source = None
		self._snapshot = None
		self._document = None
		self._sourceObject = None
		self._sourceWindowHandle = None
		self._sourceWindowIdentity = None
		self._lastHighlight = None
		self._lastHighlightChunk = None
		self._lastHighlightWord = 0
		if canRestore:
			self._restoreSourceFocus(sourceObject, sourceHandle)

	def ownsWindowObject(self, obj):
		if self._window is None or obj is None:
			return False
		current = obj
		for _ in range(8):
			if current is None:
				break
			try:
				handle = getattr(current, "windowHandle", None)
			except Exception:
				handle = None
			if handle and self._window.ownsWindowHandle(handle):
				return True
			try:
				current = getattr(current, "parent", None)
			except Exception:
				break
		return False

	def isFocused(self):
		if self._window is None:
			return False
		try:
			return bool(self._window.hasFocus())
		except Exception:
			return False

	def request_close(self):
		if self._releasing:
			return
		callback = getattr(self._controller, "_onReaderClose", None)
		stopped = False
		if callable(callback):
			try:
				stopped = bool(callback(self))
			except Exception:
				stopped = False
		if not stopped and not self._releasing:
			self.release()

	def toggle_playback(self):
		callback = getattr(self._controller, "toggle_pause", None)
		if callable(callback):
			return callback()

	def stop(self):
		callback = getattr(self._controller, "stop", None)
		if callable(callback):
			return callback("user")

	def navigate(self, direction):
		if direction < 0:
			callback = getattr(self._controller, "previous_paragraph", None)
		else:
			callback = getattr(self._controller, "next_paragraph", None)
		if callable(callback):
			return callback()

	def change_rate(self, delta):
		callback = getattr(self._controller, "change_rate", None)
		if callable(callback):
			return callback(delta)
