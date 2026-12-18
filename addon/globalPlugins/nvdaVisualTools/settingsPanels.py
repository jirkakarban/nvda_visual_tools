"""Settings panels for the add-on (DESIGN.md 9.1).

The magnifier lives in a dedicated "Visual Tools" category. The highlighter panel is returned by
the provider's `getSettingsPanelClass()` and therefore appears under Settings → Vision.
"""

import wx

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
import controlTypes  # noqa: E402
import gui  # noqa: E402
from gui import guiHelper  # noqa: E402
from gui.settingsDialogs import SettingsPanel  # noqa: E402
from logHandler import log  # noqa: E402

from . import objectTypes, shared  # noqa: E402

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
CONFLICT_KEYS = ("window", "transform", "all")
CONFLICT_LABELS = {
	"window": pgettext("magnifier conflict check", "Window check"),
	"transform": pgettext("magnifier conflict check", "Transform check"),
	"all": pgettext("magnifier conflict check", "All checks"),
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
	"""Add a color text field with a live swatch and the standard Windows color picker."""
	row = wx.BoxSizer(wx.HORIZONTAL)
	row.Add(wx.StaticText(parent, label=label), flag=wx.ALIGN_CENTER_VERTICAL)
	row.AddSpacer(guiHelper.SPACE_BETWEEN_ASSOCIATED_CONTROL_HORIZONTAL)
	textCtrl = wx.TextCtrl(parent, value=value)
	textCtrl.SetName(label)
	row.Add(textCtrl, proportion=1, flag=wx.ALIGN_CENTER_VERTICAL)
	swatch = wx.Panel(parent, size=(24, 24), style=wx.BORDER_SIMPLE)
	# Translators: Accessible name of the color preview swatch next to a color field.
	# SetLabel (not SetName) updates the native window text that MSAA/NVDA exposes.
	swatch.SetLabel(_("Selected color"))

	def updateSwatch(event=None):
		value = textCtrl.GetValue()
		if shared.isValidColor(value):
			swatch.SetBackgroundColour(_toWxColor(value))
		else:
			swatch.SetBackgroundColour(wx.SystemSettings.GetColour(wx.SYS_COLOUR_BTNFACE))
		swatch.Refresh()

	button = wx.Button(parent, label=_("Choose…"))
	textCtrl.Bind(wx.EVT_TEXT, updateSwatch)
	button.Bind(wx.EVT_BUTTON, lambda event: _showColorDialog(parent, textCtrl))
	row.Add(swatch, flag=wx.ALIGN_CENTER_VERTICAL | wx.LEFT, border=6)
	row.Add(button, flag=wx.LEFT, border=6)
	helper.addItem(row, flag=wx.EXPAND)
	updateSwatch()
	return textCtrl


class VisualToolsSettingsPanel(SettingsPanel):
	title = _("Visual Tools")
	panelDescription = _("Magnifier settings for the Visual Tools add-on")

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
		self.conflictChoice = advancedHelper.addLabeledControl(
			_("Conflict check"),
			wx.Choice,
			choices=[CONFLICT_LABELS[key] for key in CONFLICT_KEYS],
		)
		self.conflictChoice.SetSelection(
			CONFLICT_KEYS.index(settings.conflictCheck)
			if settings and settings.conflictCheck in CONFLICT_KEYS
			else CONFLICT_KEYS.index("all"),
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

		# Translators: Points users to the provider panel.
		pointer = sHelper.addItem(
			wx.StaticText(
				self,
				label=_("Outline highlighting is configured under Settings → Vision → Visual Tools Highlight."),
			),
		)
		pointer.Wrap(self.GetClientSize().width or 500)

		self.diagnostics = sHelper.addItem(wx.StaticText(self, label=""))
		self.diagnostics.SetName(_("Diagnostics"))
		self._refreshDiagnostics()

	def _onEnableChanged(self, event):
		if not self._coordinator:
			return
		self._coordinator.setMagnifierEnabled(self.enabledCheck.GetValue())
		self._refreshDiagnostics()

	def onDiscard(self):
		# The checkbox takes effect immediately; Cancel restores the state at dialog open.
		initial = getattr(self, "_enabledInitially", None)
		if not self._coordinator or initial is None:
			return
		if bool(self._coordinator.settings.enabled) != initial:
			self._coordinator.setMagnifierEnabled(initial)

	def _onRestore(self, event):
		if not self._coordinator:
			return
		self._coordinator.restoreBuiltInFeatures()
		self._enabledInitially = False
		self.enabledCheck.SetValue(False)
		self._refreshDiagnostics()

	def _refreshDiagnostics(self):
		if not self._coordinator:
			self.diagnostics.SetLabel(_("Add-on is not initialized."))
			return
		active = self._coordinator.magnifier.isActive
		lastError = self._coordinator.settings.lastError
		self.diagnostics.SetLabel(
			# Translators: Magnifier diagnostics; {active} and {error} are status values.
			_("Active: {active}\nLast error: {error}").format(
				active=_("yes") if active else _("no"),
				error=lastError or _("none"),
			),
		)

	def isValid(self):
		return True

	def onSave(self):
		if not self._coordinator:
			return
		settings = self._coordinator.settings
		# Apply a pending checkbox change before saving the remaining options. The checkbox
		# normally applies immediately; this also covers events that did not run a handler.
		requestedEnabled = self.enabledCheck.GetValue()
		if requestedEnabled != bool(settings.enabled):
			self._coordinator.setMagnifierEnabled(requestedEnabled)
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
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "conflictCheck"),
			CONFLICT_KEYS[self.conflictChoice.GetSelection()],
		)
		shared.writeValue(
			("nvdaVisualTools", "magnifier", "announceTrackingFailure"),
			self.announceCheck.GetValue(),
		)
		try:
			config.conf.save()
		except Exception:
			log.debugWarning("Visual Tools: could not save magnifier settings", exc_info=True)
		self._coordinator.magnifier.applySettings()
		self._refreshDiagnostics()


class HighlighterSettingsPanel(SettingsPanel):
	title = _("Visual Tools Highlight")
	panelDescription = _("Outline highlighting for focus, navigator, browse mode, and math")

	def __init__(self, parent, providerControl):
		self._providerControl = providerControl
		self._coordinator = shared.getCoordinator()
		self._rules = []
		self._ruleButtons = []
		self._rulesLoadFailed = False
		self._enabledInitially = bool(providerControl.getProviderInstance())
		super().__init__(parent)

	def makeSettings(self, sizer):
		sHelper = guiHelper.BoxSizerHelper(self, sizer=sizer)
		self.enabledCheck = sHelper.addItem(
			wx.CheckBox(self, label=_("&Enable outline highlighting")),
		)
		self.enabledCheck.SetValue(self._enabledInitially)
		self.enabledCheck.Bind(wx.EVT_CHECKBOX, self._onEnableChanged)

		base = ("vision", "nvdaVisualToolsHighlighter")
		styleBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Default outline"))
		styleBoxControl = styleBox.GetStaticBox()
		styleHelper = guiHelper.BoxSizerHelper(styleBoxControl, sizer=styleBox)
		self.colorText = _addColorRow(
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
			_("Style"),
			wx.Choice,
			choices=[STYLE_LABELS[key] for key in STYLE_KEYS],
		)
		self.styleChoice.SetSelection(
			STYLE_KEYS.index(shared.readValue(base + ("defaultStyle",), "solid"))
			if shared.readValue(base + ("defaultStyle",), "solid") in STYLE_KEYS
			else 0,
		)
		self.marginSpin = styleHelper.addLabeledControl(
			_("Margin (px)"),
			wx.SpinCtrl,
			min=0,
			max=20,
			initial=shared.toInt(shared.readValue(base + ("defaultMargin",), 5), 5, 0, 20),
		)
		sHelper.addItem(styleBox, flag=wx.EXPAND)

		behaviorBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Behavior"))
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
		sHelper.addItem(behaviorBox, flag=wx.EXPAND)

		rulesBox = wx.StaticBoxSizer(wx.VERTICAL, self, label=_("Rules"))
		rulesBoxControl = rulesBox.GetStaticBox()
		self.ruleList = wx.ListBox(rulesBoxControl, style=wx.LB_SINGLE)
		self.ruleList.SetName(_("Outline rules"))
		rulesBox.Add(self.ruleList, proportion=1, flag=wx.EXPAND | wx.ALL, border=3)
		buttons = wx.BoxSizer(wx.HORIZONTAL)
		self._ruleButtons = []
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
		sHelper.addItem(rulesBox, proportion=1, flag=wx.EXPAND)

		self._loadRules()
		if self._rulesLoadFailed:
			# Never present an empty rule list as editable when loading failed: saving the
			# dialog would otherwise overwrite the user's existing rules with an empty set.
			self.ruleList.Disable()
			for button in self._ruleButtons:
				button.Disable()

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
			items = raw.items() if hasattr(raw, "items") else [(key, raw[key]) for key in raw.keys()]
			for _name, section in items:
				rule = section.dict() if hasattr(section, "dict") else dict(section)
				# Normalize hand-edited spelling so the rule dialog keeps the value on edit
				# instead of silently resetting e.g. a lowercase role to "Any".
				if "role" in rule:
					rule["role"] = str(rule.get("role") or "").strip().upper()
				if "context" in rule:
					rule["context"] = str(rule.get("context") or "").strip().lower()
				if "style" in rule:
					rule["style"] = str(rule.get("style") or "").strip().lower()
				rules.append(rule)
		except Exception:
			self._rulesLoadFailed = True
			rules = []
			log.debugWarning("Visual Tools: could not load rules", exc_info=True)
		self._rules = rules
		self._refreshRuleList()

	def _refreshRuleList(self):
		self.ruleList.Clear()
		for rule in self._rules:
			target = TARGET_LABELS.get(str(rule.get("context", "") or ""), _("Any"))
			role = str(rule.get("role", "") or _("Any"))
			app = str(rule.get("appName", "") or _("Any"))
			color = str(rule.get("color", "") or "")
			self.ruleList.Append("%s / %s / %s / %s" % (target, role, app, color))
		if self._rules:
			self.ruleList.SetSelection(0)

	def _onEnableChanged(self, event):
		self._applyEnabledState(self.enabledCheck.GetValue())

	def _applyEnabledState(self, enabled):
		if not self._coordinator:
			return
		self._coordinator.setHighlighterEnabled(enabled, self._providerControl)
		# Reflect the real provider state even when start/terminate failed.
		self.enabledCheck.SetValue(bool(self._providerControl.getProviderInstance()))

	def onDiscard(self):
		# The checkbox takes effect immediately; Cancel restores the provider state at dialog open.
		if not self._coordinator:
			return
		current = self._providerControl.getProviderInstance() is not None
		if current != self._enabledInitially:
			self._coordinator.setHighlighterEnabled(self._enabledInitially, self._providerControl)
			self.enabledCheck.SetValue(bool(self._providerControl.getProviderInstance()))

	def _onAddRule(self, event):
		if self._rulesLoadFailed:
			return
		if len(self._rules) >= objectTypes.MAX_RULES:
			gui.messageBox(
				# Translators: Shown when the rule editor reaches its safety limit.
				_("The maximum number of outline rules is {count}.").format(
					count=objectTypes.MAX_RULES,
				),
				# Translators: Title of the rule-limit message.
				_("Outline rule limit"),
				wx.OK | wx.ICON_WARNING,
				self,
			)
			return
		dialog = RuleDialog(self)
		if dialog.ShowModal() == wx.ID_OK and dialog.rule:
			self._rules.append(dialog.rule)
			self._refreshRuleList()
		dialog.Destroy()

	def _onEditRule(self, event):
		index = self.ruleList.GetSelection()
		if index == wx.NOT_FOUND:
			return
		dialog = RuleDialog(self, self._rules[index])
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
				self,
			)
			return False
		return True

	def onSave(self):
		# Create the provider section if this is a fresh configuration, so the fail-soft
		# writes below have a valid target. Malformed existing sections still fail soft.
		try:
			config.conf["vision"]["nvdaVisualToolsHighlighter"]
		except KeyError:
			try:
				config.conf["vision"]["nvdaVisualToolsHighlighter"] = {}
			except Exception:
				pass
		except Exception:
			pass
		shared.ensureVisionProviderSpec("nvdaVisualToolsHighlighter")
		base = ("vision", "nvdaVisualToolsHighlighter")
		shared.writeValue(base + ("defaultColor",), self.colorText.GetValue())
		shared.writeValue(base + ("defaultWidth",), self.widthSpin.GetValue())
		shared.writeValue(base + ("defaultStyle",), STYLE_KEYS[self.styleChoice.GetSelection()])
		shared.writeValue(base + ("defaultMargin",), self.marginSpin.GetValue())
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
				self._applyEnabledState(requestedEnabled)
		try:
			config.conf.save()
		except Exception:
			log.debugWarning("Visual Tools: could not save highlighter settings", exc_info=True)
		instance = self._providerControl.getProviderInstance()
		if instance is not None and hasattr(instance, "refreshSettings"):
			instance.refreshSettings()


class RuleDialog(wx.Dialog):
	def __init__(self, parent, rule=None):
		super().__init__(parent, title=_("Outline rule"))
		self.rule = None
		rule = rule or {}
		self._roleNames = [""] + sorted(controlTypes.Role.__members__)
		self._roleLabels = [_("Any")] + [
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
		self.roleChoice.SetSelection(self._roleNames.index(rule.get("role", "")) if rule.get("role", "") in self._roleNames else 0)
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
			_("Style"),
			wx.Choice,
			choices=[STYLE_LABELS[key] for key in STYLE_KEYS],
		)
		self.styleChoice.SetSelection(STYLE_KEYS.index(rule.get("style", "solid")) if rule.get("style", "solid") in STYLE_KEYS else 0)
		self.marginSpin = sHelper.addLabeledControl(
			_("Margin (px)"),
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
		self.enabledCheck = sHelper.addItem(wx.CheckBox(self, label=_("Enabled")))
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
			"appName": self.appText.GetValue(),
			"windowClassName": self.windowText.GetValue(),
			"color": color,
			"width": self.widthSpin.GetValue(),
			"style": STYLE_KEYS[self.styleChoice.GetSelection()],
			"margin": self.marginSpin.GetValue(),
			"enabled": self.enabledCheck.GetValue(),
		}
		self.EndModal(wx.ID_OK)
