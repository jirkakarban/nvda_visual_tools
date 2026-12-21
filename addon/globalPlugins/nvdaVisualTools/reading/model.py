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
		}
