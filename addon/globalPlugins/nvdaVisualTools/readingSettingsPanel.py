# SPDX-License-Identifier: GPL-2.0-or-later
"""Embedded Reading section for the existing Visual Tools settings category (M7-T7)."""

import addonHandler

addonHandler.initTranslation()

import wx  # noqa: E402
from gui import guiHelper  # noqa: E402
from logHandler import log  # noqa: E402

from . import shared  # noqa: E402
from .reading.settings import (  # noqa: E402
	GRANULARITIES,
	MAX_SPEECH_RATE,
	MIN_SPEECH_RATE,
	TICKER_MONITORS,
	TICKER_POSITIONS,
	InPlaceSettings,
	available_font_families,
	load_reading_settings,
	parse_reading_settings,
	save_reading_settings,
)

GRANULARITY_LABELS = {
	"word": pgettext("reading highlight granularity", "Word"),
	"sentence": pgettext("reading highlight granularity", "Sentence"),
	"none": pgettext("reading highlight granularity", "None"),
}
CARET_MODE_KEYS = ("virtual", "follow")
CARET_MODE_LABELS = {
	"virtual": pgettext("reading source caret mode", "Virtual reading"),
	"follow": pgettext("reading source caret mode", "Follow source caret"),
}
TICKER_POSITION_LABELS = {
	"top": pgettext("ticker position", "Top"),
	"bottom": pgettext("ticker position", "Bottom"),
	"center": pgettext("ticker position", "Center"),
}
TICKER_MONITOR_LABELS = {
	"source": pgettext("ticker monitor", "Source monitor"),
	"primary": pgettext("ticker monitor", "Primary monitor"),
}
DIAGNOSTIC_SPEECH_LABELS = {
	"": pgettext("reading diagnostic speech", "None"),
	"ok": pgettext("reading diagnostic speech", "OK"),
	"not_applicable": pgettext("reading diagnostic speech", "Not applicable"),
	"disabled": pgettext("reading diagnostic speech", "Disabled"),
	"mode_off": pgettext("reading diagnostic speech", "Speech mode off"),
	"mode_beeps": pgettext("reading diagnostic speech", "Speech mode beeps"),
	"mode_on_demand": pgettext("reading diagnostic speech", "Speech on demand"),
	"paused": pgettext("reading diagnostic speech", "Speech paused"),
	"silence": pgettext("reading diagnostic speech", "Silent synthesizer"),
	"no_synth": pgettext("reading diagnostic speech", "No synthesizer"),
	"unsupported": pgettext("reading diagnostic speech", "Unsupported speech notifications"),
	"error": pgettext("reading diagnostic speech", "Speech error"),
	"unavailable": pgettext("reading diagnostic speech", "Unavailable"),
}
DIAGNOSTIC_ERROR_LABELS = {
	"": pgettext("reading diagnostic error", "None"),
	"source_changed": pgettext("reading diagnostic error", "Source changed"),
	"source_invalid": pgettext("reading diagnostic error", "Source invalid"),
	"source_error": pgettext("reading diagnostic error", "Source unavailable"),
	"mapping_failed": pgettext("reading diagnostic error", "Position could not be mapped"),
	"stale": pgettext("reading diagnostic error", "Position is stale"),
	"stale_endpoint": pgettext("reading diagnostic error", "Snapshot endpoint is stale"),
	"empty": pgettext("reading diagnostic error", "No readable text"),
	"invalid_snapshot": pgettext("reading diagnostic error", "Invalid snapshot"),
	"no_text": pgettext("reading diagnostic error", "No readable text"),
	"protected": pgettext("reading diagnostic error", "Protected text"),
	"unavailable": pgettext("reading diagnostic error", "Unavailable"),
	"unrenderable": pgettext("reading diagnostic error", "Text cannot be rendered"),
	"speech_unavailable": pgettext("reading diagnostic error", "Speech unavailable"),
	"presenter_error": pgettext("reading diagnostic error", "Presenter unavailable"),
	"window_unavailable": pgettext("reading diagnostic error", "Reader window unavailable"),
	"window_create_failed": pgettext("reading diagnostic error", "Window creation failed"),
	"reader_unavailable": pgettext("reading diagnostic error", "Document Reader unavailable"),
	"invalid_settings": pgettext("reading diagnostic error", "Invalid settings"),
	"layout": pgettext("reading diagnostic error", "Ticker layout unavailable"),
	"visual_unavailable": pgettext("reading diagnostic error", "Visual display unavailable"),
	"update_failed": pgettext("reading diagnostic error", "Visual update failed"),
	"show_failed": pgettext("reading diagnostic error", "Visual show failed"),
	"gdiplus_fault": pgettext("reading diagnostic error", "Graphics fault"),
	"gdiplus_unavailable": pgettext("reading diagnostic error", "Graphics unavailable"),
	"service_shutdown": pgettext("reading diagnostic error", "Renderer stopped"),
	"speech_canceled": pgettext("reading diagnostic error", "Speech canceled"),
	"chunk_too_large": pgettext("reading diagnostic error", "Text chunk is too large"),
	"mode_unavailable": pgettext("reading diagnostic error", "Mode unavailable"),
}


def _fontSelectionIndex(families, currentFont):
	if not families or not isinstance(currentFont, str):
		return 0
	lower = currentFont.casefold()
	for index, family in enumerate(families):
		if isinstance(family, str) and family.casefold() == lower:
			return index
	return 0


class ReadingSettingsSection:
	def __init__(self, parent, sizer, coordinator=None, colorRowFactory=None, outerHelper=None):
		self._parent = parent
		self._coordinator = coordinator
		self._colorRowFactory = colorRowFactory
		self._loaded = load_reading_settings()
		box = wx.StaticBoxSizer(wx.VERTICAL, parent, label=_("Reading"))
		self.boxSizer = box
		boxControl = box.GetStaticBox()
		helper = guiHelper.BoxSizerHelper(boxControl, sizer=box)
		self.followCheck = helper.addItem(
			wx.CheckBox(boxControl, label=_("Follow the reading position with the magnifier")),
		)
		self.followCheck.SetValue(bool(self._loaded.followMagnifier))
		self.caretModeChoice = helper.addLabeledControl(
			_("Source caret mode"),
			wx.Choice,
			choices=[CARET_MODE_LABELS[key] for key in CARET_MODE_KEYS],
		)
		self.caretModeChoice.SetSelection(
			CARET_MODE_KEYS.index(self._loaded.sourceCaretMode)
			if self._loaded.sourceCaretMode in CARET_MODE_KEYS
			else 0,
		)
		self.returnCheck = helper.addItem(
			wx.CheckBox(boxControl, label=_("Return to the reading position when stopping")),
		)
		self.returnCheck.SetValue(bool(self._loaded.returnToSourceOnStop))
		self.maxSnapshotSpin = helper.addLabeledControl(
			_("Maximum snapshot characters"),
			wx.SpinCtrl,
			min=1000,
			max=500000,
			initial=int(self._loaded.maxSnapshotCharacters),
		)
		self.rateSpin = helper.addLabeledControl(
			_("Reading speech rate (percent)"),
			wx.SpinCtrl,
			min=MIN_SPEECH_RATE,
			max=MAX_SPEECH_RATE,
			initial=int(self._loaded.speechRatePercent),
		)
		inPlaceBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Read from Here"))
		inPlaceControl = inPlaceBox.GetStaticBox()
		inPlaceHelper = guiHelper.BoxSizerHelper(inPlaceControl, sizer=inPlaceBox)
		self.granularityChoice = inPlaceHelper.addLabeledControl(
			_("Reading highlight granularity"),
			wx.Choice,
			choices=[GRANULARITY_LABELS[key] for key in GRANULARITIES],
		)
		self.granularityChoice.SetSelection(
			GRANULARITIES.index(self._loaded.inPlace.highlightGranularity)
			if self._loaded.inPlace.highlightGranularity in GRANULARITIES
			else 0,
		)
		if colorRowFactory is not None:
			self.highlightColorText = colorRowFactory(
				inPlaceControl,
				inPlaceHelper,
				_("Reading highlight color (#RRGGBB)"),
				self._loaded.inPlace.highlightColor,
			)
		else:
			self.highlightColorText = inPlaceHelper.addLabeledControl(
				_("Reading highlight color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.inPlace.highlightColor,
			)
		self.highlightWidthSpin = inPlaceHelper.addLabeledControl(
			_("Reading highlight width (px)"),
			wx.SpinCtrl,
			min=1,
			max=20,
			initial=int(self._loaded.inPlace.highlightWidth),
		)
		helper.addItem(inPlaceBox, flag=wx.EXPAND)
		tickerBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Ticker"))
		tickerControl = tickerBox.GetStaticBox()
		tickerHelper = guiHelper.BoxSizerHelper(tickerControl, sizer=tickerBox)
		self.tickerPositionChoice = tickerHelper.addLabeledControl(
			_("Ticker position"),
			wx.Choice,
			choices=[TICKER_POSITION_LABELS[key] for key in TICKER_POSITIONS],
		)
		self.tickerPositionChoice.SetSelection(
			TICKER_POSITIONS.index(self._loaded.ticker.position)
			if self._loaded.ticker.position in TICKER_POSITIONS
			else TICKER_POSITIONS.index("bottom"),
		)
		self.tickerFullscreenCheck = tickerHelper.addItem(
			wx.CheckBox(
				tickerControl,
				label=_("Full-screen Ticker (centered line on a solid background)"),
			),
		)
		self.tickerFullscreenCheck.SetValue(bool(self._loaded.ticker.fullscreen))
		self.tickerMonitorChoice = tickerHelper.addLabeledControl(
			_("Ticker monitor"),
			wx.Choice,
			choices=[TICKER_MONITOR_LABELS[key] for key in TICKER_MONITORS],
		)
		self.tickerMonitorChoice.SetSelection(
			TICKER_MONITORS.index(self._loaded.ticker.monitor)
			if self._loaded.ticker.monitor in TICKER_MONITORS
			else TICKER_MONITORS.index("source"),
		)
		self.tickerWpmSpin = tickerHelper.addLabeledControl(
			_("Ticker speed (words per minute)"),
			wx.SpinCtrl,
			min=20,
			max=1000,
			initial=int(self._loaded.ticker.wordsPerMinute),
		)
		self.tickerIntervalSpin = tickerHelper.addLabeledControl(
			_("Ticker update interval (ms)"),
			wx.SpinCtrl,
			min=20,
			max=60,
			initial=int(self._loaded.ticker.updateIntervalMs),
		)
		fontFamilies = available_font_families(refresh=True)
		if not fontFamilies:
			fontFamilies = ["Segoe UI"]
		currentFont = self._loaded.ticker.fontFamily
		self.tickerFontChoice = tickerHelper.addLabeledControl(
			_("Ticker font"),
			wx.Choice,
			choices=fontFamilies,
		)
		self.tickerFontChoice.SetSelection(
			_fontSelectionIndex(fontFamilies, currentFont),
		)
		self.tickerFontSizeSpin = tickerHelper.addLabeledControl(
			_("Ticker font size (pt)"),
			wx.SpinCtrl,
			min=8,
			max=200,
			initial=int(self._loaded.ticker.fontSizePt),
		)
		if colorRowFactory is not None:
			self.tickerForegroundColorText = colorRowFactory(
				tickerControl,
				tickerHelper,
				_("Ticker foreground color (#RRGGBB)"),
				self._loaded.ticker.foregroundColor,
			)
			self.tickerBackgroundColorText = colorRowFactory(
				tickerControl,
				tickerHelper,
				_("Ticker background color (#RRGGBB)"),
				self._loaded.ticker.backgroundColor,
			)
		else:
			self.tickerForegroundColorText = tickerHelper.addLabeledControl(
				_("Ticker foreground color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.ticker.foregroundColor,
			)
			self.tickerBackgroundColorText = tickerHelper.addLabeledControl(
				_("Ticker background color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.ticker.backgroundColor,
			)
		helper.addItem(tickerBox, flag=wx.EXPAND)
		readerBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Document Reader"))
		readerControl = readerBox.GetStaticBox()
		readerHelper = guiHelper.BoxSizerHelper(readerControl, sizer=readerBox)
		self.readerSpeechCheck = readerHelper.addItem(
			wx.CheckBox(readerControl, label=_("Read Document Reader aloud when speech is available")),
		)
		self.readerSpeechCheck.SetValue(bool(self._loaded.reader.speechEnabled))
		self.readerAutoScrollCheck = readerHelper.addItem(
			wx.CheckBox(readerControl, label=_("Auto-scroll Document Reader during automatic reading")),
		)
		self.readerAutoScrollCheck.SetValue(bool(self._loaded.reader.autoScroll))
		self.readerFullscreenCheck = readerHelper.addItem(
			wx.CheckBox(readerControl, label=_("Full-screen Document Reader")),
		)
		self.readerFullscreenCheck.SetValue(bool(self._loaded.reader.fullscreen))
		readerFontFamilies = list(fontFamilies)
		readerCurrentFont = self._loaded.reader.fontFamily
		self.readerFontChoice = readerHelper.addLabeledControl(
			_("Document Reader font"),
			wx.Choice,
			choices=readerFontFamilies,
		)
		self.readerFontChoice.SetSelection(
			_fontSelectionIndex(readerFontFamilies, readerCurrentFont),
		)
		self.readerFontSizeSpin = readerHelper.addLabeledControl(
			_("Document Reader font size (pt)"),
			wx.SpinCtrl,
			min=8,
			max=200,
			initial=int(self._loaded.reader.fontSizePt),
		)
		if colorRowFactory is not None:
			self.readerForegroundColorText = colorRowFactory(
				readerControl,
				readerHelper,
				_("Document Reader foreground color (#RRGGBB)"),
				self._loaded.reader.foregroundColor,
			)
			self.readerBackgroundColorText = colorRowFactory(
				readerControl,
				readerHelper,
				_("Document Reader background color (#RRGGBB)"),
				self._loaded.reader.backgroundColor,
			)
			self.readerHighlightColorText = colorRowFactory(
				readerControl,
				readerHelper,
				_("Document Reader highlight color (#RRGGBB)"),
				self._loaded.reader.highlightColor,
			)
		else:
			self.readerForegroundColorText = readerHelper.addLabeledControl(
				_("Document Reader foreground color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.reader.foregroundColor,
			)
			self.readerBackgroundColorText = readerHelper.addLabeledControl(
				_("Document Reader background color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.reader.backgroundColor,
			)
			self.readerHighlightColorText = readerHelper.addLabeledControl(
				_("Document Reader highlight color (#RRGGBB)"),
				wx.TextCtrl,
				value=self._loaded.reader.highlightColor,
			)
		helper.addItem(readerBox, flag=wx.EXPAND)
		if outerHelper is not None:
			outerHelper.addItem(box, flag=wx.EXPAND)
		else:
			sizer.Add(box, flag=wx.EXPAND | wx.ALL, border=4)
		self.diagnostics = helper.addItem(wx.StaticText(boxControl, label=""))
		self.diagnostics.SetName(_("Reading diagnostics"))
		self._refreshDiagnostics()

	def _refreshDiagnostics(self):
		controller = getattr(self._coordinator, "reading", None)
		if controller is None:
			self.diagnostics.SetLabel(_("Reading is not available."))
			return
		try:
			info = controller.diagnostics()
		except Exception:
			self.diagnostics.SetLabel(_("Reading diagnostics are unavailable."))
			return
		stateLabels = {
			"stopped": _("Stopped"),
			"starting": _("Starting"),
			"playing": _("Playing"),
			"paused": _("Paused"),
			"switching": _("Switching"),
			"suspended": _("Suspended"),
		}
		modeLabels = {
			None: _("None"),
			"inPlace": pgettext("reading mode", "Read from Here"),
			"ticker": pgettext("reading mode", "Ticker"),
			"reader": pgettext("reading mode", "Document Reader"),
		}
		state = stateLabels.get(info.get("state"), _("Unknown"))
		mode = modeLabels.get(info.get("mode"), _("Unknown"))
		errorId = info.get("errorId")
		if not isinstance(errorId, str):
			errorId = ""
		speechReason = info.get("speechReason")
		if not isinstance(speechReason, str):
			speechReason = ""
		error = DIAGNOSTIC_ERROR_LABELS.get(errorId, _("Unknown"))
		speech = DIAGNOSTIC_SPEECH_LABELS.get(speechReason, _("Unknown"))
		# Translators: Localized reading state/mode/speech/error labels and counts only.
		self.diagnostics.SetLabel(
			_(
				"State: {state}\nMode: {mode}\nSpeech: {speech}\nLast error: {error}",
			).format(
				state=state,
				mode=mode,
				speech=speech,
				error=error,
			),
		)

	def refreshDiagnostics(self):
		self._refreshDiagnostics()

	def isValid(self):
		color = self.highlightColorText.GetValue().strip()
		message = None
		if not shared.isValidColor(color):
			# Translators: Shown when the reading highlight color field is invalid.
			message = _("Reading highlight color must use #RRGGBB format.")
		elif not shared.isValidColor(self.tickerForegroundColorText.GetValue().strip()) or not shared.isValidColor(
			self.tickerBackgroundColorText.GetValue().strip(),
		):
			# Translators: Shown when a ticker color field is invalid.
			message = _("Ticker colors must use #RRGGBB format.")
		elif (
			not shared.isValidColor(self.readerForegroundColorText.GetValue().strip())
			or not shared.isValidColor(self.readerBackgroundColorText.GetValue().strip())
			or not shared.isValidColor(self.readerHighlightColorText.GetValue().strip())
		):
			# Translators: Shown when a Document Reader color field is invalid.
			message = _("Document Reader colors must use #RRGGBB format.")
		if message is not None:
			try:
				import gui
				import wx

				gui.messageBox(
					message,
					# Translators: Title of the invalid reading color message.
					_("Invalid color"),
					wx.OK | wx.ICON_ERROR,
					self._parent,
				)
			except Exception:
				try:
					import ui

					ui.message(message)
				except Exception:
					log.debugWarning(
						"Visual Tools: could not announce the invalid reading color",
						exc_info=True,
					)
			return False
		return True

	def _buildSettings(self):
		base = self._loaded
		inPlace = InPlaceSettings(
			highlightGranularity=GRANULARITIES[max(0, self.granularityChoice.GetSelection())],
			highlightColor=self.highlightColorText.GetValue().strip().upper(),
			highlightWidth=int(self.highlightWidthSpin.GetValue()),
		)
		raw = base.to_config_dict()
		fontSelection = self.tickerFontChoice.GetSelection()
		fontFamily = (
			self.tickerFontChoice.GetString(fontSelection)
			if fontSelection != wx.NOT_FOUND
			else base.ticker.fontFamily
		)
		ticker = {
			"position": TICKER_POSITIONS[max(0, self.tickerPositionChoice.GetSelection())],
			"monitor": TICKER_MONITORS[max(0, self.tickerMonitorChoice.GetSelection())],
			"fullscreen": bool(self.tickerFullscreenCheck.GetValue()),
			"wordsPerMinute": int(self.tickerWpmSpin.GetValue()),
			"updateIntervalMs": int(self.tickerIntervalSpin.GetValue()),
			"fontFamily": fontFamily,
			"fontSizePt": int(self.tickerFontSizeSpin.GetValue()),
			"foregroundColor": self.tickerForegroundColorText.GetValue().strip().upper(),
			"backgroundColor": self.tickerBackgroundColorText.GetValue().strip().upper(),
		}
		readerFontSelection = self.readerFontChoice.GetSelection()
		readerFontFamily = (
			self.readerFontChoice.GetString(readerFontSelection)
			if readerFontSelection != wx.NOT_FOUND
			else base.reader.fontFamily
		)
		reader = {
			"speechEnabled": bool(self.readerSpeechCheck.GetValue()),
			"autoScroll": bool(self.readerAutoScrollCheck.GetValue()),
			"fullscreen": bool(self.readerFullscreenCheck.GetValue()),
			"fontFamily": readerFontFamily,
			"fontSizePt": int(self.readerFontSizeSpin.GetValue()),
			"foregroundColor": self.readerForegroundColorText.GetValue().strip().upper(),
			"backgroundColor": self.readerBackgroundColorText.GetValue().strip().upper(),
			"highlightColor": self.readerHighlightColorText.GetValue().strip().upper(),
		}
		raw.update(
			{
				"followMagnifier": bool(self.followCheck.GetValue()),
				"sourceCaretMode": CARET_MODE_KEYS[max(0, self.caretModeChoice.GetSelection())],
				"returnToSourceOnStop": bool(self.returnCheck.GetValue()),
				"maxSnapshotCharacters": int(self.maxSnapshotSpin.GetValue()),
				"speechRatePercent": int(self.rateSpin.GetValue()),
				"inPlace": {
					"highlightGranularity": inPlace.highlightGranularity,
					"highlightColor": inPlace.highlightColor,
					"highlightWidth": inPlace.highlightWidth,
				},
				"ticker": ticker,
				"reader": reader,
			},
		)
		settings, errors = parse_reading_settings(raw)
		if errors:
			log.debugWarning("Visual Tools: reading panel produced invalid values; defaults used")
		return settings

	def onSave(self):
		settings = self._buildSettings()
		if not save_reading_settings(settings):
			log.warning("Visual Tools: could not write reading settings")
			return False
		coordinator = self._coordinator
		if coordinator is not None:
			controller = getattr(coordinator, "reading", None)
			if controller is not None:
				try:
					controller.update_settings(settings)
				except Exception:
					log.debugWarning("Visual Tools: could not apply reading settings live", exc_info=True)
		return True

	def onDiscard(self):
		return None
