# NVDA Visual Tools outline highlighter provider.
# Public-API implementation of per-object-type outlines (DESIGN.md 6). Replaces the M0 stub in M3.

import ctypes
import threading
from ctypes.wintypes import MSG

import addonHandler

addonHandler.initTranslation()

import api  # noqa: E402
import controlTypes  # noqa: E402
import winGDI  # noqa: E402
import winUser  # noqa: E402
from logHandler import log  # noqa: E402
from vision import providerBase  # noqa: E402
from vision.constants import Context  # noqa: E402

from globalPlugins.nvdaVisualTools import highlightWindow, nvdaCompat, objectTypes, shared  # noqa: E402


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
		if self._thread is not None and self._thread.is_alive():
			ctypes.windll.user32.PostThreadMessageW(self._thread.ident, winUser.WM_QUIT, 0, 0)
			self._thread.join(timeout=2.0)
		self._thread = None
		self._window = None
		self._items.clear()

	def registerEventExtensionPoints(self, extensionPoints):
		if extensionPoints is self._extensionPoints:
			return
		self._extensionPoints = extensionPoints
		extensionPoints.post_focusChange.register(self.handleFocusChange)
		extensionPoints.post_reviewMove.register(self.handleReviewMove)
		extensionPoints.post_browseModeMove.register(self.handleBrowseModeMove)
		extensionPoints.post_mathNavigation.register(self.handleMathNavigation)

	def handleFocusChange(self, obj):
		self._updateContext(Context.FOCUS, obj)
		self._updateContext(Context.BROWSEMODE)

	def handleReviewMove(self, context=Context.REVIEW):
		self._updateContext(Context.REVIEW)
		self._updateContext(Context.NAVIGATOR)

	def handleBrowseModeMove(self, obj):
		self._updateContext(Context.BROWSEMODE, obj)

	def handleMathNavigation(self, rect):
		if rect is None:
			self._updateContext(Context.BROWSEMODE)
		else:
			self._setItem(Context.BROWSEMODE, rect, None)

	def _updateContext(self, context, obj=None):
		try:
			rect = nvdaCompat.visionUtil.getContextRect(context, obj=obj)
		except Exception:
			rect = None
		self._setItem(context, rect, obj)

	def _setItem(self, context, rect, obj):
		if rect is None:
			self._items.pop(context, None)
		else:
			style = objectTypes.resolveStyle(
				obj or api.getFocusObject(),
				self._rules,
				self._defaultStyle,
			)
			self._items[context] = (rect, style)
		self._render()

	def _render(self):
		if self._window is None:
			return
		items = []
		focus = self._items.get(Context.FOCUS)
		navigator = self._items.get(Context.NAVIGATOR)
		if focus and navigator and focus[0] == navigator[0]:
			items.append(focus)
		else:
			if navigator:
				items.append(navigator)
			if focus:
				items.append(focus)
		for context in (Context.BROWSEMODE, Context.REVIEW):
			item = self._items.get(context)
			if item and item not in items:
				items.append(item)
		self._window.update(items)
		if items:
			log.debug(
				"Visual Tools highlight contexts=%s",
				",".join(context.name for context in self._items),
			)
