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
	InPlaceSettings,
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
		error = info.get("errorId") or _("none")
		reason = info.get("speechReason") or "ok"
		# Translators: Reading diagnostics contain only state/mode identifiers and counts.
		self.diagnostics.SetLabel(
			_(
				"State: {state}\nMode: {mode}\nSpeech: {speech}\nLast error: {error}",
			).format(
				state=state,
				mode=mode,
				speech=reason,
				error=error,
			),
		)

	def refreshDiagnostics(self):
		self._refreshDiagnostics()

	def isValid(self):
		color = self.highlightColorText.GetValue().strip()
		if not shared.isValidColor(color):
			# Translators: Shown when the reading highlight color field is invalid.
			message = _("Reading highlight color must use #RRGGBB format.")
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
					pass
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
