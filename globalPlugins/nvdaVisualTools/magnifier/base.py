"""Full-screen magnifier controller (public APIs only)."""

import time

import addonHandler

addonHandler.initTranslation()

import ui  # noqa: E402
import winUser  # noqa: E402
import wx  # noqa: E402
from logHandler import log  # noqa: E402

from .. import nvdaCompat
from . import geometry
from .config import MagnifierSettings
from .errorHandling import MagnifierStartError, RateLimitedLogger
from .filterHandler import nextFilter
from .focusManager import FocusManager
from .fullscreen import MagApi
from .spotlight import OverviewManager

_MAX_CONSECUTIVE_ERRORS = 3


class MagnifierController:
	def __init__(self, settings=None):
		self.settings = settings or MagnifierSettings()
		self._api = MagApi()
		self._tracker = FocusManager(self.settings)
		self._overview = OverviewManager(self.settings, self._setOverviewZoom, self._announce)
		self._active = False
		self._paused = False
		self._timer = None
		self._errors = 0
		self._manualSource = None
		self._lastTracked = None
		self._overviewZoom = None
		self._log = RateLimitedLogger()

	@property
	def isActive(self):
		return self._active

	@property
	def displaySize(self):
		return self._api.displaySize

	def detectsWindowsMagnifier(self):
		return self._api.detectsWindowsMagnifier()

	def _announce(self, message):
		try:
			ui.message(message)
		except Exception:
			pass

	def _setOverviewZoom(self, zoom):
		self._overviewZoom = None if zoom >= self.settings.zoomLevel else zoom
		if self._active:
			self._applyTransform()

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
		if self.settings.conflictCheck in ("window", "all") and self._api.detectsWindowsMagnifier():
			raise MagnifierStartError(
				# Translators: Another magnifier (Windows Magnifier) is running.
				_("Cannot start the magnifier. Another magnifier application may already be running."),
			)
		self._api.initialize()
		self._active = True
		self._errors = 0
		self._manualSource = None
		self._lastTracked = None
		self._tracker.reset()
		try:
			self._applyFilter()
			self._applyTransform()
		except Exception as error:
			self._active = False
			self._api.reset()
			raise MagnifierStartError(
				# Translators: The magnifier could not apply its initial view.
				_("The magnifier could not start."),
			) from error
		self._schedule()
		log.info(
			"Visual Tools magnifier started: zoom=%s mode=%s filter=%s",
			self.settings.zoomLevel,
			self.settings.trackingMode,
			self.settings.colorFilter,
		)

	def stop(self, persist=True):
		if not self._active:
			return
		self._stopTimer()
		self._overview.stop()
		self._active = False
		self._api.reset()
		self._tracker.reset()
		if persist:
			self.settings.enabled = False
			self.settings.save()
		log.info("Visual Tools magnifier stopped (persist=%s)", persist)

	def _stopTimer(self):
		if self._timer is not None:
			try:
				self._timer.Stop()
			except Exception:
				pass
			self._timer = None

	def _schedule(self):
		if not self._active or self._paused:
			return
		self._stopTimer()
		try:
			self._timer = wx.CallLater(max(10, self.settings.updateIntervalMs), self._onTimer)
		except Exception:
			self._log.log("timer", "could not schedule magnifier timer", exc_info=True)

	def _onTimer(self):
		if not self._active or self._paused:
			return
		if nvdaCompat.screenCurtainEnabled():
			self._log.log("curtain", "screen curtain became active; stopping magnifier")
			self.stop(persist=False)
			return
		try:
			self._applyTransform()
			self._errors = 0
		except Exception as error:
			self._errors += 1
			log.debugWarning("Visual Tools magnifier update failed", exc_info=True)
			if self._errors >= _MAX_CONSECUTIVE_ERRORS:
				self.stop(persist=False)
				self._announce(
					# Translators: The magnifier stopped after repeated errors.
					_("The magnifier stopped because of repeated errors."),
				)
				if self.settings.announceTrackingFailure:
					self.settings.lastError = str(error)
				return
		self._schedule()

	def _applyFilter(self):
		try:
			self._api.setColorEffect(self.settings.colorFilter)
		except Exception:
			self._log.log("filter", "could not apply color filter", exc_info=True)

	def _applyTransform(self):
		if not self._active:
			return
		displayWidth, displayHeight = self._api.displaySize
		zoom = self._overviewZoom or self.settings.zoomLevel
		if self._overview.active:
			self._api.setTransform(100, 0, 0, displayWidth, displayHeight)
			return

		point = self._tracker.getCurrentPoint()
		if point != self._lastTracked:
			self._lastTracked = point
			self._manualSource = None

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

	def _currentSource(self):
		displayWidth, displayHeight = self._api.displaySize
		zoom = self.settings.zoomLevel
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

	def _zoomBy(self, delta):
		old = self.settings.zoomLevel
		self.settings.zoomLevel = max(100, min(5000, old + delta))
		if self._active:
			self._manualSource = None
			self._applyTransform()
		self.settings.save()
		# Translators: Announced when changing the magnification level, e.g. "250 percent".
		self._announce(_("{zoom} percent").format(zoom=self.settings.zoomLevel))

	def cycleFilter(self):
		self.settings.colorFilter = nextFilter(self.settings.colorFilter)
		if self._active:
			self._applyFilter()
		self.settings.save()
		names = {
			"normal": _("Normal"),
			"grayscale": _("Grayscale"),
			"inverted": _("Inverted"),
		}
		self._announce(names.get(self.settings.colorFilter, self.settings.colorFilter))

	def pan(self, dxPercent, dyPercent):
		if not self._active:
			return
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
		self._applyTransform()

	def panToEdge(self, edge):
		if not self._active:
			return
		current = self._currentSource()
		displayWidth, displayHeight = self._api.displaySize
		self._manualSource = geometry.edgeSourceRect(
			edge,
			current[2],
			current[3],
			displayWidth,
			displayHeight,
		)
		self._applyTransform()

	def toggleOverview(self):
		if not self._active:
			return
		self._overview.toggle()

	def toggleFollow(self, attribute, label):
		value = not getattr(self.settings, attribute)
		setattr(self.settings, attribute, value)
		self.settings.save()
		self._tracker.reset()
		self._announce(
			# Translators: Announced when toggling a tracking source, e.g. "Follow mouse on".
			_("Follow {target} {state}").format(target=label, state=_("on") if value else _("off")),
		)

	def applySettings(self):
		if not self._active:
			return
		self._applyFilter()
		self._manualSource = None
		self._applyTransform()

	def pause(self):
		self._paused = True
		self._stopTimer()

	def resume(self):
		if not self._active:
			return
		self._paused = False
		self._applyTransform()
		self._schedule()
