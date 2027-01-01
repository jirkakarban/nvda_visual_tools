# SPDX-License-Identifier: GPL-2.0-or-later
"""Static release checks: manifest, catalog headers, license, and forbidden constructs."""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "addon/manifest.ini"
PO = ROOT / "addon/locale/cs/LC_MESSAGES/nvda.po"
POT = ROOT / "addon/locale/nvda.pot"


def _evalPoParts(parts):
	return "".join(ast.literal_eval(part) for part in parts)


def _parse_po(path):
	"""Return {(msgctxt, msgid): entry-data} for a PO/POT file, with plural forms."""
	entries = {}
	text = path.read_text(encoding="utf-8")
	for block in re.split(r"\n\s*\n", text):
		ctx = None
		msgid = None
		plural = None
		msgstr = None
		msgstrPlural = {}
		key = None
		parts = []

		def flush():
			nonlocal ctx, msgid, plural, msgstr, key, parts
			if key is None:
				return
			value = _evalPoParts(parts)
			if key == "ctx":
				ctx = value
			elif key == "msgid":
				msgid = value
			elif key == "plural":
				plural = value
			elif key == "msgstr":
				msgstr = value
			elif isinstance(key, tuple):
				msgstrPlural[key[1]] = value
			key = None
			parts = []

		for raw in block.splitlines():
			line = raw.strip()
			if not line or line.startswith("#"):
				continue
			if line.startswith("msgctxt "):
				flush()
				key = "ctx"
				parts = [line[len("msgctxt ") :]]
			elif line.startswith("msgid_plural "):
				flush()
				key = "plural"
				parts = [line[len("msgid_plural ") :]]
			elif line.startswith("msgid "):
				flush()
				key = "msgid"
				parts = [line[len("msgid ") :]]
			elif line.startswith("msgstr[") and "]" in line:
				flush()
				index = int(line[len("msgstr[") : line.index("]")])
				key = ("msgstr_plural", index)
				parts = [line.split(" ", 1)[1]]
			elif line.startswith("msgstr "):
				flush()
				key = "msgstr"
				parts = [line[len("msgstr ") :]]
			elif line.startswith('"'):
				parts.append(line)
		flush()
		if msgid:
			entries[(ctx, msgid)] = {
				"msgstr": msgstr,
				"msgid_plural": plural,
				"msgstr_plural": msgstrPlural,
			}
	return entries


def _source_translatable_strings():
	keys = set()
	pluralIds = set()
	for path in (ROOT / "addon").rglob("*.py"):
		if "__pycache__" in path.parts:
			continue
		tree = ast.parse(path.read_text(encoding="utf-8"))
		for node in ast.walk(tree):
			if not isinstance(node, ast.Call):
				continue
			func = node.func
			name = func.id if isinstance(func, ast.Name) else (func.attr if isinstance(func, ast.Attribute) else None)
			if name == "_" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
				keys.add((None, node.args[0].value))
			elif name == "pgettext" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
				context = node.args[0].value if isinstance(node.args[0], ast.Constant) else ""
				keys.add((context, node.args[1].value))
			elif name == "ngettext" and len(node.args) >= 3 and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
				keys.add((None, node.args[0].value))
				pluralIds.add(node.args[0].value)
	return keys, pluralIds

FORBIDDEN = (
	r"\beval\s*\(",
	r"\bexec\s*\(",
	r"\bpickle\b",
	r"\bmarshal\b",
	r"\bsubprocess\b",
	r"\bos\.system\b",
	r"\bsocket\b",
	r"\burllib\b",
	r"\bsmtplib\b",
	r"\bSendInput\b",
	r"\bkeybd_event\b",
	r"\bmouse_event\b",
	r"\bSetWindowsHookEx\b",
	r"\bOpenProcess\b",
	r"\bReadProcessMemory\b",
	r"\bWriteProcessMemory\b",
	r"\bCreateRemoteThread\b",
	r"\bwinreg\b",
	r"\bLoadLibrary\b",
	r"\bShellExecute\b",
	r"\bhttp\b",
	r"\byaml\.load\s*\(",
	r"(?<!re\.)\bcompile\s*\(",
)


def manifest_values():
	values = {}
	for line in MANIFEST.read_text(encoding="utf-8").splitlines():
		if "=" not in line or line.lstrip().startswith("#"):
			continue
		key, value = line.split("=", 1)
		values[key.strip()] = value.strip().strip('"')
	return values


class ManifestTests(unittest.TestCase):
	def test_required_fields(self):
		values = manifest_values()
		for key in (
			"name",
			"summary",
			"version",
			"description",
			"author",
			"url",
			"docFileName",
			"minimumNVDAVersion",
			"lastTestedNVDAVersion",
			"changelog",
		):
			self.assertIn(key, values, key)
		self.assertRegex(values["version"], r"^\d+\.\d+\.\d+$")
		for key in ("minimumNVDAVersion", "lastTestedNVDAVersion"):
			self.assertRegex(values[key], r"^\d{4}\.\d+\.\d+$", key)
		minimum = tuple(int(part) for part in values["minimumNVDAVersion"].split("."))
		tested = tuple(int(part) for part in values["lastTestedNVDAVersion"].split("."))
		self.assertLessEqual(minimum, tested)
		# Snapshot of nvaccess/addon-datastore-transform/nvdaAPIVersions.json at release time.
		self.assertIn(values["minimumNVDAVersion"], {"2026.1.0"})
		self.assertIn(values["lastTestedNVDAVersion"], {"2026.1.0", "2026.2.0"})
		self.assertTrue(values["url"].startswith("https://"))
		self.assertIn("<", values["author"])
		self.assertIn(">", values["author"])

	def test_documentation_files_exist(self):
		doc_file = manifest_values()["docFileName"]
		for language in ("en", "cs"):
			self.assertTrue((ROOT / "addon/doc" / language / doc_file).is_file())

	def test_license_file_exists(self):
		self.assertTrue((ROOT / "COPYING.txt").is_file())

	def test_gettext_template_exists(self):
		self.assertTrue((ROOT / "addon/locale/nvda.pot").is_file())

	def test_community_and_legal_files_exist(self):
		for relative in (
			"COPYING.txt",
			"SECURITY.md",
			"CONTRIBUTING.md",
			"CODE_OF_CONDUCT.md",
			"THIRD_PARTY_NOTICES.md",
			".github/workflows/ci.yml",
			".opencode/skills/nvda-addon-specialist/LICENSE",
		):
			self.assertTrue((ROOT / relative).is_file(), relative)

	def test_third_party_skill_license_notice(self):
		licenseText = (ROOT / ".opencode/skills/nvda-addon-specialist/LICENSE").read_text(
			encoding="utf-8",
		)
		self.assertIn("MIT License", licenseText)
		self.assertIn("Copyright (c) 2026 Taylor Arndt", licenseText)
		notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
		self.assertIn("Community-Access/accessibility-agents", notices)
		self.assertIn("MIT License", notices)
		self.assertIn("Copyright (c) 2026 Taylor Arndt", notices)
		self.assertIn("not included in the built `.nvda-addon`", notices)

	def test_readme_disclaimers_and_community_links(self):
		text = (ROOT / "README.md").read_text(encoding="utf-8")
		for snippet in (
			"not affiliated with or endorsed by",
			"NV Access",
			"not legal advice",
			"Copyright (C) 2026 Jiri Karban",
			"SECURITY.md",
			"CONTRIBUTING.md",
			"CODE_OF_CONDUCT.md",
			"THIRD_PARTY_NOTICES.md",
			"GPL-2.0-or-later",
		):
			self.assertIn(snippet, text)

	def test_provider_uses_shared_render_service_without_gdiplus_termination(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		self.assertIn("renderService", text)
		self.assertIn("acquireLease", text)
		self.assertNotIn("gdiPlusTerminate", text)
		self.assertNotIn("_gdiPlusTokenOwner", text)
		service = ROOT / "addon/globalPlugins/nvdaVisualTools/renderService.py"
		serviceText = service.read_text(encoding="utf-8")
		self.assertIn("gdiPlusInitialize", serviceText)
		self.assertNotIn("gdiPlusTerminate(", serviceText.replace("never calls gdiPlusTerminate()", ""))
		self.assertIn("gdiPlusTerminateCalls", serviceText)

	def test_highlighter_set_item_calls_have_required_arguments(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		tree = ast.parse(provider.read_text(encoding="utf-8"))
		for node in ast.walk(tree):
			if not isinstance(node, ast.Call):
				continue
			func = node.func
			if isinstance(func, ast.Attribute) and func.attr == "_setItem":
				self.assertGreaterEqual(len(node.args), 3, ast.dump(node))

	def test_optional_math_extension_point_is_guarded(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		self.assertIn('getattr(extensionPoints, "post_mathNavigation"', text)

	def test_magnifier_transform_fallback_for_nvda_2026_1(self):
		compat = (ROOT / "addon/globalPlugins/nvdaVisualTools/nvdaCompat.py").read_text(
			encoding="utf-8",
		)
		self.assertIn('ctypes.WinDLL("Magnification"', compat)
		self.assertIn("def magSetFullscreenTransform", compat)
		self.assertIn("def magSetInputTransform", compat)

	def test_screen_curtain_preserves_shared_magnification_api(self):
		base = (ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/base.py").read_text(
			encoding="utf-8",
		)
		fullscreen = (
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/fullscreen.py"
		).read_text(encoding="utf-8")
		self.assertIn("stop(persist=False, releaseApi=False)", base)
		self.assertIn("releasePreservedInitialization", base)
		self.assertIn("def releasePreservedInitialization", fullscreen)

	def test_highlighter_refreshes_review_outline_outside_edit_fields(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		self.assertIn("and self._isEditableFocus()", text)
		self.assertIn("newRect = nvdaCompat.visionUtil.getContextRect(context)", text)

	def test_highlighter_recovers_hidden_popup_focus(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		compat = (ROOT / "addon/globalPlugins/nvdaVisualTools/nvdaCompat.py").read_text(
			encoding="utf-8",
		)
		self.assertIn("winUser.isWindowVisible", text)
		self.assertIn("winUser.getGUIThreadInfo(0).hwndFocus", text)
		self.assertIn("def _focusObject(", text)
		self.assertIn("def objectFromFocusedWindow", compat)
		self.assertIn("getNVDAObjectFromEvent", compat)

	def test_color_swatch_has_accessible_name(self):
		panels = (ROOT / "addon/globalPlugins/nvdaVisualTools/settingsPanels.py").read_text(
			encoding="utf-8",
		)
		self.assertIn('swatch.SetLabel(_("Selected color"))', panels)

	def test_magnifier_overview_cancels_silently_and_zoom_ends_it(self):
		base = (ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/base.py").read_text(
			encoding="utf-8",
		)
		spotlight = (
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/spotlight.py"
		).read_text(encoding="utf-8")
		self.assertIn("def cancel(self)", spotlight)
		self.assertIn("self._overview.cancel()", base)
		self.assertNotIn("self._overview.stop()", base)
		self.assertIn("self._endOverviewForDirectViewCommand()", base)

	def test_magnifier_filter_rate_limit_and_tracking_announcement(self):
		base = (ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/base.py").read_text(
			encoding="utf-8",
		)
		self.assertIn("filterChangeAllowed", base)
		self.assertIn("Magnifier tracking unavailable", base)
		self.assertIn("takeUnavailableAnnouncement", base)
		self.assertIn("screenCurtainEnabled()", base)
		fullscreen = (
			ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/fullscreen.py"
		).read_text(encoding="utf-8")
		self.assertIn("self._lastTransform = parameters", fullscreen)
		self.assertIn("self._lastFilter", fullscreen)

	def test_highlighter_keeps_outline_on_transient_context_failure(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		self.assertIn("context rectangle unavailable", text)
		self.assertIn("keep the last", text)

	def test_last_error_never_persists_raw_exception_text(self):
		base = (ROOT / "addon/globalPlugins/nvdaVisualTools/magnifier/base.py").read_text(
			encoding="utf-8",
		)
		self.assertNotIn("lastError = str(", base)
		self.assertNotIn("lastError = str(error)", base)
		self.assertIn('_("The magnifier stopped because of repeated errors.")', base)
		coordinator = (ROOT / "addon/globalPlugins/nvdaVisualTools/coordinator.py").read_text(
			encoding="utf-8",
		)
		self.assertNotIn("lastError = str(", coordinator)

	def test_rule_load_failure_does_not_overwrite_rules(self):
		panels = (ROOT / "addon/globalPlugins/nvdaVisualTools/settingsPanels.py").read_text(
			encoding="utf-8",
		)
		self.assertIn("self._rulesLoadFailed", panels)
		self.assertIn("if not self._rulesLoadFailed:", panels)

	def test_panels_enable_checkbox_semantics(self):
		panels = (ROOT / "addon/globalPlugins/nvdaVisualTools/settingsPanels.py").read_text(
			encoding="utf-8",
		)
		# Only the magnifier panel applies enable immediately and reverts on Cancel; the
		# embedded highlighter section has an explicit no-op onDiscard and only asks for
		# confirmation when its checkbox is checked while the built-in is active.
		self.assertEqual(panels.count("\tdef onDiscard(self):"), 2)
		self.assertIn("Cancel is a safe no-op", panels)
		self.assertEqual(panels.count("\tdef _onEnableChanged(self, event):"), 1)
		self.assertEqual(panels.count("self.enabledCheck.Bind(wx.EVT_CHECKBOX"), 2)
		self.assertIn("def _onEnabledToggled(self, event):", panels)
		self.assertNotIn("_initialEnabled", panels)
		self.assertIn("def _applyEnabledState(self, enabled):", panels)
		# Both enable paths confirm before suppressing an active NVDA built-in feature.
		self.assertIn("_confirmBuiltInTakeover(self, \"magnifier\")", panels)
		self.assertIn("_confirmBuiltInTakeover(self._parent, \"highlighter\")", panels)

	def test_global_plugin_gestures_are_unique(self):
		plugin = ROOT / "addon/globalPlugins/nvdaVisualTools/__init__.py"
		tree = ast.parse(plugin.read_text(encoding="utf-8"))
		gestures = []
		for node in ast.walk(tree):
			if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
				continue
			for decorator in node.decorator_list:
				if not isinstance(decorator, ast.Call):
					continue
				if not isinstance(decorator.func, ast.Name) or decorator.func.id != "script":
					continue
				for keyword in decorator.keywords:
					if keyword.arg == "gesture" and isinstance(keyword.value, ast.Constant):
						gestures.append(keyword.value.value)
		self.assertTrue(gestures)
		self.assertEqual(len(gestures), len(set(gestures)))

	def test_suppression_flags_are_per_feature(self):
		coordinator = ROOT / "addon/globalPlugins/nvdaVisualTools/coordinator.py"
		text = coordinator.read_text(encoding="utf-8")
		self.assertIn('"suppressMagnifier"', text)
		self.assertIn('"suppressHighlighter"', text)
		install = (ROOT / "addon/installTasks.py").read_text(encoding="utf-8")
		self.assertIn("suppressMagnifier", install)
		self.assertIn("suppressHighlighter", install)

	def test_single_visual_tools_category_embeds_reading_section(self):
		plugin = (ROOT / "addon/globalPlugins/nvdaVisualTools/__init__.py").read_text(
			encoding="utf-8",
		)
		self.assertEqual(plugin.count("categoryClasses.append("), 1)
		self.assertIn("VisualToolsSettingsPanel", plugin)
		panels = (ROOT / "addon/globalPlugins/nvdaVisualTools/settingsPanels.py").read_text(
			encoding="utf-8",
		)
		self.assertIn("readingSettingsPanel.ReadingSettingsSection", panels)
		self.assertIn("Magnifier, reading, and outline highlighting settings", panels)
		# The highlighter settings are embedded in the same panel, writing the same
		# vision config keys as before the move (configuration compatibility).
		self.assertIn("HighlighterSettingsSection", panels)
		self.assertIn('base = ("vision", "nvdaVisualToolsHighlighter")', panels)
		# Outline highlighting is presented before the reading modes in the panel.
		self.assertLess(
			panels.index("self.highlighterSection = HighlighterSettingsSection("),
			panels.index("self.readingSection = readingSettingsPanel.ReadingSettingsSection("),
		)
		# The provider entry under Settings → Vision stays as a redirect stub.
		self.assertIn(
			"Outline highlighting is now configured under Settings → Visual Tools.",
			panels,
		)
		provider = (
			ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		).read_text(encoding="utf-8")
		self.assertIn("def getSettingsPanelClass", provider)
		readingPanel = (
			ROOT / "addon/globalPlugins/nvdaVisualTools/readingSettingsPanel.py"
		).read_text(encoding="utf-8")
		self.assertIn('label=_("Reading")', readingPanel)
		self.assertIn("def isValid(self):", readingPanel)
		self.assertIn("def onSave(self):", readingPanel)

	def test_reading_config_spec_includes_fullscreen_keys(self):
		text = (ROOT / "addon/globalPlugins/nvdaVisualTools/shared.py").read_text(encoding="utf-8")
		readingSpec = text.split('"reading": {', 1)[1].split('HIGHLIGHTER_PROVIDER_SPEC', 1)[0]
		self.assertGreaterEqual(readingSpec.count('"fullscreen": "boolean(default=false)"'), 2)

	def test_reading_default_gestures_and_unbound_optional_commands(self):
		plugin = ROOT / "addon/globalPlugins/nvdaVisualTools/__init__.py"
		tree = ast.parse(plugin.read_text(encoding="utf-8"))
		gestures = {}
		scripts = set()
		for node in ast.walk(tree):
			if not isinstance(node, ast.FunctionDef):
				continue
			if not node.name.startswith("script_"):
				continue
			scripts.add(node.name)
			for decorator in node.decorator_list:
				if not isinstance(decorator, ast.Call):
					continue
				if not isinstance(decorator.func, ast.Name) or decorator.func.id != "script":
					continue
				for keyword in decorator.keywords:
					if keyword.arg == "gesture" and isinstance(keyword.value, ast.Constant):
						gestures[node.name] = keyword.value.value
		self.assertEqual(gestures.get("script_toggleReadingInPlace"), "kb:NVDA+control+shift+h")
		self.assertEqual(gestures.get("script_toggleReadingTicker"), "kb:NVDA+control+shift+b")
		self.assertEqual(gestures.get("script_toggleReadingDocumentReader"), "kb:NVDA+control+shift+v")
		self.assertEqual(gestures.get("script_toggleReadingPause"), "kb:NVDA+control+shift+enter")
		self.assertEqual(gestures.get("script_stopReading"), "kb:NVDA+control+shift+x")
		for optional in (
			"script_nextReadingSentence",
			"script_previousReadingSentence",
			"script_nextReadingParagraph",
			"script_previousReadingParagraph",
			"script_increaseReadingRate",
			"script_decreaseReadingRate",
			"script_followReadingPosition",
			"script_returnToReadingPosition",
			"script_continueReadingAfterSnapshot",
		):
			self.assertIn(optional, scripts)
			self.assertNotIn(optional, gestures)

	def test_manifest_descriptions_mention_reading_and_locale_manifest_matches(self):
		values = manifest_values()
		self.assertIn("Read from Here", values["description"])
		self.assertIn("Ticker", values["description"])
		self.assertIn("Document Reader", values["description"])
		csManifest = (ROOT / "addon/locale/cs/manifest.ini").read_text(encoding="utf-8")
		self.assertIn("description", csManifest)
		self.assertIn("Číst odtud", csManifest)
		self.assertIn("Běžící řádek", csManifest)
		self.assertIn("Čtečka dokumentů", csManifest)
		self.assertEqual(set(manifest_values()), {"summary", "description", "changelog", "author", "url", "docFileName", "minimumNVDAVersion", "lastTestedNVDAVersion", "version", "name"})

	def test_reading_privacy_no_content_logging_or_persistence(self):
		readingDir = ROOT / "addon/globalPlugins/nvdaVisualTools/reading"
		for path in list(readingDir.glob("*.py")) + [
			ROOT / "addon/globalPlugins/nvdaVisualTools/readingSettingsPanel.py",
		]:
			text = path.read_text(encoding="utf-8")
			self.assertNotIn("log.exception", text, path.name)
			self.assertNotIn("print(", text, path.name)
		forbidden = ("clipboard", "OpenClipboard", "SendInput", "ocr", "OCR")
		for name in (
			"controller.py",
			"source.py",
			"speech.py",
			"inPlace.py",
			"ticker.py",
			"readerWindow.py",
			"readingOverlay.py",
			"model.py",
			"settings.py",
		):
			text = (readingDir / name).read_text(encoding="utf-8")
			self.assertNotRegex(text, r"(?m)^\s*(?:import|from)\s+_magnifier", name)
			for token in forbidden:
				self.assertNotIn(token, text, f"{name}: {token}")
		# Session/document state is never persisted: only the static settings schema keys exist.
		settingsText = (readingDir / "settings.py").read_text(encoding="utf-8")
		for key in ("sessionId", "documentText", "bookmark", "caretPosition"):
			self.assertNotIn(key, settingsText)
		# installTasks tears down live reading/rendering before config restoration.
		install = (ROOT / "addon/installTasks.py").read_text(encoding="utf-8")
		self.assertIn("shutdownForRemoval", install)
		self.assertIn("shared.getCoordinator()", install)


class DocumentationTests(unittest.TestCase):
	DOC_IDS = {
		"requirements",
		"magnifier",
		"magnifier-commands",
		"magnifier-settings",
		"highlighting",
		"highlight-settings",
		"rules",
		"reading",
		"reading-commands",
		"reading-settings",
		"built-in",
		"troubleshooting",
		"limitations",
		"privacy",
		"uninstall",
		"localization",
		"license",
	}
	REQUIRED_TEXT = {
		"en": (
			"Windows 10 or 11",
			"2026.3.3",
			"NVDA+shift+w",
			"Enable Visual Tools magnifier",
			"Enable outline highlighting",
			"Highlighted targets",
			"Highlight system focus",
			"Highlight navigator object",
			"Highlight browse mode cursor",
			"Highlight review cursor",
			"Hide extra caret outline in editable fields",
			"Restore built-in magnifier and highlight",
			"Selected color",
			"#RRGGBB",
			"Outline rule",
			"Priority",
			"Magnifier tracking unavailable",
			"200 ms",
			"Read from Here",
			"NVDA+control+shift+h",
			"NVDA+control+shift+b",
			"NVDA+control+shift+v",
			"NVDA+control+shift+enter",
			"NVDA+control+shift+x",
			"Virtual reading",
			"Reading highlight granularity",
			"Ticker",
			"Ticker position",
			"Ticker speed (words per minute)",
			"Full-screen Ticker",
			"Document Reader",
			"Full-screen Document Reader",
			"Document Reader font",
			"Document Reader foreground / background / highlight color (#RRGGBB)",
			"Play/Pause",
			"Manual",
			"ReLive",
			"Reading paused because the source changed.",
		),
		"cs": (
			"Windows 10 nebo 11",
			"2026.3.3",
			"NVDA+shift+w",
			"Povolit lupu Vizuálních nástrojů",
			"Povolit zvýrazňování obrysů",
			"Zvýrazňované cíle",
			"Zvýraznit systémový fokus",
			"Zvýraznit prohlížený objekt",
			"Zvýraznit kurzor v režimu prohlížení",
			"Zvýraznit čtecí kurzor",
			"Skrýt další obrys kurzoru v editačních polích",
			"Obnovit vestavěnou lupu a zvýraznění na obrazovce",
			"Vybraná barva",
			"#RRGGBB",
			"Pravidlo obrysu",
			"Priorita",
			"Sledování lupy není dostupné",
			"200 ms",
			"Číst odtud",
			"NVDA+control+shift+h",
			"NVDA+control+shift+b",
			"NVDA+control+shift+enter",
			"NVDA+control+shift+x",
			"Virtuální čtení",
			"Granularita zvýraznění čtení",
			"Běžící řádek",
			"Umístění běžícího řádku",
			"Rychlost běžícího řádku (slova za minutu)",
			"Běžící řádek na celou obrazovku",
			"Čtečka dokumentů",
			"NVDA+control+shift+v",
			"Čtečka dokumentů na celou obrazovku",
			"Písmo Čtečky dokumentů",
			"zvýraznění Čtečky dokumentů (#RRGGBB)",
			"Přehrát/Pozastavit",
			"Ruční",
			"ReLive",
			"Čtení bylo pozastaveno, protože se změnil zdroj.",
		),
	}

	def _doc(self, language):
		doc_file = manifest_values()["docFileName"]
		return (ROOT / "addon/doc" / language / doc_file).read_text(encoding="utf-8")

	def test_documentation_covers_configuration_and_navigation(self):
		for language, required in self.REQUIRED_TEXT.items():
			text = self._doc(language)
			self.assertIn(f'<html lang="{language}">', text)
			ids = set(re.findall(r'\bid="([^"]+)"', text))
			self.assertEqual(ids, self.DOC_IDS, language)
			hrefs = set(re.findall(r'\bhref="#([^"]+)"', text))
			self.assertTrue(hrefs, language)
			self.assertLessEqual(hrefs, ids, language)
			for snippet in required:
				self.assertIn(snippet, text, f"{language}: {snippet}")
			self.assertNotIn("2026.3.1", text)
			self.assertNotIn("example.com", text)

	def test_documentation_includes_disclaimers_and_security_contact(self):
		en = self._doc("en")
		cs = self._doc("cs")
		for text in (en, cs):
			self.assertIn("Copyright (C) 2026 Jiri Karban", text)
			self.assertIn("NV Access", text)
			self.assertIn("SECURITY.md", text)
			self.assertIn("blob/master/SECURITY.md", text)
		self.assertIn("not affiliated with", en)
		self.assertIn("endorsed by NV Access", en)
		self.assertIn("není spojen", cs)
		self.assertIn("NV Access", cs)


class CatalogTests(unittest.TestCase):
	def test_catalog_header_has_real_contacts(self):
		text = PO.read_text(encoding="utf-8")
		self.assertIn('"Language: cs\\n"', text)
		self.assertIn("Plural-Forms: nplurals=3", text)
		self.assertIn("Report-Msgid-Bugs-To: https://", text)
		self.assertNotIn("example.com", text)
		self.assertNotIn("Last-Translator: Jirka <", text)

	def test_tracking_unavailable_message_is_localized(self):
		text = PO.read_text(encoding="utf-8")
		self.assertRegex(
			text,
			r'msgid "Magnifier tracking unavailable"\nmsgstr "Sledování lupy není dostupné"',
		)
		pot = POT.read_text(encoding="utf-8")
		self.assertIn('msgid "Magnifier tracking unavailable"', pot)

	def test_highlighter_sections_and_builtin_warnings_are_localized(self):
		poEntries = _parse_po(PO)
		potEntries = _parse_po(POT)
		expected = {
			(None, "Outline Highlighting"): "Zvýrazňování obrysů",
			(None, "Highlighted targets"): "Zvýrazňované cíle",
			(None, "Highlight &system focus"): "Zvýraznit &systémový fokus",
			(None, "Highlight &navigator object"): "Zvýraznit prohlížený &objekt",
			(None, "Highlight &browse mode cursor"): "Zvýraznit kurzor v režimu &prohlížení",
			(None, "Highlight &review cursor"): "Zvýraznit č&tecí kurzor",
			(None, "Built-in magnifier is active"): "Vestavěná lupa je aktivní",
			(None, "Built-in Visual Highlight is active"): "Vestavěné zvýraznění na obrazovce je aktivní",
		}
		for key, translation in expected.items():
			self.assertEqual(poEntries[key].get("msgstr"), translation)
			self.assertIn(key, potEntries)
			self.assertEqual(potEntries[key].get("msgstr"), "")
		magnifierMessage = poEntries[
			(
				None,
				"NVDA's built-in magnifier is active. Enabling the Visual Tools magnifier will turn off "
				"the built-in magnifier for this session. It will be restored when you disable the "
				"Visual Tools magnifier or exit NVDA.\n\nDo you want to continue?",
			)
		].get("msgstr")
		self.assertTrue(magnifierMessage.startswith("Vestavěná lupa NVDA je aktivní."))
		self.assertIn("Chcete pokračovat?", magnifierMessage)
		highlighterMessage = poEntries[
			(
				None,
				"NVDA's built-in Visual Highlight is active. Enabling the Visual Tools highlighter will "
				"turn off the built-in Visual Highlight for this session. It will be restored when you "
				"disable the Visual Tools highlighter or exit NVDA.\n\nDo you want to continue?",
			)
		].get("msgstr")
		self.assertTrue(highlighterMessage.startswith("Vestavěné zvýraznění na obrazovce NVDA je aktivní."))
		self.assertIn("Chcete pokračovat?", highlighterMessage)

	def test_czech_catalog_has_no_replacement_mark_corruption(self):
		text = PO.read_text(encoding="utf-8")
		self.assertNotIn("??", text)
		segment = text.split('msgctxt "reading diagnostic speech"', 1)[1].split(
			"#. Translators: Shown when the reading highlight color field is invalid.",
			1,
		)[0]
		self.assertNotIn("?", segment)

	def test_catalogs_match_and_cover_all_source_strings(self):
		potEntries = _parse_po(POT)
		poEntries = _parse_po(PO)
		self.assertEqual(set(potEntries), set(poEntries))
		sourceKeys, pluralIds = _source_translatable_strings()
		missingFromPot = sorted(sourceKeys - set(potEntries))
		self.assertEqual(missingFromPot, [])
		missingFromPo = sorted(sourceKeys - set(poEntries))
		self.assertEqual(missingFromPo, [])
		untranslated = []
		missingPlural = []
		for key, entry in poEntries.items():
			msgstr = entry.get("msgstr")
			if key[1] in pluralIds:
				forms = entry.get("msgstr_plural") or {}
				if not entry.get("msgid_plural") or not forms or any(not value.strip() for value in forms.values()):
					missingPlural.append(key)
			elif msgstr is None or not msgstr.strip():
				untranslated.append(key)
		self.assertEqual(sorted(untranslated), [])
		self.assertEqual(sorted(missingPlural), [])
		for pluralId in pluralIds:
			self.assertIn((None, pluralId), potEntries)
			self.assertTrue(potEntries[(None, pluralId)].get("msgid_plural"))


class SecurityScanTests(unittest.TestCase):
	def test_logaudit_exercises_all_reading_modes_with_unique_markers(self):
		runner = (ROOT / "tools/logaudit/run.ps1").read_text(encoding="utf-8")
		for token in (
			"markerA",
			"markerC",
			"markerB",
			"reading-probe-control.json",
			"reading-probe.json",
			"vtLogAuditProbe",
		):
			self.assertIn(token, runner)
		probe = (
			ROOT / "tools/logaudit/probe/globalPlugins/vtLogAuditProbe.py"
		).read_text(encoding="utf-8")
		for token in ("_stepA", "_stepC", "_stepB", "markersConsumed", "reading controller"):
			self.assertIn(token, probe)
		fixture = (ROOT / "tools/logaudit/fixture.ps1").read_text(encoding="utf-8")
		self.assertIn("System.Windows.Forms.TextBox", fixture)
		self.assertIn("Document Reader", fixture)

	def test_live_ui_fixtures_declare_dpi_awareness(self):
		# WinForms fixtures must match NVDA's DPI-awareness so screen coordinates, Edit
		# boundingRects, and screenshot assertions agree at non-100% display scaling.
		for relative in (
			"tools/reading/text_fixture.ps1",
			"tools/ticker/text_fixture.ps1",
			"tools/reader/text_fixture.ps1",
			"tools/logaudit/fixture.ps1",
			"tools/m3/button.ps1",
			"tools/m3/run.ps1",
		):
			text = (ROOT / relative).read_text(encoding="utf-8")
			self.assertIn("SetProcessDPIAware", text, relative)

	def test_forbidden_constructs(self):
		hits = []
		for path in (ROOT / "addon").rglob("*.py"):
			if "__pycache__" in path.parts:
				continue
			text = path.read_text(encoding="utf-8")
			for pattern in FORBIDDEN:
				for match in re.finditer(pattern, text):
					line = text.count("\n", 0, match.start()) + 1
					hits.append(f"{path.relative_to(ROOT)}:{line}: {match.group(0)}")
		self.assertEqual(hits, [])


if __name__ == "__main__":
	unittest.main()
