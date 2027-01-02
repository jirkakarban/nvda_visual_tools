# SPDX-License-Identifier: GPL-2.0-or-later
"""Unit tests for reading settings, source, speech, and controller state machine (M7)."""

import builtins
import importlib.util
import sys
import threading
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


def _loadReadingModules():
	saved = {
		name: sys.modules.get(name)
		for name in ("addonHandler", "vt_m7pkg", "vt_m7pkg.reading")
	}
	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None
	sys.modules["addonHandler"] = addonHandler
	parent = types.ModuleType("vt_m7pkg")
	parent.__path__ = []
	reading = types.ModuleType("vt_m7pkg.reading")
	reading.__path__ = [str(ROOT / "addon/globalPlugins/nvdaVisualTools/reading")]
	sys.modules["vt_m7pkg"] = parent
	sys.modules["vt_m7pkg.reading"] = reading
	parent.reading = reading
	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	modules = {}
	try:
		for name in ("model", "settings", "source", "speech", "controller"):
			spec = importlib.util.spec_from_file_location(
				f"vt_m7pkg.reading.{name}",
				ROOT / f"addon/globalPlugins/nvdaVisualTools/reading/{name}.py",
			)
			module = importlib.util.module_from_spec(spec)
			sys.modules[spec.name] = module
			setattr(reading, name, module)
			spec.loader.exec_module(module)
			modules[name] = module
	finally:
		if oldUnderscore is None:
			del builtins._
		else:
			builtins._ = oldUnderscore
		for name, old in saved.items():
			if old is None:
				sys.modules.pop(name, None)
			else:
				sys.modules[name] = old
		for name in list(sys.modules):
			if name.startswith("vt_m7pkg"):
				sys.modules.pop(name, None)
	return SimpleNamespace(**modules)


MODS = _loadReadingModules()
model = MODS.model
settingsMod = MODS.settings
sourceMod = MODS.source
speechMod = MODS.speech
controllerMod = MODS.controller


class FakeEvent:
	def __init__(self):
		self.handlers = []
		self.events = []

	def register(self, handler):
		self.handlers.append(handler)

	def unregister(self, handler):
		if handler in self.handlers:
			self.handlers.remove(handler)

	def notify(self, **kwargs):
		self.events.append(kwargs)
		for handler in list(self.handlers):
			handler(**kwargs)


def _spanFor(text, units, position):
	position = max(0, min(position, len(text)))
	for start, end in units:
		if start <= position < end:
			return start, end
	if position == len(text):
		if units:
			return units[-1]
		return len(text), len(text)
	# position at boundary/whitespace: choose next unit if it starts at position
	for start, end in units:
		if start >= position:
			return start, end
	return position, position


def _units(text, name):
	import re

	if name == "word":
		return [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
	if name == "sentence":
		spans = []
		start = 0
		for match in re.finditer(r"[.!?]+(?:\s+|$)", text):
			spans.append((start, match.end()))
			start = match.end()
		if start < len(text):
			spans.append((start, len(text)))
		return spans or [(0, len(text))]
	if name == "line":
		spans = []
		start = 0
		for index, char in enumerate(text):
			if char == "\n":
				spans.append((start, index + 1))
				start = index + 1
		if start < len(text):
			spans.append((start, len(text)))
		return spans or [(0, len(text))]
	if name == "paragraph":
		return _units(text, "line")
	return [(0, len(text))]


class FakeTextInfo:
	"""Small public-surface TextInfo substitute with codepoint mapping and units."""

	def __init__(self, text="", start=0, end=0, obj=None, failure=None):
		self._text = text
		self.start = start
		self.end = end
		self.obj = obj
		self.failure = failure
		self.caretUpdates = 0

	@property
	def isCollapsed(self):
		return self.start == self.end

	@property
	def text(self):
		if self.failure == "text":
			raise RuntimeError("synthetic failure")
		return self._text[self.start:self.end]

	@property
	def bookmark(self):
		return (self.start, self.end)

	@property
	def boundingRects(self):
		return []

	def copy(self):
		return FakeTextInfo(self._text, self.start, self.end, self.obj, self.failure)

	def collapse(self, end=False):
		if end:
			self.start = self.end
		else:
			self.end = self.start

	def compareEndPoints(self, other, which):
		if which == "startToStart":
			diff = self.start - other.start
		elif which == "startToEnd":
			diff = self.start - other.end
		elif which == "endToStart":
			diff = self.end - other.start
		elif which == "endToEnd":
			diff = self.end - other.end
		else:
			raise ValueError("bad end point")
		return -1 if diff < 0 else (1 if diff > 0 else 0)

	def setEndPoint(self, other, which):
		if which == "startToStart":
			self.start = other.start
		elif which == "startToEnd":
			self.start = other.end
		elif which == "endToStart":
			self.end = other.start
		elif which == "endToEnd":
			self.end = other.end
		else:
			raise ValueError("bad end point")
		if self.start > self.end:
			if which.startswith("start"):
				self.end = self.start
			else:
				self.start = self.end

	def expand(self, unit):
		start, end = _spanFor(self._text, _units(self._text, unit), self.start)
		self.start, self.end = start, end

	def move(self, unit, direction, endPoint=None):
		if direction == 0:
			return 0
		spans = _units(self._text, unit)
		if direction > 0:
			target = self.end
			moved = 0
			for _ in range(direction):
				for start, end in spans:
					if start >= target:
						target = end
						moved += 1
						break
				else:
					break
			self.start = self.end = target
			return moved
		target = self.start
		moved = 0
		for _ in range(-direction):
			candidate = None
			for start, end in spans:
				if end <= target:
					candidate = start
				else:
					break
			if candidate is None:
				break
			target = candidate
			moved -= 1
		self.start = self.end = target
		return moved

	def moveToCodepointOffset(self, codepointOffset):
		if self.failure == "mapping":
			raise RuntimeError("mapping synthetic failure with text SECRET")
		if self.failure == "wrong_mapping":
			return FakeTextInfo(self._text, self.start, self.start, self.obj)
		newPosition = self.start + codepointOffset
		return FakeTextInfo(self._text, newPosition, newPosition, self.obj)

	def updateCaret(self):
		self.caretUpdates += 1
		if self.obj is not None:
			self.obj.lastCaret = (self.start, self.end)


TEXTINFOS = SimpleNamespace(
	POSITION_SELECTION="selection",
	POSITION_CARET="caret",
	POSITION_ALL="all",
	POSITION_FIRST="first",
	POSITION_LAST="last",
	UNIT_CHARACTER="character",
	UNIT_WORD="word",
	UNIT_LINE="line",
	UNIT_SENTENCE="sentence",
	UNIT_PARAGRAPH="paragraph",
	UNIT_READINGCHUNK="readingChunk",
)

CONTROL_TYPES = SimpleNamespace(
	State=SimpleNamespace(PROTECTED="PROTECTED", EDITABLE="EDITABLE"),
	Role=SimpleNamespace(PASSWORDEDIT="PASSWORDEDIT", EDITABLETEXT="EDITABLETEXT", BUTTON="BUTTON"),
)


class FakeFocus:
	def __init__(self, text="Hello world. Second sentence.", selection=None, protected=False, windowStyle=0, role="EDITABLETEXT", states=()):
		self.text = text
		self.selection = selection
		self.isProtected = protected
		self.windowStyle = windowStyle
		self.role = SimpleNamespace(name=role)
		self.states = set(states)
		self.lastCaret = None
		self.info = FakeTextInfo(text, 0, 0, obj=self)

	def makeTextInfo(self, position):
		if position == TEXTINFOS.POSITION_SELECTION:
			if self.selection is not None:
				start, end = self.selection
			else:
				start = end = 0
			return FakeTextInfo(self.text, start, end, self.info.obj)
		if position == TEXTINFOS.POSITION_ALL:
			return FakeTextInfo(self.text, 0, len(self.text), self.info.obj)
		if position == TEXTINFOS.POSITION_CARET:
			start = 0
			return FakeTextInfo(self.text, start, start, self.info.obj)
		if position == TEXTINFOS.POSITION_FIRST:
			return FakeTextInfo(self.text, 0, 0, self.info.obj)
		if position == TEXTINFOS.POSITION_LAST:
			return FakeTextInfo(self.text, len(self.text), len(self.text), self.info.obj)
		return FakeTextInfo(self.text, 0, 0, self.info.obj)


class FakeApi:
	def __init__(self, focus=None, caret=None, review=None, foreground=None):
		self.focus = focus
		self.caret = caret
		self.review = review
		self.foreground = foreground

	def getFocusObject(self):
		return self.focus

	def getCaretPosition(self):
		return self.caret

	def getReviewPosition(self):
		return self.review

	def getForegroundObject(self):
		return self.foreground


class SettingsTests(unittest.TestCase):
	def test_defaults_and_roundtrip(self):
		settings, errors = settingsMod.parse_reading_settings({})
		self.assertEqual(errors, [])
		self.assertEqual(settings.schemaVersion, 1)
		self.assertTrue(settings.followMagnifier)
		self.assertEqual(settings.sourceCaretMode, "virtual")
		self.assertFalse(settings.returnToSourceOnStop)
		self.assertEqual(settings.maxSnapshotCharacters, 250000)
		self.assertEqual(settings.speechRatePercent, 100)
		self.assertEqual(settings.inPlace.highlightGranularity, "word")
		self.assertEqual(settings.ticker.position, "bottom")
		self.assertFalse(settings.ticker.fullscreen)
		self.assertEqual(settings.reader.fontFamily, "Segoe UI")
		self.assertFalse(settings.reader.fullscreen)
		roundtrip, errors = settingsMod.parse_reading_settings(settings.to_config_dict())
		self.assertEqual(errors, [])
		self.assertEqual(roundtrip, settings)

	def test_fuzz_invalid_values_fall_back_per_field(self):
		raw = {
			"schemaVersion": "9",
			"followMagnifier": "maybe",
			"sourceCaretMode": "caret",
			"returnToSourceOnStop": "yes",
			"maxSnapshotCharacters": "99999999",
			"speechRatePercent": "notanumber",
			"inPlace": {
				"highlightGranularity": "line",
				"highlightColor": "red",
				"highlightWidth": "0",
			},
			"ticker": {
				"position": "centre",
				"monitor": "secondary",
				"fullscreen": "maybe",
				"wordsPerMinute": "-1",
				"updateIntervalMs": "1000",
				"fontFamily": "C:\\Windows\\Fonts\\evil.ttf",
				"fontSizePt": "999",
				"foregroundColor": "#FFFFFF",
				"backgroundColor": "#000000",
			},
			"reader": {
				"speechEnabled": "maybe",
				"autoScroll": "bad",
				"fullscreen": "bad",
				"fontFamily": "Tahoma",
				"fontSizePt": "12",
				"foregroundColor": "#abcdef",
				"backgroundColor": "#123456",
				"highlightColor": "nope",
			},
		}
		settings, errors = settingsMod.parse_reading_settings(raw)
		self.assertIn("schemaVersion", errors)
		self.assertIn("followMagnifier", errors)
		self.assertIn("sourceCaretMode", errors)
		self.assertIn("inPlace.highlightColor", errors)
		self.assertIn("ticker.fontFamily", errors)
		self.assertIn("ticker.fullscreen", errors)
		self.assertIn("reader.speechEnabled", errors)
		self.assertIn("reader.fullscreen", errors)
		self.assertEqual(settings.schemaVersion, 1)
		self.assertTrue(settings.followMagnifier)
		self.assertEqual(settings.sourceCaretMode, "virtual")
		self.assertTrue(settings.returnToSourceOnStop)
		self.assertEqual(settings.maxSnapshotCharacters, 250000)
		self.assertEqual(settings.speechRatePercent, 100)
		self.assertEqual(settings.inPlace.highlightGranularity, "word")
		self.assertEqual(settings.inPlace.highlightColor, "#FFFF00")
		self.assertEqual(settings.ticker.position, "center")
		self.assertEqual(settings.ticker.monitor, "source")
		self.assertFalse(settings.ticker.fullscreen)
		self.assertEqual(settings.ticker.fontFamily, "Segoe UI")
		self.assertFalse(settings.reader.fullscreen)
		self.assertEqual(settings.reader.fontFamily, "Tahoma")
		self.assertEqual(settings.reader.fontSizePt, 12)
		self.assertEqual(settings.reader.foregroundColor, "#ABCDEF")
		self.assertEqual(settings.reader.backgroundColor, "#123456")
		self.assertEqual(settings.reader.highlightColor, "#FFFF00")

	def test_fullscreen_settings_parse_and_roundtrip(self):
		raw = {
			"ticker": {"fullscreen": "yes"},
			"reader": {"fullscreen": True},
		}
		settings, errors = settingsMod.parse_reading_settings(raw)
		self.assertEqual(errors, [])
		self.assertTrue(settings.ticker.fullscreen)
		self.assertTrue(settings.reader.fullscreen)
		roundtrip, errors = settingsMod.parse_reading_settings(settings.to_config_dict())
		self.assertEqual(errors, [])
		self.assertTrue(roundtrip.ticker.fullscreen)
		self.assertTrue(roundtrip.reader.fullscreen)

	def test_section_type_failure_does_not_raise(self):
		settings, errors = settingsMod.parse_reading_settings("not-a-section")
		self.assertIn("section", errors)
		self.assertEqual(settings, settingsMod.ReadingSettings())
		settings, errors = settingsMod.parse_reading_settings({"inPlace": "broken"})
		self.assertIn("inPlace.section", errors)
		self.assertEqual(settings.inPlace.highlightGranularity, "word")

	def test_config_validator_exceptions_fail_soft_per_field(self):
		class RaisingSection:
			def __contains__(self, key):
				raise ValueError("malformed validator value")

			def get(self, key, default=None):
				raise ValueError("malformed validator value")

		settings, errors = settingsMod.parse_reading_settings(RaisingSection())
		self.assertEqual(settings, settingsMod.ReadingSettings())
		self.assertIn("followMagnifier", errors)
		self.assertIn("maxSnapshotCharacters", errors)
		self.assertNotIn("raising validator value", " ".join(errors))

		settings, errors = settingsMod.parse_reading_settings(
			{"ticker": RaisingSection(), "reader": RaisingSection()},
		)
		self.assertEqual(settings.ticker, settingsMod.TickerSettings())
		self.assertEqual(settings.reader, settingsMod.ReaderSettings())
		self.assertIn("ticker.fontFamily", errors)
		self.assertIn("reader.fontFamily", errors)

	def test_font_validation_requires_installed_families_when_available(self):
		raw = {
			"ticker": {"fontFamily": "Definitely Not Installed"},
			"reader": {"fontFamily": "tahoma"},
		}
		settings, errors = settingsMod.parse_reading_settings(
			raw,
			installed_fonts=["Segoe UI", "Tahoma"],
		)
		self.assertIn("ticker.fontFamily", errors)
		self.assertNotIn("reader.fontFamily", errors)
		self.assertEqual(settings.ticker.fontFamily, "Segoe UI")
		self.assertEqual(settings.reader.fontFamily, "Tahoma")


class SourceTests(unittest.TestCase):
	def test_protected_check_includes_es_password_style_for_edit(self):
		obj = FakeFocus(protected=False, windowStyle=sourceMod.ES_PASSWORD, role="EDITABLETEXT")
		self.assertTrue(sourceMod.isProtectedObject(obj, CONTROL_TYPES))
		self.assertFalse(sourceMod.isProtectedObject(FakeFocus(protected=False, windowStyle=0x20, role="BUTTON"), CONTROL_TYPES))
		self.assertTrue(sourceMod.isProtectedObject(FakeFocus(protected=True), CONTROL_TYPES))
		self.assertTrue(
			sourceMod.isProtectedObject(FakeFocus(states={CONTROL_TYPES.State.PROTECTED}), CONTROL_TYPES),
		)
		self.assertTrue(
			sourceMod.isProtectedObject(FakeFocus(role="PASSWORDEDIT"), CONTROL_TYPES),
		)

	def test_placeholder_only_text_is_not_readable(self):
		self.assertFalse(sourceMod.hasReadableText("\ufffc"))
		self.assertFalse(sourceMod.hasReadableText(" \u200b\u200c\u200d\u2060\ufeff\n"))
		self.assertTrue(sourceMod.hasReadableText("\ufffc Hello"))
		self.assertTrue(sourceMod.hasReadableText("Příliš"))
		# A Firefox document exposing only an object replacement character must not be
		# accepted as a usable review start position or emitted as a reading chunk.
		text = "\ufffc"
		focus = FakeFocus(text, selection=(0, 0))
		review = FakeTextInfo(text, 0, 0, focus)
		api = FakeApi(focus=focus, caret=None, review=review, foreground=focus)
		with self.assertRaises(sourceMod.SourceError) as raised:
			sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(raised.exception.reason, "unavailable")
		source = sourceMod.ReadingSource(
			FakeTextInfo(text, 0, 0, focus),
			textInfos=TEXTINFOS,
			kind="caret",
			object=focus,
		)
		self.assertIsNone(source.next_chunk())

	def test_protected_focus_refused_before_any_textinfo_or_extraction(self):
		class GuardFocus(FakeFocus):
			def makeTextInfo(self, position):
				raise AssertionError("must not call makeTextInfo")

		focus = GuardFocus(protected=True)
		api = FakeApi(focus=focus)
		with self.assertRaises(sourceMod.SourceError) as raised:
			sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(raised.exception.reason, "protected")

	def test_start_position_priority_selection_caret_review_and_stale_review(self):
		text = "Hello world. Second sentence."
		focus = FakeFocus(text, selection=(0, 13))
		api = FakeApi(focus=focus, caret=FakeTextInfo(text, 2, 2, focus), review=None, foreground=focus)
		resolved = sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(resolved.kind, "selection")
		self.assertTrue(resolved.selectionRange)
		self.assertEqual(resolved.limitInfo.text, "")

		focus = FakeFocus(text, selection=(0, 0))
		caret = FakeTextInfo(text, 2, 2, focus)
		api = FakeApi(focus=focus, caret=caret, review=None, foreground=focus)
		resolved = sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(resolved.kind, "caret")

		focus = FakeFocus(text, selection=(0, 0))
		staleObj = SimpleNamespace(parent=None, role=SimpleNamespace(name="DOCUMENT"))
		review = FakeTextInfo(text, 3, 3, staleObj)
		api = FakeApi(focus=focus, caret=None, review=review, foreground=SimpleNamespace(parent=None))
		with self.assertRaises(sourceMod.SourceError) as raised:
			sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(raised.exception.reason, "unavailable")

		review = FakeTextInfo(text, 3, 3, focus)
		api = FakeApi(focus=focus, caret=None, review=review, foreground=focus)
		resolved = sourceMod.resolve_start_position(api, TEXTINFOS, CONTROL_TYPES)
		self.assertEqual(resolved.kind, "review")

	def test_chunks_cover_text_and_map_words_and_generation(self):
		text = "PrvnĂ­ vÄ›ta. DruhĂˇ vÄ›ta s đź€ a e\u0301.\nTĹ™etĂ­ odstavec."
		info = FakeTextInfo(text, 0, 0)
		start = FakeTextInfo(text, 0, 0)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=500)
		chunks = []
		while True:
			chunk = source.next_chunk()
			if chunk is None:
				break
			chunks.append(chunk)
		self.assertEqual("".join(chunk.text for chunk in chunks), text)
		self.assertGreaterEqual(len(chunks), 2)
		first = chunks[0]
		self.assertTrue(first.words)
		rangeInfo = source.resolve_word(first, 0)
		self.assertIsNotNone(rangeInfo)
		span = first.words[0]
		self.assertEqual(rangeInfo.text, first.text[span.start:span.end])
		self.assertIsNone(source.resolve_range(first, -1, 2))
		self.assertIsNone(source.resolve_range(first, 0, len(first.text) + 1))
		self.assertIsNone(source.resolve_word(first, 999))
		oldGeneration = source.generation
		source.invalidate("foreground")
		self.assertGreater(source.generation, oldGeneration)
		self.assertIsNone(source.resolve_word(first, 0))
		self.assertIsNone(source.next_chunk())

	def test_mapping_failure_rolls_back_without_mutating(self):
		text = "Hello world."
		start = FakeTextInfo(text, 0, 0, failure="mapping")
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS)
		chunk = source.next_chunk()
		self.assertIsNotNone(chunk)
		self.assertIsNone(source.resolve_word(chunk, 0))
		# Replace chunk segment with one returning wrong text.
		chunk.rangeInfo = FakeTextInfo(text, 0, len(text), failure="wrong_mapping")
		self.assertIsNone(source.resolve_word(chunk, 0))

	def test_oversized_single_word_fails_closed(self):
		text = "X" * 50
		start = FakeTextInfo(text, 0, 0)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=10)
		with self.assertRaises(sourceMod.SourceError) as raised:
			source.next_chunk()
		self.assertEqual(raised.exception.reason, "chunk_too_large")

	def test_backward_seek_chunk_fails_closed_on_hostile_move(self):
		text = "Hello world. Second sentence."
		source = sourceMod.ReadingSource(FakeTextInfo(text, 0, 0), textInfos=TEXTINFOS)
		first = source.next_chunk()
		second = source.next_chunk()
		self.assertIsNotNone(first)
		self.assertIsNotNone(second)

		class RaisingCopyInfo(FakeTextInfo):
			def copy(self):
				return self

			def move(self, unit, direction, endPoint=None):
				raise RuntimeError("hostile move")

		# A raising backward move fails closed without corrupting the source.
		second.rangeInfo = RaisingCopyInfo(text, second.rangeInfo.start, second.rangeInfo.end)
		self.assertIsNone(source.seek_chunk(second, -1))
		# No previous unit at the very start of the document also fails closed.
		second.rangeInfo = FakeTextInfo(text, 0, first.rangeInfo.end)
		self.assertIsNone(source.seek_chunk(second, -1))

	def test_next_chunk_terminates_on_pathological_never_readable_source(self):
		# A hostile TextInfo that always yields an advancing but unreadable range must
		# terminate through the bounded iteration guard instead of hanging NVDA.
		class HostileInfo(FakeTextInfo):
			def __init__(self, start=0, end=0):
				super().__init__(text="", start=start, end=end)

			def copy(self):
				return HostileInfo(self.start, self.end)

			@property
			def text(self):
				return " "

			def expand(self, unit):
				self.end = self.start + 1

		source = sourceMod.ReadingSource(HostileInfo(0, 0), textInfos=TEXTINFOS)
		self.assertIsNone(source.next_chunk())
		self.assertTrue(source._finished)

	def test_own_caret_guard(self):
		now = [10.0]
		guard = sourceMod.OwnCaretGuard(timeout=0.25, clock=lambda: now[0])
		guard.expect()
		# One updateCaret can emit multiple caret/selection events within the window.
		self.assertTrue(guard.consume())
		self.assertTrue(guard.consume())
		guard.expect()
		now[0] = 11.0
		self.assertFalse(guard.consume())
		self.assertFalse(guard.consume())

	def test_is_password_capability_is_refused_before_extraction(self):
		class PasswordFocus(FakeFocus):
			isPassword = True

			def makeTextInfo(self, position):
				raise AssertionError("must not call makeTextInfo")

		with self.assertRaises(sourceMod.SourceError) as raised:
			sourceMod.resolve_start_position(
				FakeApi(focus=PasswordFocus()),
				TEXTINFOS,
				CONTROL_TYPES,
			)
		self.assertEqual(raised.exception.reason, "protected")

	def test_embedded_protected_range_is_refused_before_text_is_read(self):
		reads = []

		class ProtectedFieldInfo(FakeTextInfo):
			def copy(self):
				info = ProtectedFieldInfo(
					self._text,
					self.start,
					self.end,
					self.obj,
					self.failure,
				)
				info._reads = reads
				return info

			def moveToCodepointOffset(self, offset):
				info = ProtectedFieldInfo(self._text, self.start + offset, self.start + offset, self.obj)
				info._reads = reads
				return info

			def getTextWithFields(self, formatConfig=None):
				return [
					SimpleNamespace(command="controlStart", field={"role": "PASSWORDEDIT"}),
					SimpleNamespace(command="controlEnd", field={}),
				]

			@property
			def text(self):
				reads.append((self.start, self.end))
				return super().text

		text = "ordinary text then secret"
		start = ProtectedFieldInfo(text, 0, 0)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=200)
		with self.assertRaises(sourceMod.SourceError) as raised:
			source.next_chunk()
		self.assertEqual(raised.exception.reason, "protected")
		self.assertEqual(reads, [])

	def test_oversized_candidate_is_capped_without_materializing_full_text(self):
		reads = []

		class TrackingTextInfo(FakeTextInfo):
			def copy(self):
				info = TrackingTextInfo(
					self._text,
					self.start,
					self.end,
					self.obj,
					self.failure,
				)
				info._reads = reads
				return info

			def moveToCodepointOffset(self, offset):
				info = TrackingTextInfo(self._text, self.start + offset, self.start + offset, self.obj)
				info._reads = reads
				return info

			@property
			def text(self):
				reads.append(self.end - self.start)
				return super().text

		text = "X" * 5000
		start = TrackingTextInfo(text, 0, 0)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=10)
		with self.assertRaises(sourceMod.SourceError) as raised:
			source.next_chunk()
		self.assertEqual(raised.exception.reason, "chunk_too_large")
		self.assertEqual(reads, [])

	def test_bounded_snapshot_cap_continuation_and_non_mutating_endpoint(self):
		text = "První věta. Druhá věta. Třetí věta. Čtvrtá věta."
		focus = FakeFocus(text)
		start = FakeTextInfo(text, 0, 0, obj=focus)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=200)
		snapshot = source.load_snapshot(20)
		self.assertTrue(snapshot.truncated)
		self.assertGreaterEqual(len(snapshot.chunks), 1)
		self.assertLessEqual(snapshot.totalCharacters, 20)
		self.assertEqual(snapshot.generation, source.generation)
		self.assertEqual("".join(chunk.text for chunk in snapshot.chunks), text[: snapshot.totalCharacters])
		self.assertIsNone(focus.lastCaret)
		self.assertNotIn("První", repr(snapshot))
		firstGeneration = source.generation
		continued = source.continue_after_snapshot(snapshot)
		self.assertEqual(continued.generation, firstGeneration + 1)
		rest = continued.load_snapshot(1000)
		self.assertGreaterEqual(rest.totalCharacters, 1)
		self.assertEqual(snapshot.chunks[0].generation, firstGeneration)
		self.assertEqual(rest.chunks[0].generation, continued.generation)
		self.assertIsNone(focus.lastCaret)
		# Every chunk maps its words through its own retained live range.
		for chunk in list(snapshot.chunks) + list(rest.chunks):
			sourceForChunk = source if chunk in snapshot.chunks else continued
			mapped = sourceForChunk.resolve_word(chunk, 0)
			self.assertIsNotNone(mapped)
			span = chunk.words[0]
			self.assertEqual(mapped.text, chunk.text[span.start:span.end])
		# Snapshot repr never leaks document text or live objects.
		self.assertNotIn("Druhá", repr(rest))

	def test_snapshot_trims_oversized_first_chunk_and_continues_from_endpoint(self):
		text = "Alpha beta gamma delta."
		focus = FakeFocus(text)
		start = FakeTextInfo(text, 0, 0, obj=focus)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=100)
		snapshot = source.load_snapshot(10)
		self.assertTrue(snapshot.truncated)
		self.assertEqual(snapshot.totalCharacters, 10)
		self.assertEqual(snapshot.chunks[0].text, "Alpha beta")
		self.assertEqual(snapshot.chunks[0].words[1], model.WordSpan(6, 10))
		rest = source.continue_after_snapshot(snapshot).load_snapshot(100)
		self.assertEqual(rest.totalCharacters, len(text) - 10)
		self.assertTrue(rest.chunks[0].text.startswith(" "))
		self.assertEqual(rest.chunks[0].text.strip(), "gamma delta.")
		self.assertIsNone(focus.lastCaret)

	def test_snapshot_selection_limit_and_stale_endpoint_fail_closed(self):
		text = "First sentence. Second sentence."
		start = FakeTextInfo(text, 0, 0)
		limit = FakeTextInfo(text, 15, 15)
		source = sourceMod.ReadingSource(start, limit, textInfos=TEXTINFOS)
		snapshot = source.load_snapshot(1000)
		self.assertFalse(snapshot.truncated)
		self.assertEqual("".join(chunk.text for chunk in snapshot.chunks), text[:15])
		self.assertIsNotNone(snapshot.endpointInfo)
		# Invalidated source and missing endpoint fail closed.
		source.invalidate("source changed")
		with self.assertRaises(sourceMod.SourceError) as raised:
			source.continue_after_snapshot(snapshot)
		self.assertEqual(raised.exception.reason, "stale")
		source2 = sourceMod.ReadingSource(FakeTextInfo(text, 0, 0), textInfos=TEXTINFOS)
		snapshot2 = model.SourceSnapshot(
			chunks=(),
			generation=source2.generation,
			endpointInfo=None,
		)
		with self.assertRaises(sourceMod.SourceError) as raised:
			source2.continue_after_snapshot(snapshot2)
		self.assertEqual(raised.exception.reason, "stale_endpoint")

	def test_snapshot_mapping_failure_and_range_sources(self):
		text = "Broken mapping target."
		start = FakeTextInfo(text, 0, 0, failure="mapping")
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=100)
		with self.assertRaises(sourceMod.SourceError) as raised:
			source.load_snapshot(8)
		self.assertEqual(raised.exception.reason, "mapping_failed")
		# Valid snapshot chunks can seed range sources and resume after a chunk.
		text2 = "One sentence. Two sentence."
		source2 = sourceMod.ReadingSource(FakeTextInfo(text2, 0, 0), textInfos=TEXTINFOS)
		snapshot = source2.load_snapshot(1000)
		chunk = snapshot.chunks[0]
		wordRange = source2.resolve_word(chunk, 0)
		fromRange = source2.source_from_range(wordRange)
		self.assertEqual(fromRange.generation, source2.generation + 1)
		resumed = fromRange.next_chunk()
		self.assertIsNotNone(resumed)
		self.assertTrue(resumed.text.startswith("One"))
		self.assertTrue(source2.resume_after_chunk(chunk))
		after = source2.next_chunk()
		self.assertIsNotNone(after)
		self.assertTrue(after.text.startswith("Two") or after.text.strip().startswith("Two"))

	def test_large_document_bounded_snapshot_and_repeated_continuation(self):
		text = ("Large sentence with words and Czech těžký text. " * 120).strip()
		focus = FakeFocus(text)
		start = FakeTextInfo(text, 0, 0, obj=focus)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=180)
		current = source
		snapshots = []
		while True:
			snapshot = current.load_snapshot(1000)
			self.assertLessEqual(snapshot.totalCharacters, 1000)
			snapshots.append(snapshot)
			if not snapshot.truncated:
				break
			current = current.continue_after_snapshot(snapshot)
			self.assertLessEqual(len(snapshots), 40)
		self.assertGreaterEqual(len(snapshots), 3)
		# Generations strictly increase and no snapshot expansion exceeded the cap.
		generations = [snapshot.generation for snapshot in snapshots]
		self.assertEqual(generations, sorted(set(generations)))
		self.assertEqual(generations[-1] - generations[0], len(snapshots) - 1)
		self.assertIsNone(focus.lastCaret)
		# Every retained chunk maps its endpoints inside its own generation.
		for snapshot in snapshots:
			chunk = snapshot.chunks[0]
			self.assertIsNotNone(chunk.rangeInfo)
			self.assertEqual(chunk.generation, snapshot.generation)

	def test_structured_snapshot_whitelists_fields_and_degrades_safely(self):
		import re as regex

		class FieldCommand:
			def __init__(self, command, field):
				self.command = command
				self.field = field

		text = "Title\r\nBody text. Item one\r\nLink here."
		rangeInfo = SimpleNamespace(
			getTextWithFields=lambda: [
				FieldCommand("formatChange", {"role": "HEADING"}),
				FieldCommand("controlStart", {"role": SimpleNamespace(name="HEADING"), "level": 2}),
				"Title\r\n",
				FieldCommand("controlEnd", None),
				"Body text. ",
				FieldCommand("controlStart", {"role": "LISTITEM", "level": 1}),
				"Item one\r\n",
				FieldCommand("controlEnd", None),
				FieldCommand("controlStart", {"role": "LINK", "value": "https://example.invalid/secret"}),
				"Link here.",
				FieldCommand("controlEnd", None),
			],
		)
		words = tuple(
			model.WordSpan(match.start(), match.end()) for match in regex.finditer(r"\S+", text)
		)
		chunk = model.SourceChunk(
			index=0,
			text=text,
			rangeInfo=rangeInfo,
			words=words,
			generation=0,
		)
		blocks = sourceMod.extractStructureBlocks([chunk])
		self.assertTrue(blocks)
		kinds = [(block.kind, block.level) for block in blocks]
		self.assertIn(("heading", 2), kinds)
		self.assertIn(("listItem", 1), kinds)
		self.assertTrue(all(block.kind != "heading" or block.level == 2 for block in blocks))
		document = model.ReaderDocument(
			model.SourceSnapshot(chunks=(chunk,), blocks=blocks, structured=True),
		)
		self.assertEqual(document.text, "Title\nBody text. Item one\nLink here.")
		self.assertNotIn("https://example", document.text)
		# Link text remains plain paragraph text and mapping follows normalized offsets.
		self.assertEqual(document.wordRange(chunk, 0), (0, 5))
		self.assertEqual(document.wordRange(chunk, 2), (11, 16))
		self.assertEqual(document.locateOffset(12), (0, 2))
		self.assertEqual(document.blocks[0].kind, "heading")

	def test_structured_snapshot_table_degradation_and_malformed_fallback(self):
		import re as regex

		class FieldCommand:
			def __init__(self, command, field):
				self.command = command
				self.field = field

		text = "A1\tA2\r\nB1\tB2"
		words = tuple(
			model.WordSpan(match.start(), match.end()) for match in regex.finditer(r"\S+", text)
		)
		rangeInfo = SimpleNamespace(
			getTextWithFields=lambda: [
				FieldCommand(
					"controlStart",
					{
						"role": "TABLECELL",
						"table-cell-info": {"rowIndex": 0, "columnIndex": 0},
					},
				),
				"A1\tA2\r\n",
				FieldCommand("controlEnd", None),
				FieldCommand(
					"controlStart",
					{
						"role": "TABLECELL",
						"table-cell-info": {"rowNumber": 1, "columnNumber": 1},
					},
				),
				"B1\tB2",
				FieldCommand("controlEnd", None),
			],
		)
		chunk = model.SourceChunk(index=0, text=text, rangeInfo=rangeInfo, words=words)
		blocks = sourceMod.extractStructureBlocks([chunk])
		tableBlocks = [block for block in blocks if block.kind == "table"]
		self.assertEqual(len(tableBlocks), 2)
		self.assertEqual((tableBlocks[0].row, tableBlocks[0].column), (0, 0))
		self.assertEqual((tableBlocks[1].row, tableBlocks[1].column), (1, 1))
		# Malformed or mismatched getTextWithFields degrades to safe paragraphs.
		badRange = SimpleNamespace(getTextWithFields=lambda: ["wrong text"])
		badChunk = model.SourceChunk(index=0, text=text, rangeInfo=badRange, words=words)
		fallback = sourceMod.extractStructureBlocks([badChunk])
		self.assertTrue(fallback)
		self.assertTrue(all(block.kind == "paragraph" for block in fallback))
		raisingRange = SimpleNamespace(
			getTextWithFields=lambda: (_ for _ in ()).throw(RuntimeError("malformed SECRET")),
		)
		raisingChunk = model.SourceChunk(index=0, text=text, rangeInfo=raisingRange, words=words)
		self.assertTrue(all(block.kind == "paragraph" for block in sourceMod.extractStructureBlocks([raisingChunk])))

	def test_reader_document_blocks_navigation_and_lookup(self):
		text = "First line.\r\nSecond line."
		start = FakeTextInfo(text, 0, 0)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS, maxChunkCharacters=200)
		snapshot = source.load_snapshot(1000, includeStructure=True)
		self.assertTrue(snapshot.structured)
		document = model.ReaderDocument(snapshot)
		self.assertEqual(document.text, "First line.\nSecond line.")
		self.assertEqual(len(document.blocks), 2)
		self.assertIsNone(document.nextBlockOffset(-1, 0))
		self.assertEqual(document.nextBlockOffset(1, 0), len("First line.") + 1)
		self.assertEqual(document.nextBlockOffset(-1, len(document.text) - 1), 0)
		chunk = snapshot.chunks[0]
		self.assertEqual(document.wordRange(chunk, 0)[0], 0)
		self.assertGreaterEqual(document.locateOffset(document.nextBlockOffset(1, 0))[0], 0)
		self.assertGreaterEqual(document.locateOffset(len(document.text) - 1)[1], 0)
		self.assertNotIn("First", repr(document))

	def test_scroll_range_into_view_is_best_effort_and_non_mutating(self):
		class ScrollObj:
			def __init__(self):
				self.calls = 0

			def scrollIntoView(self):
				self.calls += 1

		obj = ScrollObj()
		text = "Hello world."
		start = FakeTextInfo(text, 0, 0, obj=obj)
		source = sourceMod.ReadingSource(start, textInfos=TEXTINFOS)
		chunk = source.next_chunk()
		self.assertTrue(source.scroll_range_into_view(chunk))
		self.assertEqual(obj.calls, 1)
		source.invalidate("test")
		self.assertFalse(source.scroll_range_into_view(chunk))


class SpeechTests(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.logs = []

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _makeEngine(self, mode="talk", synthName="fake", paused=False, notifications=None, exception=False):
		mods = MODS.speech
		extensions = SimpleNamespace(
			pre_speech=FakeEvent(),
			pre_speechCanceled=FakeEvent(),
			speechCanceled=FakeEvent(),
			post_speechPaused=FakeEvent(),
		)
		synthEvents = SimpleNamespace(
			synthDoneSpeaking=FakeEvent(),
			synthChanged=FakeEvent(),
			synthIndexReached=FakeEvent(),
		)
		state = SimpleNamespace(
			speechMode=SimpleNamespace(name=mode),
			isPaused=paused,
			beenCanceled=False,
		)
		synth = SimpleNamespace(
			name=synthName,
			# None means the synthesizer reports no supported notifications.
			supportedNotifications=None,
		)
		calls = {"speak": [], "cancel": 0, "pause": [], "modes": [], "raise": exception}

		class CallbackCommand:
			def __init__(self, callback, name=None):
				self.callback = callback
				self.name = name

			def run(self):
				self.callback()

		class RateCommand:
			def __init__(self, offset=0, multiplier=1):
				self.offset = offset
				self.multiplier = multiplier

		commands = SimpleNamespace(CallbackCommand=CallbackCommand, RateCommand=RateCommand)

		class SynthModule:
			def __init__(self):
				self.synthDoneSpeaking = synthEvents.synthDoneSpeaking
				self.synthChanged = synthEvents.synthChanged
				self.synthIndexReached = synthEvents.synthIndexReached
				self._synth = synth

			def getSynth(self):
				return self._synth

		synthModule = SynthModule()
		if notifications is None:
			notifications = {synthEvents.synthDoneSpeaking, synthEvents.synthIndexReached}
		synth.supportedNotifications = notifications

		class Speech:
			def getState(self):
				return state

			def speak(self, sequence):
				if calls["raise"]:
					raise RuntimeError("speak failure with content SECRET")
				calls["speak"].append(sequence)
				extensions.pre_speech.notify(speechSequence=sequence, symbolLevel=None, priority=None)

			def cancelSpeech(self):
				calls["cancel"] += 1
				extensions.pre_speechCanceled.notify()
				extensions.speechCanceled.notify()

			def pauseSpeech(self, switch):
				calls["pause"].append(bool(switch))
				state.isPaused = bool(switch)
				extensions.post_speechPaused.notify(switch=bool(switch))

		speech = Speech()
		scheduled = []
		after = []
		engine = mods.SpeechEngine(
			listener=None,
			speech=speech,
			commands=commands,
			extensions=extensions,
			synthModule=synthModule,
			schedule=scheduled.append,
			callAfter=after.append,
			isMainThread=lambda: True,
			logger=SimpleNamespace(debug=lambda *a, **k: self.logs.append(("debug", a))),
		)
		engine.register()
		return SimpleNamespace(
			engine=engine,
			speech=speech,
			state=state,
			extensions=extensions,
			synthEvents=synthEvents,
			calls=calls,
			scheduled=scheduled,
			after=after,
			commands=commands,
		)

	def test_availability_matrix(self):
		env = self._makeEngine()
		self.assertTrue(env.engine.availability().available)
		env.state.speechMode = SimpleNamespace(name="off")
		self.assertEqual(env.engine.availability().reason, "mode_off")
		env.state.speechMode = SimpleNamespace(name="beeps")
		self.assertEqual(env.engine.availability().reason, "mode_beeps")
		env.state.speechMode = SimpleNamespace(name="onDemand")
		self.assertEqual(env.engine.availability().reason, "mode_on_demand")
		env.state.speechMode = SimpleNamespace(name="talk")
		env.state.isPaused = True
		self.assertEqual(env.engine.availability().reason, "paused")
		env.state.isPaused = False
		env.engine._synthModule._synth.name = "silence"
		self.assertEqual(env.engine.availability().reason, "silence")
		env.engine._synthModule._synth.name = "fake"
		env.engine._synthModule._synth.supportedNotifications = frozenset()
		self.assertEqual(env.engine.availability().reason, "unsupported")

	def test_speak_chunk_boundaries_sequence_and_completion(self):
		env = self._makeEngine()
		env.engine.set_listener(
			SimpleNamespace(
				on_speech_boundary=lambda *args: self.logs.append(("boundary", args)),
				on_speech_complete=lambda *args: self.logs.append(("complete", args)),
				on_external_speech=lambda: self.logs.append(("external",)),
			),
		)
		text = "Hello world."
		words = (model.WordSpan(0, 5), model.WordSpan(6, 12))
		result = env.engine.speak_chunk(token=7, text=text, words=words, startWordIndex=0, ratePercent=150)
		self.assertTrue(result.ok)
		self.assertTrue(env.engine.ownsUtterance)
		seq = env.calls["speak"][0]
		self.assertIsInstance(seq[0], env.commands.RateCommand)
		self.assertEqual(seq[0].multiplier, 1.5)
		callbacks = [item for item in seq if isinstance(item, env.commands.CallbackCommand)]
		self.assertEqual(len(callbacks), 3)
		self.assertEqual([item.name for item in callbacks], ["readingBoundary0", "readingBoundary1", "readingComplete"])
		callbacks[0].run()
		callbacks[1].run()
		self.assertEqual(len(env.scheduled), 2)
		for callback in env.scheduled:
			callback()
		env.scheduled.clear()
		callbacks[2].run()
		for callback in env.scheduled:
			callback()
		self.assertIn(("boundary", (7, 0)), self.logs)
		self.assertIn(("boundary", (7, 1)), self.logs)
		self.assertIn(("complete", (7, "end_callback")), self.logs)
		self.assertFalse(env.engine.ownsUtterance)
		# Duplicate completion from synthDoneSpeaking is ignored after completion.
		env.synthEvents.synthDoneSpeaking.notify(synth=env.engine._synthModule.getSynth())
		self.assertEqual(sum(1 for event in self.logs if event[0] == "complete"), 1)

	def test_speak_chunk_replaces_prior_announcement_without_cancel_handoff(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(
				on_speech_canceled=lambda *args: events.append(("canceled", args)),
				on_external_speech=lambda: events.append(("external",)),
			),
		)
		# Simulate the prior focus announcement that the reader start replaces.
		env.speech.speak(["Focus announcement."])
		events.clear()
		result = env.engine.speak_chunk(token=1, text="Hello", words=(model.WordSpan(0, 5),))
		self.assertTrue(result.ok)
		self.assertTrue(env.engine.ownsUtterance)
		self.assertEqual(events, [])
		self.assertEqual(env.calls["cancel"], 1)
		# A later user cancel is still observed as cancellation of owned speech.
		env.speech.cancelSpeech()
		self.assertEqual(events, [("canceled", (True,))])
		self.assertFalse(env.engine.ownsUtterance)

	def test_stale_synth_done_speaking_cannot_complete_current_or_next_utterance(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(on_speech_complete=lambda *args: events.append(args)),
		)
		env.engine.speak_chunk(token=1, text="Hi", words=(model.WordSpan(0, 2),))
		seq = env.calls["speak"][-1]
		callbacks = [item for item in seq if isinstance(item, env.commands.CallbackCommand)]
		callbacks[-1].run()
		for callback in env.scheduled:
			callback()
		env.scheduled.clear()
		self.assertEqual(events, [(1, "end_callback")])
		env.engine.speak_chunk(token=2, text="Next", words=(model.WordSpan(0, 4),))
		# A synthDoneSpeaking notification without a public utterance ID must not complete the
		# newly started chunk (OneCore can deliver the previous utterance's done late).
		env.synthEvents.synthDoneSpeaking.notify(synth=env.engine._synthModule.getSynth())
		for callback in env.scheduled:
			callback()
		env.scheduled.clear()
		self.assertEqual(events, [(1, "end_callback")])
		self.assertTrue(env.engine.ownsUtterance)
		seq = env.calls["speak"][-1]
		callbacks = [item for item in seq if isinstance(item, env.commands.CallbackCommand)]
		callbacks[-1].run()
		for callback in env.scheduled:
			callback()
		self.assertEqual(events, [(1, "end_callback"), (2, "end_callback")])

	def test_pause_resume_cancel_native_and_cancel_owned_safety(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(
				on_speech_paused=lambda *args: events.append(("paused", args)),
				on_speech_canceled=lambda *args: events.append(("canceled", args)),
				on_external_speech=lambda: events.append(("external",)),
			),
		)
		env.engine.speak_chunk(token=1, text="Hello", words=(model.WordSpan(0, 5),))
		ok, reason = env.engine.pause()
		self.assertTrue(ok)
		self.assertTrue(env.engine.ownsPause)
		self.assertEqual(env.calls["pause"], [True])
		self.assertIn(("paused", (True, True)), events)
		ok, reason = env.engine.resume()
		self.assertTrue(ok)
		self.assertFalse(env.engine.ownsPause)
		self.assertEqual(env.calls["pause"], [True, False])
		self.assertIn(("paused", (False, True)), events)

		# Native Shift pause and Control cancel are not treated as reading-owned.
		env.extensions.post_speechPaused.notify(switch=True)
		self.assertIn(("paused", (True, False)), events)
		env.extensions.speechCanceled.notify()
		self.assertIn(("canceled", (True,)), events)
		self.assertFalse(env.engine.ownsUtterance)

		# Cleanup does not cancel external speech after an external handoff.
		env.engine.speak_chunk(token=3, text="Reading", words=(model.WordSpan(0, 7),))
		cancelBefore = env.calls["cancel"]
		externalSeq = ["External announcement."]
		env.speech.speak(externalSeq)
		self.assertEqual(env.calls["cancel"], cancelBefore + 1)
		self.assertFalse(env.engine.ownsUtterance)
		self.assertIn(("external",), events)
		self.assertFalse(env.engine.cancel_owned())
		self.assertEqual(env.calls["cancel"], cancelBefore + 1)
		# The external speech sequence remains in the queue/not cancelled by cleanup.
		self.assertIs(env.calls["speak"][-1], externalSeq)

	def test_cancel_owned_releases_global_pause(self):
		env = self._makeEngine()
		env.engine.set_listener(
			SimpleNamespace(
				on_speech_paused=lambda *args: self.logs.append(("paused", args)),
			),
		)
		env.engine.speak_chunk(token=1, text="Hello", words=(model.WordSpan(0, 5),))
		ok, _reason = env.engine.pause()
		self.assertTrue(ok)
		self.assertTrue(env.engine.ownsPause)
		self.assertTrue(env.state.isPaused)
		self.assertTrue(env.engine.cancel_owned())
		self.assertFalse(env.engine.ownsPause)
		self.assertFalse(env.engine.ownsUtterance)
		self.assertFalse(env.state.isPaused)
		self.assertEqual(env.calls["pause"], [True, False])
		self.assertTrue(env.engine.availability().available)
		# Cleanup must not emit a synthetic pause event that auto-resumes a reading session.
		self.assertNotIn(("paused", (False, True)), self.logs)

	def test_unavailable_speech_does_not_call_speak_or_mutate_global_state(self):
		env = self._makeEngine(mode="off")
		events = []
		env.engine.set_listener(SimpleNamespace(on_external_speech=lambda: events.append("external")))
		result = env.engine.speak_chunk(token=1, text="Hello")
		self.assertFalse(result.ok)
		self.assertEqual(result.reason, "mode_off")
		self.assertEqual(env.calls["speak"], [])
		self.assertEqual(env.calls["pause"], [])
		self.assertEqual(env.calls["cancel"], 0)
		self.assertEqual(env.state.isPaused, False)

	def test_owned_pause_ignores_pause_for_availability_and_resumes(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(SimpleNamespace(on_speech_paused=lambda *args: events.append(args)))
		env.engine.speak_chunk(token=1, text="Hello")
		ok, reason = env.engine.pause()
		self.assertTrue(ok)
		self.assertTrue(env.state.isPaused)
		self.assertTrue(env.engine.availability().available)
		ok, reason = env.engine.resume()
		self.assertTrue(ok)
		self.assertFalse(env.state.isPaused)
		self.assertTrue(env.engine.availability().available)
		self.assertEqual(env.calls["pause"], [True, False])

	def test_own_status_announcement_is_not_external_speech_handoff(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(
				on_external_speech=lambda: events.append("external"),
				on_speech_boundary=lambda *args: None,
			),
		)
		env.engine.speak_chunk(token=1, text="Hello")
		self.assertTrue(env.engine.ownsUtterance)
		env.engine.runOwnAnnouncement(lambda: env.speech.speak(["Speech rate 110 percent"]))
		self.assertEqual(events, [])
		self.assertTrue(env.engine.ownsUtterance)
		# A genuine external announcement yields ownership and pauses via the listener.
		env.speech.speak(["External"])
		self.assertEqual(events, ["external"])
		self.assertFalse(env.engine.ownsUtterance)

	def test_global_pause_restore_skips_after_external_speech_takeover(self):
		env = self._makeEngine()
		env.state.isPaused = True
		token = env.engine.captureGlobalPause()
		self.assertTrue(bool(token))
		env.state.isPaused = False
		env.speech.speak(["External"])
		self.assertFalse(env.engine.restoreGlobalPause(token))
		self.assertEqual(env.calls["pause"], [])
		env.state.isPaused = True
		token2 = env.engine.captureGlobalPause()
		env.state.isPaused = False
		self.assertTrue(env.engine.restoreGlobalPause(token2))
		self.assertEqual(env.calls["pause"], [True])

	def test_modal_dialog_speech_is_not_external_and_pause_can_be_restored(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(
				on_external_speech=lambda: events.append("external"),
				on_speech_boundary=lambda *args: None,
			),
		)
		env.state.isPaused = True
		token = env.engine.captureGlobalPause()
		env.state.isPaused = False
		env.speech.isSpeaking = lambda: True

		def showDialog():
			# NVDA dialog speech while paused first cancels the pre-existing pause.
			env.engine._onSpeechCanceled()
			env.speech.speak(["Visual Tools Reading dialog"])

		env.engine.runModalDialog(showDialog)
		self.assertEqual(events, [])
		epochBefore = env.engine._externalSpeechEpoch
		self.assertTrue(env.engine.restoreGlobalPause(token))
		self.assertEqual(env.calls["pause"], [True])
		self.assertEqual(env.engine._externalSpeechEpoch, epochBefore)
		# Genuine external speech after the modal still blocks pause restoration.
		env.state.isPaused = True
		token2 = env.engine.captureGlobalPause()
		env.state.isPaused = False
		env.speech.speak(["External announcement"])
		self.assertEqual(events, ["external"])
		self.assertFalse(env.engine.restoreGlobalPause(token2))
		self.assertEqual(env.calls["pause"], [True])

	def test_boundary_callback_ignores_stale_lower_word_index(self):
		env = self._makeEngine()
		boundaries = []
		env.engine.set_listener(
			SimpleNamespace(on_speech_boundary=lambda *args: boundaries.append(args)),
		)
		words = (model.WordSpan(0, 5), model.WordSpan(6, 12))
		env.engine.speak_chunk(token=4, text="Hello world.", words=words)
		seq = env.calls["speak"][0]
		callbacks = [item for item in seq if isinstance(item, env.commands.CallbackCommand)]
		callbacks[1].run()
		callbacks[0].run()
		for callback in env.scheduled:
			callback()
		env.scheduled.clear()
		self.assertEqual(boundaries, [(4, 1)])

	def test_synth_changed_from_background_thread_is_marshaled(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(SimpleNamespace(on_synth_changed=lambda: events.append("synth")))
		env.engine.speak_chunk(token=1, text="Hello")
		env.engine._isMainThread = lambda: False
		env.engine._synthModule.synthChanged.notify(synth=env.engine._synthModule.getSynth())
		self.assertEqual(events, [])
		self.assertTrue(env.after)
		env.after.pop()()
		self.assertEqual(events, ["synth"])
		self.assertFalse(env.engine.ownsUtterance)

	def test_synth_changed_and_exception_cleanup(self):
		env = self._makeEngine()
		events = []
		env.engine.set_listener(
			SimpleNamespace(
				on_synth_changed=lambda: events.append("synth"),
				on_speech_complete=lambda *args: events.append(("complete", args)),
			),
		)
		env.engine.speak_chunk(token=1, text="Hello")
		env.engine._synthModule.synthChanged.notify(synth=env.engine._synthModule.getSynth())
		self.assertEqual(events, ["synth"])
		self.assertFalse(env.engine.ownsUtterance)
		env2 = self._makeEngine(exception=True)
		result = env2.engine.speak_chunk(token=1, text="Hello")
		self.assertFalse(result.ok)
		self.assertEqual(result.reason, "error")
		self.assertFalse(env2.engine.ownsUtterance)
		self.assertNotIn("SECRET", repr(result))


class FakeTimer:
	def __init__(self, delay, callback):
		self.delay = delay
		self.callback = callback
		self.stopped = False

	def Stop(self):
		self.stopped = True


class FakeTimerScheduler:
	def __init__(self):
		self.timers = []

	def __call__(self, delay, callback):
		timer = FakeTimer(delay, callback)
		self.timers.append(timer)
		return timer

	def fire(self, timer):
		if not timer.stopped:
			timer.callback()

	def live(self):
		return [timer for timer in self.timers if not timer.stopped]


class FakeChunk:
	def __init__(self, text, words, rangeInfo="range", generation=0):
		self.text = text
		self.words = tuple(words)
		self.rangeInfo = rangeInfo
		self.generation = generation
		self.index = 0
		self.startInfo = None
		self.bookmark = None


class FakeSource:
	def __init__(
		self,
		chunks=None,
		mappingFailure=False,
		caretFailure=False,
		generation=0,
		snapshotTruncated=False,
		continuationChunks=None,
		continuationTruncated=False,
	):
		self.chunks = list(chunks or [])
		self.index = 0
		self.generation = generation
		self._invalidated = False
		self.mappingFailure = mappingFailure
		self.caretFailure = caretFailure
		self.caretUpdates = 0
		self.returnedPositions = []
		self.invalidations = []
		self.seekCalls = []
		self.snapshotTruncated = snapshotTruncated
		self.continuationChunks = continuationChunks
		self.continuationTruncated = continuationTruncated
		self.snapshotLoads = []
		self.snapshotError = None
		self.continueError = None
		self.continueCalls = 0
		self.resumeChunkCalls = []
		self.resumeFailure = False
		self.sourceFromRangeCalls = []
		self.nextChunkCalls = 0
		self.object = None

	@property
	def finished(self):
		return self.index >= len(self.chunks)

	def next_chunk(self, preferred_unit=None):
		self.nextChunkCalls += 1
		if self._invalidated or self.index >= len(self.chunks):
			return None
		chunk = self.chunks[self.index]
		chunk.index = self.index
		chunk.generation = self.generation
		self.index += 1
		return chunk

	def load_snapshot(self, maxCharacters, includeStructure=False):
		self.snapshotLoads.append(maxCharacters)
		if self.snapshotError is not None:
			raise sourceMod.SourceError(self.snapshotError)
		if self._invalidated:
			raise sourceMod.SourceError("stale")
		sourceChunks = list(self.chunks[self.index :]) if self.index < len(self.chunks) else list(self.chunks)
		selected = []
		total = 0
		for chunk in sourceChunks:
			if total >= maxCharacters:
				break
			chunk.generation = self.generation
			selected.append(chunk)
			total += len(chunk.text)
		truncated = bool(self.snapshotTruncated and self.index < len(self.chunks))
		if self.index >= len(self.chunks) and len(sourceChunks) > len(selected):
			truncated = True
		self.index = len(self.chunks)
		blocks = sourceMod.extractStructureBlocks(selected) if includeStructure else ()
		return model.SourceSnapshot(
			chunks=tuple(selected),
			generation=self.generation,
			truncated=truncated or (self.snapshotTruncated and self.continuationChunks is not None),
			startInfo="start",
			endpointInfo="endpoint" if selected else None,
			limitInfo=None,
			object=self.object,
			kind="caret",
			totalCharacters=total,
			blocks=blocks,
			structured=bool(includeStructure),
		)

	def continue_after_snapshot(self, snapshot):
		self.continueCalls += 1
		if self._invalidated:
			raise sourceMod.SourceError("stale")
		if self.continueError is not None:
			raise sourceMod.SourceError(self.continueError)
		if snapshot is None or snapshot.endpointInfo is None:
			raise sourceMod.SourceError("stale_endpoint")
		chunks = (
			list(self.continuationChunks)
			if self.continuationChunks is not None
			else list(self.chunks[self.index :])
		)
		created = FakeSource(
			chunks,
			generation=self.generation + 1,
			snapshotTruncated=self.continuationTruncated,
		)
		created.object = self.object
		return created

	def source_from_range(self, rangeInfo, generation=None):
		self.sourceFromRangeCalls.append(rangeInfo)
		if self._invalidated or rangeInfo is None:
			raise sourceMod.SourceError("mapping_failed")
		created = FakeSource(
			list(self.chunks[self.index :] if self.index < len(self.chunks) else self.chunks),
			mappingFailure=self.mappingFailure,
			caretFailure=self.caretFailure,
			generation=self.generation + 1 if generation is None else int(generation),
			snapshotTruncated=self.snapshotTruncated,
			continuationChunks=self.continuationChunks,
			continuationTruncated=self.continuationTruncated,
		)
		created.object = self.object
		return created

	def resume_after_chunk(self, chunk):
		self.resumeChunkCalls.append(chunk)
		return not self.resumeFailure

	def seek_chunk(self, currentChunk, direction, unitName="UNIT_SENTENCE"):
		self.seekCalls.append((direction, unitName))
		target = currentChunk.index + (1 if direction > 0 else -1)
		if target < 0 or target >= len(self.chunks):
			return None
		self.index = target + 1
		chunk = self.chunks[target]
		chunk.index = target
		return chunk

	def resolve_word(self, chunk, wordIndex):
		if self._invalidated or self.mappingFailure or wordIndex < 0 or wordIndex >= len(chunk.words):
			return None
		span = chunk.words[wordIndex]
		return "word:%d:%d" % (span.start, span.end)

	def resolve_range(self, chunk, start, end):
		return self.resolve_word(chunk, 0)

	def update_caret_at_chunk_end(self, chunk):
		self.caretUpdates += 1
		return not self.caretFailure

	def return_to_position(self, chunk, word_index=None, at_end=False):
		self.returnedPositions.append((chunk.index, word_index, at_end))
		return not self.caretFailure

	def invalidate(self, reason=None):
		self.invalidations.append(reason)
		self.generation += 1
		self._invalidated = True
		return self.generation

	def resume_from_snapshot(self, snapshot):
		return True


class FakePresenter:
	def __init__(self):
		self.calls = []
		self.showResult = True
		self.prepareError = None

	def prepare(self, **kwargs):
		if self.prepareError is not None:
			raise self.prepareError
		self.calls.append(("prepare", kwargs))

	def show(self, **kwargs):
		self.calls.append(("show", kwargs))
		return self.showResult

	def hide(self):
		self.calls.append(("hide",))

	def release(self):
		self.calls.append(("release",))

	def apply_settings(self, **kwargs):
		self.calls.append(("apply_settings", kwargs))

	def follow_reading_position(self):
		self.calls.append(("follow",))

	def set_follow_magnifier(self, enabled):
		self.calls.append(("set_follow", enabled))


class FakePresenterError(Exception):
	def __init__(self, reason):
		super().__init__(reason)
		self.reason = reason


class FakeTickerPresenter:
	def __init__(self):
		self.calls = []
		self.stageError = None
		self.commitError = None
		self.openError = None
		self.resumeResult = True
		self.seekResult = True
		self.seekError = None
		self.openCalls = []
		self.seekCalls = []
		self.prepareSnapshots = []

	def prepare(self, **kwargs):
		self.calls.append(("prepare", kwargs))
		self.prepareSnapshots.append(kwargs.get("snapshot"))
		if self.stageError is not None and kwargs.get("snapshot") is not None:
			raise self.stageError

	def stage(self, linearWord=0, now=None):
		self.calls.append(("stage", linearWord))
		if self.stageError is not None:
			raise self.stageError
		return True

	def commit(self, *, playing=True, visible=True, now=None):
		self.calls.append(("commit", playing, visible))
		if self.commitError is not None:
			raise self.commitError
		return True

	def open(self, linearWord=0, *, visible=True, playing=True, now=None):
		self.calls.append(("open", linearWord, visible, playing))
		self.openCalls.append((linearWord, visible, playing))
		if self.openError is not None:
			raise self.openError
		return True

	def pause_clock(self, **kwargs):
		self.calls.append(("pause_clock",))

	def resume_clock(self, **kwargs):
		self.calls.append(("resume_clock",))
		return self.resumeResult

	def show_strip(self):
		self.calls.append(("show_strip",))
		return True

	def seek(self, linearWord, *, playing=None, now=None):
		self.calls.append(("seek", linearWord, playing))
		self.seekCalls.append((linearWord, playing))
		if self.seekError is not None:
			raise self.seekError
		return self.seekResult

	def apply_settings(self, **kwargs):
		self.calls.append(("apply_settings", kwargs))

	def follow_reading_position(self):
		self.calls.append(("follow",))

	def set_follow_magnifier(self, enabled):
		self.calls.append(("set_follow", enabled))

	def on_display_change(self):
		self.calls.append(("display_change",))
		return True

	def hide(self):
		self.calls.append(("hide",))

	def release(self):
		self.calls.append(("release",))


class FakeAsyncTickerPresenter(FakeTickerPresenter):
	def __init__(self):
		super().__init__()
		self.stageCallbacks = []
		self.commitCallbacks = []

	def stage_async(self, callback, linearWord=0, *, now=None):
		self.calls.append(("stage_async", linearWord))
		self.stageCallbacks.append(callback)
		return True

	def commit_async(self, callback, *, playing=True, visible=True, now=None):
		self.calls.append(("commit_async", playing, visible))
		self.commitCallbacks.append(callback)
		return True


class FakeReaderPresenter:
	def __init__(self):
		self.calls = []
		self.prepareSnapshots = []
		self.openCalls = []
		self.showCalls = []
		self.modeCalls = []
		self.manualOffsets = []
		self.showResult = True
		self.prepareError = None
		self.stageError = None
		self.commitError = None
		self.openError = None
		self.mode = None
		self.manualOffset = 0
		self.document = None
		self._lastChunk = None
		self._lastWord = 0
		self._snapshot = None
		self.ownsObjects = set()
		self.focused = True

	@property
	def mode(self):
		return self._mode

	@mode.setter
	def mode(self, value):
		self._mode = value

	def prepare(self, **kwargs):
		self.calls.append(("prepare", kwargs))
		self.prepareSnapshots.append(kwargs.get("snapshot"))
		self._snapshot = kwargs.get("snapshot")
		if self.prepareError is not None:
			raise self.prepareError
		self.document = model.ReaderDocument(self._snapshot) if self._snapshot is not None else None

	def stage(self, readerMode=model.ReaderMode.MANUAL, offset=0):
		self.calls.append(("stage", readerMode, offset))
		if self.stageError is not None:
			raise self.stageError
		self.mode = readerMode
		self.manualOffset = offset
		return True

	def commit(self, *, focus=True):
		self.calls.append(("commit", focus))
		if self.commitError is not None:
			raise self.commitError
		return True

	def open(self, readerMode=model.ReaderMode.MANUAL, *, offset=0, focus=True):
		self.calls.append(("open", readerMode, offset, focus))
		self.openCalls.append((readerMode, offset, focus))
		if self.openError is not None:
			raise self.openError
		self.mode = readerMode
		self.manualOffset = offset
		return True

	def show_position(self, chunk, wordIndex):
		self.calls.append(("show_position", chunk, wordIndex))
		self.showCalls.append((chunk, wordIndex))
		self._lastChunk = chunk
		self._lastWord = wordIndex
		return self.showResult

	def clear_highlight(self):
		self.calls.append(("clear_highlight",))

	def set_reader_mode(self, readerMode, *, offset=None):
		self.calls.append(("set_reader_mode", readerMode, offset))
		self.modeCalls.append((readerMode, offset))
		self.mode = readerMode
		if offset is not None:
			self.manualOffset = offset
		elif readerMode == model.ReaderMode.MANUAL and self.document is not None and self._lastChunk is not None:
			self.manualOffset = self.document.offsetForChunkWord(self._lastChunk, self._lastWord)
		return True

	def set_manual_offset(self, offset, *, focus=False):
		self.calls.append(("set_manual_offset", offset, focus))
		self.manualOffsets.append(offset)
		self.manualOffset = offset
		return True

	def navigation_target(self, direction, chunk=None, wordIndex=None):
		self.calls.append(("navigation_target", direction))
		if self.document is None:
			return None
		if self.mode == model.ReaderMode.MANUAL:
			currentOffset = self.manualOffset
		elif chunk is not None:
			currentOffset = self.document.offsetForChunkWord(chunk, wordIndex or 0)
		else:
			currentOffset = 0
		target = self.document.nextBlockOffset(direction, currentOffset)
		if target is None:
			return None
		located = self.document.locateOffset(target)
		if located is None:
			return None
		return located[0], located[1], target

	def apply_settings(self, **kwargs):
		self.calls.append(("apply_settings", kwargs))

	def release(self):
		self.calls.append(("release",))

	def hide(self):
		self.calls.append(("hide",))

	def ownsWindowObject(self, obj):
		return obj == "reader-window" or obj in self.ownsObjects

	def isFocused(self):
		return self.focused


class FakeSpeechEngine:
	def __init__(self):
		self.listener = None
		self._availability = model.SpeechAvailability(True, "ok")
		self.speakResult = model.SpeechStartResult(True, "ok")
		self.pauseResult = (True, "ok")
		self.resumeResult = (True, "ok")
		self.cancelResult = True
		self.ownsUtterance = False
		self.ownsPause = False
		self.calls = []
		self.registered = 0
		self.unregistered = 0
		self.tokenCounter = 0

	def set_listener(self, listener):
		self.listener = listener

	def register(self):
		self.registered += 1

	def unregister(self):
		self.unregistered += 1

	def availability(self):
		return self._availability

	def speak_chunk(self, **kwargs):
		self.calls.append(("speak", kwargs))
		if self.speakResult.ok:
			self.tokenCounter += 1
			self.ownsUtterance = True
		return self.speakResult

	def pause(self):
		self.calls.append(("pause",))
		self.ownsPause = self.pauseResult[0]
		return self.pauseResult

	def resume(self):
		self.calls.append(("resume",))
		if self.resumeResult[0]:
			self.ownsPause = False
		return self.resumeResult

	def cancel_owned(self):
		self.calls.append(("cancel_owned",))
		if not self.ownsUtterance and not self.ownsPause:
			return False
		self.ownsUtterance = False
		self.ownsPause = False
		return self.cancelResult


def _chunks():
	return [
		FakeChunk("Hello world.", (model.WordSpan(0, 5), model.WordSpan(6, 12))),
		FakeChunk("Second sentence.", (model.WordSpan(0, 6), model.WordSpan(7, 16))),
	]


class ControllerTestCase(unittest.TestCase):
	def setUp(self):
		self.oldUnderscore = getattr(builtins, "_", None)
		builtins._ = lambda value: value
		self.scheduler = FakeTimerScheduler()
		self.announcements = []
		self.dialogs = []
		self.settings = settingsMod.ReadingSettings()
		self.presenter = FakePresenter()
		self.source = FakeSource(_chunks())
		self.speech = FakeSpeechEngine()
		self.curtain = False
		self.controller = self._makeController()

	def tearDown(self):
		if self.oldUnderscore is None:
			del builtins._
		else:
			builtins._ = self.oldUnderscore

	def _makeController(self, source_factory=None, presenter_factory=None, settings_provider=None, curtain_query=None):
		return controllerMod.ReadingController(
			source_factory=source_factory or (lambda: self.source),
			speech_engine=self.speech,
			presenter_factory=presenter_factory or (lambda controller: self.presenter),
			settings_provider=settings_provider or (lambda: self.settings),
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=curtain_query or (lambda: self.curtain),
		)


class ControllerStartStopTests(ControllerTestCase):
	def test_initial_diagnostics_report_stopped_without_mode(self):
		state = self.controller.diagnostics()
		self.assertEqual(state["state"], "stopped")
		self.assertIsNone(state["mode"])
		self.assertEqual(state["errorId"], "")

	def test_start_success_playing_and_diagnostics_safe(self):
		self.assertTrue(self.controller.start())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertTrue(self.presenter.calls[0][0] == "prepare")
		show = [call for call in self.presenter.calls if call[0] == "show"]
		self.assertEqual(len(show), 1)
		self.assertEqual(show[0][1]["wordIndex"], 0)
		self.assertEqual(show[0][1]["rangeInfo"], "word:0:5")
		speak = [call for call in self.speech.calls if call[0] == "speak"]
		self.assertEqual(len(speak), 1)
		self.assertEqual(speak[0][1]["text"], "Hello world.")
		self.assertEqual(speak[0][1]["startWordIndex"], 0)
		self.assertEqual(len(self.scheduler.live()), 2)
		state = self.controller.diagnostics()
		self.assertEqual(state["state"], "playing")
		self.assertEqual(state["mode"], "inPlace")
		self.assertNotIn("Hello", repr(state))
		self.assertNotIn("application", repr(state))
		# Starting the same mode again is idempotent while active.
		self.assertTrue(self.controller.start())
		self.assertEqual(len([call for call in self.speech.calls if call[0] == "speak"]), 1)

	def test_start_refuses_unavailable_speech_with_dialog_and_no_source(self):
		self.speech._availability = model.SpeechAvailability(False, "mode_off")
		called = {"source": 0}

		def sourceFactory():
			called["source"] += 1
			return self.source

		controller = self._makeController(source_factory=sourceFactory)
		self.assertFalse(controller.start())
		self.assertEqual(controller.state, model.ReadingState.STOPPED)
		self.assertEqual(called["source"], 0)
		self.assertEqual(self.dialogs, ["Speech is not available for reading right now."])
		self.assertEqual(self.presenter.calls, [])
		self.assertEqual(self.speech.calls, [])

	def test_start_protected_and_missing_text_are_generic_unavailable_and_clean(self):
		def protectedFactory():
			raise sourceMod.SourceError("protected")

		controller = self._makeController(source_factory=protectedFactory)
		self.assertFalse(controller.start())
		self.assertEqual(controller.state, model.ReadingState.STOPPED)
		self.assertEqual(controller.diagnostics()["errorId"], "protected")
		self.assertTrue(controller.diagnostics()["counts"]["errors"] >= 1)
		self.assertIn("No readable text is available at the current position.", self.announcements)

		emptySource = FakeSource([])
		controller = self._makeController(source_factory=lambda: emptySource)
		self.assertFalse(controller.start())
		self.assertEqual(controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.dialogs, [])  # speech available, so no speech-unavailable dialog

	def test_start_presenter_failure_cleans_source_and_stops(self):
		localPresenter = FakePresenter()
		localPresenter.prepareError = RuntimeError("presenter failure with content SECRET")
		controller = self._makeController(presenter_factory=lambda c: localPresenter)
		self.assertFalse(controller.start())
		self.assertEqual(controller.state, model.ReadingState.STOPPED)
		self.assertEqual(controller.diagnostics()["errorId"], "presenter_error")
		self.assertEqual([call for call in self.speech.calls if call[0] == "speak"], [])
		self.assertNotIn("SECRET", repr(controller.diagnostics()))

	def test_start_mapping_failure_cleans_up(self):
		self.source.mappingFailure = True
		self.assertFalse(self.controller.start())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))

	def test_stop_releases_and_is_idempotent(self):
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.controller.mode, None)
		self.assertTrue(any(call[0] in ("release", "hide") for call in self.presenter.calls))
		self.assertFalse(self.controller.stop("user"))
		self.assertTrue(any(call[0] == "cancel_owned" for call in self.speech.calls))
		self.assertEqual(self.scheduler.live(), [])


class ControllerSpeechAndStateTests(ControllerTestCase):
	def test_boundaries_advance_highlight_and_stale_token_ignored(self):
		self.assertTrue(self.controller.start())
		speak = [call for call in self.speech.calls if call[0] == "speak"][0][1]
		token = speak["token"]
		self.controller.on_speech_boundary(token, 1)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 1)
		show = [call for call in self.presenter.calls if call[0] == "show"][-1][1]
		self.assertEqual(show["wordIndex"], 1)
		self.assertEqual(show["rangeInfo"], "word:6:12")
		before = len([call for call in self.presenter.calls if call[0] == "show"])
		self.controller.on_speech_boundary(token + 999, 0)
		self.assertEqual(len([call for call in self.presenter.calls if call[0] == "show"]), before)

	def test_mapping_failure_pauses_and_freezes_previous_word(self):
		self.assertTrue(self.controller.start())
		token = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.source.mappingFailure = True
		self.controller.on_speech_boundary(token, 1)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 0)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertIn("The reading position could not be mapped.", self.announcements)
		self.assertFalse(self.speech.ownsUtterance)

	def test_completion_advances_chunk_then_finishes_once(self):
		self.assertTrue(self.controller.start())
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_complete(firstToken, "end_callback")
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		speakCalls = [call for call in self.speech.calls if call[0] == "speak"]
		self.assertEqual(len(speakCalls), 2)
		self.assertEqual(speakCalls[1][1]["text"], "Second sentence.")
		secondToken = speakCalls[1][1]["token"]
		self.controller.on_speech_complete(secondToken, "end_callback")
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.announcements.count("Reading finished."), 1)
		# A stale completion after stop must not announce again.
		self.controller.on_speech_complete(secondToken, "synth_done")
		self.assertEqual(self.announcements.count("Reading finished."), 1)

	def test_coalesced_word_callbacks_fall_back_to_whole_chunk_highlighting(self):
		chunks = _chunks()
		chunks[0].rangeInfo = "chunk0-range"
		chunks[1].rangeInfo = "chunk1-range"
		self.source = FakeSource(chunks)
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		# No intermediate callbacks arrived for the first multi-word chunk.
		self.controller.on_speech_complete(firstToken, "end_callback")
		self.assertFalse(self.controller._chunkWordSync)
		shows = [call for call in self.presenter.calls if call[0] == "show"]
		lastShow = shows[-1][1]
		self.assertEqual(lastShow["rangeInfo"], "chunk1-range")
		self.assertEqual(lastShow["wordIndex"], 0)
		secondToken = [call for call in self.speech.calls if call[0] == "speak"][-1][1]["token"]
		showCount = len(shows)
		self.controller.on_speech_boundary(secondToken, 1)
		self.assertEqual(len([call for call in self.presenter.calls if call[0] == "show"]), showCount)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 0)

	def test_pause_resume_user_and_restart_after_external_handoff(self):
		self.assertTrue(self.controller.start())
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(firstToken, 1)
		self.assertTrue(self.controller.pause("user"))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "user")
		self.assertEqual(self.speech.calls[-1], ("pause",))
		self.assertFalse(any(call[0] == "hide" for call in self.presenter.calls))
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.speech.calls[-1], ("resume",))

		# External speech yields owned utterance; explicit resume restarts at the current word.
		self.speech.ownsUtterance = False
		self.controller.on_external_speech()
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "external_speech")
		self.assertFalse(self.controller.diagnostics()["speechAvailable"] is False)
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		lastSpeak = [call for call in self.speech.calls if call[0] == "speak"][-1][1]
		self.assertEqual(lastSpeak["startWordIndex"], 1)

	def test_speech_mode_change_paused_and_explicit_resume_revalidates(self):
		self.assertTrue(self.controller.start())
		self.speech._availability = model.SpeechAvailability(False, "mode_off")
		self.speech.ownsUtterance = True
		timer = self.controller._speechTimer
		self.scheduler.fire(timer)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["speechReason"], "mode_off")
		self.assertFalse(self.controller.diagnostics()["speechAvailable"])
		self.assertFalse(self.speech.ownsUtterance)
		# Returning to Talk does not auto-resume.
		self.speech._availability = model.SpeechAvailability(True, "ok")
		self.speech.resumeResult = (False, "no_utterance")
		self.speech.pauseResult = (True, "ok")
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		# Explicit resume unavailable leaves session paused and does not change speech state.
		self.controller.on_speech_canceled(True)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		callCount = len(self.speech.calls)
		self.speech._availability = model.SpeechAvailability(False, "paused")
		self.assertFalse(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(len(self.speech.calls), callCount)

	def test_native_pause_resume_cancel_and_synth_change_events(self):
		self.assertTrue(self.controller.start())
		self.speech.ownsUtterance = True
		self.controller.on_speech_paused(True, owned=False)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "speech_paused")
		self.controller.on_speech_paused(False, owned=False)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.controller.on_speech_canceled(False)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "speech_canceled")
		# Explicit resume after native cancel restarts the remaining utterance.
		self.assertTrue(self.controller.resume())
		self.controller.on_synth_changed()
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "synth_changed")

	def test_b_reader_substates_follow_speech_availability(self):
		availability = model.SpeechAvailability(True, "ok")
		self.assertEqual(controllerMod._reader_mode_for(True, availability), model.ReaderMode.AUTOMATIC)
		self.assertEqual(controllerMod._reader_mode_for(False, availability), model.ReaderMode.MANUAL)
		unavailable = model.SpeechAvailability(False, "mode_off")
		self.assertEqual(controllerMod._reader_mode_for(True, unavailable), model.ReaderMode.MANUAL)


class ControllerLifecycleAndEventsTests(ControllerTestCase):
	def test_start_refuses_when_screen_curtain_is_already_active(self):
		self.curtain = True
		sourceCalls = []
		presenterCalls = []

		class RecordingPresenter(FakeTickerPresenter):
			def prepare(self, **kwargs):
				presenterCalls.append("prepare")
				super().prepare(**kwargs)

		for mode in (model.ReadingMode.IN_PLACE, model.ReadingMode.TICKER, model.ReadingMode.READER):
			localSource = FakeSource(_chunks())
			localPresenter = RecordingPresenter()

			def sourceFactory():
				sourceCalls.append(mode)
				return localSource

			controller = self._makeController(
				source_factory=sourceFactory,
				presenter_factory=lambda _controller, p=localPresenter: p,
			)
			self.assertFalse(controller.start(mode))
			self.assertEqual(controller.state, model.ReadingState.STOPPED)
			self.assertEqual(presenterCalls, [])
		self.assertEqual(sourceCalls, [])

	def test_curtain_activating_during_source_setup_aborts_before_presentation(self):
		presenterCalls = []

		class RecordingPresenter(FakeTickerPresenter):
			def prepare(self, **kwargs):
				presenterCalls.append("prepare")
				super().prepare(**kwargs)

		for mode in (model.ReadingMode.IN_PLACE, model.ReadingMode.TICKER, model.ReadingMode.READER):
			localPresenter = RecordingPresenter()

			def sourceFactory():
				self.curtain = True
				return FakeSource(_chunks())

			controller = self._makeController(
				source_factory=sourceFactory,
				presenter_factory=lambda _controller, p=localPresenter: p,
			)
			self.assertFalse(controller.start(mode))
			self.assertEqual(controller.state, model.ReadingState.STOPPED)
			self.assertEqual(presenterCalls, [])
			self.curtain = False

	def test_curtain_poll_scheduling_failure_fails_closed(self):
		self.assertTrue(self.controller.start())
		presenterCallsBefore = len(self.presenter.calls)
		self.controller._curtainTimer.Stop()
		self.controller._curtainTimer = None
		self.controller._callLater = lambda delay, callback: (_ for _ in ()).throw(
			RuntimeError("timer failure")
		)
		self.controller._startTimers()
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "screen_curtain")
		self.assertEqual(len(self.presenter.calls), presenterCallsBefore + 1)
		self.assertEqual(self.presenter.calls[-1], ("release",))

	def test_curtain_watcher_tri_state_fail_closed_and_interval(self):
		self.assertTrue(self.controller.start())
		curtainTimer = self.controller._curtainTimer
		self.assertIsNotNone(curtainTimer)
		self.assertEqual(curtainTimer.delay, controllerMod.CURTAIN_POLL_MS)
		self.curtain = False
		self.scheduler.fire(curtainTimer)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertIsNotNone(self.controller._curtainTimer)
		self.assertEqual(self.controller._curtainTimer.delay, controllerMod.CURTAIN_POLL_MS)
		# Query exceptions fail closed.
		self.controller._curtainQuery = lambda: (_ for _ in ()).throw(RuntimeError("curtain query failed"))
		timer = self.controller._curtainTimer
		self.scheduler.fire(timer)
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "screen_curtain")
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))
		# Explicit resume refuses while the fail-closed curtain query still errors.
		self.assertFalse(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)

	def test_suspend_secure_desktop_profile_and_resume_recreates_presenter(self):
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.suspend("secure_desktop"))
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertFalse(self.controller.on_secure_desktop(False))
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertGreaterEqual(sum(1 for call in self.presenter.calls if call[0] == "prepare"), 2)

		# Profile switch pauses, releases presenter, applies new settings on resume, no auto-resume.
		self.settings = settingsMod.ReadingSettings(speechRatePercent=150)
		self.assertTrue(self.controller.on_profile_switch())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "profile_switch")
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))
		# Source generation changed (reset) means resume fails closed and stops.
		self.source.generation += 1
		self.assertFalse(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertIn("The reading position is no longer available. Start reading again.", self.announcements)

	def test_config_reset_during_active_reading_pauses_and_forbids_return(self):
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.on_config_reset())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "config_reset")
		self.assertFalse(self.controller._returnAllowed)
		self.assertFalse(self.controller.return_to_source())
		self.assertIn("The reading position is no longer available.", self.announcements)
		self.assertTrue(self.controller.stop("user"))

	def test_speech_unavailable_dialog_failure_falls_back_to_announcement(self):
		self.speech._availability = model.SpeechAvailability(False, "mode_off")

		def failingDialog(message):
			raise RuntimeError("dialog failed")

		controller = self._makeController()
		controller._showUnavailableDialog = failingDialog
		self.assertFalse(controller.start())
		self.assertEqual(controller.state, model.ReadingState.STOPPED)
		self.assertIn("Speech is not available for reading right now.", self.announcements)

	def test_source_events_and_own_caret_guard(self):
		self.assertTrue(self.controller.start())
		self.controller._ownCaretGuard.expect()
		self.assertFalse(self.controller.on_caret_event())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.source.invalidations, [])
		# Expire the own-caret expectation window; a later caret event is user/source activity.
		self.controller._ownCaretGuard._until = 0.0
		self.assertTrue(self.controller.on_caret_event())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertEqual(self.controller.diagnostics()["errorId"], "source_changed")
		self.assertIn("Reading paused because the source changed.", self.announcements)
		self.assertTrue(any(call[0] == "hide" for call in self.presenter.calls))
		self.assertTrue(self.source.invalidations)
		# Resume after source invalidation fails closed and stops with a recovery hint.
		self.assertFalse(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertIn("The reading position is no longer available. Start reading again.", self.announcements)

	def test_switch_after_source_change_announces_stop_and_restart(self):
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.on_foreground_change())
		self.assertIn("Reading paused because the source changed.", self.announcements)
		self.announcements.clear()
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertEqual(self.controller.diagnostics()["errorId"], "source_changed")
		self.assertIn(
			"The reading position is no longer available. Stop reading, then start again.",
			self.announcements,
		)
		self.assertNotIn("The reading position could not be mapped.", self.announcements)
		# Stopping clears the invalidated session and a fresh source/session works.
		self.assertTrue(self.controller.stop("user"))
		self.announcements.clear()
		self.source = FakeSource(_chunks())
		self.assertTrue(self.controller.start())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)

	def test_caret_mode_external_change_fails_closed_immediately(self):
		self.settings = settingsMod.ReadingSettings(sourceCaretMode="follow")
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		# A genuine caret event outside the own-caret window is a source change and must
		# pause immediately (unless competing caret speech could be identified).
		self.assertTrue(self.controller.on_caret_event())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertEqual(self.source.invalidations, ["caret_changed"])
		self.assertIn("Reading paused because the source changed.", self.announcements)

	def test_pause_refusal_restores_preexisting_pause_token(self):
		class PauseAwareSpeech(FakeSpeechEngine):
			def __init__(self):
				super().__init__()
				self.restored = []
				self.captures = 0

			def captureGlobalPause(self):
				self.captures += 1
				return ("pause-token",)

			def restoreGlobalPause(self, token):
				self.restored.append(token)
				return True

		speech = PauseAwareSpeech()
		speech._availability = model.SpeechAvailability(False, "paused")
		controller = controllerMod.ReadingController(
			source_factory=lambda: self.source,
			speech_engine=speech,
			presenter_factory=lambda c: self.presenter,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)
		self.assertFalse(controller.start())
		self.assertEqual(speech.restored, [("pause-token",)])
		self.assertEqual(speech.calls, [])

	def test_foreground_and_document_events_pause_and_forbid_return(self):
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.on_foreground_change())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertFalse(self.controller.return_to_source())
		self.assertIn("The reading position is no longer available.", self.announcements)
		self.assertTrue(self.controller.stop("user"))

		self.source = FakeSource(_chunks())
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		self.assertTrue(self.controller.on_document_reload())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)

	def test_navigation_rate_follow_and_return_to_source(self):
		self.assertTrue(self.controller.start())
		self.assertEqual(self.controller.next_sentence(), True)
		self.assertTrue(any(call[0] == "speak" for call in self.speech.calls))
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 1)
		self.assertEqual(self.controller.previous_sentence(), True)
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 0)
		# Previous at beginning keeps session and resumes current chunk when playing.
		self.assertFalse(self.controller.previous_sentence())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)

		self.assertTrue(self.controller.change_rate(25))
		self.assertEqual(self.controller.settings.speechRatePercent, 125)
		self.assertIn("Speech rate 125 percent", self.announcements)
		self.assertTrue(self.controller.change_rate(1000))
		self.assertEqual(self.controller.settings.speechRatePercent, 200)
		self.assertFalse(self.controller.change_rate(50))

		self.assertTrue(self.controller.follow_reading_position())
		self.assertIn(("follow",), self.presenter.calls)
		self.assertTrue(self.controller.return_to_source())
		self.assertEqual(self.source.returnedPositions[-1][1], 0)
		self.assertIn("Returned to the reading position.", self.announcements)

	def test_return_to_source_on_stop_and_new_session_resets_state(self):
		self.settings = settingsMod.ReadingSettings(returnToSourceOnStop=True)
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(firstToken, 1)
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.source.returnedPositions, [(0, 1, False)])
		# Error/suspend paths never return the application caret.
		self.source = FakeSource(_chunks())
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		self.controller.suspend("secure_desktop")
		self.controller.stop("user")
		self.assertEqual(self.source.returnedPositions, [])

	def test_stop_return_to_source_failure_is_announced_not_swallowed(self):
		self.settings = settingsMod.ReadingSettings(returnToSourceOnStop=True)
		self.controller = self._makeController()
		self.assertTrue(self.controller.start())
		self.source.caretFailure = True
		self.announcements.clear()
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(len(self.source.returnedPositions), 1)
		self.assertIn("The reading position is no longer available.", self.announcements)

	def test_update_settings_applies_presentation_live_but_defers_source_options(self):
		self.assertTrue(self.controller.start())
		updated = settingsMod.ReadingSettings(
			sourceCaretMode="follow",
			maxSnapshotCharacters=1000,
			returnToSourceOnStop=True,
			speechRatePercent=175,
			followMagnifier=False,
			inPlace=settingsMod.InPlaceSettings(
				highlightGranularity="sentence",
				highlightColor="#00FF00",
				highlightWidth=6,
			),
		)
		self.assertTrue(self.controller.update_settings(updated))
		live = self.controller.settings
		self.assertEqual(live.speechRatePercent, 175)
		self.assertEqual(live.inPlace.highlightGranularity, "sentence")
		self.assertEqual(live.inPlace.highlightColor, "#00FF00")
		self.assertEqual(live.inPlace.highlightWidth, 6)
		self.assertFalse(self.controller.diagnostics()["followMagnifier"])
		# Source-affecting choices stay at the session snapshot until the next start.
		self.assertEqual(live.sourceCaretMode, "virtual")
		self.assertEqual(live.maxSnapshotCharacters, 250000)
		self.assertFalse(live.returnToSourceOnStop)
		apply = [call for call in self.presenter.calls if call[0] == "set_follow"]
		self.assertIn(("set_follow", False), apply)

	def test_switch_mode_failure_rolls_back_paused_and_shutdown_idempotent(self):
		self.assertTrue(self.controller.start())
		self.source.snapshotError = "mapping_failed"
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.READER))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.source.snapshotError = None
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.controller.shutdown()
		self.controller.shutdown_for_removal()
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertGreaterEqual(self.speech.unregistered, 1)


class TickerControllerTests(ControllerTestCase):
	def setUp(self):
		super().setUp()
		self.tickerPresenter = FakeTickerPresenter()
		self.source.snapshotTruncated = True
		self.source.continuationChunks = _chunks()
		self.controller = self._makeTickerController()

	def _makeTickerController(self, source_factory=None, tickerPresenter=None, presenter=None):
		ticker = tickerPresenter or self.tickerPresenter
		basePresenter = presenter or self.presenter

		def factory(controller, mode=None):
			if mode == model.ReadingMode.TICKER:
				return ticker
			return basePresenter

		return controllerMod.ReadingController(
			source_factory=source_factory or (lambda: self.source),
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)

	def test_ticker_seek_failure_pauses_with_mapping_failed(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.tickerPresenter.seekError = FakePresenterError("visual_unavailable")
		self.assertFalse(self.controller.next_sentence())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "mapping_failed")
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertIn("The reading position could not be mapped.", self.announcements)
		# The seek was attempted exactly once and did not advance the logical position.
		self.assertEqual(self.tickerPresenter.seekCalls, [(2, True)])
		self.assertTrue(self.controller.stop("user"))

	def test_ticker_change_rate_clamps_to_bounds_and_noops_at_the_cap(self):
		self.settings = self.settings.with_updates(
			ticker=settingsMod.TickerSettings(wordsPerMinute=995),
		)
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.change_rate(10))
		self.assertEqual(self.controller.settings.ticker.wordsPerMinute, 1000)
		self.assertIn("Ticker speed 1000 words per minute", self.announcements)
		# Already at the cap: the command is a no-op and reports failure.
		self.announcements.clear()
		self.assertFalse(self.controller.change_rate(10))
		self.assertNotIn("Ticker speed", " ".join(self.announcements))
		# The lower bound clamps to 20 words per minute.
		self.settings = self.settings.with_updates(
			ticker=settingsMod.TickerSettings(wordsPerMinute=25),
		)
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.change_rate(-100))
		self.assertEqual(self.controller.settings.ticker.wordsPerMinute, 20)
		self.assertFalse(self.controller.change_rate(-10))

	def test_ticker_start_is_visual_only_without_speech_or_dialog(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.speech.calls, [])
		self.assertEqual(self.dialogs, [])
		self.assertEqual(self.source.snapshotLoads, [250000])
		prepare = [call for call in self.tickerPresenter.calls if call[0] == "prepare"]
		self.assertEqual(len(prepare), 1)
		self.assertIsNotNone(prepare[0][1]["snapshot"])
		self.assertEqual(self.tickerPresenter.openCalls, [(0, True, True)])
		state = self.controller.diagnostics()
		self.assertEqual(state["mode"], "ticker")
		self.assertTrue(state["snapshotTruncated"])
		self.assertEqual(state["snapshotCharacters"], sum(len(chunk.text) for chunk in _chunks()))
		self.assertFalse(state["speechAvailable"])
		self.assertEqual(state["speechReason"], "not_applicable")
		self.assertEqual(state["counts"]["snapshots"], 1)
		live = self.scheduler.live()
		self.assertEqual(len(live), 1)
		self.assertEqual(live[0].delay, controllerMod.CURTAIN_POLL_MS)
		self.assertNotIn("Hello", repr(state))
		# Same-mode activation is idempotent; toggling stops cleanly.
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.toggle_ticker())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertTrue(any(call[0] == "release" for call in self.tickerPresenter.calls))
		self.assertEqual(self.scheduler.live(), [])
		self.assertIsNone(self.controller._snapshot)

	def test_ticker_pause_resume_and_external_speech_is_ignored(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.pause("user"))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertTrue(any(call[0] == "pause_clock" for call in self.tickerPresenter.calls))
		self.assertFalse(any(call[0] == "hide" for call in self.tickerPresenter.calls))
		# External announcements, speech-mode changes, and synth changes do not affect C.
		self.controller.on_external_speech()
		self.controller.on_speech_paused(True)
		self.controller.on_speech_canceled(False)
		self.controller.on_synth_changed()
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.speech.calls, [])
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(any(call[0] == "resume_clock" for call in self.tickerPresenter.calls))
		self.controller.on_external_speech()
		self.controller.on_synth_changed()
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.speech.calls, [])

	def test_ticker_anchor_navigation_return_and_end(self):
		self.source = FakeSource(_chunks())
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 1)
		self.assertGreaterEqual(self.controller.diagnostics()["counts"]["words"], 1)
		self.assertTrue(self.controller.return_to_source())
		self.assertEqual(self.source.returnedPositions[-1], (0, 1, False))
		self.assertIn("Returned to the reading position.", self.announcements)
		self.assertTrue(self.controller.next_sentence())
		self.assertEqual(self.tickerPresenter.seekCalls[-1], (2, True))
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 1)
		self.assertTrue(self.controller.previous_sentence())
		self.assertEqual(self.tickerPresenter.seekCalls[-1], (0, True))
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 0)
		self.assertFalse(self.controller.previous_sentence())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(self.controller.next_sentence())
		self.assertFalse(self.controller.next_sentence())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.announcements.count("Reading finished."), 1)
		# Stale presenter end callback after stop is ignored.
		self.controller._onTickerEnd(self.tickerPresenter)
		self.assertEqual(self.announcements.count("Reading finished."), 1)

	def test_ticker_truncated_auto_end_pauses_at_snapshot_end_and_continue_plays(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		self.controller._onTickerEnd(self.tickerPresenter)
		diag = self.controller.diagnostics()
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "snapshot_end")
		self.assertEqual(diag["errorId"], "")
		self.assertFalse(any(call[0] == "release" for call in self.tickerPresenter.calls))
		self.assertIn("End of snapshot. Use Continue after snapshot to read further.", self.announcements)
		self.assertEqual(self.source.returnedPositions, [])
		oldSource = self.source
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(oldSource.continueCalls, 1)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		commit = [call for call in self.tickerPresenter.calls if call[0] == "commit"][-1]
		self.assertEqual(commit, ("commit", True, True))

	def test_ticker_source_change_hides_pauses_and_resume_stops(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.on_foreground_change())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertEqual(self.controller.diagnostics()["errorId"], "source_changed")
		self.assertIn("Reading paused because the source changed.", self.announcements)
		self.assertTrue(any(call[0] == "hide" for call in self.tickerPresenter.calls))
		self.assertEqual(self.source.invalidations, ["foreground_changed"])
		self.assertFalse(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertIn("The reading position is no longer available. Start reading again.", self.announcements)
		self.assertEqual(self.speech.calls, [])

	def test_ticker_curtain_suspend_and_explicit_resume_recreates_at_current_word(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		self.curtain = True
		timer = self.controller._curtainTimer
		self.scheduler.fire(timer)
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "screen_curtain")
		self.assertTrue(any(call[0] == "release" for call in self.tickerPresenter.calls))
		self.curtain = False
		self.assertFalse(self.controller.on_secure_desktop(False))
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.tickerPresenter.openCalls[-1], (1, True, True))
		self.assertEqual(self.speech.calls, [])

	def test_ticker_continue_after_snapshot_replaces_generation_transactionally(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		oldSource = self.source
		oldGeneration = self.controller.diagnostics()["generation"]
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(oldSource.continueCalls, 1)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.diagnostics()["generation"], oldGeneration + 1)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 0)
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 0)
		self.assertEqual(self.controller.diagnostics()["counts"]["continues"], 1)
		self.assertGreater(self.tickerPresenter.calls.count(("stage", 0)), 0)
		self.assertTrue(any(call[0] == "commit" for call in self.tickerPresenter.calls))
		self.assertTrue(any(call[0] == "release" for call in self.tickerPresenter.calls))
		self.assertEqual(oldSource.returnedPositions, [])
		self.assertEqual(self.speech.calls, [])
		# Stale generation cannot continue again from a non-truncated snapshot.
		self.assertFalse(self.controller.continue_after_snapshot())
		self.assertIn("No further snapshot is available to continue.", self.announcements)

	def test_ticker_continue_paused_keeps_paused_state(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.pause("user"))
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		commit = [call for call in self.tickerPresenter.calls if call[0] == "commit"][-1]
		self.assertEqual(commit, ("commit", False, True))
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "user")

	def test_ticker_continue_mapping_or_stale_failure_rolls_back_paused(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		generation = self.controller.diagnostics()["generation"]
		self.source.continueError = "mapping_failed"
		releaseBefore = sum(1 for call in self.tickerPresenter.calls if call[0] == "release")
		self.assertFalse(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["generation"], generation)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "continue_failed")
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 1)
		self.assertIn("The reading position could not be mapped.", self.announcements)
		# The old presenter is paused at the same word and was not released.
		self.assertEqual(sum(1 for call in self.tickerPresenter.calls if call[0] == "release"), releaseBefore)
		self.assertTrue(any(call[0] == "pause_clock" for call in self.tickerPresenter.calls))
		self.source.continueError = "stale_endpoint"
		self.assertFalse(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.diagnostics()["errorId"], "stale_endpoint")
		self.assertIn("The reading position is no longer available.", self.announcements)

	def test_ticker_continue_presenter_failure_rolls_back_and_stops_at_end(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.tickerPresenter.stageError = FakePresenterError("visual_unavailable")
		self.assertFalse(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "visual_unavailable")
		self.assertIn("Ticker is unavailable for this text.", self.announcements)
		# Empty continuation snapshot at the document end finishes normally once.
		self.tickerPresenter.stageError = None
		self.source.continuationChunks = []
		self.controller.resume()
		self.assertFalse(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.announcements.count("Reading finished."), 1)

	def test_ticker_switch_async_waits_for_readiness_before_releasing_old_view(self):
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		asyncTicker = FakeAsyncTickerPresenter()
		self.controller._presenterFactory = (
			lambda controller, mode=None: asyncTicker
			if mode == model.ReadingMode.TICKER
			else self.presenter
		)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.state, model.ReadingState.SWITCHING)
		self.assertEqual(len(asyncTicker.stageCallbacks), 1)
		self.assertEqual(asyncTicker.commitCallbacks, [])
		self.assertFalse(any(call[0] == "release" for call in self.presenter.calls))
		asyncTicker.stageCallbacks.pop(0)(None)
		self.assertEqual(len(asyncTicker.commitCallbacks), 1)
		self.assertFalse(any(call[0] == "release" for call in self.presenter.calls))
		asyncTicker.commitCallbacks.pop(0)(None)
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))
		self.assertEqual(self.controller.diagnostics()["counts"]["switches"], 1)

	def test_ticker_pending_async_operations_cancel_cleanly(self):
		# stop during pending switch releases the hidden new presenter and ignores callbacks.
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		asyncTicker = FakeAsyncTickerPresenter()
		self.controller._presenterFactory = (
			lambda controller, mode=None: asyncTicker
			if mode == model.ReadingMode.TICKER
			else self.presenter
		)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertTrue(any(timer.delay == controllerMod.PENDING_OPERATION_TIMEOUT_MS for timer in self.scheduler.live()))
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertIsNone(self.controller._pendingPresenter)
		self.assertTrue(any(call[0] == "release" for call in asyncTicker.calls))
		asyncTicker.stageCallbacks[0](None)
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(asyncTicker.commitCallbacks, [])

		# suspend during pending switch similarly cancels pending work.
		self.source = FakeSource(_chunks())
		self.controller = self._makeController()
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		asyncTicker = FakeAsyncTickerPresenter()
		self.controller._presenterFactory = (
			lambda controller, mode=None: asyncTicker
			if mode == model.ReadingMode.TICKER
			else self.presenter
		)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.suspend("screen_curtain"))
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertIsNone(self.controller._pendingPresenter)
		asyncTicker.stageCallbacks[0](None)
		self.assertEqual(asyncTicker.commitCallbacks, [])
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)

		# source change during pending Continue fails closed without committing new view.
		firstTicker = FakeAsyncTickerPresenter()
		secondTicker = FakeAsyncTickerPresenter()
		tickerPresenters = [firstTicker, secondTicker]
		self.source = FakeSource(_chunks(), snapshotTruncated=True, continuationChunks=_chunks())

		def factory(controller, mode=None):
			if mode == model.ReadingMode.TICKER:
				return tickerPresenters.pop(0)
			return self.presenter

		self.controller = controllerMod.ReadingController(
			source_factory=lambda: self.source,
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.SWITCHING)
		self.assertTrue(self.controller.on_foreground_change(object()))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertIsNone(self.controller._pendingPresenter)
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))
		self.assertTrue(any(call[0] == "release" for call in secondTicker.calls))
		secondTicker.stageCallbacks[0](None)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)

		# timeout fails closed and restores the old paused session.
		firstTicker = FakeAsyncTickerPresenter()
		secondTicker = FakeAsyncTickerPresenter()
		tickerPresenters = [firstTicker, secondTicker]
		self.source = FakeSource(_chunks(), snapshotTruncated=True, continuationChunks=_chunks())
		self.controller = controllerMod.ReadingController(
			source_factory=lambda: self.source,
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.continue_after_snapshot())
		timeout = [timer for timer in self.scheduler.live() if timer.delay == controllerMod.PENDING_OPERATION_TIMEOUT_MS]
		self.assertEqual(len(timeout), 1)
		self.scheduler.fire(timeout[0])
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "visual_unavailable")
		self.assertIsNone(self.controller._pendingPresenter)
		self.assertTrue(any(call[0] == "release" for call in secondTicker.calls))
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))

	def test_ticker_async_switch_and_continue_failures_keep_old_paused_view(self):
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		failedTicker = FakeAsyncTickerPresenter()
		self.controller._presenterFactory = (
			lambda controller, mode=None: failedTicker
			if mode == model.ReadingMode.TICKER
			else self.presenter
		)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		failedTicker.stageCallbacks.pop(0)("window_create_failed")
		diag = self.controller.diagnostics()
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "switch_failed")
		self.assertEqual(diag["errorId"], "window_create_failed")
		self.assertFalse(any(call[0] == "release" for call in self.presenter.calls))
		self.assertTrue(any(call[0] == "release" for call in failedTicker.calls))
		self.assertIn("Ticker is unavailable for this text.", self.announcements)

		# Continue after snapshot keeps the old Ticker paused until new renderer readiness.
		firstTicker = FakeAsyncTickerPresenter()
		secondTicker = FakeAsyncTickerPresenter()
		tickerPresenters = [firstTicker, secondTicker]
		self.source = FakeSource(_chunks(), snapshotTruncated=True, continuationChunks=_chunks())

		def factory(controller, mode=None):
			if mode == model.ReadingMode.TICKER:
				return tickerPresenters.pop(0)
			return self.presenter

		self.controller = controllerMod.ReadingController(
			source_factory=lambda: self.source,
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(firstTicker, 1, 0, 1)
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.SWITCHING)
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))
		secondTicker.stageCallbacks.pop(0)("show_failed")
		diag = self.controller.diagnostics()
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "continue_failed")
		self.assertEqual(diag["errorId"], "show_failed")
		self.assertEqual(diag["wordIndex"], 1)
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))
		self.assertTrue(any(call[0] == "release" for call in secondTicker.calls))

		# A successful async Continue releases the old presenter only after show readiness.
		firstTicker = FakeAsyncTickerPresenter()
		secondTicker = FakeAsyncTickerPresenter()
		tickerPresenters = [firstTicker, secondTicker]
		self.controller = controllerMod.ReadingController(
			source_factory=lambda: self.source,
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=lambda: self.settings,
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))
		secondTicker.stageCallbacks.pop(0)(None)
		self.assertEqual(len(secondTicker.commitCallbacks), 1)
		self.assertFalse(any(call[0] == "release" for call in firstTicker.calls))
		secondTicker.commitCallbacks.pop(0)(None)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(any(call[0] == "release" for call in firstTicker.calls))

	def test_ticker_switch_from_a_uses_current_acknowledged_word(self):
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		token = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(token, 1)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(len(self.source.sourceFromRangeCalls), 1)
		self.assertEqual(self.source.sourceFromRangeCalls[0], "word:6:12")
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))
		self.assertTrue(any(call[0] == "stage" for call in self.tickerPresenter.calls))
		self.assertTrue(any(call[0] == "commit" for call in self.tickerPresenter.calls))
		self.assertEqual(self.controller.diagnostics()["counts"]["switches"], 1)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 0)
		self.assertFalse(self.speech.ownsUtterance)
		self.assertEqual(self.controller.diagnostics()["speechReason"], "not_applicable")
		# Switching back to A verifies mapping and speech start at the current visual word.
		self.controller._onTickerAnchor(self.tickerPresenter, 0, 0, 0)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(self.controller._source.resumeChunkCalls)
		speak = [call for call in self.speech.calls if call[0] == "speak"][-1][1]
		self.assertEqual(speak["startWordIndex"], 0)
		self.assertTrue(self.speech.ownsUtterance)
		self.assertEqual(self.controller.diagnostics()["counts"]["switches"], 2)
		self.assertEqual(len(self.scheduler.live()), 2)

	def test_ticker_switch_failures_roll_back_old_view_paused(self):
		# A -> C presenter failure keeps A paused and does not release its presenter.
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		self.tickerPresenter.stageError = FakePresenterError("visual_unavailable")
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "visual_unavailable")
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "switch_failed")
		self.assertFalse(any(call[0] == "release" for call in self.presenter.calls))
		self.assertIn("Ticker is unavailable for this text.", self.announcements)
		# A -> C mapping failure leaves A paused with mapping_failed.
		self.tickerPresenter.stageError = None
		self.controller.resume()
		self.source.mappingFailure = True
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertIn("The reading position could not be mapped.", self.announcements)

	def test_ticker_to_a_failure_and_speech_unavailable_roll_back_paused(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.presenter.showResult = False
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertFalse(any(call[0] == "release" for call in self.tickerPresenter.calls))
		# Explicit resume can switch once mapping works.
		self.presenter.showResult = True
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		# Speech unavailable refuses C -> A and leaves C paused at the same position.
		self.controller.stop("user")
		self.tickerPresenter = FakeTickerPresenter()
		self.source = FakeSource(_chunks(), snapshotTruncated=True)
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.speech._availability = model.SpeechAvailability(False, "mode_off")
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "speech_unavailable")
		self.assertIn("Speech is not available for reading right now.", self.announcements)

	def test_ticker_presenter_start_failure_cleans_up_without_speech(self):
		self.tickerPresenter.stageError = FakePresenterError("unrenderable")
		self.assertFalse(self.controller.start(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "unrenderable")
		self.assertTrue(any(call[0] == "release" for call in self.tickerPresenter.calls))
		self.assertEqual(self.speech.calls, [])
		self.assertEqual(self.dialogs, [])
		# Renderer/window failure during open fails closed with a static message.
		self.tickerPresenter = FakeTickerPresenter()
		self.tickerPresenter.openError = FakePresenterError("visual_unavailable")
		self.controller = self._makeTickerController()
		self.assertFalse(self.controller.start(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "visual_unavailable")
		self.assertIn("Ticker is unavailable for this text.", self.announcements)

	def test_ticker_return_on_stop_uses_current_visual_word_and_error_is_generic(self):
		self.settings = settingsMod.ReadingSettings(returnToSourceOnStop=True)
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 1, 0, 1)
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.source.returnedPositions, [(0, 1, False)])
		self.settings = settingsMod.ReadingSettings(returnToSourceOnStop=True)
		self.source = FakeSource(_chunks(), snapshotTruncated=True)
		self.tickerPresenter = FakeTickerPresenter()
		self.controller = self._makeTickerController()
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		self.controller._onTickerAnchor(self.tickerPresenter, 0, 0, 0)
		self.controller._onTickerFailed(self.tickerPresenter, "update_failed")
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "update_failed")
		self.assertTrue(any(call[0] == "hide" for call in self.tickerPresenter.calls))
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.source.returnedPositions, [])

	def test_ticker_live_settings_display_change_and_follow(self):
		self.assertTrue(self.controller.start(model.ReadingMode.TICKER))
		updated = self.settings.with_updates(
			sourceCaretMode="follow",
			maxSnapshotCharacters=1000,
			returnToSourceOnStop=True,
			followMagnifier=False,
			ticker=settingsMod.TickerSettings(
				position="top",
				fullscreen=True,
				wordsPerMinute=240,
				fontSizePt=48,
			),
		)
		self.assertTrue(self.controller.update_settings(updated))
		live = self.controller.settings
		self.assertEqual(live.ticker.position, "top")
		self.assertTrue(live.ticker.fullscreen)
		self.assertEqual(live.ticker.wordsPerMinute, 240)
		self.assertEqual(live.ticker.fontSizePt, 48)
		self.assertFalse(self.controller.diagnostics()["followMagnifier"])
		self.assertEqual(live.sourceCaretMode, "virtual")
		self.assertEqual(live.maxSnapshotCharacters, 250000)
		self.assertFalse(live.returnToSourceOnStop)
		self.assertTrue(any(call[0] == "apply_settings" for call in self.tickerPresenter.calls))
		self.assertIn(("set_follow", False), self.tickerPresenter.calls)
		self.assertTrue(self.controller.on_display_change())
		self.assertIn(("display_change",), self.tickerPresenter.calls)
		self.assertTrue(self.controller.follow_reading_position())
		self.assertIn(("follow",), self.tickerPresenter.calls)
		self.assertIn("Following reading position.", self.announcements)
		# Slower/faster adjusts the visual ticker rate for C without speech changes.
		before = self.controller.settings.ticker.wordsPerMinute
		self.assertTrue(self.controller.change_rate(10))
		self.assertEqual(self.controller.settings.ticker.wordsPerMinute, before + 10)
		self.assertIn("Ticker speed 250 words per minute", self.announcements)
		self.assertEqual(self.speech.calls, [])


class ReaderControllerTests(ControllerTestCase):
	def setUp(self):
		super().setUp()
		self.readerPresenter = FakeReaderPresenter()
		self.tickerPresenter = FakeTickerPresenter()
		self.controller = self._makeReaderController()

	def _makeReaderController(self, source_factory=None, presenter=None, readerPresenter=None, tickerPresenter=None, settings_provider=None):
		basePresenter = presenter or self.presenter
		reader = readerPresenter or self.readerPresenter
		ticker = tickerPresenter or self.tickerPresenter

		def factory(controller, mode=None):
			if mode == model.ReadingMode.READER:
				return reader
			if mode == model.ReadingMode.TICKER:
				return ticker
			return basePresenter

		return controllerMod.ReadingController(
			source_factory=source_factory or (lambda: self.source),
			speech_engine=self.speech,
			presenter_factory=factory,
			settings_provider=settings_provider or (lambda: self.settings),
			announce=self.announcements.append,
			show_unavailable_dialog=self.dialogs.append,
			call_later=self.scheduler,
			curtain_query=lambda: self.curtain,
		)

	def _readerSettings(self, **readerOverrides):
		reader = settingsMod.ReaderSettings(**readerOverrides)
		return self.settings.with_updates(reader=reader)

	def _fireDeferredSpeechStart(self):
		fired = False
		for attr in ("_readerStartTimer", "_inlineStartTimer"):
			timer = getattr(self.controller, attr)
			if timer is not None:
				self.scheduler.fire(timer)
				fired = True
		return fired

	def test_deferred_inline_start_after_source_invalidation_fails_closed(self):
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		speakBefore = len([call for call in self.speech.calls if call[0] == "speak"])
		self.announcements.clear()
		# Switching B -> A defers speech start until the reader focus-restore settles.
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.state, model.ReadingState.STARTING)
		self.assertIsNotNone(self.controller._inlineStartTimer)
		# The source changes before the deferred start fires: speech must not take over.
		self.controller._source.invalidate("external")
		self._fireDeferredSpeechStart()
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertIn("Reading paused because the source changed.", self.announcements)
		self.assertEqual(len([call for call in self.speech.calls if call[0] == "speak"]), speakBefore)

	def test_shutdown_with_pending_deferred_reader_start_stops_cleanly(self):
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.assertIsNotNone(self.controller._readerStartTimer)
		self.controller.shutdown()
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		# A late timer callback cannot start speech on the stopped session.
		speakBefore = len([call for call in self.speech.calls if call[0] == "speak"])
		self._fireDeferredSpeechStart()
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(len([call for call in self.speech.calls if call[0] == "speak"]), speakBefore)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))

	def test_reader_source_change_keeps_snapshot_and_announces_once(self):
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.announcements.clear()
		# A source change during Reader playback keeps the snapshot session running...
		self.assertTrue(self.controller.on_focus_change())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertIn("The source changed; reading continues from the saved copy.", self.announcements)
		# ...and the announcement is one-shot per session.
		self.announcements.clear()
		self.assertTrue(self.controller.on_document_reload())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertNotIn("The source changed; reading continues from the saved copy.", self.announcements)

	def test_reader_close_stop_failure_clears_session_fail_closed(self):
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		presenter = self.controller._presenter
		self.assertIsNotNone(presenter)

		def raisingStop(*args, **kwargs):
			raise RuntimeError("stop failed")

		self.controller.stop = raisingStop
		# The reader window releases itself regardless of the controller outcome, so the
		# session must not keep playing against a dead presenter.
		self.assertFalse(self.controller._onReaderClose(presenter))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertFalse(self.controller.isActive)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))

	def test_reader_start_manual_on_speech_disabled_or_unavailable(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		diag = self.controller.diagnostics()
		self.assertEqual(diag["mode"], "reader")
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "manual")
		self.assertEqual(diag["speechReason"], "disabled")
		self.assertEqual(self.readerPresenter.openCalls, [(model.ReaderMode.MANUAL, 0, True)])
		self.assertEqual(self.speech.calls, [])
		self.assertEqual(self.dialogs, [])
		live = self.scheduler.live()
		self.assertEqual(len(live), 1)
		self.assertEqual(live[0].delay, controllerMod.CURTAIN_POLL_MS)
		self.assertEqual(self.source.snapshotLoads, [250000])
		self.assertTrue(self.controller.stop("user"))
		self.assertEqual(self.speech.calls, [])
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)

		# Speech enabled but unavailable opens manual with the availability reason.
		self.settings = self._readerSettings(speechEnabled=True)
		self.speech._availability = model.SpeechAvailability(False, "mode_off")
		self.source = FakeSource(_chunks())
		self.readerPresenter = FakeReaderPresenter()
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		diag = self.controller.diagnostics()
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["speechReason"], "mode_off")
		self.assertEqual(self.speech.calls, [])
		self.assertEqual(self.dialogs, [])

	def test_reader_automatic_speaks_snapshot_chunks_highlights_and_finishes(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		# Opening the focused reader delays speech ownership until focus speech settles.
		self.assertEqual(self.controller.state, model.ReadingState.STARTING)
		self.assertEqual(self.speech.calls, [])
		self.assertTrue(self._fireDeferredSpeechStart())
		diag = self.controller.diagnostics()
		self.assertEqual(diag["mode"], "reader")
		self.assertEqual(diag["readerMode"], "automatic")
		self.assertEqual(diag["state"], "playing")
		self.assertEqual(self.readerPresenter.openCalls, [(model.ReaderMode.AUTOMATIC, 0, True)])
		self.assertEqual(self.readerPresenter.showCalls[0][1], 0)
		speak = [call for call in self.speech.calls if call[0] == "speak"]
		self.assertEqual(len(speak), 1)
		self.assertEqual(speak[0][1]["text"], "Hello world.")
		token = speak[0][1]["token"]
		self.controller.on_speech_boundary(token, 1)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 1)
		self.assertEqual(self.readerPresenter.showCalls[-1][1], 1)
		self.assertEqual(self.controller.diagnostics()["counts"]["boundaries"], 1)
		self.controller.on_speech_complete(token, "end_callback")
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		speak = [call for call in self.speech.calls if call[0] == "speak"]
		self.assertEqual(len(speak), 2)
		self.assertEqual(speak[1][1]["text"], "Second sentence.")
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], 1)
		secondToken = speak[1][1]["token"]
		self.controller.on_speech_complete(secondToken, "end_callback")
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.announcements.count("Reading finished."), 1)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		self.assertIsNone(self.controller._snapshot)

	def test_reader_coalesced_boundaries_highlight_whole_chunk(self):
		chunks = _chunks()
		chunks[0].rangeInfo = "chunk0-range"
		chunks[1].rangeInfo = "chunk1-range"
		self.source = FakeSource(chunks)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_complete(firstToken, "end_callback")
		self.assertFalse(self.controller._chunkWordSync)
		secondChunk = chunks[1]
		self.assertEqual(self.readerPresenter.showCalls[-1], (secondChunk, None))
		before = len(self.readerPresenter.showCalls)
		secondToken = [call for call in self.speech.calls if call[0] == "speak"][-1][1]["token"]
		self.controller.on_speech_boundary(secondToken, 1)
		self.assertEqual(len(self.readerPresenter.showCalls), before)
		self.assertEqual(self.controller.diagnostics()["wordIndex"], 0)

	def test_reader_pause_resume_external_speech_and_manual_fallback(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		firstToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(firstToken, 1)
		self.assertTrue(self.controller.pause("user"))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "user")
		self.assertEqual(self.speech.calls[-1], ("pause",))
		self.assertFalse(any(call[0] == "hide" for call in self.readerPresenter.calls))
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.speech.calls[-1], ("resume",))
		# External speech pauses automatic B without canceling external speech.
		self.speech.ownsUtterance = False
		self.controller.on_external_speech()
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "external_speech")
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		lastSpeak = [call for call in self.speech.calls if call[0] == "speak"][-1][1]
		self.assertEqual(lastSpeak["startWordIndex"], 1)
		# Mode availability loss falls back to Manual at the acknowledged range.
		self.speech._availability = model.SpeechAvailability(False, "mode_off")
		self.controller._pollSpeech()
		diag = self.controller.diagnostics()
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["speechReason"], "mode_off")
		self.assertEqual(diag["pausedReason"], "speech_unavailable")
		self.assertEqual(self.readerPresenter.mode, model.ReaderMode.MANUAL)
		self.assertTrue(any(call[0] == "set_reader_mode" for call in self.readerPresenter.calls))
		self.assertIn("Manual reading.", self.announcements)
		# Returning to Talk never auto-resumes and Play is refused in Manual mode.
		self.speech._availability = model.SpeechAvailability(True, "ok")
		self.assertFalse(self.controller.toggle_pause())
		self.assertEqual(self.controller.diagnostics()["readerMode"], "manual")
		self.assertFalse(self.controller.change_rate(10))

	def test_reader_synth_change_falls_back_to_manual(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.speech._availability = model.SpeechAvailability(False, "no_synth")
		self.controller.on_synth_changed()
		diag = self.controller.diagnostics()
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "synth_changed")
		self.assertEqual(self.readerPresenter.mode, model.ReaderMode.MANUAL)
		self.assertFalse(self.controller.resume())

	def test_reader_manual_caret_navigation_and_return_to_source(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.assertFalse(self.controller.toggle_pause())
		self.assertFalse(self.controller.change_rate(10))
		self.controller._onReaderManualPosition(self.readerPresenter, 1, 0, 25)
		diag = self.controller.diagnostics()
		self.assertEqual(diag["chunkIndex"], 1)
		self.assertEqual(diag["wordIndex"], 0)
		# The manual reader navigation moves to the next document block.
		doc = self.readerPresenter.document
		firstNext = doc.nextBlockOffset(1, 0)
		self.assertIsNotNone(firstNext)
		located = doc.locateOffset(firstNext)
		self.assertTrue(self.controller.next_paragraph())
		self.assertEqual(self.readerPresenter.manualOffsets[-1], firstNext)
		self.assertEqual(self.controller.diagnostics()["chunkIndex"], located[0])
		self.assertEqual(self.controller.diagnostics()["wordIndex"], located[1])
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.speech.calls, [])
		self.assertTrue(self.controller.return_to_source())
		self.assertTrue(self.source.returnedPositions)
		self.assertEqual(self.source.returnedPositions[-1][1], 0)
		# Source generation invalidation makes return fail closed but keeps B open.
		before = self.source.invalidations[:]
		self.controller.on_foreground_change("reader-window")
		self.assertEqual(self.source.invalidations, before)
		self.controller.on_foreground_change(object())
		self.assertTrue(self.source.invalidations)
		self.assertEqual(self.controller.mode, model.ReadingMode.READER)
		self.assertFalse(any(call[0] == "release" for call in self.readerPresenter.calls))
		self.assertFalse(self.controller.return_to_source())
		self.assertIn("The reading position is no longer available.", self.announcements)

	def test_reader_own_window_events_are_ignored(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.controller.on_foreground_change("reader-window")
		self.controller.on_focus_change("reader-window")
		self.controller.on_caret_event("reader-window")
		self.controller.on_document_reload("reader-window")
		self.assertEqual(self.source.invalidations, [])
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)

	def test_reader_switch_a_to_b_and_b_to_ticker_with_rollbacks(self):
		# A -> B automatic starts at the acknowledged word and releases A.
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		token = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(token, 1)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.READER))
		self.assertEqual(self.controller.mode, model.ReadingMode.READER)
		self.assertEqual(self.controller.diagnostics()["readerMode"], "automatic")
		self.assertEqual(self.controller.state, model.ReadingState.STARTING)
		self.assertTrue(self._fireDeferredSpeechStart())
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.source.sourceFromRangeCalls[-1], "word:6:12")
		self.assertTrue(any(call[0] == "release" for call in self.presenter.calls))
		self.assertIn(("stage", model.ReaderMode.AUTOMATIC, 0), self.readerPresenter.calls)
		self.assertIn(("commit", True), self.readerPresenter.calls)
		self.assertTrue(self.controller.diagnostics()["counts"]["switches"] >= 1)
		self.assertEqual(self.controller.diagnostics()["speechReason"], "ok")
		self.assertFalse(self.controller._utteranceActive is False)
		# B -> Ticker starts from the current acknowledged word, then rolls back on failure.
		self.controller._readerShowCurrentPosition()
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		self.assertTrue(any(call[0] == "commit" for call in self.tickerPresenter.calls))
		self.assertFalse(self.speech.ownsUtterance)
		# Now force Ticker -> B failure and verify paused rollback without losing Ticker.
		self.controller._source.mappingFailure = True
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.READER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "mapping_failed")
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "switch_failed")
		self.assertIn("The reading position could not be mapped.", self.announcements)

	def test_reader_manual_b_to_a_unavailable_keeps_reader_unchanged(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.readerPresenter.calls.clear()
		self.speech._availability = model.SpeechAvailability(False, "paused")
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.READER)
		self.assertEqual(self.controller.diagnostics()["readerMode"], "manual")
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "")
		self.assertEqual(self.readerPresenter.calls, [])
		self.assertIn("Speech is not available for reading right now.", self.announcements)
		# With speech available, Manual B -> A switches from the explicit reader position.
		self.speech._availability = model.SpeechAvailability(True, "ok")
		self.controller._onReaderManualPosition(self.readerPresenter, 1, 0, 20)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.IN_PLACE)
		self.assertEqual(self.source.sourceFromRangeCalls[-1], "word:0:6")
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		# B -> A waits for the expected source focus restore before speaking.
		self.assertEqual(self.controller.state, model.ReadingState.STARTING)
		self.assertTrue(self._fireDeferredSpeechStart())
		self.assertEqual(self.controller.diagnostics()["state"], "playing")

	def test_reader_invalid_source_switch_announces_restart_before_speech_check(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.controller.on_foreground_change(object())
		self.speech._availability = model.SpeechAvailability(False, "paused")
		self.announcements.clear()
		self.assertFalse(self.controller.switch_mode(model.ReadingMode.IN_PLACE))
		self.assertEqual(self.controller.mode, model.ReadingMode.READER)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "source_changed")
		self.assertIn(
			"The reading position is no longer available. Stop reading, then start again.",
			self.announcements,
		)
		self.assertNotIn("Speech is not available for reading right now.", self.announcements)

	def test_reader_switch_suppresses_only_expected_source_focus_event(self):
		topWindow = SimpleNamespace(windowHandle=999, parent=None)
		sourceObject = SimpleNamespace(windowHandle=777, parent=topWindow)
		self.source.object = sourceObject
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		# Expected focus restoration event on the source object's top-level window is ignored.
		self.assertFalse(self.controller.on_foreground_change(topWindow))
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		# An unrelated foreground change within the same window still fails closed.
		other = SimpleNamespace(windowHandle=888, parent=None)
		self.assertTrue(self.controller.on_foreground_change(other))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertEqual(self.controller.diagnostics()["pausedReason"], "source_changed")
		self.assertTrue(any(call[0] == "hide" for call in self.tickerPresenter.calls))
		# An unfocused Reader close must not arm any suppression for the same object.
		self.controller.stop("user")
		self.source = FakeSource(_chunks())
		self.source.object = sourceObject
		self.readerPresenter = FakeReaderPresenter()
		self.readerPresenter.focused = False
		self.tickerPresenter = FakeTickerPresenter()
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertTrue(self.controller.on_foreground_change(sourceObject))
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)

	def test_reader_manual_b_to_ticker_and_a_to_b_manual(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.controller._onReaderManualPosition(self.readerPresenter, 1, 0, 20)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.TICKER))
		self.assertEqual(self.controller.mode, model.ReadingMode.TICKER)
		self.assertEqual(self.controller.state, model.ReadingState.PLAYING)
		self.assertEqual(self.source.sourceFromRangeCalls[-1], "word:0:6")
		self.assertEqual(self.speech.calls, [])
		self.controller.stop("user")
		# A -> B with speech disabled opens Manual without speech/dialog.
		self.source = FakeSource(_chunks())
		self.speech.calls = []
		self.readerPresenter = FakeReaderPresenter()
		self.tickerPresenter = FakeTickerPresenter()
		self.controller = self._makeReaderController()
		self.speech._availability = model.SpeechAvailability(True, "ok")
		self.assertTrue(self.controller.start(model.ReadingMode.IN_PLACE))
		self.settings = self._readerSettings(speechEnabled=False)
		self.assertTrue(self.controller.switch_mode(model.ReadingMode.READER))
		diag = self.controller.diagnostics()
		self.assertEqual(diag["mode"], "reader")
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["speechReason"], "disabled")

	def test_reader_continue_manual_and_automatic_snapshot_end(self):
		self.settings = self._readerSettings(speechEnabled=False)
		self.source = FakeSource(_chunks(), snapshotTruncated=True, continuationChunks=_chunks())
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		oldSource = self.source
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(oldSource.continueCalls, 1)
		self.assertEqual(self.controller.mode, model.ReadingMode.READER)
		self.assertEqual(self.controller.diagnostics()["readerMode"], "manual")
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)
		self.assertGreaterEqual(self.controller.diagnostics()["generation"], 1)
		self.assertEqual(self.controller.diagnostics()["counts"]["continues"], 1)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		# Automatic B pauses at snapshot_end and Continue resumes new generation speech.
		self.controller.stop("user")
		self.settings = self._readerSettings(speechEnabled=True)
		self.speech._availability = model.SpeechAvailability(True, "ok")
		self.source = FakeSource(
			[_chunks()[0]],
			snapshotTruncated=True,
			continuationChunks=[_chunks()[1]],
		)
		self.readerPresenter = FakeReaderPresenter()
		self.tickerPresenter = FakeTickerPresenter()
		self.speech.calls = []
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		token = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_complete(token, "end_callback")
		diag = self.controller.diagnostics()
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["pausedReason"], "snapshot_end")
		self.assertEqual(diag["readerMode"], "automatic")
		self.assertIn("End of snapshot. Use Continue after snapshot to read further.", self.announcements)
		self.assertFalse(self.controller.resume())
		self.assertTrue(self.controller.continue_after_snapshot())
		self.assertEqual(self.controller.state, model.ReadingState.STARTING)
		self.assertTrue(self._fireDeferredSpeechStart())
		diag = self.controller.diagnostics()
		self.assertEqual(diag["state"], "playing")
		self.assertEqual(diag["readerMode"], "automatic")
		self.assertEqual(diag["counts"]["continues"], 1)
		self.assertEqual([call for call in self.speech.calls if call[0] == "speak"][-1][1]["text"], "Second sentence.")

	def test_reader_suspend_curtain_profile_and_resume_with_manual_settings(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self._fireDeferredSpeechStart()
		leaseToken = [call for call in self.speech.calls if call[0] == "speak"][0][1]["token"]
		self.controller.on_speech_boundary(leaseToken, 1)
		self.curtain = True
		self.scheduler.fire(self.controller._curtainTimer)
		self.assertEqual(self.controller.state, model.ReadingState.SUSPENDED)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		self.curtain = False
		self.assertFalse(self.controller.on_secure_desktop(False))
		# Static manual fallback opens same document when speech is disabled on resume.
		self.settings = self._readerSettings(speechEnabled=False)
		self.controller._settings = self.settings
		self.readerPresenter = FakeReaderPresenter()
		# Keep same controller but presenter factory returns a fresh reader presenter.
		self.controller._presenterFactory = lambda c, mode=None: self.readerPresenter if mode == model.ReadingMode.READER else self.presenter
		self.assertFalse(self.controller.resume())
		diag = self.controller.diagnostics()
		self.assertEqual(diag["state"], "paused")
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["pausedReason"], "speech_disabled")
		self.assertEqual(self.readerPresenter.openCalls[-1][0], model.ReaderMode.MANUAL)
		self.assertEqual(self.readerPresenter.openCalls[-1][1], self.controller._readerCurrentOffset())
		self.assertTrue(self.readerPresenter.calls[0][0] == "prepare")
		# Explicit resume in manual opens/reopens static reader only when presenter released.
		self.controller.stop("user")
		self.readerPresenter = FakeReaderPresenter()
		self.controller = self._makeReaderController()
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.assertTrue(self.controller.suspend("secure_desktop"))
		self.assertTrue(self.controller.resume())
		self.assertEqual(self.readerPresenter.openCalls[-1][0], model.ReaderMode.MANUAL)
		self.assertEqual(self.controller.state, model.ReadingState.PAUSED)

	def test_reader_close_callback_and_presenter_failure_cleanup(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		self.assertTrue(self.controller._onReaderClose(self.readerPresenter))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))
		# Presenter prepare failure cleans source/snapshot without speech or dialog.
		self.speech.calls = []
		self.readerPresenter = FakeReaderPresenter()
		self.readerPresenter.prepareError = FakePresenterError("window_unavailable")
		self.source = FakeSource(_chunks())
		self.controller = self._makeReaderController()
		self.assertFalse(self.controller.start(model.ReadingMode.READER))
		self.assertEqual(self.controller.state, model.ReadingState.STOPPED)
		self.assertEqual(self.controller.diagnostics()["errorId"], "window_unavailable")
		self.assertIn("Document Reader is unavailable.", self.announcements)
		self.assertEqual(self.speech.calls, [])
		self.assertEqual(self.dialogs, [])
		self.assertTrue(any(call[0] == "release" for call in self.readerPresenter.calls))

	def test_reader_update_settings_live_and_auto_to_manual_disabled(self):
		self.assertTrue(self.controller.start(model.ReadingMode.READER))
		updated = self.settings.with_updates(
			reader=settingsMod.ReaderSettings(
				speechEnabled=False,
				autoScroll=False,
				fullscreen=True,
				fontFamily="Tahoma",
				fontSizePt=40,
				foregroundColor="#112233",
				backgroundColor="#FFFFFF",
				highlightColor="#00FF00",
			),
		)
		self.assertTrue(self.controller.update_settings(updated))
		diag = self.controller.diagnostics()
		self.assertEqual(diag["readerMode"], "manual")
		self.assertEqual(diag["pausedReason"], "speech_disabled")
		self.assertTrue(any(call[0] == "apply_settings" for call in self.readerPresenter.calls))
		self.assertTrue(any(call[0] == "set_reader_mode" for call in self.readerPresenter.calls))
		self.assertEqual(self.controller.settings.reader.fontFamily, "Tahoma")
		self.assertTrue(self.controller.settings.reader.fullscreen)
		self.assertFalse(self.controller.settings.reader.speechEnabled)


if __name__ == "__main__":
	unittest.main()

