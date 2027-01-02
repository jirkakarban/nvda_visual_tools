# SPDX-License-Identifier: GPL-2.0-or-later
"""Settings panels for the add-on (DESIGN.md 9.1).

The magnifier, reading, and outline highlighting settings live in a dedicated "Visual Tools"
category; the highlighter section embeds into that panel and keeps the storage location
(``vision/nvdaVisualToolsHighlighter``) unchanged for configuration compatibility. The panel
returned by the provider's `getSettingsPanelClass()` remains as a redirect stub under
Settings → Vision so the old location stays discoverable.
"""

import wx

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
import controlTypes  # noqa: E402
import gui  # noqa: E402
import ui  # noqa: E402
from gui import guiHelper  # noqa: E402
from gui.settingsDialogs import SettingsPanel  # noqa: E402
from logHandler import log  # noqa: E402

from . import objectTypes, readingSettingsPanel, shared  # noqa: E402

FILTER_KEYS = ("normal", "grayscale", "inverted")
FILTER_LABELS = {
	"normal": pgettext("color filter", "Normal"),
	"grayscale": pgettext("color filter", "Grayscale"),
	"inverted": pgettext("color filter", "Inverted"),
}
MODE_KEYS = ("center", "relative")
MODE_LABELS = {
	"center": pgettext("tracking mode", "Center"),
	"relative": pgettext("tracking mode", "Relative"),
}
STYLE_KEYS = ("solid", "dash", "dot", "dash-dot", "dash-dot-dot")
STYLE_LABELS = {
	"solid": pgettext("outline style", "Solid"),
	"dash": pgettext("outline style", "Dash"),
	"dot": pgettext("outline style", "Dot"),
	"dash-dot": pgettext("outline style", "Dash-dot"),
	"dash-dot-dot": pgettext("outline style", "Dash-dot-dot"),
}
TARGET_KEYS = ("",) + objectTypes.CONTEXTS
TARGET_LABELS = {
	"": pgettext("highlight target", "Any"),
	"focus": pgettext("highlight target", "System focus"),
	"navigator": pgettext("highlight target", "Navigator object"),
	"review": pgettext("highlight target", "Review cursor"),
	"browse": pgettext("highlight target", "Browse mode"),
	"math": pgettext("highlight target", "Math"),
}
#: Per-target highlighter switches in panel order: (checkbox attribute, config key, label).
HIGHLIGHTER_TARGET_OPTIONS = (
	(
		"highlightFocusCheck",
		"highlightFocus",
		# Translators: Checkbox to enable the outline for the system focus.
		_("Highlight &system focus"),
	),
	(
		"highlightNavigatorCheck",
		"highlightNavigator",
		# Translators: Checkbox to enable the outline for the navigator object.
		_("Highlight &navigator object"),
	),
	(
		"highlightBrowseModeCheck",
		"highlightBrowseMode",
		# Translators: Checkbox to enable the outline for the browse mode cursor
		# (math navigation is drawn as browse mode too).
		_("Highlight &browse mode cursor"),
	),
	(
		"highlightReviewCheck",
		"highlightReview",
		# Translators: Checkbox to enable the outline for the review cursor.
		_("Highlight &review cursor"),
	),
)


def _toWxColor(value):
	try:
		return wx.Colour(int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16))
	except Exception:
		return wx.Colour(255, 0, 0)


def _toHexColor(color):
	return "#%02X%02X%02X" % (color.Red(), color.Green(), color.Blue())


def _showColorDialog(parent, textCtrl):
	data = wx.ColourData()
	data.SetChooseFull(True)
	data.SetColour(_toWxColor(textCtrl.GetValue()))
	dialog = wx.ColourDialog(parent, data)
	try:
		if dialog.ShowModal() == wx.ID_OK:
			textCtrl.SetValue(_toHexColor(dialog.GetColourData().GetColour()))
	finally:
		dialog.Destroy()


def _addColorRow(parent, helper, label, value):
	"""Add an accessible labeled color field with a live swatch and color picker."""
	textCtrl = helper.addLabeledControl(label, wx.TextCtrl, value=value)
	swatch = wx.Panel(parent, size=(24, 24), style=wx.BORDER_SIMPLE)
	# Translators: Accessible name of the color preview swatch next to a color field.
	# SetLabel (not SetName) updates the native window text that MSAA/NVDA exposes.
	swatch.SetLabel(_("Selected color"))
	warning = wx.StaticText(parent, label="")
	warningShown = [False]

	def updateSwatch(event=None):
		value = textCtrl.GetValue()
		if shared.isValidColor(value):
			swatch.SetBackgroundColour(_toWxColor(value))
		else:
			swatch.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE))
		swatch.Refresh()
		showWarning = shared.isValidColor(value) and value.upper() == objectTypes.COLOR_KEY_COLOR
		if showWarning != warningShown[0]:
			warningShown[0] = showWarning
			warning.SetLabel(
				# Translators: Warning shown when an outline color equals the reserved transparency key.
				_(
					"Pure magenta #FF00FF is reserved for transparency. Outlines using it are "
					"drawn slightly shifted.",
				)
				if showWarning
				else "",
			)
			try:
				top = parent.GetTopLevelParent() if hasattr(parent, "GetTopLevelParent") else parent
				if hasattr(top, "Layout"):
					top.Layout()
			except Exception:
				log.debugWarning("Visual Tools: could not relayout color warning", exc_info=True)

	button = wx.Button(parent, label=_("Choose…"))
	textCtrl.Bind(wx.EVT_TEXT, updateSwatch)
	button.Bind(wx.EVT_BUTTON, lambda event: _showColorDialog(parent, textCtrl))
	row = wx.BoxSizer(wx.HORIZONTAL)
	row.Add(swatch, flag=wx.ALIGN_CENTER_VERTICAL)
	row.AddSpacer(guiHelper.SPACE_BETWEEN_ASSOCIATED_CONTROL_HORIZONTAL)
	row.Add(button, flag=wx.ALIGN_CENTER_VERTICAL)
	helper.addItem(row, flag=wx.EXPAND)
	helper.addItem(warning, flag=wx.EXPAND)
	updateSwatch()
	return textCtrl


def _confirmBuiltInTakeover(parent, feature):
	"""Ask before enabling an add-on feature that turns off NVDA's built-in counterpart.

	Returns True only when the user explicitly confirms. A failed dialog fails closed so
	the built-in feature is never suppressed without the user's consent.
	"""
	if feature == "magnifier":
		# Translators: Title of the confirmation shown when NVDA's built-in magnifier is active.
		title = _("Built-in magnifier is active")
		# Translators: Confirmation shown when enabling the add-on magnifier while NVDA's
		# built-in magnifier is active and will be turned off for the session.
		message = _(
			"NVDA's built-in magnifier is active. Enabling the Visual Tools magnifier will turn off "
			"the built-in magnifier for this session. It will be restored when you disable the "
			"Visual Tools magnifier or exit NVDA.\n\n"
			"Do you want to continue?",
		)
	else:
		# Translators: Title of the confirmation shown when NVDA's built-in Visual Highlight is active.
		title = _("Built-in Visual Highlight is active")
		# Translators: Confirmation shown when enabling the add-on highlighter while NVDA's
		# built-in Visual Highlight is active and will be turned off for the session.
		message = _(
			"NVDA's built-in Visual Highlight is active. Enabling the Visual Tools highlighter will "
			"turn off the built-in Visual Highlight for this session. It will be restored when you "
			"disable the Visual Tools highlighter or exit NVDA.\n\n"
			"Do you want to continue?",
		)
	try:
		result = gui.messageBox(message, title, wx.YES_NO | wx.ICON_WARNING, parent)
	except Exception:
		log.error("Visual Tools: could not show built-in feature confirmation", exc_info=True)
		return False
	return result == wx.YES


class VisualToolsSettingsPanel(SettingsPanel):
	title = _("Visual Tools")
	# Translators: Description shown in NVDA Settings for the Visual Tools category.
	panelDescription = _("Magnifier, reading, and outline highlighting settings for the Visual Tools add-on")

	def makeSettings(self, sizer):
		self._coordinator = shared.getCoordinator()
		settings = self._coordinator.settings if self._coordinator else None
		self._enabledInitially = bool(settings and settings.enabled)
		sHelper = guiHelper.BoxSizerHelper(self, sizer=sizer)

		magnifierBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Magnifier"))
		magnifierBoxControl = magnifierBox.GetStaticBox()
		magnifierHelper = guiHelper.BoxSizerHelper(magnifierBoxControl, sizer=magnifierBox)
		self.enabledCheck = magnifierHelper.addItem(
			wx.CheckBox(magnifierBoxControl, label=_("&Enable Visual Tools magnifier")),
		)
		self.enabledCheck.SetValue(self._enabledInitially)
		self.enabledCheck.Bind(wx.EVT_CHECKBOX, self._onEnableChanged)
		self.zoomSpin = magnifierHelper.addLabeledControl(
			_("Zoom level (percent)"),
			wx.SpinCtrl,
			min=100,
			max=5000,
			initial=settings.zoomLevel if settings else 200,
		)
		self.stepSpin = magnifierHelper.addLabeledControl(
			_("Zoom step (percent)"),
			wx.SpinCtrl,
			min=10,
			max=100,
			initial=settings.zoomStep if settings else 50,
		)
		self.filterChoice = magnifierHelper.addLabeledControl(
			_("Color filter"),
			wx.Choice,
			choices=[FILTER_LABELS[key] for key in FILTER_KEYS],
		)
		self.filterChoice.SetSelection(
			FILTER_KEYS.index(settings.colorFilter) if settings and settings.colorFilter in FILTER_KEYS else 0,
		)
		self.panSpin = magnifierHelper.addLabeledControl(
			_("Pan step (percent)"),
			wx.SpinCtrl,
			min=1,
			max=100,
			initial=settings.panStepPercent if settings else 10,
		)
		sHelper.addItem(magnifierBox, flag=wx.EXPAND)

		trackingBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Tracking"))
		trackingBoxControl = trackingBox.GetStaticBox()
		trackingHelper = guiHelper.BoxSizerHelper(trackingBoxControl, sizer=trackingBox)
		self.followMouseCheck = trackingHelper.addItem(
			wx.CheckBox(trackingBoxControl, label=_("Follow mouse")),
		)
		self.followFocusCheck = trackingHelper.addItem(
			wx.CheckBox(trackingBoxControl, label=_("Follow system focus and caret")),
		)
		self.followReviewCheck = trackingHelper.addItem(
			wx.CheckBox(trackingBoxControl, label=_("Follow review cursor")),
		)
		self.followNavigatorCheck = trackingHelper.addItem(
			wx.CheckBox(trackingBoxControl, label=_("Follow navigator object")),
		)
		self.preferCaretCheck = trackingHelper.addItem(
			wx.CheckBox(trackingBoxControl, label=_("Prefer the caret over the focus rectangle")),
		)
		self.followMouseCheck.SetValue(bool(settings and settings.followMouse))
		self.followFocusCheck.SetValue(bool(settings and settings.followFocus))
		self.followReviewCheck.SetValue(bool(settings and settings.followReview))
		self.followNavigatorCheck.SetValue(bool(settings and settings.followNavigator))
		self.preferCaretCheck.SetValue(bool(settings and settings.preferCaret))
		self.modeRadio = trackingHelper.addItem(
			wx.RadioBox(
				trackingBoxControl,
				label=_("Tracking mode"),
				choices=[MODE_LABELS[key] for key in MODE_KEYS],
				majorDimension=1,
			),
		)
		self.modeRadio.SetSelection(
			MODE_KEYS.index(settings.trackingMode) if settings and settings.trackingMode in MODE_KEYS else 0,
		)
		sHelper.addItem(trackingBox, flag=wx.EXPAND)

		advancedBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Advanced"))
		advancedBoxControl = advancedBox.GetStaticBox()
		advancedHelper = guiHelper.BoxSizerHelper(advancedBoxControl, sizer=advancedBox)
		self.intervalSpin = advancedHelper.addLabeledControl(
			_("Update interval (ms)"),
			wx.SpinCtrl,
			min=10,
			max=1000,
			initial=settings.updateIntervalMs if settings else 30,
		)
		self.overviewSpin = advancedHelper.addLabeledControl(
			_("Overview idle time (ms)"),
			wx.SpinCtrl,
			min=1000,
			max=60000,
			initial=settings.overviewIdleMs if settings else 5000,
		)
		self.announceCheck = advancedHelper.addItem(
			wx.CheckBox(advancedBoxControl, label=_("Announce tracking failures")),
		)
		self.announceCheck.SetValue(bool(settings and settings.announceTrackingFailure))
		sHelper.addItem(advancedBox, flag=wx.EXPAND)

		self.restoreButton = sHelper.addItem(
			wx.Button(self, label=_("Restore built-in magnifier and highlight")),
		)
		self.restoreButton.Bind(wx.EVT_BUTTON, self._onRestore)

		self.highlighterSection = HighlighterSettingsSection(
			self,
			sizer,
			coordinator=self._coordinator,
			colorRowFactory=_addColorRow,
			outerHelper=sHelper,
		)

		self.readingSection = readingSettingsPanel.ReadingSettingsSection(
			self,
			sizer,
			coordinator=self._coordinator,
			colorRowFactory=_addColorRow,
			outerHelper=sHelper,
		)
		# Translators: Full-screen limitation of the Visual Tools magnifier.
		limitation = sHelper.addItem(
			wx.StaticText(
				self,
				label=_("Only the full-screen magnifier view is available in Visual Tools."),
			),
		)
		limitation.Wrap(self.GetClientSize().width or 500)

		self.diagnostics = sHelper.addItem(wx.StaticText(self, label=""))
		self.diagnostics.SetName(_("Diagnostics"))
		self._refreshDiagnostics()

	def _onEnableChanged(self, event):
		if not self._coordinator:
			return
		enabled = self.enabledCheck.GetValue()
		if enabled and not self._coordinator.magnifier.isActive:
			try:
				builtInActive = bool(self._coordinator.isBuiltInMagnifierActive())
			except Exception:
				log.debugWarning("Visual Tools: could not read built-in magnifier state", exc_info=True)
				# Fail closed: ask before suppressing when the built-in state is unknown.
				builtInActive = True
			if builtInActive and not _confirmBuiltInTakeover(self, "magnifier"):
				# Declined: keep NVDA's built-in magnifier running and revert the checkbox.
				self.enabledCheck.SetValue(False)
				self._refreshDiagnostics()
				return
		try:
			self._coordinator.setMagnifierEnabled(enabled)
		except Exception:
			log.error("Visual Tools: magnifier enable toggle failed", exc_info=True)
			ui.message(_("The magnifier settings could not be applied."))
		self._refreshDiagnostics()

	def onDiscard(self):
		# The checkbox takes effect immediately; Cancel restores the state at dialog open.
		initial = getattr(self, "_enabledInitially", None)
		if not self._coordinator or initial is None:
			return
		try:
			if bool(self._coordinator.settings.enabled) != initial:
				self._coordinator.setMagnifierEnabled(initial)
		except Exception:
			log.error("Visual Tools: could not restore magnifier state on cancel", exc_info=True)

	def _onRestore(self, event):
		if not self._coordinator:
			return
		try:
			self._coordinator.restoreBuiltInFeatures()
		except Exception:
			log.error("Visual Tools: restore built-in features failed", exc_info=True)
			ui.message(_("The magnifier settings could not be applied."))
		self._enabledInitially = False
		self.enabledCheck.SetValue(False)
		highlighter = getattr(self, "highlighterSection", None)
		if highlighter is not None:
			highlighter.syncAfterRestore()
		self._refreshDiagnostics()

	def _conflictStatusLabel(self):
		try:
			status = self._coordinator.magnifier.conflictStatus()
		except Exception:
			status = "unknown"
		return {
			"none": _("None"),
			"window": _("Windows Magnifier detected"),
			"unknown": _("Could not determine"),
		}.get(status, _("Could not determine"))

	def _refreshDiagnostics(self):
		section = getattr(self, "readingSection", None)
		if section is not None:
			try:
				section.refreshDiagnostics()
			except Exception:
				log.debugWarning("Visual Tools: could not refresh reading diagnostics", exc_info=True)
		if not self._coordinator:
			self.diagnostics.SetLabel(_("Add-on is not initialized."))
			return
		active = self._coordinator.magnifier.isActive
		lastError = self._coordinator.settings.lastError
		self.diagnostics.SetLabel(
			# Translators: Magnifier diagnostics; {active}, {error} and {conflict} are status values.
			_("Active: {active}\nLast error: {error}\nConflict check: {conflict}").format(
				active=_("yes") if active else _("no"),
				error=lastError or _("none"),
				conflict=self._conflictStatusLabel(),
			),
		)

	def isValid(self):
		for name in ("readingSection", "highlighterSection"):
			section = getattr(self, name, None)
			if section is not None and not section.isValid():
				return False
		return True

	def onSave(self):
		section = getattr(self, "readingSection", None)
		if section is not None:
			try:
				saved = section.onSave()
			except Exception:
				log.error("Visual Tools: could not save reading settings", exc_info=True)
				saved = False
			if saved is False:
				# Translators: Announced when reading preferences could not be saved/applied.
				ui.message(_("The reading settings could not be applied."))
				return
		highlighter = getattr(self, "highlighterSection", None)
		if highlighter is not None:
			try:
				saved = highlighter.onSave()
			except Exception:
				log.error("Visual Tools: could not save highlighter settings", exc_info=True)
				saved = False
			if saved is False:
				# Translators: Announced when the highlighter settings could not be saved/applied.
				ui.message(_("The highlighter settings could not be applied."))
				return
		if not self._coordinator:
			return
		settings = self._coordinator.settings
		# Apply a pending checkbox change before saving the remaining options. If the checkbox
		# is still checked but the magnifier is inactive (for example after a start failure or
		# automatic stop), OK/Apply retries starting it.
		requestedEnabled = self.enabledCheck.GetValue()
		if requestedEnabled != bool(settings.enabled) or (
			requestedEnabled and not self._coordinator.magnifier.isActive
		):
			try:
				self._coordinator.setMagnifierEnabled(requestedEnabled)
			except Exception:
				log.error("Visual Tools: could not apply magnifier enable state", exc_info=True)
				ui.message(_("The magnifier settings could not be applied."))
		settings.zoomLevel = self.zoomSpin.GetValue()
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "zoomStep"),
			self.stepSpin.GetValue(),
		)
		settings.colorFilter = FILTER_KEYS[self.filterChoice.GetSelection()]
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "panStepPercent"),
			self.panSpin.GetValue(),
		)
		settings.followMouse = self.followMouseCheck.GetValue()
		settings.followFocus = self.followFocusCheck.GetValue()
		settings.followReview = self.followReviewCheck.GetValue()
		settings.followNavigator = self.followNavigatorCheck.GetValue()
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "preferCaret"),
			self.preferCaretCheck.GetValue(),
		)
		settings.trackingMode = MODE_KEYS[self.modeRadio.GetSelection()]
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "updateIntervalMs"),
			self.intervalSpin.GetValue(),
		)
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "overviewIdleMs"),
			self.overviewSpin.GetValue(),
		)
		# The conflict check always uses the Windows Magnifier window scan (the legacy
		# transform probe could not work without disturbing the shared magnification
		# session), so there is no conflict-check row to save anymore.
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "announceTrackingFailure"),
			self.announceCheck.GetValue(),
		)
		try:
			config.conf.save()
		except Exception:
			log.error("Visual Tools: could not save magnifier settings", exc_info=True)
			ui.message(_("The magnifier settings could not be applied."))
		try:
			self._coordinator.magnifier.applySettings()
		except Exception:
			log.error("Visual Tools: could not apply magnifier settings", exc_info=True)
			ui.message(_("The magnifier settings could not be applied."))
		self._refreshDiagnostics()


class _VisionHandlerProviderControl:
	"""Minimal VisionProviderStateControl (vision/providerBase.py) backed by NVDA's public
	vision.handler API.

	The embedded highlighter section is not opened from the Vision settings dialog, so nobody
	hands it a GUI provider control; this adapter provides the same contract over
	`vision.handler.getProviderInfo/getProviderInstance/initializeProvider/terminateProvider`.
	Every method fails closed (None/False) when the vision handler or the provider registration
	is unavailable, matching how the section treats an unreachable coordinator.
	"""

	PROVIDER_ID = "nvdaVisualToolsHighlighter"

	def getProviderInfo(self):
		import vision  # noqa: E402

		return vision.handler.getProviderInfo(self.PROVIDER_ID)

	def getProviderInstance(self):
		try:
			import vision  # noqa: E402

			return vision.handler.getProviderInstance(self.getProviderInfo())
		except Exception:
			# Not initialized, provider unregistered, or vision unavailable: treat as stopped.
			log.debugWarning("Visual Tools: highlighter provider instance unavailable", exc_info=True)
			return None

	def startProvider(self, shouldPromptOnError=False):
		try:
			import vision  # noqa: E402

			vision.handler.initializeProvider(self.getProviderInfo())
			return True
		except Exception:
			log.error("Visual Tools: could not start highlighter provider from settings", exc_info=True)
			return False

	def terminateProvider(self, shouldPromptOnError=False):
		try:
			import vision  # noqa: E402

			vision.handler.terminateProvider(self.getProviderInfo())
			return True
		except Exception:
			log.error("Visual Tools: could not terminate highlighter provider from settings", exc_info=True)
			return False


class HighlighterSettingsSection:
	"""Outline highlighting settings embedded in the main Visual Tools settings panel.

	Reads and writes the same `vision/nvdaVisualToolsHighlighter` config keys the standalone
	panel used, so existing configurations (and per-profile overrides) keep working unchanged
	after moving the UI here.
	"""

	def __init__(
		self,
		parent,
		sizer,
		coordinator=None,
		providerControl=None,
		colorRowFactory=None,
		outerHelper=None,
	):
		self._parent = parent
		self._coordinator = coordinator
		self._providerControl = providerControl or _VisionHandlerProviderControl()
		self._colorRowFactory = colorRowFactory or _addColorRow
		self._rules = []
		self._ruleButtons = []
		self._rulesLoadFailed = False
		self._enabledInitially = False
		self._builtInSuppressionConfirmed = False
		self._build(sizer, outerHelper)

	def _build(self, sizer, outerHelper):
		parent = self._parent
		box = wx.StaticBoxSizer(wx.VERTICAL, parent, label=_("Outline Highlighting"))
		self.boxSizer = box
		boxControl = box.GetStaticBox()
		helper = guiHelper.BoxSizerHelper(boxControl, sizer=box)
		self.enabledCheck = helper.addItem(
			wx.CheckBox(boxControl, label=_("&Enable outline highlighting")),
		)
		self.enabledCheck.SetValue(self._providerControl.getProviderInstance() is not None)
		self._enabledInitially = bool(self.enabledCheck.GetValue())
		self.enabledCheck.Bind(wx.EVT_CHECKBOX, self._onEnabledToggled)

		base = ("vision", "nvdaVisualToolsHighlighter")
		# Translators: Label of the group box with checkboxes that enable or disable each
		# highlight target (system focus, navigator object, browse mode cursor, review cursor).
		targetsBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Highlighted targets"))
		targetsBoxControl = targetsBox.GetStaticBox()
		targetsHelper = guiHelper.BoxSizerHelper(targetsBoxControl, sizer=targetsBox)
		for attribute, key, label in HIGHLIGHTER_TARGET_OPTIONS:
			check = targetsHelper.addItem(wx.CheckBox(targetsBoxControl, label=label))
			check.SetValue(shared.toBool(shared.readValue(base + (key,), True), True))
			setattr(self, attribute, check)
		helper.addItem(targetsBox, flag=wx.EXPAND)
		styleBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Default outline"))
		styleBoxControl = styleBox.GetStaticBox()
		styleHelper = guiHelper.BoxSizerHelper(styleBoxControl, sizer=styleBox)
		self.colorText = self._colorRowFactory(
			styleBoxControl,
			styleHelper,
			_("Color (#RRGGBB)"),
			str(shared.readValue(base + ("defaultColor",), "#FF0000")),
		)
		self.widthSpin = styleHelper.addLabeledControl(
			_("Width (px)"),
			wx.SpinCtrl,
			min=1,
			max=20,
			initial=shared.toInt(shared.readValue(base + ("defaultWidth",), 3), 3, 1, 20),
		)
		self.styleChoice = styleHelper.addLabeledControl(
			pgettext("outline style", "Style"),
			wx.Choice,
			choices=[STYLE_LABELS[key] for key in STYLE_KEYS],
		)
		defaultStyle = shared.readValue(base + ("defaultStyle",), "solid")
		self.styleChoice.SetSelection(
			STYLE_KEYS.index(defaultStyle) if defaultStyle in STYLE_KEYS else 0,
		)
		self.marginSpin = styleHelper.addLabeledControl(
			pgettext("outline style", "Margin (px)"),
			wx.SpinCtrl,
			min=0,
			max=20,
			initial=shared.toInt(shared.readValue(base + ("defaultMargin",), 5), 5, 0, 20),
		)
		helper.addItem(styleBox, flag=wx.EXPAND)

		behaviorBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Behavior"))
		behaviorBoxControl = behaviorBox.GetStaticBox()
		behaviorHelper = guiHelper.BoxSizerHelper(behaviorBoxControl, sizer=behaviorBox)
		# Translators: Hides the extra browse/review caret outline inside editable fields.
		self.suppressCaretCheck = behaviorHelper.addItem(
			wx.CheckBox(
				behaviorBoxControl,
				label=_("Hide extra caret outline in editable fields"),
			),
		)
		self.suppressCaretCheck.SetValue(
			shared.toBool(
				shared.readValue(base + ("suppressCaretOutlineInEditableFields",), True),
				True,
			),
		)
		helper.addItem(behaviorBox, flag=wx.EXPAND)

		rulesBox = wx.StaticBoxSizer(wx.VERTICAL, boxControl, label=_("Rules"))
		rulesBoxControl = rulesBox.GetStaticBox()
		self.ruleList = wx.ListBox(rulesBoxControl, style=wx.LB_SINGLE)
		self.ruleList.SetName(_("Outline rules"))
		rulesBox.Add(self.ruleList, proportion=1, flag=wx.EXPAND | wx.ALL, border=3)
		buttons = wx.BoxSizer(wx.HORIZONTAL)
		for label, handler in (
			(_("&Add"), self._onAddRule),
			(_("&Edit"), self._onEditRule),
			(_("&Remove"), self._onRemoveRule),
		):
			button = wx.Button(rulesBoxControl, label=label)
			button.Bind(wx.EVT_BUTTON, handler)
			buttons.Add(button, flag=wx.RIGHT, border=4)
			self._ruleButtons.append(button)
		rulesBox.Add(buttons, flag=wx.ALL, border=3)
		helper.addItem(rulesBox, proportion=1, flag=wx.EXPAND)

		if outerHelper is not None:
			outerHelper.addItem(box, flag=wx.EXPAND)
		else:
			sizer.Add(box, flag=wx.EXPAND | wx.ALL, border=4)

		self._loadRules()
		if self._rulesLoadFailed:
			# Never present an empty rule list as editable when loading failed: saving the
			# dialog would otherwise overwrite the user's existing rules with an empty set.
			self.ruleList.Disable()
			for button in self._ruleButtons:
				button.Disable()

	def _onEnabledToggled(self, event):
		"""Confirm the takeover before the add-on highlighter suppresses NVDA's built-in one.

		The checkbox state is applied on OK/Apply; this only asks in advance and reverts the
		checkbox when the user declines. No prompt is shown when the state matches the state
		the dialog opened with (the built-in is already suppressed in that case).
		"""
		if not self.enabledCheck.GetValue() or self._enabledInitially or self._builtInSuppressionConfirmed:
			return
		if not self._coordinator:
			# Without a coordinator nothing can be applied or suppressed on OK/Apply
			# (_applyEnabledState is a no-op), so there is no takeover to confirm.
			return
		try:
			builtInActive = bool(self._coordinator.isBuiltInHighlighterActive())
		except Exception:
			log.debugWarning("Visual Tools: could not read built-in highlighter state", exc_info=True)
			# Fail closed: ask before suppressing when the built-in state is unknown.
			builtInActive = True
		if not builtInActive:
			return
		if _confirmBuiltInTakeover(self._parent, "highlighter"):
			self._builtInSuppressionConfirmed = True
		else:
			self.enabledCheck.SetValue(False)

	def _loadRules(self):
		self._rulesLoadFailed = False
		rules = []
		try:
			try:
				sectionNode = config.conf["vision"]["nvdaVisualToolsHighlighter"]
			except KeyError:
				sectionNode = None
			raw = sectionNode.get("rules", {}) if sectionNode is not None else {}
			if not hasattr(raw, "items") and not hasattr(raw, "keys"):
				raise ValueError("rules section is not a mapping")
			if hasattr(raw, "items"):
				items = iter(raw.items())
			else:
				items = ((key, raw[key]) for key in raw.keys())
			validRoles = set(controlTypes.Role.__members__)
			for index, (_name, section) in enumerate(items, 1):
				if index > objectTypes.MAX_RULES:
					raise ValueError("too many outline rules")
				rawRule = section.dict() if hasattr(section, "dict") else dict(section)
				parsed, error = objectTypes.parseRule(rawRule, validRoles)
				if error or parsed is None:
					raise ValueError(error or "invalid outline rule")
				rules.append(
					{
						"priority": parsed.priority,
						"context": parsed.context,
						"role": parsed.role,
						"appName": parsed.appName,
						"windowClassName": parsed.windowClassName,
						"color": parsed.style.color,
						"width": parsed.style.width,
						"style": parsed.style.style,
						"margin": parsed.style.margin,
						"enabled": parsed.enabled,
					},
				)
		except Exception:
			self._rulesLoadFailed = True
			rules = []
			log.warning(
				"Visual Tools: could not load outline rules; rule editing disabled",
				exc_info=True,
			)
		self._rules = rules
		self._refreshRuleList()

	def _ruleRoleLabel(self, roleName):
		roleName = str(roleName or "").strip().upper()
		if not roleName:
			return pgettext("outline rule", "Any")
		try:
			return controlTypes.Role[roleName].displayString
		except Exception:
			return roleName

	def _refreshRuleList(self):
		self.ruleList.Clear()
		for rule in self._rules:
			context = str(rule.get("context", "") or "")
			target = TARGET_LABELS.get(context, TARGET_LABELS[""])
			role = self._ruleRoleLabel(rule.get("role", ""))
			app = str(rule.get("appName", "") or pgettext("outline rule", "Any"))
			color = str(rule.get("color", "") or "")
			self.ruleList.Append("%s / %s / %s / %s" % (target, role, app, color))
		if self._rules:
			self.ruleList.SetSelection(0)

	def syncAfterRestore(self):
		self.enabledCheck.SetValue(False)
		self._enabledInitially = False
		self._builtInSuppressionConfirmed = False

	def _applyEnabledState(self, enabled):
		if not self._coordinator:
			return True
		ok = False
		try:
			ok = bool(self._coordinator.setHighlighterEnabled(enabled, self._providerControl))
		except Exception:
			log.error("Visual Tools: could not apply highlighter enable state", exc_info=True)
			ui.message(_("The highlighter settings could not be applied."))
		# Reflect the real provider state even when start/terminate failed.
		self.enabledCheck.SetValue(bool(self._providerControl.getProviderInstance()))
		return ok

	def _onAddRule(self, event):
		if self._rulesLoadFailed:
			return
		if len(self._rules) >= objectTypes.MAX_RULES:
			# Translators: Shown when the rule editor reaches its safety limit.
			limitMessage = ngettext(
				"The maximum number of outline rules is {count}.",
				"The maximum number of outline rules is {count}.",
				objectTypes.MAX_RULES,
			).format(count=objectTypes.MAX_RULES)
			gui.messageBox(
				limitMessage,
				# Translators: Title of the rule-limit message.
				_("Outline rule limit"),
				wx.OK | wx.ICON_WARNING,
				self._parent,
			)
			return
		dialog = RuleDialog(self._parent)
		if dialog.ShowModal() == wx.ID_OK and dialog.rule:
			self._rules.append(dialog.rule)
			self._refreshRuleList()
		dialog.Destroy()

	def _onEditRule(self, event):
		index = self.ruleList.GetSelection()
		if index == wx.NOT_FOUND:
			return
		dialog = RuleDialog(self._parent, self._rules[index])
		if dialog.ShowModal() == wx.ID_OK and dialog.rule:
			self._rules[index] = dialog.rule
			self._refreshRuleList()
		dialog.Destroy()

	def _onRemoveRule(self, event):
		index = self.ruleList.GetSelection()
		if index == wx.NOT_FOUND:
			return
		del self._rules[index]
		self._refreshRuleList()

	def isValid(self):
		if not shared.isValidColor(self.colorText.GetValue()):
			gui.messageBox(
				_("The outline color must be in #RRGGBB format."),
				_("Invalid color"),
				wx.OK | wx.ICON_ERROR,
				self._parent,
			)
			return False
		return True

	def onDiscard(self):
		"""Cancel is a safe no-op: no control applies immediately and nothing is saved."""
		return None

	def onSave(self):
		"""Write all values and apply the enable state; the host panel saves the config once."""
		try:
			# Create the provider section if this is a fresh configuration, so the fail-soft
			# writes below have a valid target. Malformed existing sections still fail soft.
			try:
				config.conf["vision"]["nvdaVisualToolsHighlighter"]
			except KeyError:
				try:
					config.conf["vision"]["nvdaVisualToolsHighlighter"] = {}
				except Exception:
					log.error(
						"Visual Tools: could not create highlighter config section",
						exc_info=True,
					)
			except Exception:
				log.error("Visual Tools: highlighter config section is malformed", exc_info=True)
			shared.ensureVisionProviderSpec("nvdaVisualToolsHighlighter")
			base = ("vision", "nvdaVisualToolsHighlighter")
			shared.writeValue(base + ("schemaVersion",), 1)
			shared.writeValue(base + ("defaultColor",), self.colorText.GetValue())
			shared.writeValue(base + ("defaultWidth",), self.widthSpin.GetValue())
			shared.writeValue(base + ("defaultStyle",), STYLE_KEYS[self.styleChoice.GetSelection()])
			shared.writeValue(base + ("defaultMargin",), self.marginSpin.GetValue())
			for attribute, key, _label in HIGHLIGHTER_TARGET_OPTIONS:
				check = getattr(self, attribute)
				shared.writeValue(base + (key,), bool(check.GetValue()))
			shared.writeValue(
				base + ("suppressCaretOutlineInEditableFields",),
				self.suppressCaretCheck.GetValue(),
			)
			if not self._rulesLoadFailed:
				rules = {}
				for index, rule in enumerate(self._rules, 1):
					rules["rule%s" % index] = rule
				shared.writeValue(base + ("rules",), rules)
			if self._coordinator:
				requestedEnabled = self.enabledCheck.GetValue()
				if requestedEnabled != (self._providerControl.getProviderInstance() is not None):
					if not self._applyEnabledState(requestedEnabled):
						return False
			instance = self._providerControl.getProviderInstance()
			if instance is not None and hasattr(instance, "refreshSettings"):
				try:
					instance.refreshSettings()
				except Exception:
					log.error("Visual Tools: could not refresh highlighter settings", exc_info=True)
					ui.message(_("The highlighter settings could not be applied."))
			return True
		except Exception:
			log.error("Visual Tools: could not save highlighter settings", exc_info=True)
			ui.message(_("The highlighter settings could not be applied."))
			return False


class HighlighterSettingsPanel(SettingsPanel):
	"""Redirect stub shown under Settings → Vision → Visual Tools Highlight.

	The highlighter settings are configured in the main Visual Tools settings panel; this panel
	keeps the old location discoverable for users who look for it there.
	"""

	title = _("Visual Tools Highlight")
	# Translators: Description of the redirect panel under Settings → Vision.
	panelDescription = _("Outline highlighting settings have moved")

	def __init__(self, parent, providerControl):
		# The provider control is unused: this panel only points to the new location.
		super().__init__(parent)

	def makeSettings(self, sizer):
		sHelper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		# Translators: Shown under Settings → Vision → Visual Tools Highlight after the settings
		# moved into the main Visual Tools settings panel.
		pointer = sHelper.addItem(
			wx.StaticText(
				self,
				label=_("Outline highlighting is now configured under Settings → Visual Tools."),
			),
		)
		pointer.Wrap(self.GetClientSize().width or 500)

	def onSave(self):
		# Nothing to save: the settings are edited in the main Visual Tools panel.
		return None


class RuleDialog(wx.Dialog):
	def __init__(self, parent, rule=None):
		super().__init__(parent, title=_("Outline rule"))
		self.rule = None
		rule = rule or {}
		self._roleNames = [""] + sorted(controlTypes.Role.__members__)
		self._roleLabels = [pgettext("outline rule", "Any")] + [
			controlTypes.Role[name].displayString for name in self._roleNames[1:]
		]
		sizer = wx.BoxSizer(wx.VERTICAL)
		sHelper = guiHelper.BoxSizerHelper(self, sizer=sizer)

		self._targetKeys = list(TARGET_KEYS)
		self.targetChoice = sHelper.addLabeledControl(
			_("Target"),
			wx.Choice,
			choices=[TARGET_LABELS[key] for key in self._targetKeys],
		)
		context = str(rule.get("context", "") or "").lower()
		self.targetChoice.SetSelection(self._targetKeys.index(context) if context in self._targetKeys else 0)
		self.roleChoice = sHelper.addLabeledControl(
			_("Role"),
			wx.Choice,
			choices=self._roleLabels,
		)
		role = str(rule.get("role", "") or "").strip().upper()
		self.roleChoice.SetSelection(self._roleNames.index(role) if role in self._roleNames else 0)
		self.appText = sHelper.addLabeledControl(
			_("Application"),
			wx.TextCtrl,
			value=str(rule.get("appName", "") or ""),
		)
		self.windowText = sHelper.addLabeledControl(
			_("Window class"),
			wx.TextCtrl,
			value=str(rule.get("windowClassName", "") or ""),
		)
		self.colorText = _addColorRow(
			self,
			sHelper,
			_("Color (#RRGGBB)"),
			str(rule.get("color", "#FF0000") or "#FF0000"),
		)
		self.widthSpin = sHelper.addLabeledControl(
			_("Width (px)"),
			wx.SpinCtrl,
			min=1,
			max=20,
			initial=shared.toInt(rule.get("width", 3), 3, 1, 20),
		)
		self.styleChoice = sHelper.addLabeledControl(
			pgettext("outline style", "Style"),
			wx.Choice,
			choices=[STYLE_LABELS[key] for key in STYLE_KEYS],
		)
		style = str(rule.get("style", "solid") or "solid").strip().lower()
		self.styleChoice.SetSelection(STYLE_KEYS.index(style) if style in STYLE_KEYS else 0)
		self.marginSpin = sHelper.addLabeledControl(
			pgettext("outline style", "Margin (px)"),
			wx.SpinCtrl,
			min=0,
			max=20,
			initial=shared.toInt(rule.get("margin", 5), 5, 0, 20),
		)
		self.prioritySpin = sHelper.addLabeledControl(
			_("Priority"),
			wx.SpinCtrl,
			min=0,
			max=10000,
			initial=shared.toInt(rule.get("priority", 50), 50, 0, 10000),
		)
		self.enabledCheck = sHelper.addItem(
			wx.CheckBox(self, label=pgettext("outline rule", "Enabled")),
		)
		self.enabledCheck.SetValue(shared.toBool(rule.get("enabled", True), True))

		sizer.Add(self.CreateButtonSizer(wx.OK | wx.CANCEL), flag=wx.ALL | wx.EXPAND, border=5)
		self.Bind(wx.EVT_BUTTON, self._onOk, id=wx.ID_OK)
		self.SetSizerAndFit(sizer)

	def _onOk(self, event):
		color = self.colorText.GetValue()
		if not shared.isValidColor(color):
			gui.messageBox(
				_("The outline color must be in #RRGGBB format."),
				_("Invalid color"),
				wx.OK | wx.ICON_ERROR,
				self,
			)
			return
		self.rule = {
			"priority": self.prioritySpin.GetValue(),
			"context": self._targetKeys[self.targetChoice.GetSelection()],
			"role": self._roleNames[self.roleChoice.GetSelection()],
			"appName": self.appText.GetValue().strip()[: objectTypes.MAX_TEXT_FIELD],
			"windowClassName": self.windowText.GetValue().strip()[: objectTypes.MAX_TEXT_FIELD],
			"color": color,
			"width": self.widthSpin.GetValue(),
			"style": STYLE_KEYS[self.styleChoice.GetSelection()],
			"margin": self.marginSpin.GetValue(),
			"enabled": self.enabledCheck.GetValue(),
		}
		self.EndModal(wx.ID_OK)
