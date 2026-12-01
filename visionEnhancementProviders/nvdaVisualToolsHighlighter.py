# NVDA Visual Tools outline highlighter provider.
# Public-API implementation of per-object-type outlines (DESIGN.md 6). Replaces the M0 stub in M3.

import ctypes
import threading
from ctypes.wintypes import MSG

import addonHandler

addonHandler.initTranslation()

import api  # noqa: E402
import controlTypes  # noqa: E402
import core  # noqa: E402
import winGDI  # noqa: E402
import winUser  # noqa: E402
from locationHelper import RectLTRB  # noqa: E402
from logHandler import log  # noqa: E402
from vision import providerBase  # noqa: E402
from vision.constants import Context  # noqa: E402

from globalPlugins.nvdaVisualTools import highlightWindow, nvdaCompat, objectTypes, shared  # noqa: E402

#: How often the highlight rectangles are re-queried to follow content that moves without an NVDA
#: event (mouse-wheel scrolling, animated windows). A wx.CallLater timer is used rather than
#: post_coreCycle because the latter only runs on wx idle events and can lag by over a second.
REFRESH_INTERVAL_MS = 100

#: Rule target names per drawing context. Math reuses BROWSEMODE but keeps its own rule target.
CONTEXT_KINDS = {
	Context.FOCUS: "focus",
	Context.NAVIGATOR: "navigator",
	Context.REVIEW: "review",
	Context.BROWSEMODE: "browse",
}


class NVTProviderSettings(providerBase.VisionEnhancementProviderSettings):
	@classmethod
	def getId(cls) -> str:
		return "nvdaVisualToolsHighlighter"

	@classmethod
	def getDisplayName(cls) -> str:
		# Translators: Name of the Visual Tools outline highlighting provider.
		return _("Visual Tools Highlight")

	def _get_supportedSettings(self):
		return []


_SETTINGS = NVTProviderSettings()


def _basePath():
	return ("vision", "nvdaVisualToolsHighlighter")


class VisionEnhancementProvider(providerBase.VisionEnhancementProvider):
	"""Draws outlines for focus, navigator, browse-mode, and math rectangles."""

	@classmethod
	def getSettings(cls) -> NVTProviderSettings:
		return _SETTINGS

	@classmethod
	def canStart(cls) -> bool:
		return True

	@classmethod
	def getSettingsPanelClass(cls):
		from globalPlugins.nvdaVisualTools.settingsPanels import HighlighterSettingsPanel

		return HighlighterSettingsPanel

	def refreshSettings(self):
		self._loadSettings()
		for context, item in list(self._items.items()):
			rect, _style, kind = item
			style = objectTypes.resolveStyle(
				self._objectForContext(context, None),
				self._rules,
				self._defaultStyle,
				kind,
			)
			self._items[context] = (rect, style, kind)
		self._render()

	def __init__(self):
		log.info("Visual Tools: starting highlighter provider")
		self._window = None
		self._thread = None
		self._ready = threading.Event()
		self._extensionPoints = None
		self._items = {}
		self._defaultStyle = objectTypes.Style()
		self._rules = []
		self._pollTimer = None
		self._mathAnchor = None
		self._loadSettings()
		winGDI.gdiPlusInitialize()
		self._thread = threading.Thread(
			name="nvdaVisualToolsHighlighter",
			target=self._run,
			daemon=True,
		)
		self._thread.start()
		if not self._ready.wait(1.0) or self._window is None:
			raise RuntimeError("Visual Tools highlighter window failed to initialize")

	def _loadSettings(self):
		base = _basePath()
		color = shared.readValue(base + ("defaultColor",), "#FF0000")
		width = shared.toInt(shared.readValue(base + ("defaultWidth",), 3), 3, 1, 20)
		style = shared.readValue(base + ("defaultStyle",), "solid")
		margin = shared.toInt(shared.readValue(base + ("defaultMargin",), 5), 5, 0, 20)
		self._defaultStyle = objectTypes.Style(color=color, width=width, style=style, margin=margin).clamped()
		rawRules = shared.readValue(base + ("rules",), {})
		validRoles = set(controlTypes.Role.__members__)
		self._rules, errors = objectTypes.parseRules(rawRules, validRoles)
		for error in errors:
			log.warning("Visual Tools: ignoring invalid outline rule: %s", error)

	def _run(self):
		try:
			self._window = highlightWindow.HighlightWindow()
			self._ready.set()
			message = MSG()
			while winUser.getMessage(ctypes.byref(message), None, 0, 0) > 0:
				winUser.translateMessage(ctypes.byref(message))
				winUser.dispatchMessage(ctypes.byref(message))
			self._window.destroy()
		except Exception:
			log.exception("Visual Tools: highlighter thread failed")
			self._ready.set()

	def terminate(self):
		log.info("Visual Tools: terminating highlighter provider")
		if self._pollTimer is not None:
			try:
				self._pollTimer.Stop()
			except Exception:
				pass
			self._pollTimer = None
		if self._thread is not None and self._thread.is_alive():
			ctypes.windll.user32.PostThreadMessageW(self._thread.ident, winUser.WM_QUIT, 0, 0)
			self._thread.join(timeout=2.0)
		self._thread = None
		self._window = None
		self._mathAnchor = None
		self._items.clear()

	def registerEventExtensionPoints(self, extensionPoints):
		if extensionPoints is self._extensionPoints:
			return
		self._extensionPoints = extensionPoints
		extensionPoints.post_focusChange.register(self.handleFocusChange)
		extensionPoints.post_reviewMove.register(self.handleReviewMove)
		extensionPoints.post_browseModeMove.register(self.handleBrowseModeMove)
		extensionPoints.post_mathNavigation.register(self.handleMathNavigation)
		self._schedulePoll()

	def _schedulePoll(self):
		if self._pollTimer is not None or self._window is None:
			return
		try:
			self._pollTimer = core.callLater(REFRESH_INTERVAL_MS, self._poll)
		except Exception:
			self._pollTimer = None
			log.debugWarning("Visual Tools: could not schedule position polling", exc_info=True)

	def _poll(self):
		"""Re-query the active rectangles on the main thread so scrolling is followed.

		NVDA's built-in highlighter only repaints the cached rectangles, so outlines lag behind
		scrolled content. Polling at a fixed interval keeps the cost bounded (0.25% total CPU
		vs a 0.09–0.18% baseline).
		"""
		self._pollTimer = None
		if self._window is None:
			return
		try:
			if self._items:
				self._refreshPositions()
		except Exception:
			log.debugWarning("Visual Tools: highlight position refresh failed", exc_info=True)
		self._schedulePoll()

	def _refreshPositions(self):
		changed = False
		for context, item in list(self._items.items()):
			rect, style, kind = item
			if kind == "math":
				newRect = self._shiftMathRect(rect)
			else:
				try:
					newRect = nvdaCompat.visionUtil.getContextRect(context)
				except Exception:
					# Transient failure (object died, display change): keep the last rectangle.
					continue
				if newRect is None:
					del self._items[context]
					changed = True
					continue
			if not _rectMoved(rect, newRect):
				continue
			log.debug("Visual Tools: %s rect %s -> %s", kind, rect, newRect)
			self._items[context] = (newRect, style, kind)
			changed = True
		if changed:
			log.debug("Visual Tools: highlight positions followed content movement")
			self._render()

	def _caretRect(self):
		try:
			return nvdaCompat.visionUtil.getContextRect(Context.BROWSEMODE)
		except Exception:
			return None

	def _shiftMathRect(self, rect):
		"""Math navigation hands us a rectangle without an object, so track the caret as an anchor.

		When the document scrolls, the browse-mode caret moves by the same offset; apply that
		offset to the math rectangle instead of re-querying (which would lose the math target).
		"""
		caret = self._caretRect()
		if caret is None or self._mathAnchor is None:
			return rect
		dx = caret.left - self._mathAnchor.left
		dy = caret.top - self._mathAnchor.top
		if not dx and not dy:
			return rect
		self._mathAnchor = caret
		try:
			return RectLTRB(rect.left + dx, rect.top + dy, rect.right + dx, rect.bottom + dy)
		except ValueError:
			return rect

	def handleFocusChange(self, obj):
		self._updateContext(Context.FOCUS, obj)
		self._updateContext(Context.BROWSEMODE)

	def handleReviewMove(self, context=Context.REVIEW):
		self._updateContext(Context.REVIEW)
		self._updateContext(Context.NAVIGATOR)

	def handleBrowseModeMove(self, obj):
		self._mathAnchor = None
		self._updateContext(Context.BROWSEMODE, obj)

	def handleMathNavigation(self, rect):
		if rect is None:
			self._mathAnchor = None
			self._updateContext(Context.BROWSEMODE)
		else:
			self._mathAnchor = self._caretRect()
			self._setItem(Context.BROWSEMODE, rect, None, kind="math")

	def _updateContext(self, context, obj=None):
		try:
			rect = nvdaCompat.visionUtil.getContextRect(context, obj=obj)
		except Exception:
			rect = None
		self._setItem(context, rect, obj)

	def _objectForContext(self, context, obj):
		if obj is not None:
			return obj
		try:
			if context == Context.FOCUS:
				return api.getFocusObject()
			if context == Context.NAVIGATOR:
				return api.getNavigatorObject()
			if context == Context.REVIEW:
				return api.getReviewPosition().obj
			if context == Context.BROWSEMODE:
				return api.getCaretObject()
		except Exception:
			pass
		try:
			return api.getFocusObject()
		except Exception:
			return obj

	def _setItem(self, context, rect, obj, kind=None):
		if kind is None:
			kind = CONTEXT_KINDS.get(context, "focus")
		if rect is None:
			if context in self._items:
				log.debug("Visual Tools: %s highlight cleared", kind)
			self._items.pop(context, None)
		else:
			style = objectTypes.resolveStyle(
				self._objectForContext(context, obj),
				self._rules,
				self._defaultStyle,
				kind,
			)
			self._items[context] = (rect, style, kind)
		self._render()

	def _render(self):
		if self._window is None:
			return
		items = []
		seen = set()

		def add(item):
			if item and item[0] not in seen:
				seen.add(item[0])
				items.append((item[0], item[1]))

		focus = self._items.get(Context.FOCUS)
		navigator = self._items.get(Context.NAVIGATOR)
		if focus and navigator and focus[0] == navigator[0]:
			add(focus)
		else:
			add(navigator)
			add(focus)
		for context in (Context.BROWSEMODE, Context.REVIEW):
			add(self._items.get(context))
		self._window.update(items)
		if items:
			log.debug(
				"Visual Tools highlight contexts=%s",
				",".join(context.name for context in self._items),
			)


def _rectMoved(first, second):
	try:
		return (
			abs(first.left - second.left) > 1
			or abs(first.top - second.top) > 1
			or abs(first.right - second.right) > 1
			or abs(first.bottom - second.bottom) > 1
		)
	except Exception:
		return True
