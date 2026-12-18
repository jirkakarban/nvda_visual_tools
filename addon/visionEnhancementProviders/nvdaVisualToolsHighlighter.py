# NVDA Visual Tools outline highlighter provider.
# Public-API implementation of per-object-type outlines (DESIGN.md 6). Replaces the M0 stub in M3.

import ctypes
import threading
import time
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

#: How often the viewport/ancestor clip is re-evaluated even when a rectangle has not moved.
#: Moving rectangles are re-clipped immediately; this slower pass catches container resizes or
#: window moves that change the visible region while the object itself stays put.
VIEWPORT_REFRESH_INTERVAL = 0.5

#: Maximum time to wait for the overlay window thread to create its window at provider startup.
_STARTUP_TIMEOUT_SECONDS = 5.0

#: Rule target names per drawing context. Math reuses BROWSEMODE but keeps its own rule target.
CONTEXT_KINDS = {
	Context.FOCUS: "focus",
	Context.NAVIGATOR: "navigator",
	Context.REVIEW: "review",
	Context.BROWSEMODE: "browse",
}


def _rectInside(inner, outer):
	return (
		inner.left >= outer.left
		and inner.top >= outer.top
		and inner.right <= outer.right
		and inner.bottom <= outer.bottom
	)


def _intersectRects(first, second):
	left = max(first.left, second.left)
	top = max(first.top, second.top)
	right = min(first.right, second.right)
	bottom = min(first.bottom, second.bottom)
	if left >= right or top >= bottom:
		return None
	try:
		return RectLTRB(left, top, right, bottom)
	except Exception:
		return None


def _rectsEqual(first, second):
	if first is None or second is None:
		return first is second
	return (
		first.left == second.left
		and first.top == second.top
		and first.right == second.right
		and first.bottom == second.bottom
	)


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
		if self._suppressCaretOutlineInEditableFields:
			removed = False
			for context, item in list(self._items.items()):
				if self._shouldSuppressCaretOutline(context, item[0], item[2]):
					del self._items[context]
					self._visibleRects.pop(context, None)
					self._clipRects.pop(context, None)
					self._targets.pop(context, None)
					removed = True
			if removed:
				self._render()
		else:
			self._updateContext(Context.BROWSEMODE)
			self._updateContext(Context.REVIEW)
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
		self._visibleRects = {}
		self._clipRects = {}
		self._targets = {}
		self._lastClipRefresh = 0.0
		self._defaultStyle = objectTypes.Style()
		self._rules = []
		self._pollTimer = None
		self._mathAnchor = None
		self._lastFocusObject = None
		self._resolvedFocusHwnd = None
		self._resolvedFocusObject = None
		self._suppressCaretOutlineInEditableFields = True
		self._suspended = False
		self._curtainHidden = False
		self._loadSettings()
		self._ownsGdiPlus = getattr(winGDI, "gdipToken", None) is None
		try:
			winGDI.gdiPlusInitialize()
		except Exception:
			self._ownsGdiPlus = False
			raise
		self._thread = threading.Thread(
			name="nvdaVisualToolsHighlighter",
			target=self._run,
			daemon=True,
		)
		self._thread.start()
		try:
			ready = self._ready.wait(_STARTUP_TIMEOUT_SECONDS) and self._window is not None
		except Exception:
			ready = False
		if not ready:
			thread = self._thread
			if thread is not None and thread.is_alive():
				try:
					ctypes.windll.user32.PostThreadMessageW(thread.ident, winUser.WM_QUIT, 0, 0)
					thread.join(timeout=1.0)
				except Exception:
					pass
			if thread is None or not thread.is_alive():
				self._window = None
				self._releaseGdiPlus()
			raise RuntimeError("Visual Tools highlighter window failed to initialize")

	def _loadSettings(self):
		base = _basePath()
		color = shared.readValue(base + ("defaultColor",), "#FF0000")
		width = shared.toInt(shared.readValue(base + ("defaultWidth",), 3), 3, 1, 20)
		style = shared.readValue(base + ("defaultStyle",), "solid")
		margin = shared.toInt(shared.readValue(base + ("defaultMargin",), 5), 5, 0, 20)
		self._defaultStyle = objectTypes.Style(color=color, width=width, style=style, margin=margin).clamped()
		self._suppressCaretOutlineInEditableFields = shared.toBool(
			shared.readValue(base + ("suppressCaretOutlineInEditableFields",), True),
			True,
		)
		rawRules = shared.readValue(base + ("rules",), {})
		validRoles = set(controlTypes.Role.__members__)
		self._rules, errors = objectTypes.parseRules(rawRules, validRoles)
		for error in errors:
			log.warning("Visual Tools: ignoring invalid outline rule: %s", error)

	def _isEditableObject(self, obj):
		try:
			role = obj.role
		except Exception:
			return False
		if role in (
			controlTypes.Role.EDITABLETEXT,
			controlTypes.Role.SPINBUTTON,
			controlTypes.Role.COMBOBOX,
		):
			return True
		try:
			return controlTypes.State.EDITABLE in obj.states
		except Exception:
			return False

	def _focusObjectIsHidden(self, obj):
		hwnd = getattr(obj, "windowHandle", None)
		if not hwnd:
			return False
		try:
			return not winUser.isWindowVisible(hwnd)
		except Exception:
			return False

	def _systemFocusObject(self):
		try:
			hwndFocus = winUser.getGUIThreadInfo(0).hwndFocus
		except Exception:
			return None
		if not hwndFocus:
			return None
		if hwndFocus == self._resolvedFocusHwnd and self._resolvedFocusObject is not None:
			return self._resolvedFocusObject
		obj = nvdaCompat.objectFromFocusedWindow(hwndFocus)
		if obj is None or self._focusObjectIsHidden(obj):
			return None
		self._resolvedFocusHwnd = hwndFocus
		self._resolvedFocusObject = obj
		return obj

	def _focusObject(self):
		"""Return the real focus object.

		After a mouse selection in a drop-down list, NVDA can keep a list item from
		the popup as the focus object even though the popup has closed and the
		underlying control has focus again. That stale item still reports its old
		rectangle, so resolve the actual OS focus control instead.
		"""
		try:
			obj = api.getFocusObject()
		except Exception:
			return None
		if obj is None or not self._focusObjectIsHidden(obj):
			return obj
		return self._systemFocusObject()

	def _isEditableFocus(self):
		obj = self._focusObject()
		return obj is not None and self._isEditableObject(obj)

	def _editableFocusRect(self):
		if not self._suppressCaretOutlineInEditableFields:
			return None
		try:
			obj = self._focusObject()
		except Exception:
			return None
		if obj is None or not self._isEditableObject(obj):
			return None
		try:
			return nvdaCompat.visionUtil.getContextRect(Context.FOCUS, obj=obj)
		except Exception:
			return None

	@staticmethod
	def _isSuppressibleCaretContext(context, kind):
		return context in (Context.BROWSEMODE, Context.REVIEW) and kind != "math"

	def _shouldSuppressCaretOutline(self, context, rect, kind):
		if not self._suppressCaretOutlineInEditableFields:
			return False
		if not self._isSuppressibleCaretContext(context, kind):
			return False
		focusRect = self._editableFocusRect()
		return focusRect is not None and _rectInside(rect, focusRect)

	def _viewportTarget(self, context, obj):
		try:
			target = obj if obj is not None else self._objectForContext(context, None)
		except Exception:
			return None
		if target is None:
			return None
		if not getattr(target, "windowHandle", None):
			root = getattr(target, "rootNVDAObject", None)
			if root is not None:
				target = root
		return target

	def _windowClientRect(self, target):
		"""Return (clientRect, applies). applies is False when no window info exists."""
		hwnd = getattr(target, "windowHandle", None) if target is not None else None
		if not hwnd:
			return None, False
		try:
			if not winUser.isWindowVisible(hwnd):
				return None, True
			client = winUser.getClientRect(hwnd)
			left, top = winUser.ClientToScreen(hwnd, client.left, client.top)
			right, bottom = winUser.ClientToScreen(hwnd, client.right, client.bottom)
			if left >= right or top >= bottom:
				return None, True
			return RectLTRB(left, top, right, bottom), True
		except Exception:
			return None, False

	def _ancestorClipRect(self, target):
		"""Intersect valid ancestor object bounds; returns (rect, applies)."""
		clip = None
		try:
			parent = getattr(target, "parent", None)
		except Exception:
			return None, False
		depth = 0
		while parent is not None and depth < 16:
			depth += 1
			try:
				location = getattr(parent, "location", None)
			except Exception:
				location = None
			if location is not None:
				try:
					rect = location.toLTRB()
				except Exception:
					rect = None
				if rect is not None and rect.left < rect.right and rect.top < rect.bottom:
					clip = rect if clip is None else _intersectRects(clip, rect)
					if clip is None:
						return None, True
			try:
				parent = getattr(parent, "parent", None)
			except Exception:
				break
		if clip is None:
			return None, False
		return clip, True

	def _viewportClip(self, target):
		"""Return (clipRect, applies).

		clipRect is the intersection of the target window's visible client area and valid
		ancestor object bounds. applies is False when no window or ancestor geometry is
		available, in which case the rectangle must not be clipped.
		"""
		try:
			clientRect, clientApplies = self._windowClientRect(target)
			parentClip, parentApplies = self._ancestorClipRect(target)
			if not clientApplies and not parentApplies:
				return None, False
			if clientApplies and clientRect is None:
				return None, True
			if parentApplies and parentClip is None:
				return None, True
			if clientApplies and parentApplies:
				return _intersectRects(clientRect, parentClip), True
			return (clientRect if clientApplies else parentClip), True
		except Exception:
			return None, False

	def _clipRectToViewport(self, context, rect, obj=None, target=None):
		"""Return (visibleRect, clipRect, target).

		visibleRect is rect clipped to the viewport (None when fully hidden). clipRect is the
		viewport bounds to which the rendered outline (including its margin) is also clipped;
		it is None when no clipping information applies.
		"""
		if target is None:
			target = self._viewportTarget(context, obj)
		clip, applies = self._viewportClip(target)
		if not applies:
			return rect, None, target
		if clip is None:
			return None, None, target
		return _intersectRects(rect, clip), clip, target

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

	def _releaseGdiPlus(self):
		if not getattr(self, "_ownsGdiPlus", False):
			return
		self._ownsGdiPlus = False
		try:
			winGDI.gdiPlusTerminate()
		except Exception:
			log.debugWarning("Visual Tools: gdiPlusTerminate failed", exc_info=True)

	def terminate(self):
		log.info("Visual Tools: terminating highlighter provider")
		if self._pollTimer is not None:
			try:
				self._pollTimer.Stop()
			except Exception:
				pass
			self._pollTimer = None
		thread = self._thread
		if thread is not None and thread.is_alive():
			try:
				ctypes.windll.user32.PostThreadMessageW(thread.ident, winUser.WM_QUIT, 0, 0)
				thread.join(timeout=2.0)
			except Exception:
				log.debugWarning("Visual Tools: highlighter thread shutdown failed", exc_info=True)
		self._thread = None
		if thread is not None and thread.is_alive():
			# Do not null the window reference or shut down GDI+ while the window thread
			# may still be painting. Leaking is safer than crashing NVDA.
			log.error("Visual Tools: highlighter thread did not exit; leaving window and GDI+ alive")
		else:
			self._window = None
			self._releaseGdiPlus()
		self._mathAnchor = None
		self._lastFocusObject = None
		self._resolvedFocusHwnd = None
		self._resolvedFocusObject = None
		self._items.clear()
		self._visibleRects.clear()
		self._clipRects.clear()
		self._targets.clear()
		self._suspended = False
		self._curtainHidden = False

	def registerEventExtensionPoints(self, extensionPoints):
		if extensionPoints is self._extensionPoints:
			return
		self._extensionPoints = extensionPoints
		extensionPoints.post_focusChange.register(self.handleFocusChange)
		extensionPoints.post_reviewMove.register(self.handleReviewMove)
		extensionPoints.post_browseModeMove.register(self.handleBrowseModeMove)
		# post_mathNavigation was added in NVDA 2026.3. Keep math highlighting optional
		# so the provider still starts on the minimum supported 2026.1 API.
		postMathNavigation = getattr(extensionPoints, "post_mathNavigation", None)
		if postMathNavigation is not None:
			postMathNavigation.register(self.handleMathNavigation)
		self._schedulePoll()

	def _schedulePoll(self):
		if self._pollTimer is not None or self._window is None:
			return
		try:
			self._pollTimer = core.callLater(REFRESH_INTERVAL_MS, self._poll)
		except Exception:
			self._pollTimer = None
			log.debugWarning("Visual Tools: could not schedule position polling", exc_info=True)

	def suspend(self):
		"""Hide the overlay while a privacy surface (secure desktop/curtain) is active."""
		self._suspended = True
		if self._window is not None:
			try:
				self._window.hide()
			except Exception:
				pass

	def resume(self):
		self._suspended = False
		if self._window is not None:
			try:
				if nvdaCompat.screenCurtainEnabled():
					self._curtainHidden = True
					self._window.hide()
				else:
					self._curtainHidden = False
					self._window.show()
					self._render()
			except Exception:
				log.debugWarning("Visual Tools: could not resume the highlighter", exc_info=True)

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
			curtain = nvdaCompat.screenCurtainEnabled()
			if curtain:
				if not self._curtainHidden:
					self._curtainHidden = True
					self._window.hide()
			elif self._curtainHidden:
				self._curtainHidden = False
				self._window.show()
				self._render()
			if not self._suspended and not curtain and self._items:
				now = time.monotonic()
				clipDue = now - self._lastClipRefresh >= VIEWPORT_REFRESH_INTERVAL
				if clipDue:
					self._lastClipRefresh = now
				self._refreshPositions(clipDue=clipDue)
		except Exception:
			log.debugWarning("Visual Tools: highlight position refresh failed", exc_info=True)
		self._schedulePoll()

	def _refreshPositions(self, clipDue=False):
		changed = False
		focusObj = None
		for context, item in list(self._items.items()):
			rect, style, kind = item
			if (
				context == Context.REVIEW
				and self._suppressCaretOutlineInEditableFields
				and self._isEditableFocus()
			):
				# Review is event-driven inside ordinary edit fields. Polling there would
				# make it follow the caret and draw a small square.
				continue
			if kind == "math":
				newRect = self._shiftMathRect(rect)
			elif context == Context.FOCUS:
				focusObj = self._focusObject()
				if focusObj is None:
					newRect = None
				else:
					try:
						newRect = nvdaCompat.visionUtil.getContextRect(context, obj=focusObj)
					except Exception:
						# Transient failure (object died, display change): keep the last rectangle.
						continue
			else:
				try:
					newRect = nvdaCompat.visionUtil.getContextRect(context)
				except Exception:
					# Transient failure (object died, display change): keep the last rectangle.
					continue
			if newRect is None:
				del self._items[context]
				self._visibleRects.pop(context, None)
				self._clipRects.pop(context, None)
				self._targets.pop(context, None)
				changed = True
				continue

			storedTarget = self._targets.get(context)
			target = focusObj if context == Context.FOCUS else storedTarget
			if target is None:
				target = self._viewportTarget(context, None)
			targetChanged = target is not storedTarget
			moved = _rectMoved(rect, newRect)
			styleChanged = False
			if context == Context.FOCUS and focusObj is not self._lastFocusObject:
				self._lastFocusObject = focusObj
				newStyle = objectTypes.resolveStyle(
					focusObj,
					self._rules,
					self._defaultStyle,
					kind,
				)
				styleChanged = newStyle != style
				style = newStyle

			# Ancestor/window geometry walks can cross process boundaries, so only re-evaluate
			# the clip when the rectangle or target moved, or on the slower periodic pass that
			# catches container/window resizes while the object itself stays put.
			needClip = (
				clipDue
				or moved
				or targetChanged
				or context not in self._visibleRects
				or context not in self._clipRects
			)
			if needClip:
				newVisible, newClip, _ = self._clipRectToViewport(
					context,
					newRect,
					target=target,
				)
				visibleChanged = not _rectsEqual(self._visibleRects.get(context), newVisible)
				clipChanged = not _rectsEqual(self._clipRects.get(context), newClip)
				self._visibleRects[context] = newVisible
				self._clipRects[context] = newClip
				self._targets[context] = target
			else:
				visibleChanged = False
				clipChanged = False
			if not moved and not styleChanged and not visibleChanged and not clipChanged:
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
		self._resolvedFocusHwnd = None
		self._resolvedFocusObject = None
		self._updateContext(Context.FOCUS, obj)
		try:
			inBrowseMode = api.isObjectInActiveTreeInterceptor(obj)
		except Exception:
			inBrowseMode = False
		if inBrowseMode:
			self._updateContext(Context.BROWSEMODE)
		else:
			self._setItem(Context.BROWSEMODE, None, None)
		isEditField = self._isEditableObject(obj)
		if isEditField and not inBrowseMode and self._suppressCaretOutlineInEditableFields:
			# A focus change is not an explicit review/navigator move. Clear caret-derived
			# outlines so they do not appear as a small square inside the edit field.
			self._setItem(Context.REVIEW, None, None)
			self._setItem(Context.NAVIGATOR, None, None)

	def handleReviewMove(self, context=Context.REVIEW):
		if context == Context.REVIEW or not self._suppressCaretOutlineInEditableFields:
			self._updateContext(Context.REVIEW)
			self._updateContext(Context.NAVIGATOR)
		else:
			# Review followed the caret or mouse. The navigator is only implicit here
			# (often a text leaf at the caret), so do not draw review/navigator squares
			# inside ordinary edit fields.
			self._setItem(Context.REVIEW, None, None)
			self._setItem(Context.NAVIGATOR, None, None)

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
		if context == Context.FOCUS and obj is None:
			obj = self._focusObject()
			if obj is None:
				self._setItem(context, None, None)
				return
		try:
			rect = nvdaCompat.visionUtil.getContextRect(context, obj=obj)
		except Exception:
			# Transient failure (object died, control recreated, display change): keep the last
			# rectangle for this context instead of clearing and redrawing it on the next event,
			# which would look like the outline is blinking. The 100 ms poll still clears it when
			# the object is really gone or the context no longer reports a rectangle.
			log.debug("Visual Tools: %s context rectangle unavailable", context)
			return
		self._setItem(context, rect, obj)

	def _objectForContext(self, context, obj):
		if obj is not None:
			return obj
		try:
			if context == Context.FOCUS:
				focusObj = self._focusObject()
				if focusObj is not None:
					return focusObj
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
		if rect is not None and self._shouldSuppressCaretOutline(context, rect, kind):
			rect = None
		if rect is None:
			if context in self._items:
				log.debug("Visual Tools: %s highlight cleared", kind)
			self._items.pop(context, None)
			self._visibleRects.pop(context, None)
			self._clipRects.pop(context, None)
			self._targets.pop(context, None)
		else:
			objForStyle = self._objectForContext(context, obj)
			style = objectTypes.resolveStyle(
				objForStyle,
				self._rules,
				self._defaultStyle,
				kind,
			)
			target = self._viewportTarget(context, objForStyle)
			visible, clip, target = self._clipRectToViewport(context, rect, target=target)
			self._items[context] = (rect, style, kind)
			self._visibleRects[context] = visible
			self._clipRects[context] = clip
			self._targets[context] = target
			if visible is None:
				log.debug("Visual Tools: %s highlight outside visible viewport", kind)
		self._render()

	def _render(self):
		if self._window is None:
			return
		items = []
		seen = set()
		drawn = []
		focusRect = self._editableFocusRect()

		def visibleFor(context, item):
			if not item:
				return None
			if context in self._visibleRects:
				return self._visibleRects[context]
			return item[0]

		def add(context, item):
			if not item:
				return
			_rect, style, kind = item
			visible = visibleFor(context, item)
			if visible is None:
				return
			if (
				focusRect is not None
				and self._isSuppressibleCaretContext(context, kind)
				and _rectInside(visible, focusRect)
			):
				return
			if visible in seen:
				return
			seen.add(visible)
			items.append((visible, style, self._clipRects.get(context)))
			drawn.append((context, kind, visible))

		focus = self._items.get(Context.FOCUS)
		navigator = self._items.get(Context.NAVIGATOR)
		focusVisible = visibleFor(Context.FOCUS, focus)
		if focus and navigator and focus[0] == navigator[0] and focusVisible is not None:
			add(Context.FOCUS, focus)
		else:
			add(Context.NAVIGATOR, navigator)
			add(Context.FOCUS, focus)
		for context in (Context.BROWSEMODE, Context.REVIEW):
			add(context, self._items.get(context))
		self._window.update(items)
		if drawn:
			log.debug(
				"Visual Tools highlight contexts=%s rects=%s",
				",".join(context.name for context, _kind, _rect in drawn),
				[
					(kind, rect.left, rect.top, rect.right, rect.bottom)
					for _context, kind, rect in drawn
				],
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
