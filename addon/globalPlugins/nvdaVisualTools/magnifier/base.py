# SPDX-License-Identifier: GPL-2.0-or-later
"""Full-screen magnifier controller (public APIs only)."""

import time

import addonHandler

addonHandler.initTranslation()

import ui  # noqa: E402
import wx  # noqa: E402
from logHandler import log  # noqa: E402

from .. import nvdaCompat
from . import geometry
from .config import MagnifierSettings
from .errorHandling import MagnifierStartError, RateLimitedLogger
from .filterHandler import filterChangeAllowed, nextFilter
from .focusManager import FocusManager
from .fullscreen import MagApi
from .spotlight import OverviewManager

winUser = nvdaCompat.winUser

_MAX_CONSECUTIVE_ERRORS = 5

#: Deferred settings-save debounce: rapid zoom/filter/toggle keystrokes coalesce into one write.
SAVE_DEBOUNCE_MS = 500

#: Minimum spacing between automatic retries of a color filter that failed to apply.
FILTER_RETRY_SECONDS = 2.0

#: How often a running magnifier re-scans for Windows Magnifier. A magnifier started after
#: ours would fight over the shared full-screen transform; early detection stops ours safely.
CONFLICT_RESCAN_SECONDS = 5.0


class MagnifierController:
	def __init__(self, settings=None, onUnexpectedStop=None, onCurtainCleared=None):
		self.settings = settings or MagnifierSettings()
		self._onUnexpectedStop = onUnexpectedStop
		self._onCurtainCleared = onCurtainCleared
		self._api = MagApi()
		self._tracker = FocusManager(self.settings)
		# Scroll-drift detection needs to know which screen area is currently magnified.
		self._tracker.setViewportProvider(self._trackingViewport)
		self._overview = OverviewManager(self.settings, self._setOverviewZoom, self._announce)
		self._active = False
		self._paused = False
		self._shutdown = False
		self._timer = None
		self._curtainCheckTimer = None
		self._curtainStopped = False
		self._errors = 0
		self._manualSource = None
		self._lastTracked = None
		self._lastAppliedSource = None
		self._overviewZoom = None
		self._lastFilterChange = None
		self._log = RateLimitedLogger()
		self._readingTarget = None
		self._readingLeaseActive = False
		self._readingOverrideSuspended = False
		self._saveTimer = None
		self._resetIncomplete = False
		self._offPrimaryAnnounced = False
		self._filterApplied = None
		self._filterRetryAt = 0.0
		self._lastConflictScan = 0.0

	def markTrackingSourceChanged(self, source):
		"""Event hook: an NVDA event indicates a tracking source may have moved.

		Used for event-driven tracking so expensive textInfo queries do not run on every
		timer tick; see FocusManager.markSourceChanged.
		"""
		if not self._active:
			return
		self._tracker.markSourceChanged(source)

	def _trackingViewport(self):
		"""Return the currently magnified source rectangle (left, top, width, height) or None.

		Installed as the FocusManager viewport provider so scroll-drift detection can tell
		whether an event-less movement (for example the focused item of a wheel-scrolled
		list) stayed inside the magnified view. None before the first transform: drift is
		then followed rather than absorbed (the pre-existing behavior).
		"""
		return self._lastAppliedSource

	@property
	def isActive(self):
		return self._active

	@property
	def displaySize(self):
		return self._api.displaySize

	def detectsWindowsMagnifier(self):
		return self._api.detectsWindowsMagnifier()

	def conflictStatus(self):
		try:
			if self._api.detectsWindowsMagnifier():
				return "window"
		except Exception:
			log.debugWarning("Visual Tools: conflict check failed", exc_info=True)
			return "unknown"
		return "none"

	def refreshDisplay(self):
		self._api.refreshDisplay()
		if self._active and not self._paused:
			self._applyTransform()

	def _touchOverview(self):
		if self._overview.active:
			self._overview.resetIdle()

	def _announce(self, message):
		try:
			ui.message(message)
		except Exception:
			log.debugWarning("Visual Tools: could not announce magnifier message", exc_info=True)

	# --- reading-follow lease -----------------------------------------------------------------

	def beginReadingSession(self):
		self._readingTarget = None
		self._readingLeaseActive = False
		self._readingOverrideSuspended = False
		if self._active and not self._paused:
			try:
				self._applyTransform()
			except Exception:
				log.debugWarning("Visual Tools: reading magnifier session start failed", exc_info=True)

	def _readingDisplaySize(self):
		try:
			method = getattr(self._api, "primaryDisplaySize", None)
			if callable(method):
				width, height = method()
				if width > 0 and height > 0:
					return width, height
		except Exception:
			log.debug("Visual Tools: primary display size probe failed", exc_info=True)
		try:
			return self._api.displaySize
		except Exception:
			log.debugWarning("Visual Tools: display size unavailable", exc_info=True)
			return 0, 0

	def setReadingTarget(self, target):
		if target is None:
			return self.clearReadingTarget()
		try:
			centerX = float(target.left) + float(target.width) / 2.0
			centerY = float(target.top) + float(target.height) / 2.0
		except Exception:
			try:
				centerX, centerY = float(target[0]), float(target[1])
			except Exception:
				return False
		displayWidth, displayHeight = self._readingDisplaySize()
		if not (0 <= centerX < displayWidth and 0 <= centerY < displayHeight):
			self._readingTarget = None
			self._readingLeaseActive = False
			return False
		self._readingTarget = (centerX, centerY)
		self._readingLeaseActive = True
		if (
			self._active
			and not self._paused
			and not self._overview.active
			and not self._readingOverrideSuspended
		):
			try:
				self._applyTransform()
			except Exception:
				log.debugWarning("Visual Tools: reading magnifier target update failed", exc_info=True)
		return True

	def clearReadingTarget(self, resetLatch=False):
		self._readingTarget = None
		self._readingLeaseActive = False
		if resetLatch:
			self._readingOverrideSuspended = False
			self._manualSource = None
		if self._active and not self._paused and not self._overview.active:
			try:
				self._applyTransform()
			except Exception:
				log.debugWarning("Visual Tools: reading magnifier release failed", exc_info=True)

	def followReadingPosition(self):
		self._readingOverrideSuspended = False
		self._manualSource = None
		try:
			if self._overview.active:
				self._overview.cancel()
		except Exception:
			log.debugWarning("Visual Tools: could not cancel the overview for reading follow", exc_info=True)
		if self._active and not self._paused:
			try:
				self._applyTransform()
			except Exception:
				log.debugWarning("Visual Tools: reading magnifier follow failed", exc_info=True)
		return True

	def _clearLastError(self):
		try:
			if not getattr(self.settings, "lastError", ""):
				return
			self.settings.lastError = ""
			save = getattr(self.settings, "save", None)
			if save is not None:
				save()
		except Exception:
			log.debugWarning("Visual Tools: could not clear magnifier last error", exc_info=True)

	def _notifyUnexpectedStop(self):
		callback = self._onUnexpectedStop
		if callback is None:
			return
		try:
			callback()
		except Exception:
			log.debugWarning("Visual Tools: unexpected-stop notification failed", exc_info=True)

	def _notifyCurtainCleared(self):
		callback = self._onCurtainCleared
		if callback is None:
			return
		try:
			callback()
		except Exception:
			log.debugWarning("Visual Tools: curtain-cleared notification failed", exc_info=True)

	def _setOverviewZoom(self, zoom):
		self._overviewZoom = None if zoom >= self.settings.zoomLevel else zoom
		if self._active:
			try:
				self._applyTransform()
			except Exception:
				# The regular timer retries and applies the normal consecutive-error policy; an
				# overview restore failure must not leave the overview or timer state stuck.
				log.debugWarning("Visual Tools: overview zoom update failed", exc_info=True)

	def start(self):
		if self._active:
			return
		log.info(
			"Visual Tools: start requested (curtain=%s)",
			nvdaCompat.screenCurtainEnabled(),
		)
		if nvdaCompat.screenCurtainEnabled():
			raise MagnifierStartError(
				# Translators: The magnifier cannot start while the screen curtain is active.
				_("Cannot start the magnifier while the screen curtain is active."),
			)
		if self._api.detectsWindowsMagnifier():
			raise MagnifierStartError(
				# Translators: Another magnifier (Windows Magnifier) is running.
				_("Cannot start the magnifier. Another magnifier application may already be running."),
			)
		if self._curtainStopped:
			# Screen Curtain disabled and tore down the shared magnification session.
			if self._api.releasePreservedInitialization() is False:
				raise MagnifierStartError(
					# Translators: The magnifier could not start.
					_("The magnifier could not start."),
				)
		self._cancelCurtainCheck()
		self._curtainStopped = False
		self._api.initialize()
		self._active = True
		self._paused = False
		self._overview.cancel()
		self._overviewZoom = None
		self._errors = 0
		self._manualSource = None
		self._lastTracked = None
		self._lastAppliedSource = None
		self._tracker.reset()
		self._resetIncomplete = False
		self._offPrimaryAnnounced = False
		self._lastConflictScan = 0.0
		self._lastFilterChange = time.monotonic()
		try:
			self._applyFilter()
			self._applyTransform()
		except Exception as error:
			self._active = False
			if not self._api.reset():
				log.error("Visual Tools: magnifier reset failed during a failed start")
			raise MagnifierStartError(
				# Translators: The magnifier could not apply its initial view.
				_("The magnifier could not start."),
			) from error
		self._schedule()
		self._clearLastError()
		log.info(
			"Visual Tools magnifier started: zoom=%s mode=%s filter=%s",
			self.settings.zoomLevel,
			self.settings.trackingMode,
			self.settings.colorFilter,
		)

	def stop(self, persist=True, releaseApi=True):
		if not self._active:
			return
		self._stopTimer()
		self._cancelCurtainCheck()
		# Cancel silently: Screen Curtain may already own the shared magnification state, and a
		# magnifier stop must not touch the API or announce "Back to normal view".
		self._overview.cancel()
		self._overviewZoom = None
		self._active = False
		self._paused = False
		self._readingTarget = None
		self._readingLeaseActive = False
		self._readingOverrideSuspended = False
		self._curtainStopped = False
		resetComplete = True
		if releaseApi:
			if nvdaCompat.screenCurtainEnabled():
				# Screen Curtain shares the full-screen magnification state. Never reset
				# the transform/color effect or call MagUninitialize while it is active;
				# release our preserved initialization after the curtain clears.
				self._curtainStopped = True
				self._scheduleCurtainCheck()
			else:
				resetComplete = self._api.reset()
		self._tracker.reset()
		if persist:
			self._cancelPendingSave()
			self.settings.enabled = False
			try:
				# Keep a reset-failure reason visible instead of clearing it with the stop.
				if getattr(self.settings, "lastError", "") and resetComplete:
					self.settings.lastError = ""
			except Exception:
				log.debugWarning("Visual Tools: could not clear magnifier last error", exc_info=True)
			self.settings.save()
		if not resetComplete:
			self._handleResetIncomplete()
		log.info(
			"Visual Tools magnifier stopped (persist=%s resetComplete=%s)",
			persist,
			resetComplete,
		)

	def _handleResetIncomplete(self):
		"""Escalate a failed neutral reset: the screen may stay magnified or input remapped.

		Without this, a failed reset leaves the user with a system-wide zoomed view (and
		possibly a still-active input transform redirect) after the magnifier logically
		stopped, with no announcement, persisted reason, or retry. The next start() retries
		the neutral reset after re-initializing the API.
		"""
		if self._resetIncomplete:
			return
		self._resetIncomplete = True
		# Translators: The magnifier stopped, but the normal view could not be fully restored.
		message = _(
			"The magnifier stopped, but the normal view could not be fully restored. "
			"If the screen stays magnified, restart NVDA."
		)
		try:
			# Persist only a static translated message, never raw exception text.
			self.settings.lastError = message
			save = getattr(self.settings, "save", None)
			if save is not None:
				save()
		except Exception:
			log.debugWarning("Visual Tools: could not persist magnifier reset failure", exc_info=True)
		self._announce(message)

	def shutdown(self):
		"""Permanently stop for plugin termination without changing settings or auto-restarting.

		If Screen Curtain owns the shared Magnification API state, leave it untouched and keep a
		lightweight timer that only balances our preserved initialization after the curtain
		clears. Unlike the normal curtain recovery path, the timer must never restart the
		magnifier on a terminated/unloaded plugin.
		"""
		wasActive = self._active
		self._shutdown = True
		self._stopTimer()
		self._overview.cancel()
		self._overviewZoom = None
		self._active = False
		self._paused = False
		self._readingTarget = None
		self._readingLeaseActive = False
		self._readingOverrideSuspended = False
		self._tracker.reset()
		if nvdaCompat.screenCurtainEnabled():
			self._curtainStopped = bool(getattr(self._api, "initialized", True))
			if self._curtainStopped:
				self._scheduleCurtainCheck()
			else:
				self._cancelCurtainCheck()
		else:
			self._cancelCurtainCheck()
			if self._curtainStopped:
				self._api.releasePreservedInitialization()
			elif wasActive or getattr(self._api, "initialized", False):
				if not self._api.reset():
					# Announce even during shutdown: a stuck zoomed screen is the one failure
					# the user must know about before restarting NVDA.
					self._handleResetIncomplete()
			self._curtainStopped = False
		self._flushPendingSave()
		log.info("Visual Tools magnifier shut down")

	def _stopTimer(self):
		if self._timer is not None:
			try:
				self._timer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop magnifier timer", exc_info=True)
			self._timer = None

	def _cancelCurtainCheck(self):
		if self._curtainCheckTimer is not None:
			try:
				self._curtainCheckTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop curtain check timer", exc_info=True)
			self._curtainCheckTimer = None

	def _scheduleCurtainCheck(self):
		self._cancelCurtainCheck()
		try:
			self._curtainCheckTimer = wx.CallLater(500, self._checkCurtain)
		except Exception:
			self._curtainCheckTimer = None

	def _checkCurtain(self):
		self._curtainCheckTimer = None
		if not self._curtainStopped:
			return
		if nvdaCompat.screenCurtainEnabled():
			self._scheduleCurtainCheck()
			return
		# Screen Curtain's disable path called MagUninitialize on the shared session.
		# Release our outstanding initialization before starting a fresh session.
		if self._api.releasePreservedInitialization() is False:
			self._scheduleCurtainCheck()
			return
		self._curtainStopped = False
		self._notifyCurtainCleared()
		if self._shutdown or not self.settings.enabled:
			return
		try:
			self.start()
		except Exception as error:
			log.debugWarning("Visual Tools: could not restore the magnifier after the curtain", exc_info=True)
			# Translators: The magnifier could not start.
			message = getattr(error, "message", None) or _("The magnifier could not start.")
			try:
				self.settings.lastError = message
				save = getattr(self.settings, "save", None)
				if save is not None:
					save()
			except Exception:
				log.debugWarning("Visual Tools: could not persist curtain restart failure", exc_info=True)
			self._notifyUnexpectedStop()
			self._announce(message)

	def _schedule(self):
		if not self._active or self._paused:
			return
		self._stopTimer()
		try:
			self._timer = wx.CallLater(max(10, self.settings.updateIntervalMs), self._onTimer)
		except Exception:
			self._log.log("timer", "could not schedule magnifier timer", exc_info=True)
			try:
				# One slow retry: a transient scheduling failure must not leave a visually
				# active magnifier with permanently frozen tracking (nothing else re-arms it).
				self._timer = wx.CallLater(1000, self._onTimer)
			except Exception:
				self._log.log(
					"timer",
					"magnifier timer unavailable; stopping the magnifier",
					level="error",
					exc_info=True,
				)
				self.stop(persist=False)
				# Translators: The magnifier stopped because its update timer failed.
				message = _("The magnifier stopped because its update timer failed.")
				self.settings.lastError = message
				try:
					self.settings.save()
				except Exception:
					log.debugWarning("Visual Tools: could not persist timer failure", exc_info=True)
				self._notifyUnexpectedStop()
				self._announce(message)

	def _onTimer(self):
		if not self._active or self._paused:
			return
		if nvdaCompat.screenCurtainEnabled():
			if not self._curtainStopped:
				self._log.log(
					"curtain",
					"screen curtain became active; stopping magnifier",
					level="debug",
				)
				self._curtainStopped = True
				# Leave the shared Magnification API untouched; Screen Curtain now owns it.
				self.stop(persist=False, releaseApi=False)
				self._curtainStopped = True
				self._scheduleCurtainCheck()
			return
		if self._checkRuntimeConflict():
			return
		try:
			self._retryFilterIfNeeded()
			self._applyTransform()
			self._errors = 0
		except Exception:
			self._errors += 1
			self._log.log("transform", "Visual Tools magnifier update failed", exc_info=True)
			if self._errors >= _MAX_CONSECUTIVE_ERRORS:
				self.stop(persist=False)
				# Translators: The magnifier stopped after repeated errors.
				message = _("The magnifier stopped because of repeated errors.")
				# Persist only a static translated message, never raw exception text that
				# could contain application content or paths.
				self.settings.lastError = message
				self.settings.save()
				self._notifyUnexpectedStop()
				self._announce(message)
				return
		self._schedule()

	def _checkRuntimeConflict(self):
		"""Stop safely when Windows Magnifier appears while this magnifier is running.

		Conflict detection normally runs only at start; a Windows Magnifier started
		afterwards would fight over the process-global full-screen transform with no
		diagnostic. The cheap window scan piggybacks on the existing timer. Returns True
		when the magnifier was stopped.
		"""
		now = time.monotonic()
		if now - self._lastConflictScan < CONFLICT_RESCAN_SECONDS:
			return False
		self._lastConflictScan = now
		if not self._api.detectsWindowsMagnifier():
			return False
		log.warning("Visual Tools: Windows Magnifier detected while running; stopping the add-on magnifier")
		self.stop(persist=False)
		# Translators: The magnifier stopped because Windows Magnifier was started.
		message = _("The magnifier stopped because Windows Magnifier was started.")
		# Persist only a static translated message, never raw exception text.
		self.settings.lastError = message
		try:
			self.settings.save()
		except Exception:
			log.debugWarning("Visual Tools: could not persist the conflict stop reason", exc_info=True)
		self._notifyUnexpectedStop()
		self._announce(message)
		return True

	def _retryFilterIfNeeded(self):
		"""Retry a color filter whose application failed earlier (for example transiently).

		A filter fault at start currently leaves the effect unapplied until the next user
		action; a bounded automatic retry on the timer keeps the visual state converging
		without hammering the API.
		"""
		if self._filterApplied == self.settings.colorFilter:
			return
		now = time.monotonic()
		if now < self._filterRetryAt:
			return
		self._filterRetryAt = now + FILTER_RETRY_SECONDS
		self._applyFilter()

	def _applyFilter(self):
		# Screen Curtain owns the shared full-screen color effect while it is active.
		if nvdaCompat.screenCurtainEnabled():
			return
		try:
			if self._api.setColorEffect(self.settings.colorFilter):
				self._filterApplied = self.settings.colorFilter
				self._filterRetryAt = 0.0
		except Exception:
			self._log.log("filter", "could not apply color filter", exc_info=True)

	def _applyTransform(self):
		if not self._active:
			return
		# Never race Screen Curtain for the shared Windows Magnification API state.
		if nvdaCompat.screenCurtainEnabled():
			return
		displayWidth, displayHeight = self._api.displaySize
		zoom = self._overviewZoom if self._overviewZoom is not None else self.settings.zoomLevel
		if self._overview.active:
			self._api.setTransform(100, 0, 0, displayWidth, displayHeight)
			self._lastAppliedSource = (0, 0, displayWidth, displayHeight)
			return
		if (
			self._readingLeaseActive
			and self._readingTarget is not None
			and not self._readingOverrideSuspended
		):
			centerX, centerY = self._readingTarget
			left, top, width, height = geometry.centerSourceRect(
				centerX,
				centerY,
				displayWidth,
				displayHeight,
				zoom,
			)
			self._api.setTransform(zoom, left, top, width, height)
			self._lastAppliedSource = (left, top, width, height)
			return

		point = self._tracker.getCurrentPoint()
		driftFollow = self._tracker.takeDriftFollow()
		if point != self._lastTracked:
			self._lastTracked = point
			self._manualSource = None
		if driftFollow and self._lastAppliedSource is not None:
			# Scroll drift that left the magnified view: pan just enough to keep the drifted
			# position visible instead of re-centering (which would jump by half the view).
			self._manualSource = geometry.includeSourceRect(
				point.x,
				point.y,
				*self._lastAppliedSource,
				displayWidth,
				displayHeight,
			)

		if self._manualSource is not None:
			left, top, width, height = self._manualSource
		elif self.settings.trackingMode == "relative":
			try:
				mouseX, mouseY = winUser.getCursorPos()
			except Exception:
				mouseX, mouseY = point.x, point.y
			left, top, width, height = geometry.relativeSourceRect(
				mouseX,
				mouseY,
				displayWidth,
				displayHeight,
				zoom,
			)
		else:
			left, top, width, height = geometry.centerSourceRect(
				point.x,
				point.y,
				displayWidth,
				displayHeight,
				zoom,
			)
		self._api.setTransform(zoom, left, top, width, height)
		self._lastAppliedSource = (left, top, width, height)
		if self._manualSource is None or driftFollow:
			self._maybeAnnounceOffPrimary(point, displayWidth, displayHeight)
		if self._manualSource is None:
			# Consume the one-shot announcement only when it can actually be delivered; a
			# manual (panned) source must not swallow it for the rest of the failure period.
			if (
				self.settings.announceTrackingFailure
				and self._tracker.takeUnavailableAnnouncement()
			):
				# Translators: Announced once when all enabled tracking sources are unavailable.
				self._announce(_("Magnifier tracking unavailable"))

	def _maybeAnnounceOffPrimary(self, point, displayWidth, displayHeight):
		"""Announce once per session when tracking points at another display.

		The full-screen magnification API only magnifies the primary display; a tracked
		point on a secondary monitor would otherwise silently show the wrong content.
		"""
		if self._offPrimaryAnnounced:
			return
		if 0 <= point.x < displayWidth and 0 <= point.y < displayHeight:
			return
		self._offPrimaryAnnounced = True
		log.debug(
			"Visual Tools: tracked point (%s, %s) is outside the primary display",
			point.x,
			point.y,
		)
		if self.settings.announceTrackingFailure:
			# Translators: The tracked position is on another display; the magnifier
			# cannot follow it.
			self._announce(
				_(
					"The tracked position is on another display; "
					"the magnifier shows the primary display only."
				),
			)

	def _currentSource(self):
		displayWidth, displayHeight = self._api.displaySize
		zoom = self.settings.zoomLevel
		if (
			self._readingLeaseActive
			and self._readingTarget is not None
			and not self._readingOverrideSuspended
		):
			readingWidth, readingHeight = self._readingDisplaySize()
			if readingWidth > 0 and readingHeight > 0:
				displayWidth, displayHeight = readingWidth, readingHeight
			centerX, centerY = self._readingTarget
			return geometry.centerSourceRect(centerX, centerY, displayWidth, displayHeight, zoom)
		if self._manualSource is not None:
			return self._manualSource
		point = self._lastTracked
		if point is None:
			return geometry.centerSourceRect(0, 0, displayWidth, displayHeight, zoom)
		return geometry.centerSourceRect(point.x, point.y, displayWidth, displayHeight, zoom)

	def zoomIn(self):
		self._zoomBy(self.settings.zoomStep)

	def zoomOut(self):
		self._zoomBy(-self.settings.zoomStep)

	def _endOverviewForDirectViewCommand(self):
		if self._overview.active:
			self._overview.cancel()
			self._overviewZoom = None
			return True
		return False

	def _zoomBy(self, delta):
		old = self.settings.zoomLevel
		if self._overview.active:
			# Zooming ends the overview and applies the new level immediately.
			self._endOverviewForDirectViewCommand()
		self.settings.zoomLevel = max(100, min(5000, old + delta))
		if self._active:
			if self._manualSource is not None:
				if self._readingLeaseActive:
					# Preserve the panned view's center during reading: clearing the manual
					# source here would jump to the frozen pre-reading tracked point because
					# the reading override stays suspended until follow is pressed again.
					displayWidth, displayHeight = self._api.displaySize
					left, top, width, height = self._manualSource
					self._manualSource = geometry.centerSourceRect(
						left + width / 2.0,
						top + height / 2.0,
						displayWidth,
						displayHeight,
						self.settings.zoomLevel,
					)
				else:
					self._manualSource = None
			self._applyTransform()
		self._saveSettingsSoon()
		self._touchOverview()
		# Translators: Announced when changing the magnification level, e.g. "250 percent".
		self._announce(_("{zoom} percent").format(zoom=self.settings.zoomLevel))

	def _saveSettingsSoon(self):
		"""Coalesce rapid keystroke settings changes into one deferred config write.

		Writing nvda.ini synchronously per keystroke costs a full config serialization on
		NVDA's main thread; the debounce keeps every change while writing at most twice a
		second. Stops and shutdown flush the pending write immediately.
		"""
		if self._saveTimer is not None:
			try:
				self._saveTimer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop the pending settings save", exc_info=True)
			self._saveTimer = None
		try:
			self._saveTimer = wx.CallLater(SAVE_DEBOUNCE_MS, self._saveSettingsNow)
		except Exception:
			self._saveTimer = None
			# Fail safe: without a timer, persist synchronously so no change is lost.
			self.settings.save()

	def _saveSettingsNow(self):
		self._saveTimer = None
		self.settings.save()

	def _cancelPendingSave(self):
		"""Stop a pending debounced save without writing (an immediate save follows)."""
		if self._saveTimer is None:
			return
		try:
			self._saveTimer.Stop()
		except Exception:
			log.debugWarning("Visual Tools: could not stop the pending settings save", exc_info=True)
		self._saveTimer = None

	def _flushPendingSave(self):
		"""Cancel any debounced save and write immediately (e.g. during shutdown)."""
		if self._saveTimer is None:
			return
		self._cancelPendingSave()
		self.settings.save()

	def cycleFilter(self):
		now = time.monotonic()
		if not filterChangeAllowed(self._lastFilterChange, now):
			# Ignore rapid repeated presses so the full-screen color effect cannot flash faster
			# than the three-flash guidance; the announced filter always matches the setting.
			return
		self._lastFilterChange = now
		self.settings.colorFilter = nextFilter(self.settings.colorFilter)
		if self._active:
			self._applyFilter()
		self._saveSettingsSoon()
		self._touchOverview()
		names = {
			"normal": pgettext("color filter", "Normal"),
			"grayscale": pgettext("color filter", "Grayscale"),
			"inverted": pgettext("color filter", "Inverted"),
		}
		self._announce(names.get(self.settings.colorFilter, self.settings.colorFilter))

	def pan(self, dxPercent, dyPercent):
		if not self._active:
			return
		self._endOverviewForDirectViewCommand()
		left, top, width, height = self._currentSource()
		displayWidth, displayHeight = self._api.displaySize
		self._manualSource = geometry.panSourceRect(
			left,
			top,
			width,
			height,
			displayWidth,
			displayHeight,
			dxPercent,
			dyPercent,
		)
		if self._readingLeaseActive:
			self._readingOverrideSuspended = True
		self._applyTransform()
		self._touchOverview()

	def panToEdge(self, edge):
		if not self._active:
			return
		self._endOverviewForDirectViewCommand()
		current = self._currentSource()
		displayWidth, displayHeight = self._api.displaySize
		self._manualSource = geometry.edgeSourceRect(
			edge,
			current[2],
			current[3],
			displayWidth,
			displayHeight,
		)
		if self._readingLeaseActive:
			self._readingOverrideSuspended = True
		self._applyTransform()
		self._touchOverview()

	def toggleOverview(self):
		if not self._active:
			return
		if self._readingLeaseActive:
			self._readingOverrideSuspended = True
		self._overview.toggle()

	def toggleFollow(self, attribute, label):
		value = not getattr(self.settings, attribute)
		setattr(self.settings, attribute, value)
		self._saveSettingsSoon()
		self._tracker.reset()
		self._touchOverview()
		self._announce(
			# Translators: Announced when toggling a tracking source, e.g. "Follow mouse on".
			_("Follow {target} {state}").format(target=label, state=_("on") if value else _("off")),
		)

	def applySettings(self):
		if not self._active:
			return
		# A new zoom level or filter replaces the 1x overview immediately instead of letting the
		# old saved zoom override the freshly saved settings when the overview expires.
		self._endOverviewForDirectViewCommand()
		self._applyFilter()
		self._manualSource = None
		self._applyTransform()
		self._touchOverview()

	def pause(self):
		if not self._active:
			return
		self._paused = True
		self._stopTimer()

	def resume(self):
		if not self._active:
			return
		self._paused = False
		try:
			self._applyTransform()
		except Exception:
			log.debugWarning("Visual Tools: could not reapply magnifier transform after resume", exc_info=True)
		finally:
			self._schedule()
