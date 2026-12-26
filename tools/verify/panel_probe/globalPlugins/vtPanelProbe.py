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

			visualPanel, visualMadeInInit = _buildPanel(settingsPanels.VisualToolsSettingsPanel, frame)
			panels.append(visualPanel)
			visualTexts = _collect_texts(visualPanel)
			result["visualToolsPanel"] = {
				"class": type(visualPanel).__name__,
				"title": getattr(type(visualPanel), "title", ""),
				"description": getattr(type(visualPanel), "panelDescription", ""),
				"madeInInit": visualMadeInInit,
				"texts": visualTexts,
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
						"conflictChoice",
						"announceCheck",
						"restoreButton",
						"readingSection",
						"diagnostics",
					)
				},
				"readingSection": _readingSectionSummary(
					getattr(visualPanel, "readingSection", None),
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
				"conflictChoices": visualPanel.conflictChoice.GetStrings() if hasattr(visualPanel, "conflictChoice") else [],
			}

			highlighterPanel, highlighterMadeInInit = _buildPanel(
				settingsPanels.HighlighterSettingsPanel,
				frame,
				_FakeProviderControl(),
			)
			panels.append(highlighterPanel)
			highlighterTexts = _collect_texts(highlighterPanel)
			result["highlighterPanel"] = {
				"class": type(highlighterPanel).__name__,
				"title": getattr(type(highlighterPanel), "title", ""),
				"description": getattr(type(highlighterPanel), "panelDescription", ""),
				"madeInInit": highlighterMadeInInit,
				"texts": highlighterTexts,
				"ruleListName": highlighterPanel.ruleList.GetName() if hasattr(highlighterPanel, "ruleList") else "",
				"buttonLabels": [button.GetLabel() for button in getattr(highlighterPanel, "_ruleButtons", [])],
				"rulesLoadFailed": bool(getattr(highlighterPanel, "_rulesLoadFailed", False)),
				"hasControls": {
					name: hasattr(highlighterPanel, name)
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
				"colorValue": highlighterPanel.colorText.GetValue() if hasattr(highlighterPanel, "colorText") else "",
				"widthRange": [
					highlighterPanel.widthSpin.GetMin(),
					highlighterPanel.widthSpin.GetMax(),
				] if hasattr(highlighterPanel, "widthSpin") else [],
				"styleChoices": highlighterPanel.styleChoice.GetStrings() if hasattr(highlighterPanel, "styleChoice") else [],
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
