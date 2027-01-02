# SPDX-License-Identifier: GPL-2.0-or-later
"""Document Reader (B) window/presenter tests with an isolated wx stub (M9)."""

import builtins
import ctypes
from ctypes import wintypes
import importlib.util
import re
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent

_focusWidget = None
_widgetSerial = [1000]


class FakeEvent:
	def __init__(self, keyCode=0):
		self.keyCode = keyCode
		self.vetoed = False
		self.skipped = False

	def GetKeyCode(self):
		return self.keyCode

	def Veto(self):
		self.vetoed = True

	def Skip(self):
		self.skipped = True


class FakeWidget:
	def __init__(self, parent=None, *args, **kwargs):
		_widgetSerial[0] += 1
		self.handle = _widgetSerial[0]
		self._parent = parent
		self._bindings = {}
		self._enabled = True
		self._name = ""
		self._shown = True
		self._destroyed = False

	def Bind(self, event, handler):
		self._bindings[event] = handler

	def GetHandle(self):
		return self.handle

	def SetName(self, name):
		self._name = name

	def GetName(self):
		return self._name

	def GetParent(self):
		return self._parent

	def Enable(self, flag=True):
		self._enabled = bool(flag)

	def IsEnabled(self):
		return self._enabled

	def SetFocus(self):
		global _focusWidget
		_focusWidget = self

	def HasFocus(self):
		return _focusWidget is self

	def Destroy(self):
		self._destroyed = True

	def Hide(self):
		self._shown = False

	def Show(self):
		self._shown = True

	def IsShown(self):
		return self._shown

	def Raise(self):
		pass


class FakeFrame(FakeWidget):
	def __init__(self, parent=None, title="", size=(0, 0)):
		super().__init__(parent)
		self._title = title
		self._size = size
		self._fullscreen = False

	def GetTitle(self):
		return self._title

	def ShowFullScreen(self, show):
		self._fullscreen = bool(show)
		if show:
			self._shown = True
		return True

	def IsFullScreen(self):
		return self._fullscreen

	def Destroy(self):
		self._destroyed = True


class FakePanel(FakeWidget):
	def __init__(self, parent=None):
		super().__init__(parent)
		self.background = None

	def SetSizer(self, sizer):
		pass

	def Layout(self):
		pass

	def SetBackgroundColour(self, colour):
		self.background = colour


class FakeBoxSizer:
	def __init__(self, orientation=0):
		self.orientation = orientation
		self.items = []

	def Add(self, item, **kwargs):
		self.items.append(item)


class FakeTextAttr:
	def __init__(self):
		self.fg = None
		self.bg = None

	def SetTextColour(self, colour):
		self.fg = colour

	def SetBackgroundColour(self, colour):
		self.bg = colour


class FakeColour:
	def __init__(self, r=0, g=0, b=0):
		self.red = r
		self.green = g
		self.blue = b

	def Get(self, includeAlpha=False):
		return (self.red, self.green, self.blue)

	def __eq__(self, other):
		return isinstance(other, FakeColour) and self.Get() == other.Get()

	def __repr__(self):
		return "FakeColour(%r,%r,%r)" % (self.red, self.green, self.blue)


class FakeFont:
	def __init__(self, *args, **kwargs):
		self.args = args
		self.kwargs = kwargs


class FakeTextCtrl(FakeWidget):
	def __init__(self, parent=None, value="", style=0):
		super().__init__(parent)
		self._value = value
		self._style = style
		self.selection = (0, 0)
		self.insertion = 0
		self.styles = []
		self.scrollCalls = []
		self.font = None
		self.foreground = None
		self.background = None
		self.minSize = None

	def SetEditable(self, flag):
		pass

	def SetMinSize(self, size):
		self.minSize = size

	def GetValue(self):
		return self._value

	def SetFont(self, font):
		self.font = font

	def SetForegroundColour(self, colour):
		self.foreground = colour

	def SetBackgroundColour(self, colour):
		self.background = colour

	def SetStyle(self, start, end, attr):
		self.styles.append((start, end, attr))
		return True

	def GetInsertionPoint(self):
		return self.insertion

	def SetInsertionPoint(self, offset):
		self.insertion = int(offset)
		self.selection = (self.insertion, self.insertion)

	def ShowPosition(self, offset):
		self.scrollCalls.append(int(offset))

	def SetFocus(self):
		super().SetFocus()


class FakeStaticText(FakeWidget):
	def __init__(self, parent=None, label=""):
		super().__init__(parent)
		self._label = label
		self.foreground = None

	def GetLabel(self):
		return self._label

	def SetLabel(self, label):
		self._label = label

	def SetForegroundColour(self, colour):
		self.foreground = colour


class FakeButton(FakeWidget):
	def __init__(self, parent=None, label=""):
		super().__init__(parent)
		self._label = label

	def GetLabel(self):
		return self._label


def _loadReaderModules():
	stubNames = (
		"addonHandler",
		"logHandler",
		"wx",
		"vt_m9pkg",
		"vt_m9pkg.reading",
	)
	saved = {name: sys.modules.get(name) for name in stubNames}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		error=lambda *a, **k: None,
	)
	wx = types.ModuleType("wx")
	for name, value in {
		"VERTICAL": 1,
		"HORIZONTAL": 2,
		"EXPAND": 4,
		"ALL": 8,
		"LEFT": 16,
		"RIGHT": 32,
		"BOTTOM": 64,
		"TE_MULTILINE": 1,
		"TE_READONLY": 2,
		"TE_RICH2": 4,
		"EVT_BUTTON": 100,
		"EVT_CLOSE": 101,
		"EVT_CHAR_HOOK": 102,
		"EVT_KEY_UP": 103,
		"EVT_LEFT_UP": 104,
		"FONTFAMILY_DEFAULT": 70,
		"FONTSTYLE_NORMAL": 90,
		"FONTWEIGHT_NORMAL": 400,
		"WXK_ESCAPE": 27,
	}.items():
		setattr(wx, name, value)
	wx.Frame = FakeFrame
	wx.Panel = FakePanel
	wx.BoxSizer = FakeBoxSizer
	wx.TextCtrl = FakeTextCtrl
	wx.StaticText = FakeStaticText
	wx.Button = FakeButton
	wx.TextAttr = FakeTextAttr
	wx.Colour = FakeColour
	wx.Font = FakeFont
	wx.Window = SimpleNamespace(FindFocus=lambda: _focusWidget)
	wx.CallAfter = lambda callback: callback()

	parent = types.ModuleType("vt_m9pkg")
	parent.__path__ = []
	reading = types.ModuleType("vt_m9pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	sys.modules["vt_m9pkg"] = parent
	sys.modules["vt_m9pkg.reading"] = reading
	parent.reading = reading
	sys.modules["addonHandler"] = addonHandler
	sys.modules["logHandler"] = logHandler
	sys.modules["wx"] = wx
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	modules = {}
	try:
		for name in ("model", "readerWindow"):
			spec = importlib.util.spec_from_file_location(
				f"vt_m9pkg.reading.{name}",
				ROOT / f"addon/globalPlugins/nvdaVisualTools/reading/{name}.py",
			)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			setattr(reading, name, module)
			spec.loader.exec_module(module)
			modules[name] = module
		return SimpleNamespace(wx=wx, **modules)
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		for name in list(sys.modules):
			if name.startswith("vt_m9pkg"):
				sys.modules.pop(name, None)


MODS = _loadReaderModules()
model = MODS.model
readerMod = MODS.readerWindow
settingsMod = None
try:
	spec = importlib.util.spec_from_file_location(
		"vt_m9_settings",
		ROOT / "addon/globalPlugins/nvdaVisualTools/reading/settings.py",
	)
	settingsMod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(settingsMod)
except Exception:
	settingsMod = None


def makeSettings(**readerOverrides):
	readerDefaults = dict(
		speechEnabled=True,
		autoScroll=True,
		fullscreen=False,
		fontFamily="Segoe UI",
		fontSizePt=28,
		foregroundColor="#000000",
		backgroundColor="#FFFFFF",
		highlightColor="#FFFF00",
	)
	readerDefaults.update(readerOverrides)
	reader = SimpleNamespace(**readerDefaults)
	return SimpleNamespace(reader=reader)


def makeChunk(text, start=0, generation=0):
	words = tuple(model.WordSpan(match.start(), match.end()) for match in re.finditer(r"\S+", text))
	return model.SourceChunk(
		index=0,
		text=text,
		startInfo=SimpleNamespace(),
		rangeInfo=SimpleNamespace(),
		words=words,
		generation=generation,
	)


def makeSnapshot():
	text = "First paragraph.\r\nSecond paragraph."
	chunk = makeChunk(text)
	normalized = model.normalizeReaderText(text)
	secondStart = normalized.index("Second")
	blocks = (
		model.ReaderBlock(0, len("First paragraph."), "paragraph"),
		model.ReaderBlock(secondStart, len(normalized), "heading", 2),
	)
	return model.SourceSnapshot(
		chunks=(chunk,),
		generation=0,
		truncated=False,
		startInfo=SimpleNamespace(),
		endpointInfo=SimpleNamespace(),
		object=SimpleNamespace(windowHandle=777),
		totalCharacters=len(text),
		blocks=blocks,
		structured=True,
	)


def makeTextSnapshot(text, chunks=None):
	if chunks is None:
		chunks = (makeChunk(text),)
	else:
		chunks = tuple(chunks)
	return model.SourceSnapshot(
		chunks=chunks,
		generation=0,
		truncated=False,
		startInfo=SimpleNamespace(),
		endpointInfo=SimpleNamespace(),
		object=SimpleNamespace(windowHandle=777),
		totalCharacters=sum(len(chunk.text) for chunk in chunks),
		blocks=(),
		structured=True,
	)


class FakeController:
	def __init__(self):
		self.announcements = []
		self.calls = []
		self.manualPositions = []
		self.closeResult = True

	def _announce(self, message):
		self.announcements.append(message)

	def toggle_pause(self):
		self.calls.append(("toggle_pause",))
		return True

	def stop(self, reason="user"):
		self.calls.append(("stop", reason))
		return True

	def previous_paragraph(self):
		self.calls.append(("previous_paragraph",))
		return True

	def next_paragraph(self):
		self.calls.append(("next_paragraph",))
		return True

	def change_rate(self, delta):
		self.calls.append(("change_rate", delta))
		return True

	def _onReaderManualPosition(self, presenter, chunkIndex, localWordIndex, offset):
		self.manualPositions.append((chunkIndex, localWordIndex, offset))

	def _onReaderClose(self, presenter):
		self.calls.append(("close",))
		return self.closeResult


class ReaderPresenterTests(unittest.TestCase):
	def setUp(self):
		global _focusWidget
		_focusWidget = None
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.controller = FakeController()
		self.presenter = readerMod.ReaderPresenter(self.controller)
		self.settings = makeSettings()
		self.snapshot = makeSnapshot()

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _prepare(self, settings=None):
		self.presenter.prepare(
			settings=settings or self.settings,
			source=SimpleNamespace(object=SimpleNamespace(windowHandle=777)),
			snapshot=self.snapshot,
		)

	def test_stage_and_commit_two_phase_open(self):
		self._prepare()
		# Staging configures the hidden window for the requested mode without showing it.
		self.assertTrue(self.presenter.stage(model.ReaderMode.AUTOMATIC, offset=0))
		window = self.presenter.window
		self.assertEqual(self.presenter.mode, model.ReaderMode.AUTOMATIC)
		self.assertFalse(window.IsShown())
		self.assertTrue(window.buttons["playPause"].IsEnabled())
		# Committing focuses and shows the staged window.
		self.assertTrue(self.presenter.commit(focus=True))
		self.assertTrue(window.IsShown())
		self.assertTrue(self.presenter.isFocused())
		self.assertEqual(self.presenter.mode, model.ReaderMode.AUTOMATIC)
		# The staged automatic session highlights the acknowledged position.
		self.assertTrue(self.presenter.show_position(self.snapshot.chunks[0], 0))
		# A staged manual window places the caret at the requested offset instead.
		self.assertTrue(self.presenter.stage(model.ReaderMode.MANUAL, offset=7))
		self.assertEqual(self.presenter.mode, model.ReaderMode.MANUAL)
		self.assertEqual(window.insertionPoint(), 7)
		self.assertFalse(window.buttons["playPause"].IsEnabled())

	def test_non_bmp_offsets_use_utf16_at_the_native_control_boundary(self):
		self.snapshot = makeTextSnapshot("😀 x y")
		self._prepare()
		self.assertTrue(self.presenter.stage(model.ReaderMode.AUTOMATIC, offset=0))
		self.assertTrue(self.presenter.commit(focus=True))
		window = self.presenter.window
		chunk = self.snapshot.chunks[0]
		# Word 1 is "x": Python codepoint offset 2..3, UTF-16 code units 3..4.
		self.assertTrue(self.presenter.show_position(chunk, 1))
		self.assertEqual(window.textCtrl.styles[-1][0:2], (3, 4))
		# Manual caret positions round-trip through native UTF-16 positions.
		self.assertTrue(self.presenter.stage(model.ReaderMode.MANUAL, offset=2))
		self.assertEqual(window.textCtrl.insertion, 3)
		self.assertEqual(window.insertionPoint(), 2)
		window.textCtrl.SetInsertionPoint(4)  # after "x" in UTF-16
		self.assertEqual(window.insertionPoint(), 3)
		window.showPosition(4)
		self.assertEqual(window.textCtrl.scrollCalls[-1], 5)

	def test_crlf_split_across_chunks_is_normalized_once(self):
		snapshot = makeTextSnapshot(
			"",
			chunks=(makeChunk("a\r"), makeChunk("\nb")),
		)
		document = model.ReaderDocument(snapshot)
		self.assertEqual(document.text, "a\nb")
		self.assertEqual(document.wordRange(snapshot.chunks[0], 0), (0, 1))
		self.assertEqual(document.wordRange(snapshot.chunks[1], 0), (2, 3))
		self.snapshot = snapshot
		self._prepare()
		self.assertTrue(self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True))
		self.assertEqual(self.presenter.window.textCtrl.GetValue(), "a\nb")

	def test_prepare_creates_hidden_accessible_reader_with_labelled_controls(self):
		self._prepare()
		window = self.presenter.window
		self.assertIsNotNone(window)
		# Preparing only stages the hidden window; the mode stays at its MANUAL default
		# until stage/commit applies the requested mode.
		self.assertEqual(self.presenter.mode, model.ReaderMode.MANUAL)
		self.assertEqual(window._title, "Visual Tools Document Reader")
		self.assertFalse(window.IsShown())
		self.assertEqual(window.textCtrl.GetValue(), "First paragraph.\nSecond paragraph.")
		self.assertEqual(window.textCtrl.GetName(), "Reader text")
		self.assertEqual(window.statusLabel.GetName(), "Reading status")
		self.assertEqual(window.statusLabel.GetLabel(), "Manual")
		self.assertEqual(
			[window.buttons[key].GetLabel() for key in ("playPause", "stop", "previous", "next", "slower", "faster", "close")],
			["Play/Pause", "Stop", "Previous", "Next", "Slower", "Faster", "Close"],
		)
		for button in window.buttons.values():
			self.assertEqual(button.GetName(), button.GetLabel())

	def test_manual_mode_disables_playback_rate_highlight_and_autoscroll(self):
		self._prepare()
		self.assertTrue(self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True))
		window = self.presenter.window
		self.assertEqual(self.presenter.mode, model.ReaderMode.MANUAL)
		self.assertTrue(window.IsShown())
		self.assertTrue(self.presenter.isFocused())
		self.assertEqual(window.statusLabel.GetLabel(), "Manual")
		self.assertFalse(window.buttons["playPause"].IsEnabled())
		self.assertFalse(window.buttons["slower"].IsEnabled())
		self.assertFalse(window.buttons["faster"].IsEnabled())
		for key in ("stop", "previous", "next", "close"):
			self.assertTrue(window.buttons[key].IsEnabled())
		# No speech, highlight, or automatic scrolling happens in Manual mode.
		self.assertFalse(self.presenter.show_position(self.snapshot.chunks[0], 0))
		self.assertTrue(window.textCtrl.styles)
		self.assertTrue(all(style[2] is window._baseAttr for style in window.textCtrl.styles))
		self.assertEqual(window.textCtrl.scrollCalls, [])
		self.assertEqual(self.presenter.manual_offset(), 0)

	def test_automatic_highlight_uses_non_selection_styles_and_autoscroll(self):
		self._prepare()
		self.assertTrue(self.presenter.open(model.ReaderMode.AUTOMATIC, offset=0, focus=True))
		window = self.presenter.window
		self.assertEqual(window.statusLabel.GetLabel(), "Automatic")
		self.assertTrue(window.buttons["playPause"].IsEnabled())
		self.assertTrue(window.buttons["slower"].IsEnabled())
		self.assertTrue(window.buttons["faster"].IsEnabled())
		chunk = self.snapshot.chunks[0]
		window.textCtrl.selection = (3, 5)
		window.textCtrl.insertion = 4
		self.assertTrue(self.presenter.show_position(chunk, 1))
		self.assertGreaterEqual(len(window.textCtrl.styles), 1)
		self.assertEqual(window.textCtrl.selection, (3, 5))
		self.assertEqual(window.textCtrl.insertion, 4)
		self.assertEqual(len(window.textCtrl.scrollCalls), 1)
		firstStart, firstEnd = window.textCtrl.styles[-1][0:2]
		# Moving the word clears the previous word using the base attribute first.
		self.assertTrue(self.presenter.show_position(chunk, 2))
		self.assertEqual(window.textCtrl.styles[-2][0:2], (firstStart, firstEnd))
		self.assertEqual(window.textCtrl.styles[-2][2], window._baseAttr)
		self.assertEqual(window.textCtrl.selection, (3, 5))
		self.assertEqual(window.textCtrl.insertion, 4)

	def test_mode_fallback_preserves_acknowledged_range_and_disables_controls(self):
		self._prepare()
		self.assertTrue(self.presenter.open(model.ReaderMode.AUTOMATIC, offset=0, focus=True))
		chunk = self.snapshot.chunks[0]
		self.presenter.show_position(chunk, 1)
		expectedOffset = self.presenter.document.offsetForChunkWord(chunk, 1)
		self.assertTrue(self.presenter.set_reader_mode(model.ReaderMode.MANUAL))
		window = self.presenter.window
		self.assertEqual(window.statusLabel.GetLabel(), "Manual")
		self.assertFalse(window.buttons["playPause"].IsEnabled())
		self.assertEqual(self.presenter.manual_offset(), expectedOffset)
		self.assertIsNotNone(self.presenter.document)
		self.assertTrue(window._baseAttr is not None)
		# Highlight was cleared back to base style.
		self.assertEqual(window.textCtrl.styles[-1][2], window._baseAttr)

	def test_manual_navigation_blocks_and_caret_publication(self):
		self._prepare()
		self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True)
		window = self.presenter.window
		target = self.presenter.navigation_target(1)
		self.assertIsNotNone(target)
		chunkIndex, localWord, offset = target
		self.assertEqual(chunkIndex, 0)
		self.assertEqual(localWord, 2)
		self.assertGreater(offset, 0)
		self.presenter.set_manual_offset(offset)
		# Simulate explicit reader caret navigation and publication.
		window.textCtrl.SetInsertionPoint(offset)
		self.presenter.notify_manual_caret()
		self.assertEqual(self.controller.manualPositions[-1], (0, 2, offset))
		# There is no previous block at the document start; navigation clamps to the
		# start of the first block instead of returning None.
		self.assertEqual(self.presenter.navigation_target(-1), (0, 0, 0))
		# Automatic navigation targets use the acknowledged chunk/word.
		self.presenter.set_reader_mode(model.ReaderMode.AUTOMATIC)
		autoTarget = self.presenter.navigation_target(1, chunk=self.snapshot.chunks[0], wordIndex=0)
		self.assertEqual(autoTarget[2], offset)

	def test_apply_settings_updates_font_colors_and_autoscroll(self):
		self._prepare()
		self.presenter.open(model.ReaderMode.AUTOMATIC, offset=0, focus=True)
		window = self.presenter.window
		chunk = self.snapshot.chunks[0]
		self.presenter.show_position(chunk, 0)
		scrollBefore = len(window.textCtrl.scrollCalls)
		updated = makeSettings(
			fontFamily="Tahoma",
			fontSizePt=36,
			foregroundColor="#112233",
			backgroundColor="#445566",
			highlightColor="#778899",
			autoScroll=False,
		)
		self.assertTrue(self.presenter.apply_settings(settings=updated))
		self.assertIn("Tahoma", window.textCtrl.font.args)
		self.assertEqual(window.textCtrl.foreground, MODS.wx.Colour(0x11, 0x22, 0x33))
		self.assertEqual(window.textCtrl.background, MODS.wx.Colour(0x44, 0x55, 0x66))
		self.assertEqual(window.textCtrl.scrollCalls, window.textCtrl.scrollCalls[:scrollBefore])
		# Highlight was re-applied with the new color after restyling.
		self.assertEqual(window.textCtrl.styles[-1][2].bg, MODS.wx.Colour(0x77, 0x88, 0x99))

	def test_fullscreen_setting_applies_on_open_and_toggles_live(self):
		self._prepare(settings=makeSettings(fullscreen=True))
		window = self.presenter.window
		self.assertFalse(window._fullscreenActive)
		self.assertTrue(self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True))
		self.assertTrue(window._fullscreenActive)
		self.assertTrue(window.IsFullScreen())
		self.assertTrue(self.presenter.isFocused())
		self.assertEqual(window.statusLabel.GetLabel(), "Manual")
		# Presentation-safe live change restores the normal window and keeps focus in the reader.
		self.assertTrue(self.presenter.apply_settings(settings=makeSettings(fullscreen=False)))
		self.assertFalse(window._fullscreenActive)
		self.assertFalse(window.IsFullScreen())
		self.assertTrue(window.IsShown())
		self.assertTrue(self.presenter.isFocused())
		# Enabling live returns to full-screen; manual controls and Escape remain available.
		self.assertTrue(self.presenter.apply_settings(settings=makeSettings(fullscreen=True)))
		self.assertTrue(window._fullscreenActive)
		event = FakeEvent(MODS.wx.WXK_ESCAPE)
		window._onCharHook(event)
		self.assertFalse(event.skipped)
		# Invalid full-screen values are refused like other reader settings.
		with self.assertRaises(readerMod.ReaderError):
			readerMod._validateReaderSettings(makeSettings(fullscreen="yes"))

	def test_button_actions_escape_close_and_ownership(self):
		self._prepare()
		self.presenter.open(model.ReaderMode.AUTOMATIC, offset=0, focus=True)
		window = self.presenter.window
		for key in ("playPause", "stop", "previous", "next", "slower", "faster", "close"):
			window._onButton(key)
		self.assertIn(("toggle_pause",), self.controller.calls)
		self.assertIn(("stop", "user"), self.controller.calls)
		self.assertIn(("previous_paragraph",), self.controller.calls)
		self.assertIn(("next_paragraph",), self.controller.calls)
		self.assertIn(("change_rate", -10), self.controller.calls)
		self.assertIn(("change_rate", 10), self.controller.calls)
		self.assertIn(("close",), self.controller.calls)
		# Escape requests close through the character hook.
		event = FakeEvent(MODS.wx.WXK_ESCAPE)
		window._onCharHook(event)
		self.assertFalse(event.skipped)
		self.assertEqual(self.controller.calls.count(("close",)), 2)
		# Other keys are not captured.
		other = FakeEvent(65)
		window._onCharHook(other)
		self.assertTrue(other.skipped)
		# Own window objects are recognized for event filtering.
		self.assertTrue(self.presenter.ownsWindowObject(SimpleNamespace(windowHandle=window.textCtrl.GetHandle())))
		self.assertTrue(
			self.presenter.ownsWindowObject(
				SimpleNamespace(windowHandle=123, parent=SimpleNamespace(windowHandle=window.GetHandle())),
			),
		)
		self.assertFalse(self.presenter.ownsWindowObject(SimpleNamespace(windowHandle=999999, parent=None)))

	def _allowSourceRestore(self):
		self.presenter._sourceWindowIdentity = (100, 100)
		self.presenter._windowIdentity = lambda handle: (100, 100)
		self.presenter._isWindowHandle = lambda handle: True
		self.presenter._foregroundProcessId = lambda: 100
		self.presenter._currentProcessId = lambda: 9999

	def test_release_clears_content_and_restores_focus_only_when_reader_had_focus(self):
		self._prepare()
		self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True)
		self._allowSourceRestore()
		window = self.presenter.window
		restored = []
		self.presenter._restoreSourceFocus = lambda sourceObject, handle: restored.append((sourceObject, handle)) or True
		self.assertTrue(self.presenter.isFocused())
		self.presenter.release()
		self.assertTrue(window._destroyed)
		self.assertIsNone(self.presenter.window)
		self.assertIsNone(self.presenter.document)
		self.assertIsNone(self.presenter._snapshot)
		self.assertEqual(len(restored), 1)
		self.assertEqual(restored[0][1], 777)
		# If the reader did not have focus, closing must not steal focus to the source.
		global _focusWidget
		_focusWidget = None
		self.presenter = readerMod.ReaderPresenter(self.controller)
		self._prepare()
		self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=False)
		# Simulate focus elsewhere after open.
		outside = FakeWidget()
		outside.SetFocus()
		restored.clear()
		self.presenter._restoreSourceFocus = lambda sourceObject, handle: restored.append((sourceObject, handle)) or True
		self.presenter.release()
		self.assertEqual(restored, [])

	def test_release_refuses_focus_restore_for_invalid_source_or_unexpected_foreground(self):
		def prepareStored():
			global _focusWidget
			_focusWidget = None
			self.presenter = readerMod.ReaderPresenter(self.controller)
			self._prepare()
			self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True)
			self._allowSourceRestore()
			restored = []
			self.presenter._restoreSourceFocus = lambda sourceObject, handle: restored.append(handle) or True
			return restored

		restored = prepareStored()
		self.presenter._source._invalidated = True
		self.presenter.release()
		self.assertEqual(restored, [])

		restored = prepareStored()
		self.presenter._source.generation = 1
		self.presenter._source._invalidated = False
		self.presenter._snapshot.generation = 0
		self.presenter.release()
		self.assertEqual(restored, [])

		restored = prepareStored()
		self.presenter._sourceObject.windowHandle = 778
		self.presenter.release()
		self.assertEqual(restored, [])

		restored = prepareStored()
		self.presenter._windowIdentity = lambda handle: (101, 101)
		self.presenter.release()
		self.assertEqual(restored, [])

		restored = prepareStored()
		self.presenter._foregroundProcessId = lambda: 555
		self.presenter.release()
		self.assertEqual(restored, [])

		# Missing/zero foreground is refused conservatively instead of treating it as valid.
		restored = prepareStored()
		self.presenter._foregroundProcessId = lambda: 0
		self.presenter.release()
		self.assertEqual(restored, [])

	def test_focus_identity_helpers_preserve_64bit_handles_and_reject_zero(self):
		seen = []

		class FakeUser32:
			def GetWindowThreadProcessId(self, hwnd, pointer):
				seen.append(int(hwnd.value if hasattr(hwnd, "value") else hwnd))
				pid = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD))
				pid[0] = 222
				return 111

			def GetForegroundWindow(self):
				return 0x100000001

			def IsWindow(self, hwnd):
				return 1

		class FakeKernel32:
			def GetCurrentProcessId(self):
				return 999

		fakeUser32 = FakeUser32()
		originalUser32 = readerMod._user32
		originalKernel32 = readerMod._kernel32
		readerMod._user32 = lambda: fakeUser32
		readerMod._kernel32 = lambda: FakeKernel32()
		try:
			presenter = readerMod.ReaderPresenter(self.controller)
			self.assertIsNone(presenter._windowIdentity(0))
			self.assertEqual(presenter._windowIdentity(0x100000001), (111, 222))
			self.assertEqual(seen[-1], 0x100000001)
			self.assertEqual(presenter._foregroundProcessId(), 222)
			self.assertTrue(presenter._isWindowHandle(0x100000001))
			self.assertEqual(presenter._currentProcessId(), 999)
		finally:
			readerMod._user32 = originalUser32
			readerMod._kernel32 = originalKernel32

	def test_validation_errors_are_static_and_close_falls_back_when_controller_declines(self):
		with self.assertRaises(readerMod.ReaderError) as raised:
			self.presenter.prepare(
				settings=makeSettings(foregroundColor="invalid"),
				source=None,
				snapshot=self.snapshot,
			)
		self.assertEqual(raised.exception.reason, "invalid_settings")
		empty = model.SourceSnapshot(chunks=(makeChunk("   "),))
		with self.assertRaises(readerMod.ReaderError) as raised:
			self.presenter.prepare(settings=self.settings, source=None, snapshot=empty)
		self.assertEqual(raised.exception.reason, "empty")
		self.controller.closeResult = False
		self._prepare()
		self.presenter.open(model.ReaderMode.MANUAL, offset=0, focus=True)
		window = self.presenter.window
		self.presenter.request_close()
		self.assertTrue(window._destroyed)


if __name__ == "__main__":
	unittest.main()
