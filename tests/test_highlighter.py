# SPDX-License-Identifier: GPL-2.0-or-later
"""Behavior tests for highlighter provider clipping, polling cache, and suppression."""

import builtins
import importlib.util
import sys
import threading
import types
import unittest
from enum import IntEnum
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent


class FakeRect:
	def __init__(self, left, top, right, bottom):
		if left > right or top > bottom:
			raise ValueError("invalid rect")
		self.left = left
		self.top = top
		self.right = right
		self.bottom = bottom

	def toLTRB(self):
		return self

	def __eq__(self, other):
		if not isinstance(other, FakeRect):
			return NotImplemented
		return (
			self.left == other.left
			and self.top == other.top
			and self.right == other.right
			and self.bottom == other.bottom
		)

	def __hash__(self):
		return hash((self.left, self.top, self.right, self.bottom))

	def __repr__(self):
		return f"FakeRect({self.left}, {self.top}, {self.right}, {self.bottom})"


class FakeRole(IntEnum):
	BUTTON = 1
	EDITABLETEXT = 2
	SPINBUTTON = 3
	COMBOBOX = 4
	LINK = 5


class FakeState(IntEnum):
	EDITABLE = 1


class FakeContext(IntEnum):
	FOCUS = 1
	NAVIGATOR = 2
	REVIEW = 3
	BROWSEMODE = 4
	CARET = 5
	MOUSE = 6


def _load_provider_module():
	stub_names = (
		"addonHandler",
		"api",
		"controlTypes",
		"core",
		"winGDI",
		"winUser",
		"locationHelper",
		"logHandler",
		"vision",
		"vision.providerBase",
		"vision.constants",
		"globalPlugins",
		"globalPlugins.nvdaVisualTools",
		"globalPlugins.nvdaVisualTools.highlightWindow",
		"globalPlugins.nvdaVisualTools.nvdaCompat",
		"globalPlugins.nvdaVisualTools.objectTypes",
		"globalPlugins.nvdaVisualTools.shared",
	)
	saved = {name: sys.modules.get(name) for name in stub_names}

	addonHandler = types.ModuleType("addonHandler")
	addonHandler.initTranslation = lambda: None

	api = types.ModuleType("api")
	api.getFocusObject = lambda: None
	api.getNavigatorObject = lambda: None
	api.getReviewPosition = lambda: None
	api.getCaretObject = lambda: None
	api.isObjectInActiveTreeInterceptor = lambda obj: False

	controlTypes = types.ModuleType("controlTypes")
	controlTypes.Role = FakeRole
	controlTypes.State = FakeState

	core = types.ModuleType("core")
	core.callLater = lambda *args, **kwargs: None

	winGDI = types.ModuleType("winGDI")

	winUser = types.ModuleType("winUser")
	winUser.WM_QUIT = 0x12
	winUser.isWindowVisible = lambda hwnd: True
	winUser.getClientRect = lambda hwnd: FakeRect(0, 0, 500, 400)
	winUser.ClientToScreen = lambda hwnd, x, y: (x + 200, y + 100)
	winUser.getGUIThreadInfo = lambda threadId: SimpleNamespace(hwndFocus=0)
	winUser.getMessage = lambda *args: 0
	winUser.translateMessage = lambda *args: None
	winUser.dispatchMessage = lambda *args: None

	locationHelper = types.ModuleType("locationHelper")
	locationHelper.RectLTRB = FakeRect

	logHandler = types.ModuleType("logHandler")
	logHandler.log = SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		info=lambda *a, **k: None,
		warning=lambda *a, **k: None,
		error=lambda *a, **k: None,
		exception=lambda *a, **k: None,
	)

	vision = types.ModuleType("vision")
	vision.__path__ = []
	providerBase = types.ModuleType("vision.providerBase")
	providerBase.VisionEnhancementProviderSettings = type(
		"VisionEnhancementProviderSettings",
		(),
		{},
	)
	providerBase.VisionEnhancementProvider = type("VisionEnhancementProvider", (), {})
	constants = types.ModuleType("vision.constants")
	constants.Context = FakeContext
	vision.providerBase = providerBase
	vision.constants = constants

	globalPlugins = types.ModuleType("globalPlugins")
	globalPlugins.__path__ = []
	addonPkg = types.ModuleType("globalPlugins.nvdaVisualTools")
	addonPkg.__path__ = []
	highlightWindow = types.ModuleType("globalPlugins.nvdaVisualTools.highlightWindow")
	highlightWindow.HighlightWindow = type("HighlightWindow", (), {})
	nvdaCompat = types.ModuleType("globalPlugins.nvdaVisualTools.nvdaCompat")
	visionUtil = SimpleNamespace(getContextRect=lambda context, obj=None: None)
	nvdaCompat.visionUtil = visionUtil
	nvdaCompat.screenCurtainEnabled = lambda: False
	nvdaCompat.winUser = winUser
	nvdaCompat.winGDI = winGDI
	shared = types.ModuleType("globalPlugins.nvdaVisualTools.shared")
	shared.readValue = lambda path, default=None: default
	shared.toBool = lambda value, default=False: default if value is None else bool(value)
	shared.toInt = lambda value, default=0, minimum=None, maximum=None: default
	shared.writeValue = lambda path, value: True
	globalPlugins.nvdaVisualTools = addonPkg
	addonPkg.highlightWindow = highlightWindow
	addonPkg.nvdaCompat = nvdaCompat
	addonPkg.shared = shared

	# objectTypes is pure and loaded from the real source file.
	spec_obj = importlib.util.spec_from_file_location(
		"globalPlugins.nvdaVisualTools.objectTypes",
		ROOT / "addon/globalPlugins/nvdaVisualTools/objectTypes.py",
	)
	objectTypes = importlib.util.module_from_spec(spec_obj)
	sys.modules["globalPlugins.nvdaVisualTools.objectTypes"] = objectTypes
	spec_obj.loader.exec_module(objectTypes)
	addonPkg.objectTypes = objectTypes

	modules = {
		"addonHandler": addonHandler,
		"api": api,
		"controlTypes": controlTypes,
		"core": core,
		"winGDI": winGDI,
		"winUser": winUser,
		"locationHelper": locationHelper,
		"logHandler": logHandler,
		"vision": vision,
		"vision.providerBase": providerBase,
		"vision.constants": constants,
		"globalPlugins": globalPlugins,
		"globalPlugins.nvdaVisualTools": addonPkg,
		"globalPlugins.nvdaVisualTools.highlightWindow": highlightWindow,
		"globalPlugins.nvdaVisualTools.nvdaCompat": nvdaCompat,
		"globalPlugins.nvdaVisualTools.shared": shared,
	}
	sys.modules.update(modules)

	oldUnderscore = getattr(builtins, "_", None)
	builtins._ = lambda value: value
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_provider",
			ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py",
		)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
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
		sys.modules.pop("vt_provider", None)
	return module, winUser, nvdaCompat, objectTypes


module, winUserStub, nvdaCompatStub, objectTypes = _load_provider_module()


class FakeWindow:
	def __init__(self):
		self.updates = []

	def update(self, items):
		self.updates.append(list(items))


class FakeTarget:
	def __init__(self, windowHandle=10, parent=None, role=FakeRole.BUTTON, states=()):
		self.windowHandle = windowHandle
		self.parent = parent
		self.role = role
		self.states = set(states)


def _make_provider():
	provider = object.__new__(module.VisionEnhancementProvider)
	provider._window = FakeWindow()
	provider._thread = None
	provider._threadDone = True
	provider._failed = False
	provider._terminated = False
	provider._windowShown = True
	provider._extensionPoints = None
	provider._items = {}
	provider._visibleRects = {}
	provider._clipRects = {}
	provider._windowHidden = {}
	provider._targets = {}
	provider._defaultStyle = objectTypes.Style()
	provider._rules = []
	provider._pollTimer = None
	provider._mathAnchor = None
	provider._lastFocusObject = None
	provider._resolvedFocusHwnd = None
	provider._resolvedFocusObject = None
	provider._suppressCaretOutlineInEditableFields = False
	provider._contextEnabled = {context: True for context in module.CONTEXT_CONFIG_KEYS}
	provider._lastClipRefresh = 0.0
	provider._suspended = False
	provider._curtainHidden = False
	provider._idlePollStreak = 0
	provider._renderFaultReported = False
	return provider


def _reset_win_user():
	winUserStub.isWindowVisible = lambda hwnd: True
	winUserStub.getClientRect = lambda hwnd: FakeRect(0, 0, 500, 400)
	winUserStub.ClientToScreen = lambda hwnd, x, y: (x + 200, y + 100)


class RectHelperTests(unittest.TestCase):
	def test_intersection_and_equality(self):
		first = FakeRect(0, 0, 100, 100)
		second = FakeRect(50, 50, 150, 150)
		self.assertEqual(module._intersectRects(first, second), FakeRect(50, 50, 100, 100))
		self.assertIsNone(module._intersectRects(first, FakeRect(100, 100, 200, 200)))
		self.assertIsNone(module._intersectRects(first, FakeRect(200, 200, 300, 300)))
		self.assertTrue(module._rectsEqual(None, None))
		self.assertFalse(module._rectsEqual(None, first))
		self.assertTrue(module._rectsEqual(FakeRect(1, 2, 3, 4), FakeRect(1, 2, 3, 4)))
		self.assertFalse(module._rectsEqual(FakeRect(1, 2, 3, 4), FakeRect(1, 2, 3, 5)))
		self.assertTrue(module._rectInside(FakeRect(10, 10, 20, 20), FakeRect(0, 0, 30, 30)))
		self.assertFalse(module._rectInside(FakeRect(10, 10, 40, 20), FakeRect(0, 0, 30, 30)))


class ClipTests(unittest.TestCase):
	def setUp(self):
		_reset_win_user()

	def test_clips_rect_to_window_client_area(self):
		provider = _make_provider()
		target = FakeTarget()
		rect = FakeRect(100, 50, 300, 200)
		visible, clip, resolved, windowHidden = provider._clipRectToViewport(
			FakeContext.FOCUS,
			rect,
			target=target,
		)
		self.assertIs(resolved, target)
		self.assertFalse(windowHidden)
		self.assertEqual(clip, FakeRect(200, 100, 700, 500))
		self.assertEqual(visible, FakeRect(200, 100, 300, 200))

	def test_intersects_window_and_ancestor_bounds(self):
		provider = _make_provider()
		parent = FakeTarget(windowHandle=0, parent=None)
		parent.location = FakeRect(250, 150, 400, 450)
		target = FakeTarget(parent=parent)
		visible, clip, _, windowHidden = provider._clipRectToViewport(
			FakeContext.FOCUS,
			FakeRect(100, 50, 300, 200),
			target=target,
		)
		self.assertFalse(windowHidden)
		self.assertEqual(clip, FakeRect(250, 150, 400, 450))
		self.assertEqual(visible, FakeRect(250, 150, 300, 200))

	def test_completely_hidden_window_clips_everything(self):
		provider = _make_provider()
		winUserStub.isWindowVisible = lambda hwnd: False
		visible, clip, _, windowHidden = provider._clipRectToViewport(
			FakeContext.FOCUS,
			FakeRect(100, 50, 300, 200),
			target=FakeTarget(),
		)
		self.assertIsNone(visible)
		self.assertIsNone(clip)
		self.assertTrue(windowHidden)

	def test_missing_window_geometry_does_not_clip(self):
		provider = _make_provider()
		rect = FakeRect(100, 50, 300, 200)
		visible, clip, _, windowHidden = provider._clipRectToViewport(
			FakeContext.FOCUS,
			rect,
			target=FakeTarget(windowHandle=0),
		)
		self.assertIs(visible, rect)
		self.assertIsNone(clip)
		self.assertFalse(windowHidden)

	def test_zero_sized_client_area_clips_everything(self):
		provider = _make_provider()
		winUserStub.getClientRect = lambda hwnd: FakeRect(0, 0, 0, 0)
		visible, clip, _, windowHidden = provider._clipRectToViewport(
			FakeContext.FOCUS,
			FakeRect(100, 50, 300, 200),
			target=FakeTarget(),
		)
		self.assertIsNone(visible)
		self.assertIsNone(clip)
		self.assertTrue(windowHidden)


class RenderAndPollTests(unittest.TestCase):
	def setUp(self):
		_reset_win_user()
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: None

	def test_outside_viewport_stays_active_but_is_not_drawn(self):
		provider = _make_provider()
		target = FakeTarget()
		provider._setItem(FakeContext.FOCUS, FakeRect(2000, 2000, 2100, 2100), target)
		self.assertIn(FakeContext.FOCUS, provider._items)
		self.assertIsNone(provider._visibleRects[FakeContext.FOCUS])
		self.assertEqual(provider._window.updates[-1], [])

		provider._setItem(FakeContext.FOCUS, FakeRect(250, 150, 350, 250), target)
		update = provider._window.updates[-1]
		self.assertEqual(len(update), 1)
		visible, _style, clip = update[0]
		self.assertEqual(visible, FakeRect(250, 150, 350, 250))
		self.assertEqual(clip, FakeRect(200, 100, 700, 500))

	def test_partial_outline_passes_clip_rect_for_margin_clipping(self):
		provider = _make_provider()
		target = FakeTarget()
		provider._setItem(FakeContext.FOCUS, FakeRect(450, 50, 650, 150), target)
		visible, _style, clip = provider._window.updates[-1][0]
		self.assertEqual(visible, FakeRect(450, 100, 650, 150))
		self.assertEqual(clip, FakeRect(200, 100, 700, 500))

	def test_hidden_window_keeps_context_active_but_hidden(self):
		provider = _make_provider()
		winUserStub.isWindowVisible = lambda hwnd: False
		provider._setItem(FakeContext.FOCUS, FakeRect(250, 150, 350, 250), FakeTarget())
		self.assertIn(FakeContext.FOCUS, provider._items)
		self.assertIsNone(provider._visibleRects[FakeContext.FOCUS])
		self.assertTrue(provider._windowHidden[FakeContext.FOCUS])
		self.assertEqual(provider._window.updates[-1], [])

	def test_previously_hidden_window_redraws_immediately_when_visible(self):
		provider = _make_provider()
		target = FakeTarget()
		rect = FakeRect(250, 150, 350, 250)
		winUserStub.isWindowVisible = lambda hwnd: False
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: rect
		provider._setItem(FakeContext.NAVIGATOR, rect, target)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertIsNone(provider._visibleRects[FakeContext.NAVIGATOR])
		self.assertTrue(provider._windowHidden[FakeContext.NAVIGATOR])
		self.assertEqual(provider._window.updates[-1], [])

		calls = []
		original = provider._clipRectToViewport

		def wrapped(*args, **kwargs):
			calls.append((args, kwargs))
			return original(*args, **kwargs)

		provider._clipRectToViewport = wrapped
		# Still hidden: stationary fast poll skips the expensive clip walk.
		provider._refreshPositions(clipDue=False)
		self.assertEqual(calls, [])

		# Window becomes visible without the object's rectangle moving: the next fast poll
		# notices the visible client area and re-clips immediately.
		winUserStub.isWindowVisible = lambda hwnd: True
		provider._refreshPositions(clipDue=False)
		self.assertEqual(len(calls), 1)
		self.assertEqual(provider._visibleRects[FakeContext.NAVIGATOR], rect)
		self.assertFalse(provider._windowHidden[FakeContext.NAVIGATOR])
		self.assertTrue(provider._window.updates[-1])

	def test_zero_sized_visible_window_does_not_force_clip_walk_every_tick(self):
		provider = _make_provider()
		target = FakeTarget()
		rect = FakeRect(250, 150, 350, 250)
		winUserStub.getClientRect = lambda hwnd: FakeRect(0, 0, 0, 0)
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: rect
		provider._setItem(FakeContext.NAVIGATOR, rect, target)
		self.assertTrue(provider._windowHidden[FakeContext.NAVIGATOR])
		calls = []
		original = provider._clipRectToViewport
		provider._clipRectToViewport = lambda *a, **k: calls.append(1) or original(*a, **k)
		provider._refreshPositions(clipDue=False)
		self.assertEqual(calls, [])

	def test_polling_skips_clip_walk_when_stationary_and_rechecks_periodically(self):
		provider = _make_provider()
		target = FakeTarget()
		rect = FakeRect(250, 150, 350, 250)
		provider._items[FakeContext.NAVIGATOR] = (
			rect,
			provider._defaultStyle,
			"navigator",
		)
		provider._visibleRects[FakeContext.NAVIGATOR] = rect
		provider._clipRects[FakeContext.NAVIGATOR] = None
		provider._targets[FakeContext.NAVIGATOR] = target
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: rect

		calls = []
		original = provider._clipRectToViewport

		def wrapped(*args, **kwargs):
			calls.append((args, kwargs))
			return original(*args, **kwargs)

		provider._clipRectToViewport = wrapped
		provider._refreshPositions(clipDue=False)
		self.assertEqual(calls, [])

		provider._refreshPositions(clipDue=True)
		self.assertEqual(len(calls), 1)

		moved = FakeRect(260, 160, 360, 260)
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: moved
		provider._refreshPositions(clipDue=False)
		self.assertEqual(len(calls), 2)
		self.assertEqual(provider._items[FakeContext.NAVIGATOR][0], moved)

	def test_suspended_or_curtain_hidden_provider_does_not_update_overlay(self):
		provider = _make_provider()
		provider._setItem(FakeContext.FOCUS, FakeRect(250, 150, 350, 250), FakeTarget())
		self.assertEqual(len(provider._window.updates), 1)
		provider._suspended = True
		provider._setItem(FakeContext.FOCUS, FakeRect(260, 160, 360, 260), FakeTarget())
		self.assertEqual(len(provider._window.updates), 1)
		provider._suspended = False
		provider._curtainHidden = True
		provider._render()
		self.assertEqual(len(provider._window.updates), 1)
		provider._curtainHidden = False
		provider._render()
		self.assertEqual(len(provider._window.updates), 2)

	def test_polling_removes_context_when_rect_disappears(self):
		provider = _make_provider()
		rect = FakeRect(250, 150, 350, 250)
		provider._items[FakeContext.NAVIGATOR] = (rect, provider._defaultStyle, "navigator")
		provider._visibleRects[FakeContext.NAVIGATOR] = rect
		provider._clipRects[FakeContext.NAVIGATOR] = FakeRect(200, 100, 700, 500)
		provider._targets[FakeContext.NAVIGATOR] = FakeTarget()
		nvdaCompatStub.visionUtil.getContextRect = lambda context, obj=None: None
		provider._refreshPositions(clipDue=False)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._items)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._visibleRects)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._clipRects)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._targets)


class CaretSuppressionTests(unittest.TestCase):
	def test_editable_object_detection(self):
		provider = _make_provider()
		self.assertTrue(provider._isEditableObject(FakeTarget(role=FakeRole.EDITABLETEXT)))
		self.assertTrue(provider._isEditableObject(FakeTarget(role=FakeRole.SPINBUTTON)))
		self.assertTrue(provider._isEditableObject(FakeTarget(role=FakeRole.COMBOBOX)))
		self.assertTrue(
			provider._isEditableObject(FakeTarget(role=FakeRole.BUTTON, states=(FakeState.EDITABLE,))),
		)
		self.assertFalse(provider._isEditableObject(FakeTarget(role=FakeRole.BUTTON)))

		class BadObject:
			@property
			def role(self):
				raise RuntimeError("hostile")

		self.assertFalse(provider._isEditableObject(BadObject()))

	def test_suppression_only_for_browse_and_review_inside_editable_focus(self):
		provider = _make_provider()
		inner = FakeRect(10, 10, 20, 20)
		provider._editableFocusRect = lambda: FakeRect(0, 0, 100, 100)
		provider._suppressCaretOutlineInEditableFields = True
		self.assertTrue(
			provider._shouldSuppressCaretOutline(FakeContext.BROWSEMODE, inner, "browse"),
		)
		self.assertTrue(provider._shouldSuppressCaretOutline(FakeContext.REVIEW, inner, "review"))
		self.assertFalse(provider._shouldSuppressCaretOutline(FakeContext.BROWSEMODE, inner, "math"))
		self.assertFalse(provider._shouldSuppressCaretOutline(FakeContext.FOCUS, inner, "focus"))
		self.assertFalse(
			provider._shouldSuppressCaretOutline(
				FakeContext.BROWSEMODE,
				FakeRect(200, 200, 210, 210),
				"browse",
			),
		)
		provider._suppressCaretOutlineInEditableFields = False
		self.assertFalse(
			provider._shouldSuppressCaretOutline(FakeContext.BROWSEMODE, inner, "browse"),
		)


class ReviewMoveContextTests(unittest.TestCase):
	"""post_reviewMove context semantics: explicit review vs caret/mouse-following moves.

	NVDA notifies review-position changes with Context.REVIEW for explicit review moves and
	with Context.CARET / Context.MOUSE when the review cursor follows the caret or mouse.
	Browse-mode caret navigation arrives as Context.CARET; the navigator object then is the
	element at the virtual caret (e.g. a whole heading), so its outline must follow just as
	NVDA's built-in Visual Highlight does.
	"""

	def setUp(self):
		_reset_win_user()
		self.rects = {
			FakeContext.FOCUS: FakeRect(210, 110, 690, 490),
			FakeContext.NAVIGATOR: FakeRect(250, 150, 600, 200),
			FakeContext.BROWSEMODE: FakeRect(250, 150, 270, 200),
			FakeContext.REVIEW: FakeRect(250, 150, 270, 200),
		}
		self.oldGetContextRect = nvdaCompatStub.visionUtil.getContextRect
		nvdaCompatStub.visionUtil.getContextRect = (
			lambda context, obj=None: self.rects.get(context)
		)
		self.addCleanup(
			setattr, nvdaCompatStub.visionUtil, "getContextRect", self.oldGetContextRect
		)
		self.oldInTree = module.api.isObjectInActiveTreeInterceptor
		module.api.isObjectInActiveTreeInterceptor = lambda obj: False
		self.addCleanup(
			setattr, module.api, "isObjectInActiveTreeInterceptor", self.oldInTree
		)

	def _provider(self, *, editableFocus=False, inBrowseMode=False, suppress=True):
		provider = _make_provider()
		provider._suppressCaretOutlineInEditableFields = suppress
		provider._objectForContext = lambda context, obj: FakeTarget()
		provider._isEditableFocus = lambda: editableFocus
		if inBrowseMode:
			module.api.isObjectInActiveTreeInterceptor = lambda obj: True
		return provider

	def test_browse_mode_caret_move_keeps_element_and_caret_outlines(self):
		provider = self._provider(inBrowseMode=True)
		provider.handleBrowseModeMove(FakeTarget())
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.BROWSEMODE, provider._items)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		# The navigator outline covers the whole element (heading), while the browse-mode
		# outline stays on the virtual caret character.
		self.assertEqual(
			provider._items[FakeContext.NAVIGATOR][0], self.rects[FakeContext.NAVIGATOR]
		)
		self.assertEqual(
			provider._items[FakeContext.BROWSEMODE][0], self.rects[FakeContext.BROWSEMODE]
		)
		self.assertNotEqual(
			provider._items[FakeContext.NAVIGATOR][0],
			provider._items[FakeContext.BROWSEMODE][0],
		)
		# The implicit review outline follows too, but its caret rectangle coincides with
		# the browse-mode caret outline so the renderer draws that rectangle only once.
		self.assertIn(FakeContext.REVIEW, provider._items)
		drawnRects = [item[0] for item in provider._window.updates[-1]]
		self.assertEqual(len(drawnRects), 2)
		self.assertIn(self.rects[FakeContext.NAVIGATOR], drawnRects)
		self.assertIn(self.rects[FakeContext.BROWSEMODE], drawnRects)

	def test_browse_mode_document_with_editable_state_is_not_suppressed(self):
		# Some browsers expose their browse-mode document as editable text; inside an
		# active, non-pass-through tree interceptor the implicit review and navigator
		# outlines must stay.
		provider = self._provider(editableFocus=True, inBrowseMode=True)
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertIn(FakeContext.REVIEW, provider._items)

	def test_non_editable_caret_move_updates_review_and_navigator_outlines(self):
		provider = self._provider()
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertIn(FakeContext.REVIEW, provider._items)
		self.assertEqual(
			provider._items[FakeContext.NAVIGATOR][0], self.rects[FakeContext.NAVIGATOR]
		)
		self.assertEqual(
			provider._items[FakeContext.REVIEW][0], self.rects[FakeContext.REVIEW]
		)

	def test_caret_move_in_editable_field_hides_implicit_review_and_navigator(self):
		provider = self._provider(editableFocus=True)
		for context, kind in (
			(FakeContext.REVIEW, "review"),
			(FakeContext.NAVIGATOR, "navigator"),
		):
			provider._items[context] = (
				FakeRect(250, 150, 270, 200),
				provider._defaultStyle,
				kind,
			)
		for context in (FakeContext.CARET, FakeContext.MOUSE):
			provider.handleReviewMove(context)
			self.assertNotIn(FakeContext.REVIEW, provider._items)
			self.assertNotIn(FakeContext.NAVIGATOR, provider._items)

	def test_caret_move_with_suppression_off_updates_review_and_navigator(self):
		provider = self._provider(editableFocus=True, suppress=False)
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.REVIEW, provider._items)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)

	def test_explicit_review_move_updates_review_and_navigator(self):
		provider = self._provider(editableFocus=True)
		provider.handleReviewMove(FakeContext.REVIEW)
		self.assertIn(FakeContext.REVIEW, provider._items)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)


class ContextTargetToggleTests(unittest.TestCase):
	"""Per-target switches: a disabled target is neither queried nor drawn."""

	def setUp(self):
		_reset_win_user()
		self.rects = {
			FakeContext.FOCUS: FakeRect(210, 110, 690, 490),
			FakeContext.NAVIGATOR: FakeRect(250, 150, 600, 200),
			FakeContext.BROWSEMODE: FakeRect(250, 150, 270, 200),
			FakeContext.REVIEW: FakeRect(250, 150, 270, 200),
		}
		self.calls = []
		self.oldGetContextRect = nvdaCompatStub.visionUtil.getContextRect

		def getContextRect(context, obj=None):
			self.calls.append(context)
			return self.rects.get(context)

		nvdaCompatStub.visionUtil.getContextRect = getContextRect
		self.addCleanup(
			setattr, nvdaCompatStub.visionUtil, "getContextRect", self.oldGetContextRect
		)
		self.oldInTree = module.api.isObjectInActiveTreeInterceptor
		module.api.isObjectInActiveTreeInterceptor = lambda obj: False
		self.addCleanup(
			setattr, module.api, "isObjectInActiveTreeInterceptor", self.oldInTree
		)
		self.oldFocus = module.api.getFocusObject
		module.api.getFocusObject = lambda: FakeTarget()
		self.addCleanup(setattr, module.api, "getFocusObject", self.oldFocus)
		self.oldReadValue = module.shared.readValue
		self.addCleanup(setattr, module.shared, "readValue", self.oldReadValue)

	def _provider(self, **disabled):
		provider = _make_provider()
		for name, value in disabled.items():
			provider._contextEnabled[getattr(FakeContext, name)] = value
		return provider

	def test_load_settings_reads_target_switches_with_true_defaults(self):
		provider = _make_provider()
		provider._loadSettings()
		for context in module.CONTEXT_CONFIG_KEYS:
			self.assertTrue(provider._isContextEnabled(context))
		values = {
			("vision", "nvdaVisualToolsHighlighter", "highlightNavigator"): False,
			("vision", "nvdaVisualToolsHighlighter", "highlightBrowseMode"): False,
			("vision", "nvdaVisualToolsHighlighter", "highlightReview"): False,
		}
		module.shared.readValue = lambda path, default=None: values.get(tuple(path), default)
		provider._loadSettings()
		self.assertTrue(provider._isContextEnabled(FakeContext.FOCUS))
		self.assertFalse(provider._isContextEnabled(FakeContext.NAVIGATOR))
		self.assertFalse(provider._isContextEnabled(FakeContext.BROWSEMODE))
		self.assertFalse(provider._isContextEnabled(FakeContext.REVIEW))

	def test_disabled_focus_is_not_queried_and_existing_outline_is_cleared(self):
		provider = self._provider(FOCUS=False)
		provider._items[FakeContext.FOCUS] = (
			self.rects[FakeContext.FOCUS],
			provider._defaultStyle,
			"focus",
		)
		provider.handleFocusChange(FakeTarget())
		self.assertNotIn(FakeContext.FOCUS, provider._items)
		self.assertNotIn(FakeContext.FOCUS, self.calls)

	def test_disabled_navigator_keeps_browse_caret_outline(self):
		module.api.isObjectInActiveTreeInterceptor = lambda obj: True
		provider = self._provider(NAVIGATOR=False)
		provider._suppressCaretOutlineInEditableFields = True
		provider.handleBrowseModeMove(FakeTarget())
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.BROWSEMODE, provider._items)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._items)
		self.assertNotIn(FakeContext.NAVIGATOR, self.calls)
		# Re-enabling the target restores the element outline on the next move.
		provider._contextEnabled[FakeContext.NAVIGATOR] = True
		provider.handleReviewMove(FakeContext.CARET)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertEqual(
			provider._items[FakeContext.NAVIGATOR][0], self.rects[FakeContext.NAVIGATOR]
		)

	def test_disabled_review_keeps_navigator_on_explicit_review_move(self):
		provider = self._provider(REVIEW=False)
		provider.handleReviewMove(FakeContext.REVIEW)
		self.assertNotIn(FakeContext.REVIEW, provider._items)
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertNotIn(FakeContext.REVIEW, self.calls)

	def test_disabled_browse_mode_also_removes_math_outline(self):
		provider = self._provider(BROWSEMODE=False)
		provider.handleBrowseModeMove(FakeTarget())
		self.assertNotIn(FakeContext.BROWSEMODE, provider._items)
		self.assertNotIn(FakeContext.BROWSEMODE, self.calls)
		self.calls.clear()
		provider.handleMathNavigation(FakeRect(250, 150, 600, 200))
		self.assertNotIn(FakeContext.BROWSEMODE, provider._items)
		self.assertIsNone(provider._mathAnchor)
		self.assertNotIn(FakeContext.BROWSEMODE, self.calls)
		# Re-enabled: math navigation is drawn again under the browse-mode target.
		provider._contextEnabled[FakeContext.BROWSEMODE] = True
		provider.handleMathNavigation(FakeRect(250, 150, 600, 200))
		self.assertIn(FakeContext.BROWSEMODE, provider._items)
		self.assertEqual(provider._items[FakeContext.BROWSEMODE][2], "math")
		self.assertEqual(
			provider._items[FakeContext.BROWSEMODE][0], FakeRect(250, 150, 600, 200)
		)

	def test_set_item_refuses_disabled_context(self):
		provider = self._provider(REVIEW=False)
		provider._setItem(
			FakeContext.REVIEW, self.rects[FakeContext.REVIEW], FakeTarget()
		)
		self.assertNotIn(FakeContext.REVIEW, provider._items)

	def test_refresh_settings_clears_disabled_targets_and_restores_reenabled(self):
		provider = _make_provider()
		provider._objectForContext = lambda context, obj: FakeTarget()
		for context in (
			FakeContext.FOCUS,
			FakeContext.NAVIGATOR,
			FakeContext.BROWSEMODE,
			FakeContext.REVIEW,
		):
			provider._setItem(context, self.rects[context], FakeTarget())
			self.assertIn(context, provider._items)
		values = {
			("vision", "nvdaVisualToolsHighlighter", "highlightNavigator"): False,
			("vision", "nvdaVisualToolsHighlighter", "highlightReview"): False,
		}
		module.shared.readValue = lambda path, default=None: values.get(tuple(path), default)
		provider.refreshSettings()
		self.assertIn(FakeContext.FOCUS, provider._items)
		self.assertNotIn(FakeContext.NAVIGATOR, provider._items)
		self.assertIn(FakeContext.BROWSEMODE, provider._items)
		self.assertNotIn(FakeContext.REVIEW, provider._items)
		# Re-enabling both targets queries and draws them again immediately.
		module.shared.readValue = lambda path, default=None: default
		self.calls.clear()
		provider.refreshSettings()
		self.assertIn(FakeContext.NAVIGATOR, provider._items)
		self.assertIn(FakeContext.REVIEW, provider._items)
		self.assertIn(FakeContext.NAVIGATOR, self.calls)
		self.assertIn(FakeContext.REVIEW, self.calls)


class AdaptivePollTests(unittest.TestCase):
	def test_poll_interval_decays_when_idle_and_resets_on_event(self):
		provider = _make_provider()
		provider._idlePollStreak = 0
		self.assertEqual(provider._pollIntervalMs(), module.REFRESH_INTERVAL_MS)
		provider._idlePollStreak = module.IDLE_POLL_DECAY_SHORT
		self.assertEqual(provider._pollIntervalMs(), module.REFRESH_INTERVAL_MS * 2)
		provider._idlePollStreak = module.IDLE_POLL_DECAY_LONG
		self.assertEqual(provider._pollIntervalMs(), module.IDLE_REFRESH_INTERVAL_MS)
		# Any NVDA event resets the poll to full speed.
		provider.handleFocusChange(None)
		self.assertEqual(provider._idlePollStreak, 0)
		self.assertEqual(provider._pollIntervalMs(), module.REFRESH_INTERVAL_MS)

	def test_poll_without_movement_grows_the_idle_streak(self):
		provider = _make_provider()
		provider._windowShown = True
		self.assertEqual(provider._idlePollStreak, 0)
		provider._poll()
		self.assertEqual(provider._idlePollStreak, 1)

	def test_poll_faulted_lease_triggers_coordinator_recovery_once(self):
		provider = _make_provider()
		recovered = []

		class FakeCoordinator:
			def onHighlighterRenderFault(self):
				recovered.append(True)

		module.shared.getCoordinator = lambda: FakeCoordinator()
		try:
			provider._lease = SimpleNamespace(errorType="gdiplus_fault")
			provider._poll()
			self.assertEqual(recovered, [True])
			self.assertTrue(provider._failed)
			self.assertTrue(provider._renderFaultReported)
			# The escalation is one-shot; further polls stay cheap.
			provider._poll()
			self.assertEqual(recovered, [True])
		finally:
			del module.shared.getCoordinator

	def test_show_window_only_sets_flag_when_window_accepts(self):
		class RejectingWindow:
			def show(self):
				return False

		provider = _make_provider()
		provider._window = RejectingWindow()
		provider._windowShown = False
		provider._showWindow()
		self.assertFalse(provider._windowShown)


class StartupSourceTests(unittest.TestCase):
	def test_startup_does_not_block_on_event_wait(self):
		source = (
			ROOT / "addon/visionEnhancementProviders/nvdaVisualToolsHighlighter.py"
		).read_text(encoding="utf-8")
		self.assertNotIn("self._ready.wait(", source)
		self.assertNotIn("thread.join(", source)
		self.assertNotIn("_gdiPlusTokenOwner", source)
		self.assertNotIn("gdiPlusTerminate", source)
		self.assertIn("isShutdownComplete", source)

	def test_shutdown_completion_follows_render_lease_release(self):
		provider = object.__new__(module.VisionEnhancementProvider)
		provider._window = None
		provider._lease = None
		provider._threadDone = False
		provider._failed = False
		provider._terminated = False
		provider._windowShown = False
		provider._pollTimer = None
		provider._mathAnchor = None
		provider._lastFocusObject = None
		provider._resolvedFocusHwnd = None
		provider._resolvedFocusObject = None
		provider._items = {}
		provider._visibleRects = {}
		provider._clipRects = {}
		provider._windowHidden = {}
		provider._targets = {}

		class FakeLease:
			def __init__(self):
				self.released = 0
				self.isReleased = False

			def hide(self):
				pass

			def release(self):
				self.released += 1
				self.isReleased = True

		lease = FakeLease()
		provider._lease = lease
		provider._window = lease
		self.assertFalse(provider.isShutdownComplete)
		provider.terminate()
		self.assertEqual(lease.released, 1)
		self.assertTrue(provider.isShutdownComplete)
		# A second terminate is harmless and does not release the lease twice.
		provider.terminate()
		self.assertEqual(lease.released, 1)

	def test_render_lease_error_is_reported_as_startup_failure(self):
		provider = object.__new__(module.VisionEnhancementProvider)
		provider._failed = False
		provider._lease = SimpleNamespace(errorType="window_create_failed")
		self.assertTrue(provider.startupFailed)


if __name__ == "__main__":
	unittest.main()
