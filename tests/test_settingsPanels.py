# SPDX-License-Identifier: GPL-2.0-or-later
"""Settings panel behavior tests with an isolated wx/NVDA stub environment (M10).

The real settingsPanels.py, readingSettingsPanel.py, shared.py, objectTypes.py, and
reading/settings.py are loaded under a fake ``vt_spkg`` package with stubbed wx, gui,
ui, config, controlTypes, addonHandler, and logHandler modules. The stub modules are
restored after loading; the synthetic vt_spkg package deliberately stays registered for
the whole test run because reading/settings.py performs ``from .. import shared`` at
call time (inside load/save_reading_settings).
"""

import builtins
import enum
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
ADDON_DIR = ROOT / "addon/globalPlugins/nvdaVisualTools"

WX_ID_OK = 5100
WX_ID_CANCEL = 5101

_WX_CONSTANTS = {
	"VERTICAL": 1,
	"HORIZONTAL": 2,
	"EXPAND": 4,
	"ALL": 8,
	"LEFT": 16,
	"RIGHT": 32,
	"ALIGN_CENTER_VERTICAL": 128,
	"BORDER_SIMPLE": 64,
	"LB_SINGLE": 1,
	"EVT_BUTTON": 100,
	"EVT_CHECKBOX": 101,
	"EVT_TEXT": 102,
	"ID_OK": WX_ID_OK,
	"ID_CANCEL": WX_ID_CANCEL,
	"NOT_FOUND": -1,
	"OK": 4,
	"CANCEL": 8,
	"YES_NO": 256,
	"YES": 9,
	"NO": 10,
	"ICON_WARNING": 512,
	"ICON_ERROR": 1024,
	"SYS_COLOUR_BTNFACE": 15,
}

_createdWidgets = []


class FakeWidget:
	"""Base for all wx control stubs: records bindings, labels, and enable/disable."""

	def __init__(self, parent=None, *args, **kwargs):
		self.parent = parent
		self.bindings = {}
		self.enabled = True
		self.enableCalls = 0
		self.disableCalls = 0
		_createdWidgets.append(self)

	def Bind(self, event, handler, id=None):
		self.bindings[event] = handler

	def Enable(self, flag=True):
		self.enableCalls += 1
		self.enabled = bool(flag)

	def Disable(self):
		self.disableCalls += 1
		self.enabled = False

	def IsEnabled(self):
		return self.enabled


class FakeCheckBox(FakeWidget):
	def __init__(self, parent=None, label=""):
		super().__init__(parent)
		self.label = label
		self.value = False

	def SetValue(self, value):
		self.value = bool(value)

	def GetValue(self):
		return self.value


class FakeSpinCtrl(FakeWidget):
	def __init__(self, parent=None, min=0, max=100, initial=0):
		super().__init__(parent)
		self.minimum = min
		self.maximum = max
		self.value = initial

	def GetValue(self):
		return self.value

	def SetValue(self, value):
		self.value = value


class FakeChoice(FakeWidget):
	def __init__(self, parent=None, choices=()):
		super().__init__(parent)
		self.choices = list(choices)
		self.selection = 0

	def SetSelection(self, index):
		self.selection = index

	def GetSelection(self):
		return self.selection

	def GetString(self, index):
		return self.choices[index]


class FakeListBox(FakeWidget):
	def __init__(self, parent=None, style=0):
		super().__init__(parent)
		self.style = style
		self.items = []
		self.selection = None
		self.name = ""

	def SetName(self, name):
		self.name = name

	def Clear(self):
		self.items = []
		self.selection = None

	def Append(self, item):
		self.items.append(item)

	def SetSelection(self, index):
		self.selection = index

	def GetSelection(self):
		return self.selection


class FakeStaticText(FakeWidget):
	def __init__(self, parent=None, label=""):
		super().__init__(parent)
		self.label = label
		self.name = ""
		self.wrapWidth = None

	def SetLabel(self, label):
		self.label = label

	def SetName(self, name):
		self.name = name

	def Wrap(self, width):
		self.wrapWidth = width


class FakeTextCtrl(FakeWidget):
	def __init__(self, parent=None, value="", style=0):
		super().__init__(parent)
		self.value = value

	def GetValue(self):
		return self.value

	def SetValue(self, value):
		self.value = value


class FakeButton(FakeWidget):
	def __init__(self, parent=None, label=""):
		super().__init__(parent)
		self.label = label


class FakePanel(FakeWidget):
	def __init__(self, parent=None, size=None, style=0):
		super().__init__(parent)
		self.size = size
		self.style = style
		self.label = ""
		self.background = None

	def SetLabel(self, label):
		self.label = label

	def SetBackgroundColour(self, colour):
		self.background = colour

	def Refresh(self):
		pass


class FakeRadioBox(FakeWidget):
	def __init__(self, parent=None, label="", choices=(), majorDimension=0):
		super().__init__(parent)
		self.label = label
		self.choices = list(choices)
		self.selection = 0

	def SetSelection(self, index):
		self.selection = index

	def GetSelection(self):
		return self.selection


class FakeSizer:
	def __init__(self, orientation=0):
		self.orientation = orientation
		self.items = []

	def Add(self, item, proportion=None, flag=0, border=0):
		self.items.append(item)
		return item

	def AddSpacer(self, size):
		self.items.append(("spacer", size))


class FakeBoxSizer(FakeSizer):
	pass


class FakeStaticBoxSizer(FakeSizer):
	def __init__(self, orientation=0, parent=None, label=""):
		super().__init__(orientation)
		self.parent = parent
		self.label = label
		self.staticBox = FakeWidget(parent)

	def GetStaticBox(self):
		return self.staticBox


class FakeColour:
	def __init__(self, red=0, green=0, blue=0):
		self.red = red
		self.green = green
		self.blue = blue

	def Red(self):
		return self.red

	def Green(self):
		return self.green

	def Blue(self):
		return self.blue

	def __eq__(self, other):
		return (
			isinstance(other, FakeColour)
			and (self.red, self.green, self.blue) == (other.red, other.green, other.blue)
		)

	def __repr__(self):
		return "FakeColour(%r, %r, %r)" % (self.red, self.green, self.blue)


class FakeColourData:
	def __init__(self):
		self.chooseFull = False
		self.colour = None

	def SetChooseFull(self, flag):
		self.chooseFull = bool(flag)

	def SetColour(self, colour):
		self.colour = colour

	def GetColour(self):
		return self.colour


class FakeColourDialog(FakeWidget):
	def __init__(self, parent=None, data=None):
		super().__init__(parent)
		self.data = data
		self.destroyed = False
		self.modalResult = WX_ID_CANCEL

	def ShowModal(self):
		return self.modalResult

	def GetColourData(self):
		return self.data

	def Destroy(self):
		self.destroyed = True


class FakeDialog(FakeWidget):
	def __init__(self, parent=None, title=""):
		super().__init__(parent)
		self.title = title
		self.sizer = None
		self.modalResults = []
		self.modalResult = WX_ID_CANCEL
		self.destroyed = False

	def CreateButtonSizer(self, flags):
		return SimpleNamespace(flags=flags)

	def SetSizerAndFit(self, sizer):
		self.sizer = sizer

	def ShowModal(self):
		return self.modalResult

	def EndModal(self, result):
		self.modalResults.append(result)

	def Destroy(self):
		self.destroyed = True


SPACE_BETWEEN_ASSOCIATED_CONTROL_HORIZONTAL = 12


class FakeBoxSizerHelper:
	def __init__(self, parent, sizer=None):
		self.parent = parent
		self.sizer = sizer
		self.items = []
		self.labeled = []

	def addItem(self, item, flag=0, border=0, proportion=None):
		self.items.append(item)
		return item

	def addLabeledControl(self, label, controlClass, **kwargs):
		control = controlClass(self.parent, **kwargs)
		self.items.append(control)
		self.labeled.append((label, control))
		return control


class FakeConf:
	"""Dict-backed config.conf stand-in with a counting/raisable save()."""

	def __init__(self):
		self.spec = {}
		self.data = {}
		self.saveCalls = 0
		self.saveError = None

	def __getitem__(self, key):
		return self.data[key]

	def __setitem__(self, key, value):
		self.data[key] = value

	def save(self):
		self.saveCalls += 1
		if self.saveError is not None:
			raise self.saveError


class FakeRole(enum.Enum):
	BUTTON = 1
	EDITABLETEXT = 2
	SPINBUTTON = 3
	LINK = 4

	@property
	def displayString(self):
		return "role:%s" % self.name


class FakeSettingsPanel:
	"""Minimal gui.settingsDialogs.SettingsPanel stand-in (no-op hook methods)."""

	def __init__(self, parent):
		self.parent = parent

	def GetClientSize(self):
		return SimpleNamespace(width=600)

	def Destroy(self):
		pass

	def onDiscard(self):
		pass


def _loadSettingsModules():
	"""Load the real panel modules with stubbed NVDA/wx dependencies."""
	stubNames = (
		"addonHandler",
		"config",
		"controlTypes",
		"gui",
		"gui.guiHelper",
		"gui.settingsDialogs",
		"logHandler",
		"ui",
		"wx",
	)
	saved = {name: sys.modules.get(name) for name in stubNames}

	addonHandlerStub = types.ModuleType("addonHandler")
	addonHandlerStub.initTranslation = lambda: None

	logHandlerStub = types.ModuleType("logHandler")
	logHandlerStub.log = SimpleNamespace(
		debug=lambda *args, **kwargs: None,
		debugWarning=lambda *args, **kwargs: None,
		info=lambda *args, **kwargs: None,
		warning=lambda *args, **kwargs: None,
		error=lambda *args, **kwargs: None,
		exception=lambda *args, **kwargs: None,
	)

	wxStub = types.ModuleType("wx")
	for name, value in _WX_CONSTANTS.items():
		setattr(wxStub, name, value)
	wxStub.CheckBox = FakeCheckBox
	wxStub.SpinCtrl = FakeSpinCtrl
	wxStub.Choice = FakeChoice
	wxStub.ListBox = FakeListBox
	wxStub.StaticText = FakeStaticText
	wxStub.TextCtrl = FakeTextCtrl
	wxStub.Button = FakeButton
	wxStub.Panel = FakePanel
	wxStub.RadioBox = FakeRadioBox
	wxStub.BoxSizer = FakeBoxSizer
	wxStub.StaticBoxSizer = FakeStaticBoxSizer
	wxStub.Colour = FakeColour
	wxStub.ColourData = FakeColourData
	wxStub.ColourDialog = FakeColourDialog
	wxStub.Dialog = FakeDialog
	wxStub.FontEnumerator = None
	wxStub.SystemSettings = SimpleNamespace(GetColour=lambda constant: FakeColour(240, 240, 240))
	wxStub.CallAfter = lambda callback: callback()

	guiHelperStub = types.ModuleType("gui.guiHelper")
	guiHelperStub.BoxSizerHelper = FakeBoxSizerHelper
	guiHelperStub.SPACE_BETWEEN_ASSOCIATED_CONTROL_HORIZONTAL = SPACE_BETWEEN_ASSOCIATED_CONTROL_HORIZONTAL

	guiStub = types.ModuleType("gui")
	guiStub.guiHelper = guiHelperStub
	guiStub.messageBoxes = []
	guiStub.messageBoxCalls = []
	guiStub.messageBoxResult = None

	def _messageBox(message, title="", style=0, parent=None):
		guiStub.messageBoxes.append((message, title))
		guiStub.messageBoxCalls.append((message, title, style, parent))
		result = guiStub.messageBoxResult
		return result() if callable(result) else result

	guiStub.messageBox = _messageBox

	settingsDialogsStub = types.ModuleType("gui.settingsDialogs")
	settingsDialogsStub.SettingsPanel = FakeSettingsPanel
	guiStub.settingsDialogs = settingsDialogsStub

	uiStub = types.ModuleType("ui")
	uiStub.messages = []
	uiStub.message = lambda text: uiStub.messages.append(text)

	configStub = types.ModuleType("config")
	configStub.conf = FakeConf()

	controlTypesStub = types.ModuleType("controlTypes")
	controlTypesStub.Role = FakeRole

	for name, module in (
		("addonHandler", addonHandlerStub),
		("config", configStub),
		("controlTypes", controlTypesStub),
		("gui", guiStub),
		("gui.guiHelper", guiHelperStub),
		("gui.settingsDialogs", settingsDialogsStub),
		("logHandler", logHandlerStub),
		("ui", uiStub),
		("wx", wxStub),
	):
		sys.modules[name] = module

	oldBuiltins = {name: getattr(builtins, name, None) for name in ("_", "ngettext", "pgettext")}
	builtins._ = lambda value: value
	builtins.ngettext = lambda singular, plural, count: singular if count == 1 else plural
	builtins.pgettext = lambda context, value: value
	try:
		package = types.ModuleType("vt_spkg")
		package.__path__ = []
		readingPackage = types.ModuleType("vt_spkg.reading")
		readingPackage.__path__ = [str(ADDON_DIR / "reading")]
		sys.modules["vt_spkg"] = package
		sys.modules["vt_spkg.reading"] = readingPackage
		package.reading = readingPackage

		def _load(name, path):
			spec = importlib.util.spec_from_file_location(name, path)
			module = importlib.util.module_from_spec(spec)
			sys.modules[name] = module
			spec.loader.exec_module(module)
			return module

		sharedModule = _load("vt_spkg.shared", ADDON_DIR / "shared.py")
		package.shared = sharedModule
		objectTypesModule = _load("vt_spkg.objectTypes", ADDON_DIR / "objectTypes.py")
		package.objectTypes = objectTypesModule
		readingSettingsModule = _load("vt_spkg.reading.settings", ADDON_DIR / "reading/settings.py")
		readingPackage.settings = readingSettingsModule
		readingSettingsPanelModule = _load(
			"vt_spkg.readingSettingsPanel",
			ADDON_DIR / "readingSettingsPanel.py",
		)
		package.readingSettingsPanel = readingSettingsPanelModule
		settingsPanelsModule = _load("vt_spkg.settingsPanels", ADDON_DIR / "settingsPanels.py")
		package.settingsPanels = settingsPanelsModule
		return SimpleNamespace(
			wx=wxStub,
			gui=guiStub,
			ui=uiStub,
			config=configStub,
			shared=sharedModule,
			objectTypes=objectTypesModule,
			readingSettingsPanel=readingSettingsPanelModule,
			settingsPanels=settingsPanelsModule,
		)
	finally:
		for name, old in oldBuiltins.items():
			if old is None:
				delattr(builtins, name)
			else:
				setattr(builtins, name, old)
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		# NOTE: the vt_spkg* entries stay registered on purpose: reading/settings.py
		# resolves `from .. import shared` at call time whenever reading settings load.


MODS = _loadSettingsModules()
sp = MODS.settingsPanels
sharedMod = MODS.shared
objectTypesMod = MODS.objectTypes
readingSettingsPanelMod = MODS.readingSettingsPanel
wxStub = MODS.wx
guiStub = MODS.gui
uiStub = MODS.ui
conf = MODS.config.conf


class FakeSettings:
	def __init__(self, **overrides):
		self.enabled = False
		self.zoomLevel = 200
		self.zoomStep = 50
		self.colorFilter = "normal"
		self.followMouse = True
		self.followFocus = True
		self.followReview = True
		self.followNavigator = True
		self.preferCaret = True
		self.trackingMode = "center"
		self.panStepPercent = 10
		self.updateIntervalMs = 30
		self.overviewIdleMs = 5000
		self.announceTrackingFailure = True
		self.lastError = ""
		for key, value in overrides.items():
			setattr(self, key, value)


class FakeMagnifier:
	def __init__(self):
		self.isActive = False
		self.applyCalls = 0
		self.conflictStatusResult = "none"

	def applySettings(self):
		self.applyCalls += 1

	def conflictStatus(self):
		return self.conflictStatusResult


class FakeCoordinator:
	def __init__(self, settings=None, magnifier=None, reading=None):
		self.settings = settings if settings is not None else FakeSettings()
		self.magnifier = magnifier if magnifier is not None else FakeMagnifier()
		self.reading = reading
		self.calls = []
		self.builtInMagnifierActive = False
		self.builtInHighlighterActive = False

	def isBuiltInMagnifierActive(self):
		return self.builtInMagnifierActive

	def isBuiltInHighlighterActive(self):
		return self.builtInHighlighterActive

	def setMagnifierEnabled(self, enabled):
		self.calls.append(("setMagnifierEnabled", bool(enabled)))

	def setHighlighterEnabled(self, enabled, providerControl):
		self.calls.append(("setHighlighterEnabled", bool(enabled), providerControl))
		return True

	def restoreBuiltInFeatures(self):
		self.calls.append(("restoreBuiltInFeatures",))


class FakeProviderInstance:
	def __init__(self):
		self.refreshCalls = 0

	def refreshSettings(self):
		self.refreshCalls += 1


class FakeProviderControl:
	def __init__(self, instance=None):
		self.instance = instance

	def getProviderInstance(self):
		return self.instance


def _resetWidgets():
	del _createdWidgets[:]


def _resetConf(vision=None, nvda=None):
	conf.data.clear()
	conf.spec.clear()
	conf.saveCalls = 0
	conf.saveError = None
	if vision is not None:
		conf.data["vision"] = vision
	if nvda is not None:
		conf.data["nvdaVisualTools"] = nvda


def _ruleDict(**overrides):
	rule = {
		"priority": 10,
		"context": "focus",
		"role": "BUTTON",
		"appName": "notepad",
		"windowClassName": "Edit",
		"color": "#00FF00",
		"width": 2,
		"style": "dash",
		"margin": 1,
		"enabled": True,
	}
	rule.update(overrides)
	return rule


class SettingsPanelsTestCase(unittest.TestCase):
	def setUp(self):
		self.oldBuiltins = {name: getattr(builtins, name, None) for name in ("_", "ngettext", "pgettext")}
		builtins._ = lambda value: value
		builtins.ngettext = lambda singular, plural, count: singular if count == 1 else plural
		builtins.pgettext = lambda context, value: value
		_resetWidgets()
		guiStub.messageBoxes.clear()
		guiStub.messageBoxCalls.clear()
		guiStub.messageBoxResult = None
		uiStub.messages.clear()
		_resetConf()
		sharedMod.setCoordinator(None)
		self.coordinator = FakeCoordinator()
		sharedMod.setCoordinator(self.coordinator)

	def tearDown(self):
		for name, old in self.oldBuiltins.items():
			if old is None:
				delattr(builtins, name)
			else:
				setattr(builtins, name, old)
		sharedMod.setCoordinator(None)


class AddColorRowTests(SettingsPanelsTestCase):
	def _addRow(self, value):
		_resetWidgets()
		parent = FakeWidget()
		helper = FakeBoxSizerHelper(parent)
		textCtrl = sp._addColorRow(parent, helper, "Color (#RRGGBB)", value)
		swatch = [widget for widget in _createdWidgets if isinstance(widget, FakePanel)][-1]
		warning = [widget for widget in _createdWidgets if isinstance(widget, FakeStaticText)][-1]
		return textCtrl, swatch, warning

	def test_swatch_has_accessible_name_and_shows_the_selected_color(self):
		textCtrl, swatch, warning = self._addRow("#00FF00")
		self.assertEqual(swatch.label, "Selected color")
		self.assertEqual(swatch.background, FakeColour(0x00, 0xFF, 0x00))
		self.assertEqual(warning.label, "")

	def test_key_color_shows_the_reserved_transparency_warning(self):
		for keyColor in ("#FF00FF", "#ff00ff"):
			textCtrl, swatch, warning = self._addRow(keyColor)
			self.assertIn("reserved for transparency", warning.label)
			self.assertIn("#FF00FF", warning.label)
			self.assertEqual(swatch.background, FakeColour(255, 0, 255))

	def test_warning_appears_only_for_the_key_color(self):
		for value in ("#FF0000", "#ff00f0", "not-a-color", ""):
			textCtrl, swatch, warning = self._addRow(value)
			self.assertEqual(warning.label, "")
		# An invalid color paints the neutral swatch instead of a color.
		textCtrl, swatch, warning = self._addRow("not-a-color")
		self.assertEqual(swatch.background, FakeColour(240, 240, 240))

	def test_warning_toggles_live_as_the_text_changes(self):
		textCtrl, swatch, warning = self._addRow("#FF0000")
		handler = textCtrl.bindings[wxStub.EVT_TEXT]
		textCtrl.SetValue("#FF00FF")
		handler(None)
		self.assertIn("reserved for transparency", warning.label)
		textCtrl.SetValue("#123456")
		handler(None)
		self.assertEqual(warning.label, "")
		# Invalid text clears the swatch color but never shows the warning.
		textCtrl.SetValue("junk")
		handler(None)
		self.assertEqual(warning.label, "")
		self.assertEqual(swatch.background, FakeColour(240, 240, 240))


class HighlighterPanelTests(SettingsPanelsTestCase):
	def setUp(self):
		super().setUp()
		self.providerControl = FakeProviderControl()
		self.parent = FakeWidget()
		self.sizer = FakeBoxSizer(wxStub.VERTICAL)

	def _makeSection(self, providerControl=None):
		return sp.HighlighterSettingsSection(
			self.parent,
			self.sizer,
			coordinator=self.coordinator,
			providerControl=providerControl or self.providerControl,
		)

	def test_build_creates_default_outline_and_rule_controls(self):
		section = self._makeSection()
		self.assertFalse(section._rulesLoadFailed)
		self.assertEqual(section.colorText.value, "#FF0000")
		self.assertEqual(section.widthSpin.value, 3)
		self.assertEqual(section.styleChoice.selection, 0)
		self.assertEqual(section.marginSpin.value, 5)
		self.assertTrue(section.suppressCaretCheck.value)
		for check in (
			section.highlightFocusCheck,
			section.highlightNavigatorCheck,
			section.highlightBrowseModeCheck,
			section.highlightReviewCheck,
		):
			self.assertTrue(check.value)
		self.assertFalse(section.enabledCheck.value)
		self.assertEqual(section.ruleList.name, "Outline rules")
		self.assertEqual(len(section._ruleButtons), 3)
		self.assertEqual(
			[button.label for button in section._ruleButtons],
			["&Add", "&Edit", "&Remove"],
		)
		# The section's box is added to the host sizer when no outer helper is given.
		self.assertTrue(any(item is section.boxSizer for item in self.sizer.items))

	def test_target_switches_read_and_save_config(self):
		_resetConf(
			vision={
				"nvdaVisualToolsHighlighter": {
					"highlightFocus": False,
					"highlightNavigator": True,
					"highlightBrowseMode": False,
					"highlightReview": False,
				},
			},
		)
		instance = FakeProviderInstance()
		self.providerControl.instance = instance
		section = self._makeSection()
		self.assertFalse(section.highlightFocusCheck.value)
		self.assertTrue(section.highlightNavigatorCheck.value)
		self.assertFalse(section.highlightBrowseModeCheck.value)
		self.assertFalse(section.highlightReviewCheck.value)
		section.highlightFocusCheck.SetValue(True)
		section.highlightNavigatorCheck.SetValue(False)
		section.highlightBrowseModeCheck.SetValue(True)
		section.highlightReviewCheck.SetValue(True)
		self.assertTrue(section.onSave())
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertTrue(saved["highlightFocus"])
		self.assertFalse(saved["highlightNavigator"])
		self.assertTrue(saved["highlightBrowseMode"])
		self.assertTrue(saved["highlightReview"])
		self.assertEqual(instance.refreshCalls, 1)

	def test_valid_rules_populate_and_enable_the_rule_list(self):
		_resetConf(
			vision={
				"nvdaVisualToolsHighlighter": {
					"defaultColor": "#123456",
					"rules": {"rule1": _ruleDict()},
				},
			},
		)
		section = self._makeSection()
		self.assertFalse(section._rulesLoadFailed)
		self.assertEqual(len(section.ruleList.items), 1)
		self.assertTrue(section.ruleList.enabled)
		self.assertEqual(section.ruleList.selection, 0)
		self.assertIn("System focus", section.ruleList.items[0])
		self.assertIn("#00FF00", section.ruleList.items[0])
		self.assertEqual(section.colorText.value, "#123456")

	def test_rules_section_that_is_not_a_mapping_disables_rule_controls(self):
		_resetConf(
			vision={"nvdaVisualToolsHighlighter": {"rules": "corrupt-not-a-mapping"}},
		)
		section = self._makeSection()
		self.assertTrue(section._rulesLoadFailed)
		self.assertEqual(section._rules, [])
		self.assertFalse(section.ruleList.enabled)
		self.assertGreaterEqual(section.ruleList.disableCalls, 1)
		for button in section._ruleButtons:
			self.assertFalse(button.enabled)
			self.assertGreaterEqual(button.disableCalls, 1)

	def test_unparseable_rule_disables_rule_controls(self):
		_resetConf(
			vision={
				"nvdaVisualToolsHighlighter": {
					"rules": {"rule1": _ruleDict(role="NOT_A_REAL_ROLE")},
				},
			},
		)
		section = self._makeSection()
		self.assertTrue(section._rulesLoadFailed)
		self.assertFalse(section.ruleList.enabled)

	def test_on_save_writes_defaults_rules_and_refreshes_the_provider(self):
		_resetConf(
			vision={
				"nvdaVisualToolsHighlighter": {
					"rules": {
						"rule1": _ruleDict(),
						"rule2": _ruleDict(context="", role="", appName="", style="solid"),
					},
				},
			},
		)
		instance = FakeProviderInstance()
		self.providerControl.instance = instance
		section = self._makeSection()
		self.assertTrue(section.enabledCheck.value)
		section.colorText.SetValue("#0000FF")
		section.widthSpin.SetValue(7)
		self.assertTrue(section.onSave())
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertEqual(saved["defaultColor"], "#0000FF")
		self.assertEqual(saved["defaultWidth"], 7)
		self.assertEqual(saved["schemaVersion"], 1)
		self.assertEqual(set(saved["rules"]), {"rule1", "rule2"})
		self.assertEqual(saved["rules"]["rule1"]["color"], "#00FF00")
		self.assertEqual(saved["rules"]["rule2"]["context"], "")
		# The host panel performs the single config.conf.save(); the section never saves.
		self.assertEqual(conf.saveCalls, 0)
		self.assertEqual(instance.refreshCalls, 1)
		# The checkbox matched the running provider; no enable toggle was requested.
		self.assertEqual(self.coordinator.calls, [])

	def test_on_save_enable_request_routes_through_the_coordinator(self):
		instance = FakeProviderInstance()
		self.providerControl.instance = instance
		section = self._makeSection()
		self.assertTrue(section.enabledCheck.value)
		section.enabledCheck.SetValue(False)
		self.assertTrue(section.onSave())
		self.assertIn(("setHighlighterEnabled", False, self.providerControl), self.coordinator.calls)
		# The checkbox reflects the real provider state even after a failed toggle.
		self.assertTrue(section.enabledCheck.value)

	def test_on_save_returns_false_when_coordinator_rejects_enable_toggle(self):
		instance = FakeProviderInstance()
		self.providerControl.instance = instance
		section = self._makeSection()
		section.enabledCheck.SetValue(False)
		self.coordinator.setHighlighterEnabled = lambda enabled, providerControl: False
		self.assertFalse(section.onSave())
		# The provider was not actually terminated, so the checkbox reflects that.
		self.assertTrue(section.enabledCheck.value)

	def test_enable_toggle_confirms_before_suppressing_active_builtin(self):
		self.coordinator.builtInHighlighterActive = True
		guiStub.messageBoxResult = wxStub.NO
		section = self._makeSection()
		self.assertFalse(section.enabledCheck.value)
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertEqual(len(guiStub.messageBoxCalls), 1)
		message, title, style, parent = guiStub.messageBoxCalls[0]
		self.assertEqual(title, "Built-in Visual Highlight is active")
		self.assertIn("built-in Visual Highlight", message)
		self.assertIn("will turn off", message)
		self.assertEqual(style, wxStub.YES_NO | wxStub.ICON_WARNING)
		self.assertIs(parent, self.parent)
		self.assertFalse(section.enabledCheck.value)
		self.assertEqual(self.coordinator.calls, [])

	def test_enable_toggle_accepts_confirmed_builtin_suppression(self):
		self.coordinator.builtInHighlighterActive = True
		guiStub.messageBoxResult = wxStub.YES
		section = self._makeSection()
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertTrue(section.enabledCheck.value)
		self.assertTrue(section._builtInSuppressionConfirmed)
		# Re-toggling within the same dialog does not ask again.
		section.enabledCheck.SetValue(False)
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertEqual(len(guiStub.messageBoxCalls), 1)

	def test_enable_toggle_without_active_builtin_does_not_confirm(self):
		section = self._makeSection()
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertTrue(section.enabledCheck.value)
		self.assertEqual(guiStub.messageBoxCalls, [])

	def test_enable_toggle_restoring_initial_state_does_not_confirm(self):
		instance = FakeProviderInstance()
		self.providerControl.instance = instance
		self.coordinator.builtInHighlighterActive = True
		section = self._makeSection()
		self.assertTrue(section.enabledCheck.value)
		section.enabledCheck.SetValue(False)
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertEqual(guiStub.messageBoxCalls, [])

	def test_confirmation_dialog_failure_fails_closed(self):
		self.coordinator.builtInHighlighterActive = True

		def broken(*args, **kwargs):
			raise RuntimeError("synthetic dialog failure")

		guiStub.messageBoxResult = broken
		section = self._makeSection()
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertFalse(section.enabledCheck.value)

	def test_builtin_state_probe_failure_still_confirms(self):
		section = self._makeSection()

		def broken():
			raise RuntimeError("synthetic probe failure")

		self.coordinator.isBuiltInHighlighterActive = broken
		guiStub.messageBoxResult = wxStub.NO
		section.enabledCheck.SetValue(True)
		section._onEnabledToggled(None)
		self.assertEqual(len(guiStub.messageBoxCalls), 1)
		self.assertFalse(section.enabledCheck.value)

	def test_on_save_does_not_overwrite_stored_rules_when_loading_failed(self):
		_resetConf(
			vision={
				"nvdaVisualToolsHighlighter": {
					"rules": "corrupt-not-a-mapping",
					"defaultColor": "#FF0000",
				},
			},
		)
		section = self._makeSection()
		self.assertTrue(section._rulesLoadFailed)
		section.colorText.SetValue("#00AA55")
		self.assertTrue(section.onSave())
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertEqual(saved["rules"], "corrupt-not-a-mapping")
		self.assertEqual(saved["defaultColor"], "#00AA55")
		self.assertEqual(conf.saveCalls, 0)

	def test_on_save_creates_a_missing_provider_section(self):
		# NVDA always provides the "vision" section; only the provider key may be absent.
		_resetConf(vision={})
		section = self._makeSection()
		self.assertTrue(section.onSave())
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertEqual(saved["schemaVersion"], 1)
		self.assertEqual(saved["defaultColor"], "#FF0000")
		self.assertEqual(saved["rules"], {})
		self.assertEqual(conf.saveCalls, 0)

	def test_cancel_discards_without_writing_highlighter_settings(self):
		_resetConf(vision={"nvdaVisualToolsHighlighter": {"defaultColor": "#FF0000"}})
		section = self._makeSection()
		section.colorText.SetValue("#0000FF")
		# Cancelling must not persist any pending edit.
		self.assertIsNone(section.onDiscard())
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertEqual(saved["defaultColor"], "#FF0000")
		self.assertEqual(conf.saveCalls, 0)

	def test_is_valid_rejects_an_invalid_color_with_a_message_box(self):
		section = self._makeSection()
		section.colorText.SetValue("oops")
		self.assertFalse(section.isValid())
		self.assertEqual(len(guiStub.messageBoxes), 1)
		message, title = guiStub.messageBoxes[0]
		self.assertIn("#RRGGBB", message)
		self.assertEqual(title, "Invalid color")
		section.colorText.SetValue("#00FF00")
		self.assertTrue(section.isValid())
		self.assertEqual(len(guiStub.messageBoxes), 1)

	def test_section_defaults_to_the_vision_handler_control(self):
		section = sp.HighlighterSettingsSection(self.parent, self.sizer)
		self.assertIsInstance(section._providerControl, sp._VisionHandlerProviderControl)
		# Without a vision module the control fails closed: nothing appears enabled.
		self.assertFalse(section.enabledCheck.value)

	def test_vision_handler_control_fails_closed_without_a_vision_module(self):
		control = sp._VisionHandlerProviderControl()
		self.assertIsNone(control.getProviderInstance())
		self.assertFalse(control.startProvider())
		self.assertFalse(control.terminateProvider())

	def test_vision_handler_control_routes_through_vision_handler(self):
		calls = []

		def record(name, result=None):
			calls.append(name)
			return result

		fakeVision = types.SimpleNamespace(
			handler=SimpleNamespace(
				getProviderInfo=lambda pid: record("getProviderInfo", "info"),
				getProviderInstance=lambda info: record("getProviderInstance", "instance"),
				initializeProvider=lambda info: record("initializeProvider"),
				terminateProvider=lambda info: record("terminateProvider"),
			),
		)
		old = sys.modules.get("vision")
		sys.modules["vision"] = fakeVision
		try:
			control = sp._VisionHandlerProviderControl()
			self.assertEqual(control.getProviderInstance(), "instance")
			self.assertTrue(control.startProvider())
			self.assertTrue(control.terminateProvider())
		finally:
			if old is None:
				sys.modules.pop("vision", None)
			else:
				sys.modules["vision"] = old
		self.assertEqual(
			calls,
			[
				"getProviderInfo",
				"getProviderInstance",
				"getProviderInfo",
				"initializeProvider",
				"getProviderInfo",
				"terminateProvider",
			],
		)

	def test_redirect_stub_panel_points_to_the_main_settings_panel(self):
		panel = sp.HighlighterSettingsPanel(self.parent, self.providerControl)
		panel.makeSettings(self.sizer)
		# The stub exposes no editable controls; the settings live in the main panel.
		self.assertFalse(hasattr(panel, "colorText"))
		self.assertFalse(hasattr(panel, "ruleList"))
		pointers = [
			widget
			for widget in _createdWidgets
			if "Settings → Visual Tools" in str(getattr(widget, "label", ""))
		]
		self.assertTrue(pointers)


class RuleDialogTests(SettingsPanelsTestCase):
	def _makeDialog(self, rule=None):
		_resetWidgets()
		return sp.RuleDialog(FakeWidget(), rule=rule)

	def test_blank_rule_uses_default_values(self):
		dialog = self._makeDialog()
		self.assertEqual(dialog.targetChoice.selection, 0)
		self.assertEqual(dialog.roleChoice.selection, 0)
		self.assertEqual(dialog.colorText.value, "#FF0000")
		self.assertEqual(dialog.prioritySpin.value, 50)
		self.assertTrue(dialog.enabledCheck.value)
		dialog._onOk(None)
		self.assertEqual(dialog.rule["context"], "")
		self.assertEqual(dialog.rule["role"], "")
		self.assertEqual(dialog.rule["priority"], 50)
		self.assertTrue(dialog.rule["enabled"])

	def test_ok_collects_the_edited_rule_and_closes_the_dialog(self):
		dialog = self._makeDialog(
			{
				"context": "navigator",
				"role": "LINK",
				"appName": "  myapp  ",
				"windowClassName": "Edit",
				"color": "#00FF00",
				"width": 2,
				"style": "dot",
				"margin": 4,
				"priority": 7,
				"enabled": True,
			},
		)
		dialog._onOk(None)
		self.assertEqual(dialog.modalResults, [wxStub.ID_OK])
		self.assertEqual(dialog.rule["context"], "navigator")
		self.assertEqual(dialog.rule["role"], "LINK")
		self.assertEqual(dialog.rule["appName"], "myapp")
		self.assertEqual(dialog.rule["windowClassName"], "Edit")
		self.assertEqual(dialog.rule["color"], "#00FF00")
		self.assertEqual(dialog.rule["width"], 2)
		self.assertEqual(dialog.rule["style"], "dot")
		self.assertEqual(dialog.rule["margin"], 4)
		self.assertEqual(dialog.rule["priority"], 7)

	def test_invalid_color_keeps_the_dialog_open_without_a_rule(self):
		dialog = self._makeDialog()
		dialog.colorText.SetValue("nope")
		dialog._onOk(None)
		self.assertIsNone(dialog.rule)
		self.assertEqual(dialog.modalResults, [])
		self.assertEqual(len(guiStub.messageBoxes), 1)
		message, title = guiStub.messageBoxes[0]
		self.assertIn("#RRGGBB", message)
		self.assertEqual(title, "Invalid color")

	def test_unknown_role_degrades_to_any_instead_of_failing(self):
		dialog = self._makeDialog({"role": "NOT_A_REAL_ROLE"})
		dialog._onOk(None)
		self.assertEqual(dialog.rule["role"], "")
		self.assertEqual(guiStub.messageBoxes, [])
		self.assertEqual(dialog.modalResults, [wxStub.ID_OK])

	def test_long_text_fields_are_truncated_to_the_configured_limit(self):
		dialog = self._makeDialog()
		dialog.appText.SetValue("a" * 300)
		dialog.windowText.SetValue("b" * 300)
		dialog._onOk(None)
		self.assertEqual(dialog.rule["appName"], "a" * objectTypesMod.MAX_TEXT_FIELD)
		self.assertEqual(dialog.rule["windowClassName"], "b" * objectTypesMod.MAX_TEXT_FIELD)


class VisualToolsPanelTests(SettingsPanelsTestCase):
	def setUp(self):
		super().setUp()
		_resetConf(nvda={"magnifier": {}, "reading": {}})
		self.magnifier = FakeMagnifier()
		self.settings = FakeSettings(enabled=True)
		self.coordinator = FakeCoordinator(settings=self.settings, magnifier=self.magnifier)
		sharedMod.setCoordinator(self.coordinator)

	def _makePanel(self):
		panel = sp.VisualToolsSettingsPanel(FakeWidget())
		panel.makeSettings(FakeBoxSizer(wxStub.VERTICAL))
		return panel

	def test_make_settings_builds_controls_from_coordinator_state(self):
		panel = self._makePanel()
		self.assertTrue(panel.enabledCheck.value)
		self.assertEqual(panel.zoomSpin.value, 200)
		self.assertEqual(panel.stepSpin.value, 50)
		self.assertEqual(panel.filterChoice.selection, 0)
		self.assertTrue(panel.followMouseCheck.value)
		self.assertTrue(panel.followFocusCheck.value)
		self.assertTrue(panel.preferCaretCheck.value)
		self.assertEqual(panel.modeRadio.selection, 0)
		self.assertEqual(panel.intervalSpin.value, 30)
		self.assertTrue(panel.readingSection is not None)
		# The highlighter settings are embedded as a section with its own controls.
		self.assertTrue(panel.highlighterSection is not None)
		self.assertEqual(panel.highlighterSection.colorText.value, "#FF0000")
		self.assertEqual(panel.highlighterSection.widthSpin.value, 3)
		self.assertEqual(panel.highlighterSection.ruleList.name, "Outline rules")
		self.assertEqual(panel.diagnostics.name, "Diagnostics")
		self.assertIn("Active: no", panel.diagnostics.label)

	def test_highlighter_section_is_built_before_reading_section(self):
		self._makePanel()
		labels = [getattr(widget, "label", "") for widget in _createdWidgets]
		self.assertIn("&Enable outline highlighting", labels)
		self.assertIn("Follow the reading position with the magnifier", labels)
		self.assertLess(
			labels.index("&Enable outline highlighting"),
			labels.index("Follow the reading position with the magnifier"),
		)

	def test_on_save_persists_embedded_highlighter_values_with_a_single_config_save(self):
		_resetConf(nvda={"magnifier": {}, "reading": {}}, vision={"nvdaVisualToolsHighlighter": {}})
		panel = self._makePanel()
		panel.highlighterSection.colorText.SetValue("#0000FF")
		panel.highlighterSection.widthSpin.SetValue(9)
		panel.onSave()
		saved = conf.data["vision"]["nvdaVisualToolsHighlighter"]
		self.assertEqual(saved["defaultColor"], "#0000FF")
		self.assertEqual(saved["defaultWidth"], 9)
		self.assertEqual(saved["schemaVersion"], 1)
		# Exactly one config save: the host saves on behalf of all embedded sections.
		self.assertEqual(conf.saveCalls, 1)

	def test_is_valid_rejects_an_invalid_embedded_highlighter_color(self):
		panel = self._makePanel()
		panel.highlighterSection.colorText.SetValue("junk")
		self.assertFalse(panel.isValid())
		panel.highlighterSection.colorText.SetValue("#00FF00")
		self.assertTrue(panel.isValid())

	def test_make_settings_without_a_coordinator_uses_safe_defaults(self):
		sharedMod.setCoordinator(None)
		panel = self._makePanel()
		self.assertFalse(panel.enabledCheck.value)
		self.assertEqual(panel.zoomSpin.value, 200)
		self.assertEqual(panel.diagnostics.label, "Add-on is not initialized.")

	def test_on_save_retries_the_start_of_an_enabled_but_inactive_magnifier(self):
		panel = self._makePanel()
		self.magnifier.isActive = False
		panel.zoomSpin.SetValue(400)
		panel.stepSpin.SetValue(77)
		panel.onSave()
		self.assertIn(("setMagnifierEnabled", True), self.coordinator.calls)
		self.assertEqual(self.settings.zoomLevel, 400)
		self.assertEqual(conf.data["nvdaVisualTools"]["magnifier"]["zoomStep"], 77)
		self.assertEqual(conf.data["nvdaVisualTools"]["magnifier"]["panStepPercent"], 10)
		self.assertEqual(self.settings.colorFilter, "normal")
		self.assertEqual(self.settings.trackingMode, "center")
		self.assertEqual(conf.data["nvdaVisualTools"]["magnifier"]["updateIntervalMs"], 30)
		self.assertEqual(conf.data["nvdaVisualTools"]["reading"]["speechRatePercent"], 100)
		self.assertEqual(conf.saveCalls, 1)
		self.assertEqual(self.magnifier.applyCalls, 1)
		self.assertEqual(uiStub.messages, [])

	def test_on_save_leaves_an_active_magnifier_enabled_state_alone(self):
		self.magnifier.isActive = True
		panel = self._makePanel()
		panel.onSave()
		self.assertEqual(self.coordinator.calls, [])

	def test_on_save_announces_failure_when_the_config_save_raises(self):
		panel = self._makePanel()
		conf.saveError = RuntimeError("synthetic config save failure")
		panel.onSave()
		self.assertEqual(uiStub.messages, ["The magnifier settings could not be applied."])
		# The failure is announced but does not abort applying the live magnifier.
		self.assertEqual(self.magnifier.applyCalls, 1)
		self.assertEqual(conf.saveCalls, 1)

	def test_restore_syncs_highlighter_checkbox_before_ok_apply(self):
		panel = self._makePanel()
		providerControl = FakeProviderControl(FakeProviderInstance())
		panel.highlighterSection._providerControl = providerControl
		panel.highlighterSection.enabledCheck.SetValue(True)
		panel.highlighterSection._enabledInitially = True
		panel._onRestore(None)
		self.assertIn(("restoreBuiltInFeatures",), self.coordinator.calls)
		self.assertFalse(panel.highlighterSection.enabledCheck.value)
		self.assertFalse(panel.highlighterSection._enabledInitially)
		# Restore stopped the provider; a following OK must not re-enable it.
		providerControl.instance = None
		panel.onSave()
		self.assertNotIn(
			("setHighlighterEnabled", True, providerControl),
			self.coordinator.calls,
		)
		self.assertFalse(panel.highlighterSection.enabledCheck.value)

	def test_on_discard_restores_the_enabled_state_from_dialog_open(self):
		panel = self._makePanel()
		self.assertTrue(panel._enabledInitially)
		# The checkbox takes effect immediately; cancel must undo the live change.
		self.settings.enabled = False
		panel.onDiscard()
		self.assertIn(("setMagnifierEnabled", True), self.coordinator.calls)

	def test_on_discard_is_a_noop_when_the_enabled_state_unchanged(self):
		panel = self._makePanel()
		panel.onDiscard()
		self.assertEqual(self.coordinator.calls, [])

	def test_on_discard_without_a_coordinator_is_safe(self):
		sharedMod.setCoordinator(None)
		panel = self._makePanel()
		panel.onDiscard()
		self.assertEqual(uiStub.messages, [])

	def test_enable_checkbox_applies_immediately_and_reports_failures(self):
		panel = self._makePanel()
		panel.enabledCheck.SetValue(False)
		panel._onEnableChanged(None)
		self.assertIn(("setMagnifierEnabled", False), self.coordinator.calls)
		self.assertEqual(uiStub.messages, [])

		def broken(enabled):
			raise RuntimeError("synthetic enable failure")

		self.coordinator.setMagnifierEnabled = broken
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertEqual(uiStub.messages, ["The magnifier settings could not be applied."])

	def test_enable_checkbox_confirms_before_suppressing_active_builtin(self):
		self.settings.enabled = False
		self.magnifier.isActive = False
		self.coordinator.builtInMagnifierActive = True
		guiStub.messageBoxResult = wxStub.NO
		panel = self._makePanel()
		self.assertFalse(panel.enabledCheck.value)
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertEqual(len(guiStub.messageBoxCalls), 1)
		message, title, style, parent = guiStub.messageBoxCalls[0]
		self.assertEqual(title, "Built-in magnifier is active")
		self.assertIn("built-in magnifier", message)
		self.assertIn("will turn off", message)
		self.assertEqual(style, wxStub.YES_NO | wxStub.ICON_WARNING)
		self.assertIs(parent, panel)
		self.assertFalse(panel.enabledCheck.value)
		self.assertEqual(self.coordinator.calls, [])

	def test_enable_checkbox_accepts_confirmed_builtin_suppression(self):
		self.settings.enabled = False
		self.magnifier.isActive = False
		self.coordinator.builtInMagnifierActive = True
		guiStub.messageBoxResult = wxStub.YES
		panel = self._makePanel()
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertTrue(panel.enabledCheck.value)
		self.assertIn(("setMagnifierEnabled", True), self.coordinator.calls)

	def test_enable_checkbox_without_active_builtin_does_not_confirm(self):
		self.settings.enabled = False
		self.magnifier.isActive = False
		panel = self._makePanel()
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertEqual(guiStub.messageBoxCalls, [])
		self.assertIn(("setMagnifierEnabled", True), self.coordinator.calls)

	def test_magnifier_confirmation_dialog_failure_fails_closed(self):
		self.settings.enabled = False
		self.magnifier.isActive = False
		self.coordinator.builtInMagnifierActive = True

		def broken(*args, **kwargs):
			raise RuntimeError("synthetic dialog failure")

		guiStub.messageBoxResult = broken
		panel = self._makePanel()
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertFalse(panel.enabledCheck.value)
		self.assertEqual(self.coordinator.calls, [])

	def test_magnifier_state_probe_failure_still_confirms(self):
		self.settings.enabled = False
		self.magnifier.isActive = False
		panel = self._makePanel()

		def broken():
			raise RuntimeError("synthetic probe failure")

		self.coordinator.isBuiltInMagnifierActive = broken
		guiStub.messageBoxResult = wxStub.NO
		panel.enabledCheck.SetValue(True)
		panel._onEnableChanged(None)
		self.assertEqual(len(guiStub.messageBoxCalls), 1)
		self.assertFalse(panel.enabledCheck.value)
		self.assertEqual(self.coordinator.calls, [])


if __name__ == "__main__":
	unittest.main()
