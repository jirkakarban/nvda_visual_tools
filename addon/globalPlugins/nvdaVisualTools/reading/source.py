# SPDX-License-Identifier: GPL-2.0-or-later
"""Public-API text source acquisition, bounded segments, and codepoint mapping (M7-T2)."""

import re
import time
from dataclasses import dataclass

from .model import (
	ReaderBlock,
	SourceChunk,
	SourceSnapshot,
	WordSpan,
	normalizeReaderText,
	normalizedReaderOffset,
)

ES_PASSWORD = 0x20
DEFAULT_MAX_CHUNK_CHARACTERS = 1200
_WORD_RE = re.compile(r"\S+")
# Placeholder/format characters that carry no readable text on their own. Firefox can expose
# an object replacement character for an embedded web document when its browse-mode virtual
# buffer is not prepared yet; treating that as readable text makes Read from Here start
# silently and immediately end with nothing spoken or outlined.
_UNREADABLE_PLACEHOLDER_CHARS = ("\ufffc", "\u200b", "\u200c", "\u200d", "\u2060", "\ufeff")


def hasReadableText(text):
	if not isinstance(text, str):
		return False
	for char in _UNREADABLE_PLACEHOLDER_CHARS:
		text = text.replace(char, "")
	return bool(text.strip())


class SourceError(Exception):
	def __init__(self, reason):
		super().__init__(reason)
		self.reason = reason


@dataclass(frozen=True)
class ResolvedStart:
	startInfo: object
	limitInfo: object = None
	kind: str = "caret"
	object: object = None
	selectionRange: bool = False


class OwnCaretGuard:
	"""Tag controller-initiated caret updates so their events do not invalidate the source.

	A single public TextInfo.updateCaret() call can emit more than one caret/selection event
	on real controls, so the guard accepts any caret event within its short expectation window.
	"""

	def __init__(self, timeout=0.25, clock=time.monotonic):
		self._timeout = timeout
		self._clock = clock
		self._until = 0.0

	def expect(self):
		self._until = self._clock() + self._timeout

	def consume(self):
		if self._until and self._clock() <= self._until:
			return True
		self._until = 0.0
		return False

	def reset(self):
		self._until = 0.0


def _safeRoleName(obj):
	try:
		role = getattr(obj, "role", None)
		return getattr(role, "name", None) or str(role or "")
	except Exception:
		return ""


def isProtectedObject(obj, controlTypes=None):
	"""Fail-closed protected/password capability check performed before any text extraction."""
	if obj is None:
		return False
	try:
		if bool(getattr(obj, "isPassword", False)):
			return True
		if bool(getattr(obj, "isProtected", False)):
			return True
	except Exception:
		return True
	try:
		states = getattr(obj, "states", ()) or ()
		role = None
		try:
			role = getattr(obj, "role", None)
		except Exception:
			return True
		roleName = getattr(role, "name", None) or str(role or "")
		if controlTypes is not None:
			stateEnum = getattr(controlTypes, "State", None)
			roleEnum = getattr(controlTypes, "Role", None)
			protected = getattr(stateEnum, "PROTECTED", None)
			if protected is not None and protected in states:
				return True
			if role == getattr(roleEnum, "PASSWORDEDIT", None):
				return True
		else:
			for state in states:
				if str(getattr(state, "name", state)).upper() == "PROTECTED":
					return True
		if str(roleName).upper() == "PASSWORDEDIT":
			return True
		try:
			style = int(getattr(obj, "windowStyle", 0) or 0)
		except Exception:
			return True
		# WinForms UseSystemPasswordChar was observed with ES_PASSWORD style but without
		# PROTECTED/isProtected in M6-T2; only apply this to Edit-like objects.
		if (style & ES_PASSWORD) and "EDIT" in str(roleName).upper():
			return True
	except Exception:
		return True
	return False


def _chain(obj, maxDepth=16):
	seen = set()
	current = obj
	for _ in range(maxDepth):
		if current is None or id(current) in seen:
			break
		seen.add(id(current))
		yield current
		try:
			current = getattr(current, "parent", None)
		except Exception:
			break


def isValidReviewSource(reviewObj, focusObj, foregroundObj=None):
	"""Return True only when the review object belongs to the current focus/foreground context."""
	if reviewObj is None or focusObj is None:
		return False
	try:
		if reviewObj is focusObj or reviewObj == focusObj:
			return True
	except Exception:
		pass
	try:
		for candidate in _chain(reviewObj):
			if candidate is focusObj or candidate == focusObj:
				return True
		for candidate in _chain(focusObj):
			if candidate is reviewObj or candidate == reviewObj:
				return True
		reviewRoot = getattr(reviewObj, "rootNVDAObject", None)
		focusRoot = getattr(focusObj, "rootNVDAObject", None)
		if reviewRoot is not None and reviewRoot is focusRoot:
			return True
		if foregroundObj is not None:
			for candidate in _chain(reviewObj):
				if candidate is foregroundObj or candidate == foregroundObj:
					return True
			for candidate in _chain(foregroundObj):
				if candidate is reviewObj or candidate == reviewObj:
					return True
	except Exception:
		return False
	return False


def _capTextRange(info, maxCharacters):
	"""Return (boundedCopy, tooLong, lengthKnown) using public TextInfo endpoints.

	The endpoint operation must be invoked on the expanded range (moveToCodepointOffset
	is relative to the range start and rejects offsets beyond its length). On backends
	without codepoint mapping the original range is returned for compatibility.
	"""
	if info is None:
		return None, False, False
	try:
		limit = max(1, int(maxCharacters))
	except Exception:
		limit = 1
	try:
		end = info.copy()
		end.collapse(end=True)
		limitPoint = info.moveToCodepointOffset(limit)
		limitPoint.collapse()
		comparison = end.compareEndPoints(limitPoint, "startToStart")
		if comparison is None:
			return info.copy(), False, False
		if comparison > 0:
			start = info.copy()
			start.collapse()
			bounded = start.copy()
			bounded.setEndPoint(limitPoint, "endToEnd")
			return bounded, True, True
		return info.copy(), False, True
	except ValueError:
		# Offset beyond the range length: the range is no longer than the cap.
		try:
			return info.copy(), False, True
		except Exception:
			return None, False, False
	except Exception:
		try:
			return info.copy(), False, False
		except Exception:
			return None, False, False


def _objectChainProtected(obj, controlTypes=None):
	if obj is None:
		return False
	for candidate in _chain(obj):
		if isProtectedObject(candidate, controlTypes):
			return True
	return False


def _fieldLooksProtected(field, controlTypes=None):
	if field is None:
		return False
	try:
		getter = getattr(field, "get", None)
		if not callable(getter):
			return False
		for key in ("isPassword", "isProtected"):
			try:
				if bool(getter(key, False)):
					return True
			except Exception:
				return True
		role = getter("role", None)
		if _roleName(role) == "PASSWORDEDIT":
			return True
		states = getter("states", None) or ()
		stateEnum = getattr(controlTypes, "State", None) if controlTypes is not None else None
		protectedState = getattr(stateEnum, "PROTECTED", None)
		for state in states:
			if protectedState is not None and state == protectedState:
				return True
			if str(getattr(state, "name", state)).upper() == "PROTECTED":
				return True
		control = getter("control", None)
		if control is not None and _objectChainProtected(control, controlTypes):
			return True
		try:
			style = int(getter("windowStyle", 0) or 0)
		except Exception:
			return True
		if (style & ES_PASSWORD) and "EDIT" in _roleName(role):
			return True
		return False
	except Exception:
		return True


def _rangeLooksProtected(info, controlTypes=None):
	"""Fail-closed protected-field check before reading a candidate range's text."""
	if info is None:
		return False
	for attr in ("obj", "NVDAObjectAtStart", "focusableNVDAObjectAtStart"):
		try:
			candidate = getattr(info, attr, None)
		except Exception:
			return True
		if _objectChainProtected(candidate, controlTypes):
			return True
	getter = getattr(info, "getTextWithFields", None)
	if not callable(getter):
		return False
	try:
		try:
			sequence = getter()
		except TypeError:
			sequence = getter({})
	except NotImplementedError:
		return False
	except Exception:
		return True
	if sequence is None or isinstance(sequence, str):
		return False
	try:
		for itemCount, item in enumerate(sequence):
			if itemCount > 10000:
				return True
			if isinstance(item, str):
				continue
			command = getattr(item, "command", None)
			if command in ("controlStart", "formatChange"):
				if _fieldLooksProtected(getattr(item, "field", None), controlTypes):
					return True
	except Exception:
		return True
	return False


def _hasUsableText(info, textInfos, maxCharacters=DEFAULT_MAX_CHUNK_CHARACTERS, controlTypes=None):
	for unitName in ("UNIT_LINE", "UNIT_PARAGRAPH", "UNIT_READINGCHUNK", "UNIT_WORD"):
		unit = getattr(textInfos, unitName, None)
		if unit is None:
			continue
		try:
			probe = info.copy()
			probe.expand(unit)
			bounded, _tooLong, _known = _capTextRange(probe, maxCharacters)
			if bounded is None:
				continue
			if _rangeLooksProtected(bounded, controlTypes):
				raise SourceError("protected")
			if hasReadableText(bounded.text):
				return True
		except SourceError:
			raise
		except Exception:
			continue
	return False


def _loadDefaults():
	from .. import nvdaCompat

	return nvdaCompat.api, nvdaCompat.textInfos, getattr(nvdaCompat, "controlTypes", None)


def resolve_start_position(api=None, textInfos=None, controlTypes=None):
	"""Resolve A/B start position: selection, usable caret, validated review, else unavailable."""
	if api is None or textInfos is None or controlTypes is None:
		defaultApi, defaultTextInfos, defaultControlTypes = _loadDefaults()
		api = api if api is not None else defaultApi
		textInfos = textInfos if textInfos is not None else defaultTextInfos
		controlTypes = controlTypes if controlTypes is not None else defaultControlTypes
	if api is None or textInfos is None:
		raise SourceError("unavailable")
	try:
		focus = api.getFocusObject()
	except Exception:
		raise SourceError("unavailable")
	if focus is None:
		raise SourceError("unavailable")
	if isProtectedObject(focus, controlTypes):
		raise SourceError("protected")
	# 1. Non-collapsed selection.
	try:
		selection = focus.makeTextInfo(textInfos.POSITION_SELECTION)
	except Exception:
		selection = None
	if selection is not None:
		try:
			selectionObj = getattr(selection, "obj", focus)
		except Exception:
			selectionObj = focus
		boundedSelection, _tooLong, _known = _capTextRange(
			selection,
			DEFAULT_MAX_CHUNK_CHARACTERS,
		)
		if isProtectedObject(selectionObj, controlTypes) or _rangeLooksProtected(
			boundedSelection,
			controlTypes,
		):
			raise SourceError("protected")
		try:
			if not bool(getattr(selection, "isCollapsed", True)):
				startInfo = selection.copy()
				startInfo.collapse()
				limitInfo = selection.copy()
				limitInfo.collapse(end=True)
				return ResolvedStart(
					startInfo=startInfo,
					limitInfo=limitInfo,
					kind="selection",
					object=selectionObj,
					selectionRange=True,
				)
		except Exception:
			pass
	# 2. Caret position when it yields usable text.
	try:
		caret = api.getCaretPosition()
	except Exception:
		caret = None
	if caret is not None:
		try:
			caretObj = getattr(caret, "obj", focus)
		except Exception:
			caretObj = focus
		if isProtectedObject(caretObj, controlTypes):
			raise SourceError("protected")
		if _hasUsableText(caret, textInfos, controlTypes=controlTypes):
			startInfo = caret.copy()
			startInfo.collapse()
			return ResolvedStart(startInfo=startInfo, kind="caret", object=caretObj)
	# 3. Review position only when it belongs to the current focus/foreground context.
	try:
		review = api.getReviewPosition()
	except Exception:
		review = None
	if review is not None:
		try:
			reviewObj = getattr(review, "obj", None)
		except Exception:
			reviewObj = None
		if isProtectedObject(reviewObj, controlTypes):
			raise SourceError("protected")
		try:
			foregroundObj = api.getForegroundObject()
		except Exception:
			foregroundObj = None
		if isValidReviewSource(reviewObj, focus, foregroundObj) and _hasUsableText(
			review,
			textInfos,
			controlTypes=controlTypes,
		):
			startInfo = review.copy()
			startInfo.collapse()
			return ResolvedStart(startInfo=startInfo, kind="review", object=reviewObj)
	raise SourceError("unavailable")


_ROLE_KIND = {
	"HEADING": "heading",
	"LISTITEM": "listItem",
	"TABLE": "table",
	"TABLECELL": "table",
	"TABLEROWHEADER": "table",
	"TABLECOLUMNHEADER": "table",
	"PARAGRAPH": "paragraph",
	"BLOCKQUOTE": "paragraph",
}
_KIND_PRIORITY = {"heading": 4, "listItem": 3, "table": 2, "paragraph": 1}


def _roleName(value):
	try:
		name = getattr(value, "name", None)
	except Exception:
		name = None
	if name:
		return str(name).strip().upper()
	if isinstance(value, str):
		return value.strip().upper()
	return ""


def _fieldGet(field, key, default=None):
	if field is None:
		return default
	try:
		getter = getattr(field, "get", None)
		if callable(getter):
			return getter(key, default)
	except Exception:
		return default
	return default


def _fieldInt(field, keys, default=-1, minimum=-1, maximum=100000):
	for key in keys:
		value = _fieldGet(field, key, None)
		if value is None or isinstance(value, bool):
			continue
		try:
			parsed = int(value)
		except Exception:
			continue
		if parsed >= minimum:
			return min(parsed, maximum)
	return default


def _fieldBlockDescriptor(field):
	roleName = _roleName(_fieldGet(field, "role", None))
	kind = _ROLE_KIND.get(roleName)
	if kind is None:
		return None
	if kind == "heading":
		level = _fieldInt(field, ("level",), default=1, minimum=0, maximum=9)
		return (kind, max(1, level), -1, -1)
	if kind == "listItem":
		level = _fieldInt(field, ("level",), default=0, minimum=0, maximum=9)
		return (kind, level, -1, -1)
	if kind == "table":
		cellInfo = _fieldGet(field, "table-cell-info", None)
		row = _fieldInt(
			cellInfo,
			("rowIndex", "rowNumber", "row", "row-index", "row-number"),
			default=-1,
			minimum=0,
		)
		column = _fieldInt(
			cellInfo,
			("columnIndex", "columnNumber", "column", "column-index", "column-number"),
			default=-1,
			minimum=0,
		)
		if row < 0:
			row = _fieldInt(field, ("rowIndex", "rowNumber", "row"), default=-1, minimum=0)
		if column < 0:
			column = _fieldInt(
				field,
				("columnIndex", "columnNumber", "column"),
				default=-1,
				minimum=0,
			)
		return (kind, 0, row, column)
	return (kind, 0, -1, -1)


def _fieldCommandsForChunk(chunk, normalizedText):
	"""Read only whitelisted control-field structure; never activate links/objects."""
	rangeInfo = getattr(chunk, "rangeInfo", None)
	getter = getattr(rangeInfo, "getTextWithFields", None)
	if not callable(getter):
		return None
	try:
		try:
			sequence = getter()
		except TypeError:
			sequence = getter({})
	except Exception:
			return None
	if sequence is None:
		return None
	if isinstance(sequence, str):
		sequence = [sequence]
	emittedParts = []
	raw = []
	stack = []
	cursor = 0
	maxItems = max(256, len(normalizedText) * 8 + 64)
	try:
		for itemCount, item in enumerate(sequence):
			if itemCount > maxItems or cursor > len(normalizedText):
				return None
			if isinstance(item, str):
				piece = normalizeReaderText(item)
				emittedParts.append(piece)
				cursor += len(piece)
				continue
			command = getattr(item, "command", None)
			if not isinstance(command, str):
				continue
			if command == "controlStart":
				if len(stack) >= 128:
					return None
				stack.append((_fieldBlockDescriptor(getattr(item, "field", None)), cursor))
			elif command == "controlEnd":
				if stack:
					descriptor, start = stack.pop()
					if descriptor is not None and cursor > start:
						kind, level, row, column = descriptor
						raw.append((start, cursor, kind, level, row, column))
			elif command == "formatChange":
				# Formatting/link metadata is deliberately ignored; text stays plain.
				continue
	except Exception:
		return None
	if "".join(emittedParts) != normalizedText:
		return None
	return raw


def _paragraphBlocks(text, base):
	blocks = []
	start = 0
	for index, char in enumerate(text):
		if char == "\n":
			if index > start:
				blocks.append(ReaderBlock(base + start, base + index, "paragraph", 0))
			start = index + 1
	if start < len(text):
		blocks.append(ReaderBlock(base + start, base + len(text), "paragraph", 0))
	if not blocks and text:
		blocks.append(ReaderBlock(base, base + len(text), "paragraph", 0))
	return blocks


def _canonicalBlocksForChunk(text, base, raw):
	if not text:
		return []
	length = len(text)
	if not raw:
		return _paragraphBlocks(text, base)
	intervals = []
	for start, end, kind, level, row, column in raw:
		start = max(0, min(int(start), length))
		end = max(0, min(int(end), length))
		if end <= start:
			continue
		intervals.append((start, end, kind, level, row, column))
	if not intervals:
		return _paragraphBlocks(text, base)
	boundaries = {0, length}
	for start, end, _kind, _level, _row, _column in intervals:
		boundaries.add(start)
		boundaries.add(end)
	points = sorted(boundaries)
	segments = []
	for left, right in zip(points, points[1:]):
		if right <= left:
			continue
		active = [
			interval
			for interval in intervals
			if interval[0] <= left and interval[1] >= right
		]
		if active:
			chosen = max(
				active,
				key=lambda item: (
					_KIND_PRIORITY.get(item[2], 0),
					item[3],
					-(item[1] - item[0]),
				),
			)
			kind, level, row, column = chosen[2], chosen[3], chosen[4], chosen[5]
		else:
			kind, level, row, column = "paragraph", 0, -1, -1
		segments.append((left, right, kind, level, row, column))
	blocks = []
	for left, right, kind, level, row, column in segments:
		if kind == "paragraph":
			for block in _paragraphBlocks(text[left:right], base + left):
				blocks.append(block)
		else:
			blocks.append(ReaderBlock(base + left, base + right, kind, level, row, column))
	merged = []
	for block in blocks:
		if (
			merged
			and merged[-1].end == block.start
			and merged[-1].kind == block.kind
			and merged[-1].level == block.level
			and merged[-1].row == block.row
			and merged[-1].column == block.column
		):
			previous = merged[-1]
			merged[-1] = ReaderBlock(
				previous.start,
				block.end,
				previous.kind,
				previous.level,
				previous.row,
				previous.column,
			)
		else:
			merged.append(block)
	return merged


def extractStructureBlocks(chunks):
	"""Build canonical whitelisted reader blocks over globally normalized text."""
	chunks = tuple(chunks)
	combined = "".join(getattr(chunk, "text", "") or "" for chunk in chunks)
	normalizedAll = normalizeReaderText(combined)
	blocks = []
	rawPosition = 0
	for chunk in chunks:
		original = getattr(chunk, "text", "") or ""
		rawStart = rawPosition
		rawEnd = rawStart + len(original)
		rawPosition = rawEnd
		start = normalizedReaderOffset(combined, rawStart)
		end = normalizedReaderOffset(combined, rawEnd)
		normalized = normalizedAll[start:end]
		if normalized:
			raw = _fieldCommandsForChunk(chunk, normalized)
			blocks.extend(_canonicalBlocksForChunk(normalized, start, raw))
	return tuple(blocks)


class ReadingSource:
	"""Incremental source over retained live TextInfo boundaries."""

	def __init__(
		self,
		startInfo,
		limitInfo=None,
		textInfos=None,
		maxChunkCharacters=DEFAULT_MAX_CHUNK_CHARACTERS,
		kind="caret",
		object=None,
		generation=0,
		controlTypes=None,
	):
		if startInfo is None:
			raise SourceError("unavailable")
		if textInfos is None:
			_, textInfos, defaultControlTypes = _loadDefaults()
			if controlTypes is None:
				controlTypes = defaultControlTypes
		self._textInfos = textInfos
		self._controlTypes = controlTypes
		self._maxChunkCharacters = max(1, int(maxChunkCharacters))
		self._startInfo = startInfo.copy()
		self._startInfo.collapse()
		self.currentStart = self._startInfo.copy()
		self.currentStart.collapse()
		self._limitInfo = None
		if limitInfo is not None:
			self._limitInfo = limitInfo.copy()
			self._limitInfo.collapse()
		self._kind = kind
		self.object = object
		self._generation = int(generation)
		self._invalidated = False
		self._finished = False
		self._chunkIndex = 0

	@property
	def generation(self):
		return self._generation

	def isValidFor(self, generation):
		try:
			expected = int(generation)
		except Exception:
			return False
		return not self._invalidated and self._generation == expected

	@property
	def kind(self):
		return self._kind

	@property
	def finished(self):
		return self._finished

	def invalidate(self, reason=None):
		self._generation += 1
		self._invalidated = True
		return self._generation

	def _compare(self, first, second):
		try:
			return first.compareEndPoints(second, "startToStart")
		except Exception:
			return None

	def _atOrPastLimit(self, point):
		if self._limitInfo is None:
			return False
		comparison = self._compare(point, self._limitInfo)
		return comparison is not None and comparison >= 0

	def _unitsFor(self, preferredUnit=None):
		names = []
		if preferredUnit:
			names.append(preferredUnit)
		for name in ("UNIT_SENTENCE", "UNIT_LINE", "UNIT_PARAGRAPH", "UNIT_WORD"):
			if name not in names:
				names.append(name)
		return names

	def next_chunk(self, preferred_unit=None):
		if self._invalidated or self._finished:
			return None
		for _ in range(1000):
			startPoint = self.currentStart.copy()
			startPoint.collapse()
			if self._atOrPastLimit(startPoint):
				self._finished = True
				return None
			chosen = None
			units = self._unitsFor(preferred_unit)
			for unitName in units:
				unit = getattr(self._textInfos, unitName, None)
				if unit is None:
					continue
				try:
					probe = startPoint.copy()
					probe.collapse()
					probe.expand(unit)
					if bool(getattr(probe, "isCollapsed", False)):
						continue
					endPoint = probe.copy()
					endPoint.collapse(end=True)
					if self._compare(endPoint, startPoint) is None:
						continue
					if self._compare(endPoint, startPoint) <= 0:
						continue
					if self._limitInfo is not None and self._compare(endPoint, self._limitInfo) > 0:
						endPoint = self._limitInfo.copy()
					if self._compare(endPoint, startPoint) <= 0:
						continue
					rangeInfo = startPoint.copy()
					rangeInfo.setEndPoint(endPoint, "endToEnd")
					bounded = rangeInfo
					tooLong = False
					if hasattr(rangeInfo, "moveToCodepointOffset"):
						bounded, tooLong, _known = _capTextRange(
							rangeInfo,
							self._maxChunkCharacters,
						)
						if bounded is None:
							continue
					if tooLong:
						if unitName == "UNIT_WORD":
							raise SourceError("chunk_too_large")
						continue
					if _rangeLooksProtected(bounded, self._controlTypes):
						raise SourceError("protected")
					text = bounded.text
					if not text:
						continue
					if not hasReadableText(text):
						self.currentStart = endPoint.copy()
						self.currentStart.collapse()
						if self._atOrPastLimit(self.currentStart):
							self._finished = True
							return None
						chosen = "skip"
						break
					if len(text) > self._maxChunkCharacters:
						if unitName == "UNIT_WORD":
							raise SourceError("chunk_too_large")
						continue
					chosen = (startPoint, endPoint, rangeInfo, text)
					break
				except SourceError:
					raise
				except Exception:
					continue
			if chosen == "skip":
				preferred_unit = None
				continue
			if chosen is None:
				self._finished = True
				return None
			startPoint, endPoint, rangeInfo, text = chosen
			words = tuple(
				WordSpan(match.start(), match.end()) for match in _WORD_RE.finditer(text)
			)
			bookmark = None
			try:
				bookmark = rangeInfo.bookmark
			except Exception:
				pass
			chunk = SourceChunk(
				index=self._chunkIndex,
				text=text,
				startInfo=startPoint.copy(),
				rangeInfo=rangeInfo.copy(),
				bookmark=bookmark,
				words=words,
				generation=self._generation,
			)
			self._chunkIndex += 1
			self.currentStart = endPoint.copy()
			self.currentStart.collapse()
			if self._atOrPastLimit(self.currentStart):
				self._finished = True
			return chunk
		self._finished = True
		return None

	def load_snapshot(self, maxCharacters, includeStructure=False):
		"""Materialize a bounded in-memory snapshot with retained live ranges.

		Loading never mutates the application caret/review position. Reaching the
		character cap stops at the last retained endpoint and marks the snapshot as
		truncated so Continue after snapshot can start a new generation there.
		When includeStructure is true, whitelisted getTextWithFields structure is
		degraded into paragraph/heading/list/table blocks for Document Reader.
		"""
		if self._invalidated:
			raise SourceError("stale")
		try:
			limit = int(maxCharacters)
		except Exception:
			raise SourceError("invalid_limit")
		limit = max(1, limit)
		chunks = []
		total = 0
		truncated = False
		while True:
			if self._invalidated:
				raise SourceError("stale")
			if total >= limit:
				truncated = not self._finished
				break
			priorStart = self.currentStart.copy()
			priorChunkIndex = self._chunkIndex
			priorFinished = self._finished
			try:
				chunk = self.next_chunk()
			except SourceError:
				raise
			except Exception:
				raise SourceError("source_error")
			if chunk is None:
				break
			remaining = limit - total
			if len(chunk.text) <= remaining:
				chunks.append(chunk)
				total += len(chunk.text)
				if total >= limit and not self._finished:
					truncated = True
					break
				continue
			if chunks:
				# Stop before this chunk; restore the source cursor so a caller can
				# continue from the same point if needed.
				self.currentStart = priorStart
				self.currentStart.collapse()
				self._chunkIndex = priorChunkIndex
				self._finished = priorFinished
				truncated = True
				break
			# A single first chunk exceeds the configured limit: trim it at a
			# validated codepoint boundary and retain the trimmed end range.
			keep = max(1, remaining)
			trimmedRange = self.resolve_range(chunk, 0, keep)
			if trimmedRange is None:
				self.currentStart = priorStart
				self.currentStart.collapse()
				self._chunkIndex = priorChunkIndex
				self._finished = priorFinished
				raise SourceError("mapping_failed")
			trimmedText = chunk.text[:keep]
			words = tuple(
				WordSpan(match.start(), match.end()) for match in _WORD_RE.finditer(trimmedText)
			)
			bookmark = None
			try:
				bookmark = trimmedRange.bookmark
			except Exception:
				pass
			chunks.append(
				SourceChunk(
					index=chunk.index,
					text=trimmedText,
					startInfo=chunk.startInfo.copy() if chunk.startInfo is not None else trimmedRange.copy(),
					rangeInfo=trimmedRange.copy(),
					bookmark=bookmark,
					words=words,
					generation=self._generation,
				),
			)
			total += keep
			endPoint = trimmedRange.copy()
			endPoint.collapse(end=True)
			self.currentStart = endPoint
			self._finished = self._atOrPastLimit(endPoint)
			truncated = True
			break
		if self._invalidated:
			raise SourceError("stale")
		if not chunks:
			return SourceSnapshot(
				chunks=(),
				generation=self._generation,
				truncated=False,
				startInfo=self._startInfo.copy(),
				endpointInfo=self._startInfo.copy(),
				limitInfo=self._limitInfo.copy() if self._limitInfo is not None else None,
				object=self.object,
				kind=self._kind,
				totalCharacters=0,
				blocks=(),
				structured=bool(includeStructure),
			)
		firstRange = chunks[0].rangeInfo
		startPoint = firstRange.copy() if firstRange is not None else chunks[0].startInfo.copy()
		startPoint.collapse()
		lastRange = chunks[-1].rangeInfo
		endPoint = lastRange.copy()
		endPoint.collapse(end=True)
		blocks = extractStructureBlocks(chunks) if includeStructure else ()
		return SourceSnapshot(
			chunks=tuple(chunks),
			generation=self._generation,
			truncated=truncated,
			startInfo=startPoint,
			endpointInfo=endPoint,
			limitInfo=self._limitInfo.copy() if self._limitInfo is not None else None,
			object=self.object,
			kind=self._kind,
			totalCharacters=total,
			blocks=blocks,
			structured=bool(includeStructure),
		)

	def _validatePoint(self, pointInfo, startPoint=None):
		if pointInfo is None:
			return None
		try:
			point = pointInfo.copy()
			point.collapse()
		except Exception:
			return None
		if self._compare(point, point) is None:
			return None
		if startPoint is not None:
			comparison = self._compare(point, startPoint)
			if comparison is None or comparison < 0:
				return None
		return point

	def continue_after_snapshot(self, snapshot):
		"""Return a new source generation starting at the retained snapshot endpoint.

		The operation reads only retained TextInfo copies; it never consults or
		mutates the application caret. A stale/invalid endpoint fails closed.
		"""
		if self._invalidated or snapshot is None:
			raise SourceError("stale")
		if snapshot.generation != self._generation:
			raise SourceError("stale")
		startPoint = self._validatePoint(snapshot.endpointInfo)
		if startPoint is None:
			raise SourceError("stale_endpoint")
		if snapshot.startInfo is not None:
			startCompare = self._compare(startPoint, snapshot.startInfo)
			if startCompare is not None and startCompare < 0:
				raise SourceError("stale_endpoint")
		limitInfo = snapshot.limitInfo if snapshot.limitInfo is not None else self._limitInfo
		return ReadingSource(
			startPoint,
			limitInfo.copy() if limitInfo is not None else None,
			textInfos=self._textInfos,
			maxChunkCharacters=self._maxChunkCharacters,
			kind=self._kind,
			object=snapshot.object if snapshot.object is not None else self.object,
			generation=self._generation + 1,
			controlTypes=self._controlTypes,
		)

	def source_from_range(self, rangeInfo, generation=None):
		"""Create a new source generation starting at a retained range (non-mutating)."""
		if self._invalidated or rangeInfo is None:
			raise SourceError("mapping_failed")
		try:
			startPoint = rangeInfo.copy()
			startPoint.collapse()
		except Exception:
			raise SourceError("mapping_failed")
		return ReadingSource(
			startPoint,
			self._limitInfo.copy() if self._limitInfo is not None else None,
			textInfos=self._textInfos,
			maxChunkCharacters=self._maxChunkCharacters,
			kind=self._kind,
			object=self.object,
			generation=self._generation + 1 if generation is None else int(generation),
			controlTypes=self._controlTypes,
		)

	def source_after_range(self, rangeInfo, generation=None):
		"""Create a new source generation starting just after a retained range."""
		if self._invalidated or rangeInfo is None:
			raise SourceError("mapping_failed")
		try:
			startPoint = rangeInfo.copy()
			startPoint.collapse(end=True)
		except Exception:
			raise SourceError("mapping_failed")
		return ReadingSource(
			startPoint,
			self._limitInfo.copy() if self._limitInfo is not None else None,
			textInfos=self._textInfos,
			maxChunkCharacters=self._maxChunkCharacters,
			kind=self._kind,
			object=self.object,
			generation=self._generation + 1 if generation is None else int(generation),
			controlTypes=self._controlTypes,
		)

	def resume_after_chunk(self, chunk):
		"""Reposition an existing source to continue after a retained snapshot chunk."""
		if self._invalidated or chunk is None or chunk.rangeInfo is None:
			return False
		if chunk.generation != self._generation:
			return False
		try:
			anchor = chunk.rangeInfo.copy()
			anchor.collapse(end=True)
		except Exception:
			return False
		if self._compare(anchor, anchor) is None:
			return False
		self.currentStart = anchor.copy()
		self.currentStart.collapse()
		self._finished = self._atOrPastLimit(self.currentStart)
		self._chunkIndex = max(self._chunkIndex, int(getattr(chunk, "index", 0) or 0) + 1)
		return True

	def seek_chunk(self, currentChunk, direction, unitName="UNIT_SENTENCE"):
		if currentChunk is None or direction == 0 or self._invalidated:
			return None
		if direction > 0:
			anchor = currentChunk.rangeInfo.copy()
			anchor.collapse(end=True)
			self.currentStart = anchor
		else:
			anchor = currentChunk.rangeInfo.copy()
			anchor.collapse()
			unit = getattr(self._textInfos, unitName, None)
			if unit is None:
				return None
			try:
				moved = anchor.move(unit, -1)
			except Exception:
				return None
			if not moved:
				return None
			self.currentStart = anchor
		self._finished = False
		return self.next_chunk(preferred_unit=unitName)

	def resolve_range(self, chunk, start, end):
		"""Map Python codepoint offsets within a retained chunk; fail closed on mismatch."""
		if chunk is None or self._invalidated or chunk.generation != self._generation:
			return None
		if not isinstance(start, int) or not isinstance(end, int):
			return None
		if start < 0 or end < start or end > len(chunk.text):
			return None
		segment = chunk.rangeInfo
		if segment is None:
			return None
		try:
			startPoint = segment.moveToCodepointOffset(start)
			endPoint = segment.moveToCodepointOffset(end)
			startPoint.collapse()
			endPoint.collapse()
			if self._compare(endPoint, startPoint) < 0:
				return None
			result = startPoint.copy()
			result.setEndPoint(endPoint, "endToEnd")
			if result.text != chunk.text[start:end]:
				return None
			return result
		except Exception:
			return None

	def resolve_word(self, chunk, wordIndex):
		if chunk is None or not isinstance(wordIndex, int):
			return None
		if wordIndex < 0 or wordIndex >= len(chunk.words):
			return None
		span = chunk.words[wordIndex]
		return self.resolve_range(chunk, span.start, span.end)

	def update_caret_at_chunk_end(self, chunk):
		if chunk is None:
			return False
		try:
			target = chunk.rangeInfo.copy()
			target.collapse(end=True)
			target.updateCaret()
			return True
		except Exception:
			return False

	def return_to_position(self, chunk, word_index=None, at_end=False):
		if chunk is None:
			return False
		try:
			if word_index is not None:
				target = self.resolve_word(chunk, word_index)
				if target is None:
					return False
				target.collapse()
			else:
				target = chunk.rangeInfo.copy()
				target.collapse(end=at_end)
			target.updateCaret()
			return True
		except Exception:
			return False

	def current_bookmark(self):
		try:
			return self.currentStart.bookmark
		except Exception:
			return None

	def scroll_range_into_view(self, chunk):
		"""Best-effort non-mutating public scroll-into-view for the current bounded range."""
		if chunk is None or self._invalidated:
			return False
		candidates = []
		try:
			info = chunk.rangeInfo
			for attr in ("NVDAObjectAtStart", "obj"):
				try:
					candidate = getattr(info, attr, None)
				except Exception:
					candidate = None
				if candidate is not None:
					candidates.append(candidate)
		except Exception:
			pass
		if self.object is not None:
			candidates.append(self.object)
		seen = set()
		for candidate in candidates:
			if id(candidate) in seen:
				continue
			seen.add(id(candidate))
			try:
				method = getattr(candidate, "scrollIntoView", None)
			except Exception:
				continue
			if not callable(method):
				continue
			try:
				method()
				return True
			except Exception:
				continue
		return False
