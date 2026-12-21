# SPDX-License-Identifier: GPL-2.0-or-later
"""M6-T5 wx reader compatibility probe. Never bundled with the add-on."""

import ctypes
import time

import wx

from logHandler import log


TEXT = (
	"Visual Tools reader probe.\r\n"
	"P\u0159\u00edli\u0161 \u017elu\u0165ou\u010dk\u00fd k\u016f\u0148 \u00fap\u011bl \u010f\u00e1belsk\u00e9 \u00f3dy.\r\n"
	"Czech and English text with \U0001F600 emoji and e\u0301 combining marks.\r\n"
	"\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd \u2014 right-to-left text in the reader.\r\n"
	+ ("Long wrapped paragraph for automatic scrolling and text attributes. " * 40)
)


def _forceForeground(window):
	try:
		user32 = ctypes.windll.user32
		hwnd = window.GetHandle()
		user32.ShowWindow(hwnd, 9)
		user32.SetForegroundWindow(hwnd)
		user32.BringWindowToTop(hwnd)
	except Exception:
		pass
	window.Raise()
	window.SetFocus()


class WxProbe:
	def __init__(self, doneCallback):
		self._done = doneCallback
		self._finished = False
		self._start = time.monotonic()
		self._timers = []
		self.sourceFrame = None
		self.readerFrame = None
		self.readerText = None
		self.statusLabel = None
		self.buttons = {}
		self._result = {
			"scenario": "wx",
			"controls": {},
			"styling": {},
			"geometry": {},
			"manualMode": {},
			"focus": {},
			"magnifier": {},
		}
		try:
			import versionInfo

			self._result["environment"] = {
				"nvdaVersion": getattr(versionInfo, "version", None),
			}
		except Exception:
			self._result["environment"] = {}

	def start(self):
		try:
			import speech
			import synthDriverHandler

			state = speech.getState()
			mode = getattr(state, "speechMode", None)
			synth = synthDriverHandler.getSynth()
			synthName = getattr(synth, "name", None)
			self._result["speech"] = {
				"speechMode": getattr(mode, "name", str(mode)),
				"isPaused": bool(getattr(state, "isPaused", False)),
				"synthName": synthName,
				"automaticAvailable": bool(
					getattr(mode, "name", "") == "talk"
					and not getattr(state, "isPaused", False)
					and synthName not in (None, "silence"),
				),
			}
		except Exception as exc:
			self._result["speech"] = {"errorType": type(exc).__name__}
		try:
			self._build()
		except Exception as exc:
			self._result["buildErrorType"] = type(exc).__name__
			self._finish()
			return
		self._later(120, self._activateReader)

	def cancel(self):
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		self._destroyWindows()

	def _later(self, milliseconds, callback):
		timer = wx.CallLater(milliseconds, self._timed, callback)
		self._timers.append(timer)
		return timer

	def _timed(self, callback):
		if self._finished:
			return
		try:
			callback()
		except Exception as exc:
			self._result["errorType"] = type(exc).__name__
			self._finish()

	def _tick(self):
		try:
			wx.GetApp().Yield(True)
		except Exception:
			pass

	def _build(self):
		self.sourceFrame = wx.Frame(
			None,
			title="Visual Tools M6 source probe",
			size=(320, 180),
		)
		sourcePanel = wx.Panel(self.sourceFrame)
		wx.StaticText(sourcePanel, label="Source window", pos=(16, 16))
		self.sourceFrame.Show()

		self.readerFrame = wx.Frame(
			None,
			title="Visual Tools M6 reader probe",
			size=(680, 500),
		)
		panel = wx.Panel(self.readerFrame)
		sizer = wx.BoxSizer(wx.VERTICAL)
		style = wx.TE_MULTILINE | wx.TE_READONLY | getattr(wx, "TE_RICH2", 0)
		self.readerText = wx.TextCtrl(panel, value=TEXT, style=style)
		self.readerText.SetName("Reader text")
		self.readerText.SetMinSize((600, 320))
		sizer.Add(self.readerText, proportion=1, flag=wx.EXPAND | wx.ALL, border=8)
		self.statusLabel = wx.StaticText(panel, label="Manual")
		self.statusLabel.SetName("Reading status")
		sizer.Add(self.statusLabel, flag=wx.LEFT | wx.RIGHT, border=8)
		buttonRow = wx.BoxSizer(wx.HORIZONTAL)
		for key, label in (
			("play", "Play/Pause"),
			("stop", "Stop"),
			("previous", "Previous"),
			("next", "Next"),
			("slower", "Slower"),
			("faster", "Faster"),
			("close", "Close"),
		):
			button = wx.Button(panel, label=label, name=label)
			self.buttons[key] = button
			buttonRow.Add(button, flag=wx.ALL, border=4)
		sizer.Add(buttonRow, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM, border=8)
		self.highlightCheck = wx.CheckBox(panel, label="Highlight current word")
		self.highlightCheck.SetName("Highlight current word")
		sizer.Add(self.highlightCheck, flag=wx.LEFT | wx.RIGHT | wx.BOTTOM, border=8)
		panel.SetSizer(sizer)
		self.readerFrame.Show()
		self._focusWindow(self.sourceFrame)
		self._tick()
		self._result["controls"] = {
			"richTextControlAvailable": self.readerText is not None,
			"richTextCreationStyle": int(self.readerText.GetWindowStyleFlag()),
			"readOnlyStyle": bool(int(self.readerText.GetWindowStyleFlag()) & wx.TE_READONLY),
			"textLength": len(self.readerText.GetValue()),
			"textRoundTrip": self.readerText.GetValue() == TEXT,
			"textRoundTripNormalized": (
				self.readerText.GetValue().replace("\r\n", "\n") == TEXT.replace("\r\n", "\n")
			),
			"hasCzech": "\u0159" in self.readerText.GetValue(),
			"hasEmoji": "\U0001F600" in self.readerText.GetValue(),
			"hasRtl": "\u05e9" in self.readerText.GetValue(),
			"statusLabel": self.statusLabel.GetLabel(),
			"statusName": self.statusLabel.GetName(),
			"buttonLabels": [button.GetLabel() for button in self.buttons.values()],
			"buttonAccessibleNames": [button.GetName() for button in self.buttons.values()],
			"highlightCheckLabel": self.highlightCheck.GetLabel(),
			"isEditableBefore": bool(self.readerText.IsEditable()) if hasattr(self.readerText, "IsEditable") else None,
		}
		try:
			result = self.readerText.SetEditable(False)
			self._result["controls"]["setEditableFalseReturned"] = result is not False
		except Exception as exc:
			self._result["controls"]["setEditableFalseErrorType"] = type(exc).__name__
		self._result["controls"]["isEditableAfter"] = (
			bool(self.readerText.IsEditable()) if hasattr(self.readerText, "IsEditable") else None
		)
		self._result["controls"]["windowStyle"] = int(self.readerFrame.GetWindowStyleFlag())
		self._result["controls"]["frameIsTopLevel"] = bool(self.readerFrame.IsTopLevel())
		self._result["controls"]["frameStayOnTop"] = bool(
			int(self.readerFrame.GetWindowStyleFlag()) & getattr(wx, "STAY_ON_TOP", 0),
		)
		self._result["controls"]["frameHasCaption"] = bool(
			int(self.readerFrame.GetWindowStyleFlag()) & wx.CAPTION,
		)
		self._result["controls"]["frameResizable"] = bool(
			int(self.readerFrame.GetWindowStyleFlag()) & wx.RESIZE_BORDER,
		)

	def _focusWindow(self, window):
		_forceForeground(window)

	def _activateReader(self):
		self._result["focus"]["sourceFocusedBeforeOpen"] = bool(self.sourceFrame.HasFocus())
		_forceForeground(self.readerFrame)
		self.readerText.SetFocus()
		self._tick()
		self._result["focus"]["readerTextFocused"] = bool(self.readerText.HasFocus())
		try:
			import api

			focus = api.getFocusObject()
			focusInfo = {
				"className": type(focus).__name__,
				"windowHandleMatches": getattr(focus, "windowHandle", 0) == self.readerText.GetHandle(),
				"hasMakeTextInfo": callable(getattr(focus, "makeTextInfo", None)),
			}
			try:
				focusInfo["roleName"] = getattr(getattr(focus, "role", None), "name", None)
			except Exception as exc:
				focusInfo["roleErrorType"] = type(exc).__name__
			try:
				focusInfo["isProtected"] = bool(focus.isProtected)
			except Exception as exc:
				focusInfo["protectedErrorType"] = type(exc).__name__
			try:
				import controlTypes

				states = focus.states
				focusInfo["readonlyState"] = bool(
					getattr(controlTypes.State, "READONLY", None) in states,
				)
				focusInfo["focusedState"] = bool(
					getattr(controlTypes.State, "FOCUSED", None) in states,
				)
			except Exception as exc:
				focusInfo["statesErrorType"] = type(exc).__name__
			self._result["focus"]["nvdaFocus"] = focusInfo
		except Exception as exc:
			self._result["focus"]["nvdaFocusErrorType"] = type(exc).__name__
		self._later(100, self._testStylingAndGeometry)

	def _testStylingAndGeometry(self):
		textCtrl = self.readerText
		length = len(textCtrl.GetValue())
		testPos = min(40, max(0, length - 1))
		selectionBefore = textCtrl.GetSelection()
		insertionBefore = textCtrl.GetInsertionPoint()
		style = wx.TextAttr()
		style.SetTextColour(wx.Colour(200, 0, 0))
		style.SetBackgroundColour(wx.Colour(255, 255, 0))
		styling = {
			"selectionBefore": list(selectionBefore),
			"insertionBefore": insertionBefore,
			"styleMethodNames": sorted(
				name for name in dir(textCtrl) if "style" in name.lower() or "attr" in name.lower()
			),
		}
		try:
			setResult = textCtrl.SetStyle(0, min(length, 20), style)
			styling["setStyleReturn"] = repr(setResult)[:80]
			styling["setStyleOk"] = True
		except Exception as exc:
			styling["setStyleOk"] = False
			styling["setStyleErrorType"] = type(exc).__name__
		styleCheckPos = min(max(0, length - 1), 10)
		attr = None
		try:
			attr = textCtrl.GetStyle(styleCheckPos)
			styling["getStyleVariant"] = "oneArg"
		except TypeError as firstError:
			styling["getStyleOneArgErrorType"] = type(firstError).__name__
			try:
				outputAttr = wx.TextAttr()
				returned = textCtrl.GetStyle(styleCheckPos, outputAttr)
				styling["getStyleTwoArgReturn"] = repr(returned)[:80]
				styling["getStyleTwoArgOutputType"] = type(outputAttr).__name__
				if returned is not False:
					attr = outputAttr
					styling["getStyleVariant"] = "twoArg"
				else:
					raise firstError
			except Exception as exc:
				styling["getStyleErrorType"] = type(exc).__name__
		except Exception as exc:
			styling["getStyleErrorType"] = type(exc).__name__
		if attr is not None:
			styling["getStyleOk"] = True
			try:
				styling["foreground"] = attr.GetTextColour().Get(False)
				styling["background"] = attr.GetBackgroundColour().Get(False)
			except Exception as exc:
				styling["attrReadErrorType"] = type(exc).__name__
		else:
			styling["getStyleOk"] = False
		self._tick()
		styling["selectionUnchanged"] = list(textCtrl.GetSelection()) == list(selectionBefore)
		styling["insertionUnchanged"] = textCtrl.GetInsertionPoint() == insertionBefore
		styling["selectionAfter"] = list(textCtrl.GetSelection())
		styling["insertionAfter"] = textCtrl.GetInsertionPoint()
		# Try applying styles over many words and forcing scroll without selecting text.
		wordStyleCount = 0
		try:
			for pos in range(0, min(length, 500), 25):
				wordStyle = wx.TextAttr()
				wordStyle.SetBackgroundColour(wx.Colour(230, 240, 255))
				textCtrl.SetStyle(pos, min(pos + 12, length), wordStyle)
				wordStyleCount += 1
			styling["multiWordStyleCount"] = wordStyleCount
			styling["selectionAfterMultiWord"] = list(textCtrl.GetSelection())
			styling["insertionAfterMultiWord"] = textCtrl.GetInsertionPoint()
		except Exception as exc:
			styling["multiWordErrorType"] = type(exc).__name__
		self._result["styling"] = styling

		geometry = {}
		try:
			extent = textCtrl.GetTextExtent(testPos)
			geometry["getTextExtentPosition"] = list(extent) if isinstance(extent, tuple) else repr(extent)
		except Exception as exc:
			geometry["getTextExtentPositionErrorType"] = type(exc).__name__
		try:
			extent = textCtrl.GetTextExtent("Reader probe text")
			geometry["getTextExtentString"] = list(extent) if isinstance(extent, tuple) else repr(extent)
		except Exception as exc:
			geometry["getTextExtentStringErrorType"] = type(exc).__name__
		try:
			positionResult = textCtrl.PositionToXY(testPos)
			geometry["positionToXY"] = repr(positionResult)
			if isinstance(positionResult, tuple) and len(positionResult) == 3:
				ok, col, row = positionResult
				if ok:
					geometry["xyToPositionRoundTrip"] = textCtrl.XYToPosition(col, row) == testPos
			elif isinstance(positionResult, tuple) and len(positionResult) == 2:
				geometry["xyToPositionRoundTrip"] = (
					textCtrl.XYToPosition(positionResult[0], positionResult[1]) == testPos
				)
		except Exception as exc:
			geometry["positionToXYErrorType"] = type(exc).__name__
		try:
			before = textCtrl.GetScrollPos(wx.VERTICAL)
			geometry["lineCount"] = int(textCtrl.GetNumberOfLines())
			geometry["clientHeight"] = int(textCtrl.GetClientSize().height)
			textCtrl.ShowPosition(max(0, length - 1))
			self._tick()
			after = textCtrl.GetScrollPos(wx.VERTICAL)
			geometry["scrollPositionBefore"] = int(before)
			geometry["scrollPositionAfter"] = int(after)
			geometry["autoScrollChangedView"] = int(before) != int(after)
		except Exception as exc:
			geometry["autoScrollErrorType"] = type(exc).__name__
		try:
			textCtrl.SetInsertionPoint(testPos)
			geometry["insertionPointAfterSet"] = int(textCtrl.GetInsertionPoint())
			geometry["insertionPointSetOk"] = textCtrl.GetInsertionPoint() == testPos
		except Exception as exc:
			geometry["insertionPointErrorType"] = type(exc).__name__
		self._result["geometry"] = geometry
		self._later(100, self._testManualMode)

	def _testManualMode(self):
		manual = {
			"statusText": self.statusLabel.GetLabel(),
			"statusName": self.statusLabel.GetName(),
		}
		for key in ("play", "slower", "faster"):
			try:
				self.buttons[key].Disable()
				manual[key + "Enabled"] = bool(self.buttons[key].IsEnabled())
			except Exception as exc:
				manual[key + "ErrorType"] = type(exc).__name__
		try:
			self.highlightCheck.Disable()
			manual["highlightEnabled"] = bool(self.highlightCheck.IsEnabled())
		except Exception as exc:
			manual["highlightErrorType"] = type(exc).__name__
		for key in ("stop", "previous", "next", "close"):
			try:
				manual[key + "Enabled"] = bool(self.buttons[key].IsEnabled())
			except Exception as exc:
				manual[key + "ErrorType"] = type(exc).__name__
		try:
			pos = min(60, max(0, len(self.readerText.GetValue()) - 1))
			self.readerText.ShowPosition(pos)
			self.readerText.SetInsertionPoint(pos)
			self._tick()
			manual["manualNavigationInsertion"] = int(self.readerText.GetInsertionPoint())
			manual["manualNavigationWorks"] = self.readerText.GetInsertionPoint() == pos
		except Exception as exc:
			manual["manualNavigationErrorType"] = type(exc).__name__
		self._result["manualMode"] = manual
		self._later(100, self._testMagnifier)

	def _testMagnifier(self):
		magnifier = {}
		try:
			from globalPlugins.nvdaVisualTools import shared

			coordinator = shared.getCoordinator()
			magnifier["coordinatorAvailable"] = coordinator is not None
			if coordinator is not None:
				try:
					coordinator.setMagnifierEnabled(True)
					magnifier["startRequested"] = True
					magnifier["activeAfterStart"] = bool(coordinator.magnifier.isActive)
				except Exception as exc:
					magnifier["startErrorType"] = type(exc).__name__
		except Exception as exc:
			magnifier["coordinatorErrorType"] = type(exc).__name__
		self._result["magnifier"] = magnifier
		self._later(250, self._stopMagnifier)

	def _stopMagnifier(self):
		magnifier = self._result.get("magnifier", {})
		try:
			from globalPlugins.nvdaVisualTools import shared

			coordinator = shared.getCoordinator()
			if coordinator is not None:
				coordinator.setMagnifierEnabled(False)
				magnifier["stopRequested"] = True
				magnifier["activeAfterStop"] = bool(coordinator.magnifier.isActive)
		except Exception as exc:
			magnifier["stopErrorType"] = type(exc).__name__
		self._later(150, self._closeAndReturnFocus)

	def _closeAndReturnFocus(self):
		focus = self._result["focus"]
		try:
			focus["readerHadFocusBeforeClose"] = bool(self.readerText.HasFocus())
			self.readerFrame.Destroy()
			self.readerFrame = None
			self._tick()
			_forceForeground(self.sourceFrame)
			self._tick()
			focus["sourceFocusedAfterClose"] = bool(self.sourceFrame.HasFocus())
			focus["wxFindFocusIsSource"] = wx.Window.FindFocus() is self.sourceFrame
		except Exception as exc:
			focus["closeErrorType"] = type(exc).__name__
		self._finish()

	def _destroyWindows(self):
		for attr in ("readerFrame", "sourceFrame"):
			frame = getattr(self, attr, None)
			if frame is not None:
				try:
					frame.Destroy()
				except Exception:
					pass
				setattr(self, attr, None)

	def _finish(self):
		if self._finished:
			return
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		self._destroyWindows()
		try:
			import speech

			speech.cancelSpeech()
		except Exception:
			pass
		self._result["ok"] = "buildErrorType" not in self._result and "errorType" not in self._result
		self._done(self._result)
