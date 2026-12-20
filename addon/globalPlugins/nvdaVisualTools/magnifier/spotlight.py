# SPDX-License-Identifier: GPL-2.0-or-later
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
		try:
			self._setZoom(100)
		except Exception:
			self._active = False
			self._savedZoom = None
			raise
		# Translators: Announced when the entire-screen overview starts.
		self._announce(_("Entire screen overview"))
		self._scheduleEnd()

	def _scheduleEnd(self):
		self._cancelTimer()
		try:
			self._timer = wx.CallLater(self._settings.overviewIdleMs, self.stop)
		except Exception:
			log.debugWarning("Visual Tools: overview timer failed", exc_info=True)

	def resetIdle(self):
		"""Restart the idle countdown after an explicit user command."""
		if self._active:
			self._scheduleEnd()

	def _cancelTimer(self):
		if self._timer is not None:
			try:
				self._timer.Stop()
			except Exception:
				log.debugWarning("Visual Tools: could not stop overview timer", exc_info=True)
			self._timer = None

	def stop(self):
		"""End the overview, restore the previous zoom and announce it."""
		if not self._active:
			return
		self._cancelTimer()
		self._active = False
		savedZoom = self._savedZoom
		self._savedZoom = None
		if savedZoom is not None:
			try:
				self._setZoom(savedZoom)
			except Exception:
				log.debugWarning("Visual Tools: overview zoom restore failed", exc_info=True)
		# Translators: Announced when returning from the entire-screen overview.
		self._announce(_("Back to normal view"))

	def cancel(self):
		"""End the overview silently without touching the magnification API.

		Used when the magnifier stops (Screen Curtain may already own the shared API state),
		when a zoom/pan command supersedes the overview, or when settings are applied.
		"""
		self._cancelTimer()
		self._active = False
		self._savedZoom = None
