# SPDX-License-Identifier: GPL-2.0-or-later
# NVDA Visual Tools add-on.
# Full-screen magnifier implementation on public Windows/NVDA APIs (no `_magnifier` fork).

import addonHandler

addonHandler.initTranslation()

import globalCommands  # noqa: E402
import globalPluginHandler  # noqa: E402
import gui.settingsDialogs as settingsDialogs  # noqa: E402
import ui  # noqa: E402
import wx  # noqa: E402
from logHandler import log  # noqa: E402
from scriptHandler import script  # noqa: E402

from . import settingsPanels, shared  # noqa: E402
from .coordinator import Coordinator  # noqa: E402

#: Maps an add-on action to the built-in global-command script used when the add-on magnifier is off.
DELEGATED_SCRIPTS = {
	"toggle": "toggleMagnifier",
	"zoomIn": "zoomIn",
	"zoomOut": "zoomOut",
	"filter": "cycleFilters",
	"panLeft": "panLeft",
	"panRight": "panRight",
	"panUp": "panUp",
	"panDown": "panDown",
	"panToLeftEdge": "panToLeftEdge",
	"panToRightEdge": "panToRightEdge",
	"panToTopEdge": "panToTopEdge",
	"panToBottomEdge": "panToBottomEdge",
	"overview": "showEntireScreenOverview",
	"followMouse": "toggleFollowMouse",
	"followFocus": "toggleFollowSystemFocus",
	"followReview": "toggleFollowReview",
	"followNavigator": "toggleFollowNavigatorObject",
}


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = shared.SCRCAT_VISUAL_TOOLS

	def __init__(self):
		super().__init__()
		self.coordinator = Coordinator()
		shared.setCoordinator(self.coordinator)
		self._panelRegistered = False
		self._initFailed = False
		self._terminated = False
		try:
			self.coordinator.onPluginInit()
		except Exception:
			self._initFailed = True
			log.error("Visual Tools: coordinator init failed", exc_info=True)
		# The Magnification API/GUI is safe only after the core event loop starts.
		wx.CallAfter(self._postStartup)
		try:
			if settingsPanels.VisualToolsSettingsPanel not in settingsDialogs.NVDASettingsDialog.categoryClasses:
				settingsDialogs.NVDASettingsDialog.categoryClasses.append(
					settingsPanels.VisualToolsSettingsPanel,
				)
			self._panelRegistered = True
		except Exception:
			log.debugWarning("Visual Tools: could not register the settings category", exc_info=True)

	def _postStartup(self):
		if self._terminated:
			return
		if self._initFailed:
			log.warning("Visual Tools: skipping post-startup because coordinator init failed")
			return
		try:
			self.coordinator.postStartup()
		except Exception:
			log.error("Visual Tools: post-startup failed", exc_info=True)

	def terminate(self):
		self._terminated = True
		try:
			if self._panelRegistered:
				try:
					settingsDialogs.NVDASettingsDialog.categoryClasses.remove(
						settingsPanels.VisualToolsSettingsPanel,
					)
				except ValueError:
					log.debugWarning("Visual Tools: settings category was already unregistered")
				self._panelRegistered = False
			self.coordinator.onPluginTerminate()
		finally:
			super().terminate()

	# --- reading routing/events ------------------------------------------------------------

	def _readingAction(self, methodName, *args, **kwargs):
		controller = getattr(self.coordinator, "reading", None)
		if controller is None:
			log.warning("Visual Tools: reading command %s ignored: controller unavailable", methodName)
			# Translators: Announced when a reading command is called without a controller.
			ui.message(_("Reading is not available."))
			return None
		try:
			method = getattr(controller, methodName, None)
			if not callable(method):
				log.warning("Visual Tools: reading command %s is not available", methodName)
				ui.message(_("This reading command is not available."))
				return None
			result = method(*args, **kwargs)
			try:
				state = controller.diagnostics()
				log.info(
					"Visual Tools: reading command %s result=%s mode=%s state=%s error=%s paused=%s speech=%s",
					methodName,
					result,
					state.get("mode"),
					state.get("state"),
					state.get("errorId"),
					state.get("pausedReason"),
					state.get("speechReason"),
				)
			except Exception:
				log.info("Visual Tools: reading command %s result=%s", methodName, result)
			return result
		except Exception:
			log.error("Visual Tools: reading command failed", exc_info=True)
			ui.message(_("This reading command is not available."))
			return None

	def _forwardReadingEvent(self, methodName, *args):
		controller = getattr(self.coordinator, "reading", None)
		if controller is None or not controller.isActive:
			return
		try:
			method = getattr(controller, methodName, None)
			if callable(method):
				method(*args)
		except Exception:
			log.debugWarning("Visual Tools: reading source event failed", exc_info=True)

	def _notifyTrackingSource(self, source):
		"""Forward an NVDA object event to the magnifier for event-driven tracking."""
		try:
			if self.coordinator is not None:
				self.coordinator.onTrackingEvent(source)
		except Exception:
			log.debugWarning("Visual Tools: magnifier tracking event failed", exc_info=True)

	def event_foreground(self, obj, nextHandler):
		try:
			self._forwardReadingEvent("on_foreground_change", obj)
			self._notifyTrackingSource("focus")
		finally:
			nextHandler()

	def event_gainFocus(self, obj, nextHandler):
		try:
			self._forwardReadingEvent("on_focus_change", obj)
			self._notifyTrackingSource("focus")
		finally:
			nextHandler()

	def event_caret(self, obj, nextHandler):
		try:
			self._forwardReadingEvent("on_caret_event", obj)
			self._notifyTrackingSource("focus")
		finally:
			nextHandler()

	def event_documentLoadComplete(self, obj, nextHandler):
		try:
			self._forwardReadingEvent("on_document_reload", obj)
		finally:
			nextHandler()

	# --- routing ---------------------------------------------------------------------------

	def _route(self, action, gesture):
		if self.coordinator.magnifier.isActive:
			if action == "toggle":
				try:
					self.coordinator.setMagnifierEnabled(False)
				except Exception:
					log.error("Visual Tools: magnifier toggle failed", exc_info=True)
					ui.message(_("This magnifier command is not available."))
			else:
				self._handleActive(action)
		else:
			self._delegate(action, gesture)

	def _handleActive(self, action):
		try:
			self._handleActiveUnsafe(action)
		except Exception:
			log.error("Visual Tools: magnifier command failed", exc_info=True)
			# Translators: Announced when a magnifier command fails unexpectedly.
			ui.message(_("This magnifier command is not available."))

	def _handleActiveUnsafe(self, action):
		magnifier = self.coordinator.magnifier
		if action == "zoomIn":
			magnifier.zoomIn()
		elif action == "zoomOut":
			magnifier.zoomOut()
		elif action == "filter":
			magnifier.cycleFilter()
		elif action == "panLeft":
			magnifier.pan(-self.coordinator.settings.panStepPercent, 0)
		elif action == "panRight":
			magnifier.pan(self.coordinator.settings.panStepPercent, 0)
		elif action == "panUp":
			magnifier.pan(0, -self.coordinator.settings.panStepPercent)
		elif action == "panDown":
			magnifier.pan(0, self.coordinator.settings.panStepPercent)
		elif action == "panToLeftEdge":
			magnifier.panToEdge("left")
		elif action == "panToRightEdge":
			magnifier.panToEdge("right")
		elif action == "panToTopEdge":
			magnifier.panToEdge("top")
		elif action == "panToBottomEdge":
			magnifier.panToEdge("bottom")
		elif action == "overview":
			magnifier.toggleOverview()
		elif action == "followMouse":
			magnifier.toggleFollow("followMouse", _("mouse"))
		elif action == "followFocus":
			magnifier.toggleFollow("followFocus", _("system focus"))
		elif action == "followReview":
			magnifier.toggleFollow("followReview", _("review cursor"))
		elif action == "followNavigator":
			magnifier.toggleFollow("followNavigator", _("navigator object"))
		elif action == "viewCycle":
			# Translators: Announced when the user requests another magnifier view while the add-on magnifier is active.
			ui.message(
				_(
					"Visual Tools supports the full-screen view only; "
					"disable the Visual Tools magnifier to use other built-in views.",
				),
			)
		else:
			# Translators: Announced for an unavailable magnifier command.
			ui.message(_("This magnifier command is not available."))

	def _delegate(self, action, gesture):
		scriptName = DELEGATED_SCRIPTS.get(action)
		if not scriptName:
			# Translators: Announced when a built-in magnifier command has no equivalent.
			ui.message(_("This magnifier command is not available."))
			return
		function = getattr(globalCommands.commands, "script_%s" % scriptName, None)
		if function is None:
			ui.message(_("This magnifier command is not available."))
			return
		try:
			function(gesture)
		except Exception:
			log.error("Visual Tools: delegated built-in magnifier command failed", exc_info=True)
			ui.message(_("This magnifier command is not available."))

	# --- scripts ---------------------------------------------------------------------------

	@script(
		description=_("Toggles the Visual Tools magnifier"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+w",
	)
	def script_toggleMagnifier(self, gesture):
		self._route("toggle", gesture)

	@script(
		description=_("Increases the magnifier zoom level"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+=",
	)
	def script_zoomIn(self, gesture):
		self._route("zoomIn", gesture)

	@script(
		description=_("Decreases the magnifier zoom level"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+-",
	)
	def script_zoomOut(self, gesture):
		self._route("zoomOut", gesture)

	@script(
		description=_("Cycles the magnifier color filter"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+i",
	)
	def script_cycleFilters(self, gesture):
		self._route("filter", gesture)

	@script(
		description=_("Pans the magnified view left"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+alt+leftArrow",
	)
	def script_panLeft(self, gesture):
		self._route("panLeft", gesture)

	@script(
		description=_("Pans the magnified view right"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+alt+rightArrow",
	)
	def script_panRight(self, gesture):
		self._route("panRight", gesture)

	@script(
		description=_("Pans the magnified view up"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+alt+upArrow",
	)
	def script_panUp(self, gesture):
		self._route("panUp", gesture)

	@script(
		description=_("Pans the magnified view down"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+alt+downArrow",
	)
	def script_panDown(self, gesture):
		self._route("panDown", gesture)

	@script(
		description=_("Pans the magnified view to the left edge"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+alt+leftArrow",
	)
	def script_panToLeftEdge(self, gesture):
		self._route("panToLeftEdge", gesture)

	@script(
		description=_("Pans the magnified view to the right edge"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+alt+rightArrow",
	)
	def script_panToRightEdge(self, gesture):
		self._route("panToRightEdge", gesture)

	@script(
		description=_("Pans the magnified view to the top edge"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+alt+upArrow",
	)
	def script_panToTopEdge(self, gesture):
		self._route("panToTopEdge", gesture)

	@script(
		description=_("Pans the magnified view to the bottom edge"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+alt+downArrow",
	)
	def script_panToBottomEdge(self, gesture):
		self._route("panToBottomEdge", gesture)

	@script(
		description=_("Temporarily shows an overview of the entire screen"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+l",
	)
	def script_showEntireScreenOverview(self, gesture):
		self._route("overview", gesture)

	@script(
		description=_("Toggles magnifier mouse tracking"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_toggleFollowMouse(self, gesture):
		self._route("followMouse", gesture)

	@script(
		description=_("Toggles magnifier system focus tracking"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_toggleFollowFocus(self, gesture):
		self._route("followFocus", gesture)

	@script(
		description=_("Toggles magnifier review cursor tracking"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_toggleFollowReview(self, gesture):
		self._route("followReview", gesture)

	@script(
		description=_("Toggles magnifier navigator object tracking"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_toggleFollowNavigator(self, gesture):
		self._route("followNavigator", gesture)

	@script(
		description=_("Cycles the magnifier view (full-screen only in this version)"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_cycleMagnifierView(self, gesture):
		self._route("viewCycle", gesture)

	@script(
		description=_("Starts or stops Read from Here"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+control+shift+h",
	)
	def script_toggleReadingInPlace(self, gesture):
		self._readingAction("toggle_in_place")

	@script(
		description=_("Starts or stops Ticker"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+control+shift+b",
	)
	def script_toggleReadingTicker(self, gesture):
		self._readingAction("toggle_ticker")

	@script(
		description=_("Starts or stops Document Reader"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+control+shift+v",
	)
	def script_toggleReadingDocumentReader(self, gesture):
		self._readingAction("toggle_reader")

	@script(
		description=_("Pauses or resumes reading"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+control+shift+enter",
	)
	def script_toggleReadingPause(self, gesture):
		self._readingAction("toggle_pause")

	@script(
		description=_("Stops reading"),
		category=shared.SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+control+shift+x",
	)
	def script_stopReading(self, gesture):
		self._readingAction("stop", "user")

	@script(
		description=_("Moves to the next reading sentence"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_nextReadingSentence(self, gesture):
		self._readingAction("next_sentence")

	@script(
		description=_("Moves to the previous reading sentence"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_previousReadingSentence(self, gesture):
		self._readingAction("previous_sentence")

	@script(
		description=_("Moves to the next reading paragraph"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_nextReadingParagraph(self, gesture):
		self._readingAction("next_paragraph")

	@script(
		description=_("Moves to the previous reading paragraph"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_previousReadingParagraph(self, gesture):
		self._readingAction("previous_paragraph")

	@script(
		description=_("Increases the reading speech rate"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_increaseReadingRate(self, gesture):
		self._readingAction("change_rate", 10)

	@script(
		description=_("Decreases the reading speech rate"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_decreaseReadingRate(self, gesture):
		self._readingAction("change_rate", -10)

	@script(
		description=_("Follows the reading position with the magnifier"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_followReadingPosition(self, gesture):
		self._readingAction("follow_reading_position")

	@script(
		description=_("Returns to the current reading position in the source"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_returnToReadingPosition(self, gesture):
		self._readingAction("return_to_source")

	@script(
		description=_("Continue after snapshot"),
		category=shared.SCRCAT_VISUAL_TOOLS,
	)
	def script_continueReadingAfterSnapshot(self, gesture):
		self._readingAction("continue_after_snapshot")
