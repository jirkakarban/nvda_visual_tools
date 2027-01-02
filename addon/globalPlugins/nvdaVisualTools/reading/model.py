# SPDX-License-Identifier: GPL-2.0-or-later
"""Ephemeral reading model types. No session or document content is serialized."""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class ReadingMode(str, Enum):
	IN_PLACE = "inPlace"
	TICKER = "ticker"
	READER = "reader"


class ReadingState(str, Enum):
	STOPPED = "stopped"
	STARTING = "starting"
	PLAYING = "playing"
	PAUSED = "paused"
	SWITCHING = "switching"
	SUSPENDED = "suspended"


class ReaderMode(str, Enum):
	AUTOMATIC = "automatic"
	MANUAL = "manual"


@dataclass(frozen=True)
class SpeechAvailability:
	available: bool
	reason: str = "ok"


@dataclass(frozen=True)
class SpeechStartResult:
	ok: bool
	reason: str = "ok"


@dataclass(frozen=True)
class WordSpan:
	start: int
	end: int

	def __post_init__(self):
		if self.start < 0:
			raise ValueError("negative word start")
		if self.end < self.start:
			raise ValueError("word end before start")


@dataclass(frozen=True)
class ReadingRect:
	left: int
	top: int
	width: int
	height: int

	@property
	def right(self):
		return self.left + self.width

	@property
	def bottom(self):
		return self.top + self.height

	@property
	def is_valid(self):
		return self.width > 0 and self.height > 0

	def intersect(self, other):
		left = max(self.left, other.left)
		top = max(self.top, other.top)
		right = min(self.right, other.right)
		bottom = min(self.bottom, other.bottom)
		if left >= right or top >= bottom:
			return None
		return ReadingRect(left, top, right - left, bottom - top)

	def expand(self, margin):
		return ReadingRect(
			self.left - margin,
			self.top - margin,
			self.width + 2 * margin,
			self.height + 2 * margin,
		)

	def to_tuple(self):
		return self.left, self.top, self.width, self.height

	def to_location(self):
		from locationHelper import RectLTRB

		return RectLTRB(self.left, self.top, self.right, self.bottom)


@dataclass(frozen=True)
class ReadingSnapshot:
	sequence: int
	rects: tuple
	color: str = "#FFFF00"
	width: int = 3
	style: str = "solid"
	margin: int = 0

	def __post_init__(self):
		object.__setattr__(self, "rects", tuple(self.rects))


@dataclass
class SourceChunk:
	"""A bounded source segment; repr deliberately omits text and live TextInfo references."""

	index: int
	text: str = field(repr=False)
	startInfo: Any = field(default=None, repr=False)
	rangeInfo: Any = field(default=None, repr=False)
	bookmark: Any = field(default=None, repr=False)
	words: tuple = ()
	generation: int = 0

	def __repr__(self):
		return "<SourceChunk index=%d generation=%d words=%d length=%d>" % (
			self.index,
			self.generation,
			len(self.words),
			len(self.text),
		)


def normalizeReaderText(text):
	"""Normalize line endings exactly as the Windows edit control exposes them."""
	if not isinstance(text, str):
		return ""
	return text.replace("\r\n", "\n").replace("\r", "\n")


def normalizedReaderOffset(text, offset):
	"""Translate an original chunk offset to a normalized reader-text offset."""
	if not isinstance(text, str):
		return 0
	try:
		offset = int(offset)
	except Exception:
		return 0
	offset = max(0, min(offset, len(text)))
	return len(normalizeReaderText(text[:offset]))


def utf16OffsetForReaderOffset(text, offset):
	"""Convert a Python codepoint offset into a native UTF-16 code-unit position."""
	if not isinstance(text, str):
		return 0
	try:
		offset = int(offset)
	except Exception:
		return 0
	offset = max(0, min(offset, len(text)))
	if offset <= 0:
		return 0
	return len(text[:offset].encode("utf-16-le")) // 2


def readerOffsetForUtf16Offset(text, offset):
	"""Convert a native UTF-16 code-unit position into a Python codepoint offset."""
	if not isinstance(text, str) or not text:
		return 0
	try:
		offset = int(offset)
	except Exception:
		return 0
	if offset <= 0:
		return 0
	raw = text.encode("utf-16-le")
	unitCount = len(raw) // 2
	if offset >= unitCount:
		return len(text)
	prefix = raw[: offset * 2]
	try:
		return len(prefix.decode("utf-16-le", errors="ignore"))
	except Exception:
		return 0


@dataclass(frozen=True)
class ReaderBlock:
	"""One whitelisted Document Reader block; no content is stored or serialized."""

	start: int
	end: int
	kind: str = "paragraph"
	level: int = 0
	row: int = -1
	column: int = -1


@dataclass
class SourceSnapshot:
	"""Bounded, memory-only snapshot shared by C (Ticker) and B (Document Reader).

	Chunks retain their bounded live source ranges for mapping, switching, and
	return-to-source. The snapshot never stores application titles, bookmarks, or
	session identifiers, and its repr omits all document text and live objects.
	"""

	chunks: tuple = ()
	generation: int = 0
	truncated: bool = False
	startInfo: Any = field(default=None, repr=False)
	endpointInfo: Any = field(default=None, repr=False)
	limitInfo: Any = field(default=None, repr=False)
	object: Any = field(default=None, repr=False)
	kind: str = "caret"
	totalCharacters: int = 0
	blocks: tuple = ()
	structured: bool = False

	def __post_init__(self):
		self.chunks = tuple(self.chunks)
		self.blocks = tuple(self.blocks)

	@property
	def wordCount(self):
		return sum(len(chunk.words) for chunk in self.chunks)

	def __repr__(self):
		return "<SourceSnapshot chunks=%d generation=%d truncated=%s characters=%d blocks=%d>" % (
			len(self.chunks),
			self.generation,
			self.truncated,
			self.totalCharacters,
			len(self.blocks),
		)


class ReaderDocument:
	"""Read-only reader text model with normalized offsets and block navigation.

	All offsets are Python codepoint offsets into the normalized reader text. Source
	chunks keep their original text for live mapping; only the reader view normalizes
	CRLF/CR to LF (matching the native edit control). No text is logged or serialized.
	"""

	def __init__(self, snapshot):
		chunks = tuple(getattr(snapshot, "chunks", ()) or ())
		self._entries = []
		self._chunks = chunks
		combined = "".join(getattr(chunk, "text", "") or "" for chunk in chunks)
		self._sourceText = combined
		normalizedAll = normalizeReaderText(combined)
		rawPosition = 0
		for chunk in chunks:
			original = getattr(chunk, "text", "") or ""
			rawStart = rawPosition
			rawEnd = rawStart + len(original)
			rawPosition = rawEnd
			start = normalizedReaderOffset(combined, rawStart)
			end = normalizedReaderOffset(combined, rawEnd)
			normalized = normalizedAll[start:end]
			self._entries.append((chunk, normalized, start, end, rawStart))
		self._text = normalizedAll
		self._blocks = self._normalizeBlocks(tuple(getattr(snapshot, "blocks", ()) or ()))

	def __repr__(self):
		return "<ReaderDocument chunks=%d characters=%d blocks=%d>" % (
			len(self._entries),
			len(self._text),
			len(self._blocks),
		)

	@property
	def text(self):
		return self._text

	@property
	def blocks(self):
		return self._blocks

	@property
	def chunkCount(self):
		return len(self._entries)

	def _normalizeBlocks(self, rawBlocks):
		textLength = len(self._text)
		blocks = []
		for block in rawBlocks:
			try:
				start = max(0, min(int(block.start), textLength))
				end = max(0, min(int(block.end), textLength))
			except Exception:
				continue
			if end <= start:
				continue
			kind = block.kind if block.kind in ("paragraph", "heading", "listItem", "table") else "paragraph"
			try:
				level = max(0, min(int(block.level), 9))
			except Exception:
				level = 0
			try:
				row = int(block.row)
				column = int(block.column)
			except Exception:
				row = column = -1
			blocks.append(ReaderBlock(start, end, kind, level, row, column))
		blocks.sort(key=lambda item: (item.start, item.end))
		if not blocks and textLength:
			start = 0
			for index, char in enumerate(self._text):
				if char == "\n":
					if index > start:
						blocks.append(ReaderBlock(start, index, "paragraph"))
					start = index + 1
			if start < textLength:
				blocks.append(ReaderBlock(start, textLength, "paragraph"))
			if not blocks:
				blocks.append(ReaderBlock(0, textLength, "paragraph"))
		return tuple(blocks)

	def _entryIndexFor(self, chunk):
		for index, (candidate, _normalized, _start, _end, _rawStart) in enumerate(self._entries):
			if candidate is chunk:
				return index
		return -1

	def chunkRange(self, chunk):
		index = self._entryIndexFor(chunk)
		if index < 0:
			return None
		_entry, _normalized, start, end, _rawStart = self._entries[index]
		return start, end

	def wordRange(self, chunk, wordIndex):
		index = self._entryIndexFor(chunk)
		if index < 0:
			return None
		entry, _normalized, _start, _end, rawStart = self._entries[index]
		words = getattr(entry, "words", ()) or ()
		if not isinstance(wordIndex, int) or wordIndex < 0 or wordIndex >= len(words):
			return None
		span = words[wordIndex]
		normalizedStart = normalizedReaderOffset(self._sourceText, rawStart + span.start)
		normalizedEnd = normalizedReaderOffset(self._sourceText, rawStart + span.end)
		if normalizedEnd <= normalizedStart:
			return None
		return normalizedStart, normalizedEnd

	def offsetForChunkWord(self, chunk, wordIndex, *, atEnd=False):
		wordRange = self.wordRange(chunk, wordIndex)
		if wordRange is not None:
			return wordRange[1] if atEnd else wordRange[0]
		chunkRange = self.chunkRange(chunk)
		if chunkRange is not None:
			return chunkRange[1] if atEnd else chunkRange[0]
		return 0

	def locateOffset(self, offset):
		"""Return (chunkIndex, localWordIndex) for a reader offset, or None."""
		if not self._entries:
			return None
		try:
			offset = int(offset)
		except Exception:
			offset = 0
		offset = max(0, min(offset, len(self._text)))
		chosen = len(self._entries) - 1
		for index, (_chunk, _normalized, start, end, _rawStart) in enumerate(self._entries):
			if start <= offset < end or (offset == end and index == len(self._entries) - 1):
				chosen = index
				break
			if offset < start:
				chosen = max(0, index - 1) if index > 0 else 0
				break
		chunk, _normalized, _start, _end, rawStart = self._entries[chosen]
		words = getattr(chunk, "words", ()) or ()
		if not words:
			return chosen, 0
		chosenWord = len(words) - 1
		for wordIndex, span in enumerate(words):
			wordStart = normalizedReaderOffset(self._sourceText, rawStart + span.start)
			wordEnd = normalizedReaderOffset(self._sourceText, rawStart + span.end)
			if wordStart <= offset < wordEnd:
				return chosen, wordIndex
			if offset < wordStart:
				chosenWord = wordIndex
				break
		return chosen, max(0, chosenWord)

	def blockIndexAt(self, offset):
		if not self._blocks:
			return -1
		try:
			offset = int(offset)
		except Exception:
			offset = 0
		for index, block in enumerate(self._blocks):
			if block.start <= offset < block.end:
				return index
			if offset < block.start:
				return max(0, index - 1) if index > 0 else 0
		return len(self._blocks) - 1

	def nextBlockOffset(self, direction, currentOffset):
		if not self._blocks or direction == 0:
			return None
		index = self.blockIndexAt(currentOffset)
		if index < 0:
			return None
		target = index + (1 if direction > 0 else -1)
		if target < 0 or target >= len(self._blocks):
			return None
		return self._blocks[target].start


@dataclass(frozen=True)
class TickerSnapshot:
	"""Immutable plain-data snapshot for the render thread (bounded visible run only)."""

	sequence: int
	bounds: tuple
	words: tuple
	progress: float = 0.0
	fontFamily: str = "Segoe UI"
	fontSizePt: int = 36
	foregroundColor: str = "#FFFFFF"
	backgroundColor: str = "#000000"
	padding: int = 0

	def __post_init__(self):
		object.__setattr__(self, "bounds", tuple(int(value) for value in self.bounds))
		object.__setattr__(self, "words", tuple(str(word) for word in self.words))
		try:
			progress = float(self.progress)
		except Exception:
			progress = 0.0
		object.__setattr__(self, "progress", max(0.0, min(1.0, progress)))

	def __repr__(self):
		return "<TickerSnapshot sequence=%d bounds=%r words=%d progress=%.3f>" % (
			self.sequence,
			self.bounds,
			len(self.words),
			self.progress,
		)


@dataclass
class ReadingSession:
	sessionId: int
	mode: ReadingMode = ReadingMode.IN_PLACE
	state: ReadingState = ReadingState.STOPPED
	generation: int = 0
	readerMode: ReaderMode = None
	speechAvailable: bool = False
	speechReason: str = ""
	pausedReason: str = ""
	errorId: str = ""
	wordIndex: int = 0
	chunkIndex: int = 0
	followMagnifier: bool = True
	snapshotTruncated: bool = False
	snapshotCharacters: int = 0

	def diagnostic_state(self):
		return {
			"mode": self.mode.value if self.mode is not None else None,
			"state": self.state.value,
			"generation": self.generation,
			"readerMode": self.readerMode.value if self.readerMode is not None else None,
			"speechAvailable": self.speechAvailable,
			"speechReason": self.speechReason,
			"pausedReason": self.pausedReason,
			"errorId": self.errorId,
			"wordIndex": self.wordIndex,
			"chunkIndex": self.chunkIndex,
			"snapshotTruncated": self.snapshotTruncated,
			"snapshotCharacters": self.snapshotCharacters,
		}
