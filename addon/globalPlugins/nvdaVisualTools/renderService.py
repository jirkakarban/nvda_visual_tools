# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared lazy render thread and reason-based leases for object and reading visuals (M7-T4).

All native windows, HDCs, WM_PAINT handling and GDI+ calls live on this service's render
thread. The service never calls gdiPlusTerminate(): NVDA's GDI+ token is process-global and
not refcounted. Snapshot updates are delivered through a FIFO task queue and only immutable
plain-data snapshots are retained for painting.
"""

import ctypes
from ctypes.wintypes import MSG
import queue
import threading
from logHandler import log

_TASK_MESSAGE = 0x8001
_QS_ALLINPUT = 0x04FF
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x102
_WAIT_FAILED = 0xFFFFFFFF


def _waitForRenderInput(timeoutMs=50):
	try:
		user32 = ctypes.windll.user32
		function = user32.MsgWaitForMultipleObjects
		function.argtypes = [
			ctypes.c_uint,
			ctypes.c_void_p,
			ctypes.c_int,
			ctypes.c_uint,
			ctypes.c_uint,
		]
		function.restype = ctypes.c_uint
		return int(function(0, None, 0, int(timeoutMs), _QS_ALLINPUT))
	except Exception:
		return _WAIT_FAILED


def _loadCompatAndWinApi():
	from . import nvdaCompat

	return nvdaCompat, nvdaCompat.winUser


def _compatGdiPlus():
	try:
		from . import nvdaCompat

		return nvdaCompat
	except Exception:
		return None


_fallbackGdiPlusAttempted = False


def ensureGdiPlusForPaint():
	"""Ensure a usable GDI+ token before a paint operation on the render thread.

	An independent consumer may terminate NVDA's process-global GDI+ token at any time.
	The service permits at most one guarded re-initialization per active lease interval.
	If the token cannot be recovered, painting fails closed without trying again in a loop.
	"""
	compat = _compatGdiPlus()
	if compat is None or not compat.gdiPlusAvailable():
		return False
	service = _sharedService
	try:
		if service is not None:
			return service._ensureGdiPlusForPaint()
	except Exception:
		log.debugWarning("Visual Tools: render service GDI+ check failed", exc_info=True)
	if compat.gdiPlusTokenActive():
		return True
	# Fallback for the rare case of no shared service (module state reset): attempt at most
	# one unguarded re-initialization so a persistently dead token cannot cause a paint loop.
	global _fallbackGdiPlusAttempted
	if _fallbackGdiPlusAttempted:
		return False
	_fallbackGdiPlusAttempted = True
	try:
		compat.gdiPlusInitialize()
		return bool(compat.gdiPlusTokenActive())
	except Exception:
		log.debugWarning("Visual Tools: fallback GDI+ initialization failed", exc_info=True)
		return False


class RenderLease:
	"""Main-thread handle for one visual reason ("object" or "reading")."""

	def __init__(self, service, reason, windowClass):
		self.service = service
		self.reason = reason
		self.windowClass = windowClass
		self._lock = threading.Lock()
		self._snapshot = ()
		self._updateQueued = False
		self._visible = False
		self._releaseRequested = False
		self._releasedEvent = threading.Event()
		self._window = None
		self._errorType = None

	@property
	def snapshot(self):
		with self._lock:
			return self._snapshot

	@property
	def visible(self):
		with self._lock:
			return self._visible

	@property
	def isReleased(self):
		return self._releasedEvent.is_set()

	def waitReleased(self, timeout=None):
		return self._releasedEvent.wait(timeout=timeout)

	@property
	def releaseRequested(self):
		with self._lock:
			return self._releaseRequested

	@property
	def errorType(self):
		return self._errorType

	@property
	def handle(self):
		window = self._window
		return getattr(window, "handle", None) if window is not None else None

	def update(self, items):
		if isinstance(items, tuple):
			snapshot = items
		elif isinstance(items, list):
			snapshot = tuple(items)
		else:
			# Frozen primitive snapshot objects (for example ReadingSnapshot) are immutable
			# by contract and are passed through unchanged to the owning window.
			snapshot = items
		with self._lock:
			if self._releaseRequested or self._releasedEvent.is_set():
				return False
			self._snapshot = snapshot
			if self._updateQueued:
				# Coalesce rapid updates: the already queued task will paint the latest
				# snapshot, so a stalled renderer cannot accumulate text-bearing tasks.
				return True
			self._updateQueued = True
		if not self.service._submit(self._doUpdate):
			with self._lock:
				self._updateQueued = False
			return False
		return True

	def show(self):
		with self._lock:
			if self._releaseRequested or self._releasedEvent.is_set():
				return False
			self._visible = True
		return self.service._submit(self._doShow)

	def hide(self):
		with self._lock:
			if self._releasedEvent.is_set():
				return False
			self._visible = False
		return self.service._submit(self._doHide)

	def release(self):
		with self._lock:
			if self._releaseRequested or self._releasedEvent.is_set():
				return False
			self._releaseRequested = True
		self.service._submitRelease(self)
		return True

	def whenReady(self, callback):
		"""Schedule ``callback(errorType)`` on the main thread after prior lease tasks.

		The callback never runs synchronously on the render thread. It reports the
		lease's static error identifier, or ``None`` when window creation, update and
		show tasks submitted so far all succeeded.
		"""
		if not callable(callback):
			return False
		with self._lock:
			if self._releaseRequested or self._releasedEvent.is_set():
				return False

		def task():
			errorType = self._errorType
			if errorType is None and (self.releaseRequested or self.service._shutdown):
				errorType = "service_shutdown"

			def deliver():
				try:
					callback(errorType)
				except Exception:
					log.debugWarning("Visual Tools: render readiness callback failed", exc_info=True)

			self.service._dispatchMain(deliver)

		return self.service._submit(task)

	# --- render-thread tasks ----------------------------------------------------------------

	def _isStillWanted(self):
		with self._lock:
			return not self._releaseRequested and not self._releasedEvent.is_set()

	def _ensureWindow(self):
		if self._window is not None:
			return self._window
		if self._errorType is not None:
			return None
		if not self._isStillWanted():
			return None
		window = self.service._createWindow(self)
		if window is None:
			return None
		self._window = window
		self.service._registerWindow(self, window)
		try:
			window.update(self.snapshot)
		except Exception:
			self._errorType = "update_failed"
		if self.visible:
			try:
				window.show()
			except Exception:
				self._errorType = "show_failed"
		return window

	def _doUpdate(self):
		with self._lock:
			self._updateQueued = False
			wanted = not self._releaseRequested and not self._releasedEvent.is_set()
		if not wanted:
			return
		window = self._ensureWindow()
		if window is None or self._errorType is not None:
			return
		with self._lock:
			snapshot = self._snapshot
		try:
			window.update(snapshot)
		except Exception:
			self._errorType = "update_failed"

	def _doShow(self):
		if not self._isStillWanted():
			return
		window = self._ensureWindow()
		if window is None or self._errorType is not None:
			return
		try:
			window.show()
		except Exception:
			self._errorType = "show_failed"

	def _doHide(self):
		window = self._window
		if window is None:
			return
		try:
			window.hide()
		except Exception:
			self._errorType = "hide_failed"

	def _doRelease(self):
		window = self._window
		self._window = None
		if window is not None:
			try:
				self.service._unregisterWindow(self, window)
			except Exception:
				log.debugWarning("Visual Tools: could not unregister a render window", exc_info=True)
			try:
				window.destroy()
			except Exception:
				log.debugWarning("Visual Tools: could not destroy a render window", exc_info=True)
		with self._lock:
			self._snapshot = ()
			self._updateQueued = False
		self._releasedEvent.set()
		self.service._onLeaseReleased(self)

	def _finishWithoutThread(self):
		with self._lock:
			self._window = None
			self._snapshot = ()
			self._updateQueued = False
		self._releasedEvent.set()


class RenderService:
	"""One add-on-wide render thread. No add-on-owned GDI+ termination."""

	def __init__(self, dispatch_to_main=None):
		self._lock = threading.Lock()
		self._thread = None
		self._threadId = None
		self._threadReady = False
		self._done = threading.Event()
		self._quitRequested = False
		self._wakeFailureLogged = False
		self._tasks = queue.Queue()
		self._windows = {}
		self._leases = []
		self._listener = None
		self._dispatchToMain = dispatch_to_main
		self._shutdown = False
		self._threadErrorType = None
		self._gdiPlusInitCount = 0
		self._gdiPlusRecoveryAttempts = 0
		self._gdiPlusFaultDetected = False
		self._gdiPlusRecovered = False
		self._gdiPlusFaulted = False
		self._gdiPlusTerminateCalls = 0

	@property
	def isRunning(self):
		thread = self._thread
		return bool(thread is not None and thread.is_alive())

	@property
	def threadReady(self):
		with self._lock:
			return bool(self._threadReady and self._thread is not None and self._thread.is_alive())

	@property
	def gdiPlusInitCount(self):
		return self._gdiPlusInitCount

	@property
	def gdiPlusRecoveryAttempts(self):
		return self._gdiPlusRecoveryAttempts

	@property
	def gdiPlusFaultDetected(self):
		return self._gdiPlusFaultDetected

	@property
	def gdiPlusRecovered(self):
		return self._gdiPlusRecovered

	@property
	def gdiPlusFaulted(self):
		return self._gdiPlusFaulted

	@property
	def gdiPlusTerminateCalls(self):
		return self._gdiPlusTerminateCalls

	@property
	def threadErrorType(self):
		return self._threadErrorType

	def setListener(self, listener):
		with self._lock:
			self._listener = listener

	def setDispatchToMain(self, dispatcher):
		with self._lock:
			self._dispatchToMain = dispatcher

	def acquireLease(self, reason, windowClass):
		lease = RenderLease(self, reason, windowClass)
		with self._lock:
			if self._shutdown:
				lease._errorType = "service_shutdown"
				lease._releaseRequested = True
				lease._releasedEvent.set()
				return lease
			if not self._leases:
				# A new active interval after an idle period gets a fresh recovery allowance.
				self._gdiPlusRecoveryAttempts = 0
				self._gdiPlusFaultDetected = False
				self._gdiPlusRecovered = False
				self._gdiPlusFaulted = False
			self._leases.append(lease)
			listener = self._listener
		if listener is not None:
			callback = getattr(listener, "onRenderLeaseAcquired", None)
			if callable(callback):
				try:
					callback(lease)
				except Exception:
					log.debugWarning("Visual Tools: render lease acquire listener failed", exc_info=True)
		if not self._ensureThreadStarted():
			with self._lock:
				try:
					self._leases.remove(lease)
				except ValueError:
					pass
				errorType = self._threadErrorType
				if errorType is None:
					errorType = "service_shutdown" if self._shutdown else "thread_start_failed"
				if lease._errorType is None:
					lease._errorType = errorType
				lease._snapshot = ()
				lease._updateQueued = False
				lease._releasedEvent.set()
				listener = self._listener
			self._notifyReleased(listener, lease)
		return lease

	def acquireLeaseReasons(self):
		with self._lock:
			return tuple(lease.reason for lease in self._leases)

	@property
	def hasOutstandingLeases(self):
		with self._lock:
			return bool(self._leases)

	@property
	def hasActiveLeases(self):
		with self._lock:
			return any(lease.reason and not lease.releaseRequested for lease in self._leases)

	def leaseCount(self, reason=None):
		with self._lock:
			if reason is None:
				return len(self._leases)
			return sum(1 for lease in self._leases if lease.reason == reason)

	def _ensureThreadStarted(self):
		with self._lock:
			if self._shutdown:
				return False
			thread = self._thread
			if thread is not None and thread.is_alive():
				return True
			self._done.clear()
			self._quitRequested = False
			thread = threading.Thread(
				target=self._threadMain,
				name="nvdaVisualToolsRender",
				daemon=True,
			)
			self._thread = thread
			try:
				thread.start()
			except Exception:
				self._thread = None
				self._threadErrorType = "thread_start_failed"
				log.error("Visual Tools: render service thread could not start", exc_info=True)
				return False
			return True

	def _submit(self, task):
		with self._lock:
			if self._shutdown:
				return False
			thread = self._thread
			if thread is None or not thread.is_alive():
				return False
			self._tasks.put(task)
			ready = self._threadReady
			threadId = self._threadId
		if ready and threadId is not None:
			self._postWake(threadId)
		return True

	def _submitRelease(self, lease):
		with self._lock:
			thread = self._thread
			alive = thread is not None and thread.is_alive()
			if not alive:
				direct = True
				ready = False
				threadId = None
			elif self._shutdown:
				# The shutdown finalizer marks every outstanding lease released after
				# destroying windows on the render thread.
				return
			else:
				direct = False
				self._tasks.put(lease._doRelease)
				ready = self._threadReady
				threadId = self._threadId
		if direct:
			self._finishLeaseWithoutThread(lease)
			return
		if ready and threadId is not None:
			self._postWake(threadId)

	def _finishLeaseWithoutThread(self, lease):
		lease._finishWithoutThread()
		with self._lock:
			try:
				self._leases.remove(lease)
			except ValueError:
				pass
			listener = self._listener
		self._notifyReleased(listener, lease)

	def _postWake(self, threadId):
		result = 0
		for attempt in range(2):
			try:
				result = ctypes.windll.user32.PostThreadMessageW(threadId, _TASK_MESSAGE, 0, 0)
			except Exception:
				result = 0
				if attempt == 0:
					log.debugWarning("Visual Tools: render wake post failed", exc_info=True)
			if result:
				self._wakeFailureLogged = False
				return True
		# The message loop also polls with a short timeout, so queued updates, hides and
		# release tasks still drain even when the wake post reports failure (a zero BOOL
		# return does not raise a Python exception).
		if not self._wakeFailureLogged:
			self._wakeFailureLogged = True
			log.error("Visual Tools: render wake post failed; relying on timed queue drain")
		return False

	def _threadMain(self):
		self._threadId = threading.get_ident()
		try:
			compat, winUser = _loadCompatAndWinApi()
			message = MSG()
			if winUser is not None:
				try:
					winUser.peekMessage(ctypes.byref(message), 0, 0, 0, 0)
				except Exception:
					log.debug("Visual Tools: render thread queue probe failed", exc_info=True)
			self._initializeGdiPlusAtStart(compat)
			with self._lock:
				self._threadReady = True
			self._drainTasks()
			if winUser is None:
				self._threadErrorType = self._threadErrorType or "winuser_unavailable"
				return
			while True:
				self._drainTasks()
				if self._quitRequested:
					break
				waitResult = _waitForRenderInput(50)
				if waitResult == _WAIT_FAILED:
					self._threadErrorType = self._threadErrorType or "render_thread_failed"
					break
				if waitResult != _WAIT_OBJECT_0:
					continue
				result = winUser.getMessage(ctypes.byref(message), None, 0, 0)
				if result < 0:
					self._threadErrorType = self._threadErrorType or "render_thread_failed"
					break
				if result == 0:
					break
				if message.message == _TASK_MESSAGE:
					self._drainTasks()
					continue
				winUser.translateMessage(ctypes.byref(message))
				winUser.dispatchMessage(ctypes.byref(message))
		except Exception:
			self._threadErrorType = "render_thread_failed"
		finally:
			with self._lock:
				self._threadReady = False
			self._destroyAllWindowsOnThread()
			self._done.set()

	def _initializeGdiPlusAtStart(self, compat):
		try:
			if compat is None or not compat.gdiPlusAvailable():
				self._threadErrorType = "gdiplus_unavailable"
				return
			if not compat.gdiPlusTokenActive():
				try:
					compat.gdiPlusInitialize()
					self._gdiPlusInitCount += 1
				except Exception:
					self._threadErrorType = "gdiplus_init_failed"
		except Exception:
			self._threadErrorType = "gdiplus_init_failed"

	def _markGdiPlusFaulted(self):
		alreadyFaulted = self._gdiPlusFaulted
		self._gdiPlusFaulted = True
		if alreadyFaulted:
			return
		# Safe visual shutdown: stop updating and hide any active windows once the single
		# recovery attempt is exhausted or fails. Windows are still destroyed on release.
		with self._lock:
			windows = list(self._windows.values())
			leases = list(self._leases)
		for lease in leases:
			if lease._errorType is None:
				lease._errorType = "gdiplus_fault"
		for window in windows:
			try:
				window.hide()
			except Exception:
				log.debugWarning("Visual Tools: could not hide a faulted render window", exc_info=True)

	def _ensureGdiPlusForPaint(self):
		compat = _compatGdiPlus()
		if compat is None or not compat.gdiPlusAvailable():
			return False
		try:
			if compat.gdiPlusTokenActive():
				return True
			self._gdiPlusFaultDetected = True
			if self._gdiPlusRecoveryAttempts >= 1:
				self._markGdiPlusFaulted()
				return False
			self._gdiPlusRecoveryAttempts += 1
			try:
				compat.gdiPlusInitialize()
				self._gdiPlusInitCount += 1
			except Exception:
				self._markGdiPlusFaulted()
				return False
			if not compat.gdiPlusTokenActive():
				self._markGdiPlusFaulted()
				return False
			self._gdiPlusRecovered = True
			return True
		except Exception:
			self._markGdiPlusFaulted()
			return False

	def _drainTasks(self):
		while True:
			try:
				task = self._tasks.get_nowait()
			except queue.Empty:
				return
			try:
				task()
			except Exception:
				log.debugWarning("Visual Tools: render service task failed", exc_info=True)

	def _ensureGdiPlusForWindowCreate(self):
		compat = _compatGdiPlus()
		if compat is None or not compat.gdiPlusAvailable():
			return False
		try:
			if compat.gdiPlusTokenActive():
				return True
			if not self._windows and self._gdiPlusRecoveryAttempts == 0:
				# Normal lazy initialization after an idle interval (including when an unrelated
				# consumer terminated the token while the add-on held no lease).
				self._gdiPlusFaultDetected = True
				if self._gdiPlusFaulted:
					return False
				try:
					compat.gdiPlusInitialize()
					self._gdiPlusInitCount += 1
				except Exception:
					self._gdiPlusFaulted = True
					return False
				if not compat.gdiPlusTokenActive():
					self._gdiPlusFaulted = True
					return False
				self._gdiPlusRecovered = True
				return True
		except Exception:
			log.debugWarning("Visual Tools: GDI+ window-create check failed", exc_info=True)
		return self._ensureGdiPlusForPaint()

	def _createWindow(self, lease):
		if self._threadErrorType is not None:
			lease._errorType = self._threadErrorType
			return None
		if not self._ensureGdiPlusForWindowCreate():
			lease._errorType = "gdiplus_fault" if self._gdiPlusFaulted else "gdiplus_unavailable"
			return None
		try:
			return lease.windowClass()
		except Exception:
			lease._errorType = "window_create_failed"
			return None

	def _registerWindow(self, lease, window):
		self._windows[lease] = window
		setService = getattr(window, "setService", None)
		if callable(setService):
			try:
				setService(self, lease)
			except Exception:
				log.debugWarning("Visual Tools: could not attach the render service to a window", exc_info=True)

	def _notifyWindowDpiChanged(self, lease):
		"""Render-thread window notification marshalled back to NVDA's main thread."""
		with self._lock:
			listener = self._listener
		if listener is None:
			return
		callback = getattr(listener, "onRenderWindowDpiChanged", None)
		if not callable(callback):
			return
		self._dispatchMain(lambda: self._invokeWindowDpiChanged(listener, lease))

	def _invokeWindowDpiChanged(self, listener, lease):
		try:
			callback = getattr(listener, "onRenderWindowDpiChanged", None)
			if callable(callback):
				callback(lease)
		except Exception:
			log.debugWarning("Visual Tools: render window DPI listener failed", exc_info=True)

	def _unregisterWindow(self, lease, window):
		self._windows.pop(lease, None)

	def _onLeaseReleased(self, lease):
		with self._lock:
			try:
				self._leases.remove(lease)
			except ValueError:
				pass
			listener = self._listener
		self._notifyReleased(listener, lease)

	def _notifyReleased(self, listener, lease):
		if listener is None:
			return
		callback = getattr(listener, "onRenderLeaseReleased", None)
		if not callable(callback):
			return
		self._dispatchMain(lambda: self._invokeReleased(listener, lease))

	def _invokeReleased(self, listener, lease):
		try:
			callback = getattr(listener, "onRenderLeaseReleased", None)
			if callable(callback):
				callback(lease)
		except Exception:
			log.debugWarning("Visual Tools: render lease release listener failed", exc_info=True)

	def _dispatchMain(self, callback):
		with self._lock:
			dispatcher = self._dispatchToMain
		if callable(dispatcher):
			try:
				dispatcher(callback)
				return True
			except Exception:
				pass
		try:
			import wx

			callAfter = getattr(wx, "CallAfter", None)
			if callable(callAfter):
				callAfter(callback)
				return True
		except Exception:
			pass
		# Never invoke listener callbacks synchronously on the render thread. Production
		# always has a dispatcher; tests inject one. Losing a notification is fail-closed.
		log.debug("Visual Tools: render main-thread dispatch unavailable")
		return False

	def _destroyAllWindowsOnThread(self):
		with self._lock:
			windows = list(self._windows.items())
			leases = list(self._leases)
			self._windows.clear()
			self._leases.clear()
			listener = self._listener
		released = []
		threadError = self._threadErrorType
		for lease, window in windows:
			with lease._lock:
				lease._window = None
				lease._snapshot = ()
				lease._updateQueued = False
			try:
				window.destroy()
			except Exception:
				log.debugWarning("Visual Tools: could not destroy a render window on shutdown", exc_info=True)
		for lease in leases:
			with lease._lock:
				lease._window = None
				lease._snapshot = ()
				lease._updateQueued = False
			if threadError is not None and not lease.releaseRequested and lease._errorType is None:
				lease._errorType = threadError
			if not lease._releasedEvent.is_set():
				lease._releasedEvent.set()
			released.append(lease)
		for lease in released:
			self._notifyReleased(listener, lease)

	def shutdown(self):
		with self._lock:
			if self._shutdown:
				return
			self._shutdown = True
			thread = self._thread
			alive = thread is not None and thread.is_alive()
			threadId = self._threadId
			ready = self._threadReady
		if not alive:
			self._finishAllLeasesWithoutThread()
			self._done.set()
			return
		self._tasks.put(self._doQuit)
		if ready and threadId is not None:
			self._postWake(threadId)

	def _finishAllLeasesWithoutThread(self):
		with self._lock:
			leases = list(self._leases)
			self._leases.clear()
			self._windows.clear()
			listener = self._listener
		for lease in leases:
			lease._finishWithoutThread()
			self._notifyReleased(listener, lease)

	def _doQuit(self):
		# The render loop checks this flag directly, so shutdown never depends on a
		# successful PostQuitMessage/wakeup call.
		self._quitRequested = True

	def waitForShutdown(self, timeout=2.0):
		return self._done.wait(timeout=timeout)


_serviceLock = threading.Lock()
_sharedService = None


def sharedRenderService():
	global _sharedService
	with _serviceLock:
		if _sharedService is None or _sharedService._shutdown:
			_sharedService = RenderService()
		return _sharedService


def resetSharedRenderServiceForTests():
	global _sharedService
	with _serviceLock:
		_sharedService = None
