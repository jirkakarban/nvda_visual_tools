# SPDX-License-Identifier: GPL-2.0-or-later
# Test-only NVDA global plugin: constructs the Visual Tools settings panels inside a live NVDA
# process and writes a JSON report for tools/verify/panel-probe.ps1. Never bundled.

import json
import os
import traceback

import wx

import globalPluginHandler
from logHandler import log


class _FakeProviderControl:
	def getProviderInstance(self):
		return None

	def startProvider(self):
		return False

	def terminateProvider(self):
		return False


def _collect_texts(window):
	texts = []

	def walk(widget):
		try:
			for getter in ("GetLabel", "GetName", "GetTitle", "GetHint"):
				getterFunc = getattr(widget, getter, None)
				if callable(getterFunc):
					try:
						value = getterFunc()
					except Exception:
						continue
					if isinstance(value, str) and value:
						texts.append(value)
			children = widget.GetChildren()
		except Exception:
			children = []
		for child in children:
			walk(child)

	walk(window)
	return texts


def _widgetSummary(widget):
	return {
		"class": type(widget).__name__,
		"label": getattr(widget, "GetLabel", lambda: "")(),
		"name": getattr(widget, "GetName", lambda: "")(),
	}


def _buildPanel(panelClass, parent, *args):
	panel = panelClass(parent, *args)
	sizer = wx.BoxSizer(wx.VERTICAL)
	made = hasattr(panel, "enabledCheck")
	if not made:
		panel.makeSettings(sizer)
		panel.SetSizer(sizer)
		panel.Layout()
	return panel, made


def _readValue(shared, path, default=None):
	try:
		return shared.readValue(path, default)
	except Exception:
		return default


def _readingSectionSummary(section):
	if section is None:
		return {"present": False}
	return {
		"present": True,
		"controls": {
			name: hasattr(section, name)
			for name in (
				"followCheck",
				"caretModeChoice",
				"returnCheck",
				"maxSnapshotSpin",
				"rateSpin",
				"granularityChoice",
				"highlightColorText",
				"highlightWidthSpin",
				"tickerPositionChoice",
				"tickerFullscreenCheck",
				"tickerMonitorChoice",
				"tickerWpmSpin",
				"tickerIntervalSpin",
				"tickerFontChoice",
				"tickerFontSizeSpin",
				"tickerForegroundColorText",
				"tickerBackgroundColorText",
				"readerSpeechCheck",
				"readerAutoScrollCheck",
				"readerFullscreenCheck",
				"readerFontChoice",
				"readerFontSizeSpin",
				"readerForegroundColorText",
				"readerBackgroundColorText",
				"readerHighlightColorText",
				"diagnostics",
			)
		},
		"diagnosticsLabel": section.diagnostics.GetLabel() if hasattr(section, "diagnostics") else "",
		"diagnosticsName": section.diagnostics.GetName() if hasattr(section, "diagnostics") else "",
		"granularityChoices": section.granularityChoice.GetStrings()
		if hasattr(section, "granularityChoice")
		else [],
		"caretModeChoices": section.caretModeChoice.GetStrings()
		if hasattr(section, "caretModeChoice")
		else [],
		"tickerPositionChoices": section.tickerPositionChoice.GetStrings()
		if hasattr(section, "tickerPositionChoice")
		else [],
		"tickerMonitorChoices": section.tickerMonitorChoice.GetStrings()
		if hasattr(section, "tickerMonitorChoice")
		else [],
		"tickerFontChoice": section.tickerFontChoice.GetStringSelection()
		if hasattr(section, "tickerFontChoice")
		else "",
		"tickerFontCount": section.tickerFontChoice.GetCount()
		if hasattr(section, "tickerFontChoice")
		else 0,
		"rateRange": [section.rateSpin.GetMin(), section.rateSpin.GetMax()]
		if hasattr(section, "rateSpin")
		else [],
		"maxSnapshotRange": [section.maxSnapshotSpin.GetMin(), section.maxSnapshotSpin.GetMax()]
		if hasattr(section, "maxSnapshotSpin")
		else [],
		"highlightWidthRange": [section.highlightWidthSpin.GetMin(), section.highlightWidthSpin.GetMax()]
		if hasattr(section, "highlightWidthSpin")
		else [],
		"tickerWpmRange": [section.tickerWpmSpin.GetMin(), section.tickerWpmSpin.GetMax()]
		if hasattr(section, "tickerWpmSpin")
		else [],
		"tickerIntervalRange": [section.tickerIntervalSpin.GetMin(), section.tickerIntervalSpin.GetMax()]
		if hasattr(section, "tickerIntervalSpin")
		else [],
		"tickerFontSizeRange": [section.tickerFontSizeSpin.GetMin(), section.tickerFontSizeSpin.GetMax()]
		if hasattr(section, "tickerFontSizeSpin")
		else [],
		"readerFontChoice": section.readerFontChoice.GetStringSelection()
		if hasattr(section, "readerFontChoice")
		else "",
		"readerFontCount": section.readerFontChoice.GetCount()
		if hasattr(section, "readerFontChoice")
		else 0,
		"readerFontSizeRange": [section.readerFontSizeSpin.GetMin(), section.readerFontSizeSpin.GetMax()]
		if hasattr(section, "readerFontSizeSpin")
		else [],
	}


def _highlighterSectionSummary(section):
	if section is None:
		return {"present": False}
	return {
		"present": True,
		"class": type(section).__name__,
		"providerControlClass": type(getattr(section, "_providerControl", None)).__name__,
		"boxLabel": section.boxSizer.GetStaticBox().GetLabel() if hasattr(section, "boxSizer") else "",
		"controls": {
			name: hasattr(section, name)
			for name in (
				"enabledCheck",
				"highlightFocusCheck",
				"highlightNavigatorCheck",
				"highlightBrowseModeCheck",
				"highlightReviewCheck",
				"colorText",
				"widthSpin",
				"styleChoice",
				"marginSpin",
				"suppressCaretCheck",
				"ruleList",
			)
		},
		"targetStates": {
			name: bool(getattr(section, name).GetValue())
			for name in (
				"highlightFocusCheck",
				"highlightNavigatorCheck",
				"highlightBrowseModeCheck",
				"highlightReviewCheck",
			)
			if hasattr(section, name) and hasattr(getattr(section, name), "GetValue")
		},
		"ruleListName": section.ruleList.GetName() if hasattr(section, "ruleList") else "",
		"buttonLabels": [button.GetLabel() for button in getattr(section, "_ruleButtons", [])],
		"rulesLoadFailed": bool(getattr(section, "_rulesLoadFailed", False)),
		"colorValue": section.colorText.GetValue() if hasattr(section, "colorText") else "",
		"widthRange": [
			section.widthSpin.GetMin(),
			section.widthSpin.GetMax(),
		] if hasattr(section, "widthSpin") else [],
		"styleChoices": section.styleChoice.GetStrings() if hasattr(section, "styleChoice") else [],
	}


_TRANSLATION_MSGS = (
	"Outline Highlighting",
	"Highlighted targets",
	"Highlight &system focus",
	"Highlight &navigator object",
	"Highlight &browse mode cursor",
	"Highlight &review cursor",
	"Built-in magnifier is active",
	"Built-in Visual Highlight is active",
	"NVDA's built-in magnifier is active. Enabling the Visual Tools magnifier will turn off "
	"the built-in magnifier for this session. It will be restored when you disable the "
	"Visual Tools magnifier or exit NVDA.\n\n"
	"Do you want to continue?",
	"NVDA's built-in Visual Highlight is active. Enabling the Visual Tools highlighter will "
	"turn off the built-in Visual Highlight for this session. It will be restored when you "
	"disable the Visual Tools highlighter or exit NVDA.\n\n"
	"Do you want to continue?",
)


def _collectSectionLabels(panel):
	"""Return static box labels in sizer order (used to verify section ordering)."""
	labels = []

	def walk(sizer):
		try:
			children = list(sizer.GetChildren())
		except Exception:
			return
		for item in children:
			try:
				child = item.GetSizer()
			except Exception:
				child = None
			if child is None:
				continue
			getStaticBox = getattr(child, "GetStaticBox", None)
			if callable(getStaticBox):
				try:
					label = getStaticBox().GetLabel()
				except Exception:
					label = ""
				if label:
					labels.append(label)
			walk(child)

	try:
		root = panel.GetSizer()
	except Exception:
		root = None
	if root is not None:
		walk(root)
	return labels


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	def __init__(self):
		super().__init__()
		self._done = False
		wx.CallLater(2500, self._run)

	def _run(self):
		if self._done:
			return
		self._done = True
		outPath = os.environ.get("VT_PANEL_PROBE_OUT", "")
		if not outPath:
			# Fallback: the probe add-on is staged at <config>\addons\vtPanelProbe\globalPlugins.
			addonRoot = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
			outPath = os.path.join(os.path.dirname(addonRoot), "panel-probe.json")
		result = {"ok": False, "errors": []}
		frame = None
		panels = []
		dialogs = []
		try:
			from globalPlugins.nvdaVisualTools import settingsPanels, shared

			frame = wx.Frame(None)
			result["coordinatorAvailable"] = shared.getCoordinator() is not None
			translateFunc = getattr(settingsPanels, "_", None)
			translations = {}
			for msgid in _TRANSLATION_MSGS:
				try:
					translations[msgid] = translateFunc(msgid) if callable(translateFunc) else ""
				except Exception:
					translations[msgid] = ""
			result["translations"] = translations

			visualPanel, visualMadeInInit = _buildPanel(settingsPanels.VisualToolsSettingsPanel, frame)
			panels.append(visualPanel)
			visualTexts = _collect_texts(visualPanel)
			result["visualToolsPanel"] = {
				"class": type(visualPanel).__name__,
				"title": getattr(type(visualPanel), "title", ""),
				"description": getattr(type(visualPanel), "panelDescription", ""),
				"madeInInit": visualMadeInInit,
				"texts": visualTexts,
				"sectionOrder": _collectSectionLabels(visualPanel),
				"hasControls": {
					name: hasattr(visualPanel, name)
					for name in (
						"enabledCheck",
						"zoomSpin",
						"stepSpin",
						"filterChoice",
						"panSpin",
						"followMouseCheck",
						"followFocusCheck",
						"followReviewCheck",
						"followNavigatorCheck",
						"preferCaretCheck",
						"modeRadio",
						"intervalSpin",
						"overviewSpin",
						"announceCheck",
						"restoreButton",
						"readingSection",
						"diagnostics",
					)
				},
				"readingSection": _readingSectionSummary(
					getattr(visualPanel, "readingSection", None),
				),
				"highlighterSection": _highlighterSectionSummary(
					getattr(visualPanel, "highlighterSection", None),
				),
				"diagnosticsLabel": visualPanel.diagnostics.GetLabel() if hasattr(visualPanel, "diagnostics") else "",
				"diagnosticsName": visualPanel.diagnostics.GetName() if hasattr(visualPanel, "diagnostics") else "",
				"zoomRange": [
					visualPanel.zoomSpin.GetMin(),
					visualPanel.zoomSpin.GetMax(),
				] if hasattr(visualPanel, "zoomSpin") else [],
				"zoomValue": visualPanel.zoomSpin.GetValue() if hasattr(visualPanel, "zoomSpin") else None,
				"filterChoices": visualPanel.filterChoice.GetStrings() if hasattr(visualPanel, "filterChoice") else [],
				"modeChoices": visualPanel.modeRadio.GetStrings() if hasattr(visualPanel, "modeRadio") else [],
			}

			highlighterStub, stubMadeInInit = _buildPanel(
				settingsPanels.HighlighterSettingsPanel,
				frame,
				_FakeProviderControl(),
			)
			panels.append(highlighterStub)
			stubTexts = _collect_texts(highlighterStub)
			result["highlighterStubPanel"] = {
				"class": type(highlighterStub).__name__,
				"title": getattr(type(highlighterStub), "title", ""),
				"description": getattr(type(highlighterStub), "panelDescription", ""),
				"madeInInit": stubMadeInInit,
				"texts": stubTexts,
				# The Vision entry is a redirect: it must expose no editable controls.
				"editableControls": {
					name: hasattr(highlighterStub, name)
					for name in (
						"enabledCheck",
						"colorText",
						"widthSpin",
						"styleChoice",
						"marginSpin",
						"suppressCaretCheck",
						"ruleList",
					)
				},
			}

			ruleDialog = settingsPanels.RuleDialog(frame)
			dialogs.append(ruleDialog)
			result["ruleDialog"] = {
				"title": ruleDialog.GetTitle(),
				"texts": _collect_texts(ruleDialog),
				"defaults": {
					"color": ruleDialog.colorText.GetValue(),
					"priority": ruleDialog.prioritySpin.GetValue(),
					"width": ruleDialog.widthSpin.GetValue(),
					"margin": ruleDialog.marginSpin.GetValue(),
					"enabled": ruleDialog.enabledCheck.GetValue(),
					"targetChoices": ruleDialog.targetChoice.GetStrings(),
					"roleCount": ruleDialog.roleChoice.GetCount(),
					"styleChoices": ruleDialog.styleChoice.GetStrings(),
				},
			}
			result["ok"] = True
		except Exception:
			result["errors"].append(traceback.format_exc())
		finally:
			for dialog in dialogs:
				try:
					dialog.Destroy()
				except Exception:
					pass
			for panel in panels:
				try:
					panel.Destroy()
				except Exception:
					pass
			if frame is not None:
				try:
					frame.Destroy()
				except Exception:
					pass
			if outPath:
				try:
					with open(outPath, "w", encoding="utf-8") as stream:
						json.dump(result, stream, ensure_ascii=False, indent=1)
				except Exception:
					log.error("vtPanelProbe: could not write result file", exc_info=True)
