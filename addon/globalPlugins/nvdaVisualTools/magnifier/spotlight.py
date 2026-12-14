"""Screen overview (zoom to 1.0, temporary)."""

import wx

import addonHandler

addonHandler.initTranslation()

from logHandler import log  # noqa: E402


class OverviewManager:
	def __init__(self, settings, setZoom, announce):
		self._settings = settings
		self._setZoom = setZoom
		self._announce = announce
		self._active = False
		self._savedZoom = None
		self._timer = None

	@property
	def active(self):
		return self._active

	def toggle(self):
		if self._active:
			self.stop()
		else:
			self.start()

	def start(self):
		if self._active:
			return
		self._active = True
		self._savedZoom = self._settings.zoomLevel
		self._setZoom(100)
		# Translators: Announced when the entire-screen overview starts.
		self._announce(_("Entire screen overview"))
		self._scheduleEnd()

	def _scheduleEnd(self):
		self._cancel()
		try:
			self._timer = wx.CallLater(self._settings.overviewIdleMs, self.stop)
		except Exception:
			log.debugWarning("Visual Tools: overview timer failed", exc_info=True)

	def resetIdle(self):
		"""Restart the idle countdown after an explicit user command."""
		if self._active:
			self._scheduleEnd()

	def _cancel(self):
		if self._timer is not None:
			try:
				self._timer.Stop()
			except Exception:
				pass
			self._timer = None

	def stop(self):
		if not self._active:
			return
		self._cancel()
		self._active = False
		if self._savedZoom is not None:
			self._setZoom(self._savedZoom)
			self._savedZoom = None
		# Translators: Announced when returning from the entire-screen overview.
		self._announce(_("Back to normal view"))
