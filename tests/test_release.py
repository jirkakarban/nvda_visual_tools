"""Static release checks: manifest, catalog headers, license, and forbidden constructs."""

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "addon/manifest.ini"
PO = ROOT / "addon/locale/cs/LC_MESSAGES/nvda.po"
POT = ROOT / "addon/locale/nvda.pot"


def _parse_po(path):
	"""Return {msgid: msgstr} for a PO/POT file, handling wrapped multi-line strings."""
	entries = {}
	text = path.read_text(encoding="utf-8")
	for block in re.split(r"\n\s*\n", text):
		lines = [line.strip() for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
		msgid = None
		msgstr = None
		capture = None
		parts = []
		for line in lines:
			if line.startswith("msgid "):
				capture = "msgid"
				parts = [line[len("msgid ") :]]
				msgid = None
			elif line.startswith("msgctxt "):
				capture = "msgctxt"
			elif line.startswith("msgid_plural "):
				capture = "msgid_plural"
			elif line.startswith("msgstr"):
				if capture == "msgid":
					msgid = "".join(ast.literal_eval(part) for part in parts)
				capture = "msgstr"
				parts = [line.split(" ", 1)[1]]
				msgstr = None
			elif line.startswith('"'):
				parts.append(line)
			else:
				continue
			# Flush when a continuation run ends at the next keyword handled above.
		if capture == "msgid":
			msgid = "".join(ast.literal_eval(part) for part in parts)
		elif capture == "msgstr":
			msgstr = "".join(ast.literal_eval(part) for part in parts)
		if msgid:
			entries.setdefault(msgid, msgstr)
	return entries


def _source_translatable_strings():
	strings = set()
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
				strings.add(node.args[0].value)
			elif name == "pgettext" and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
				strings.add(node.args[1].value)
	return strings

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

	def test_provider_releases_gdiplus(self):
		provider = ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		text = provider.read_text(encoding="utf-8")
		self.assertIn("gdiPlusInitialize", text)
		self.assertIn("gdiPlusTerminate", text)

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

	def test_panels_revert_immediate_enable_on_cancel(self):
		panels = (ROOT / "addon/globalPlugins/nvdaVisualTools/settingsPanels.py").read_text(
			encoding="utf-8",
		)
		self.assertEqual(panels.count("\tdef onDiscard(self):"), 2)
		self.assertNotIn("_initialEnabled", panels)
		self.assertIn("self._coordinator.setHighlighterEnabled(self._enabledInitially", panels)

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


class DocumentationTests(unittest.TestCase):
	DOC_IDS = {
		"requirements",
		"magnifier",
		"magnifier-commands",
		"magnifier-settings",
		"highlighting",
		"highlight-settings",
		"rules",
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
			"2026.3.2",
			"NVDA+shift+w",
			"Enable Visual Tools magnifier",
			"Enable outline highlighting",
			"Hide extra caret outline in editable fields",
			"Restore built-in magnifier and highlight",
			"Selected color",
			"#RRGGBB",
			"Outline rule",
			"Priority",
			"Magnifier tracking unavailable",
			"200 ms",
		),
		"cs": (
			"Windows 10 nebo 11",
			"2026.3.2",
			"NVDA+shift+w",
			"Povolit lupu Vizuálních nástrojů",
			"Povolit zvýrazňování obrysů",
			"Skrýt další obrys kurzoru v editačních polích",
			"Obnovit vestavěnou lupu a zvýraznění na obrazovce",
			"Vybraná barva",
			"#RRGGBB",
			"Pravidlo obrysu",
			"Priorita",
			"Sledování lupy není dostupné",
			"200 ms",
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

	def test_catalogs_match_and_cover_all_source_strings(self):
		potEntries = _parse_po(POT)
		poEntries = _parse_po(PO)
		self.assertEqual(set(potEntries) - {""}, set(poEntries) - {""})
		missingFromPot = sorted(_source_translatable_strings() - set(potEntries))
		self.assertEqual(missingFromPot, [])
		missingFromPo = sorted(_source_translatable_strings() - set(poEntries))
		self.assertEqual(missingFromPo, [])
		untranslated = sorted(
			msgid
			for msgid, msgstr in poEntries.items()
			if msgid and (msgstr is None or not msgstr.strip())
		)
		self.assertEqual(untranslated, [])


class SecurityScanTests(unittest.TestCase):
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
