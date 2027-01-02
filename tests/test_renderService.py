# SPDX-License-Identifier: GPL-2.0-or-later
"""Threading, lease, and GDI+ guard tests for the shared render service (M7-T4)."""

import ctypes
from ctypes.wintypes import MSG
import importlib.util
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


class _CompatState:
	def __init__(self):
		self.tokenActive = True
		self.available = True
		self.initCalls = 0
		self.terminateCalls = 0

	def initialize(self):
		self.initCalls += 1
		self.tokenActive = True


def _makeWinUser():
	user32 = ctypes.WinDLL("user32", use_last_error=True)
	user32.PeekMessageW.argtypes = [
		ctypes.POINTER(MSG),
		ctypes.c_void_p,
		ctypes.c_uint,
		ctypes.c_uint,
		ctypes.c_uint,
	]
	user32.PeekMessageW.restype = ctypes.c_int
	user32.GetMessageW.argtypes = [
		ctypes.POINTER(MSG),
		ctypes.c_void_p,
		ctypes.c_uint,
		ctypes.c_uint,
	]
	user32.GetMessageW.restype = ctypes.c_int
	user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
	user32.TranslateMessage.restype = ctypes.c_int
	user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
	user32.DispatchMessageW.restype = ctypes.c_ssize_t
	module = types.ModuleType("vt_render_pkg.nvdaCompat.winUser")
	module.peekMessage = lambda pointer, hwnd, minimum, maximum, remove: user32.PeekMessageW(
		pointer,
		None,
		int(minimum),
		int(maximum),
		int(remove),
	)
	module.getMessage = lambda pointer, hwnd, minimum, maximum: user32.GetMessageW(
		pointer,
		None,
		int(minimum),
		int(maximum),
	)
	module.translateMessage = lambda pointer: user32.TranslateMessage(pointer)
	module.dispatchMessage = lambda pointer: user32.DispatchMessageW(pointer)
	return module


def _loadRenderService():
	savedLog = sys.modules.get("logHandler")
	logHandler = types.ModuleType("logHandler")
	logHandler.log = types.SimpleNamespace(
		debug=lambda *a, **k: None,
		debugWarning=lambda *a, **k: None,
		error=lambda *a, **k: None,
	)
	sys.modules["logHandler"] = logHandler
	pkg = types.ModuleType("vt_render_pkg")
	pkg.__path__ = []
	compat = types.ModuleType("vt_render_pkg.nvdaCompat")
	state = _CompatState()
	compat.state = state
	compat.winUser = _makeWinUser()
	compat.gdiPlusAvailable = lambda: state.available
	compat.gdiPlusTokenActive = lambda: state.tokenActive
	compat.gdiPlusInitialize = state.initialize
	compat.gdiPlusTerminate = lambda: state.__setattr__(
		"terminateCalls",
		state.terminateCalls + 1,
	)
	compat.gdipClear = lambda *a, **k: None
	compat.gdipSetSmoothingModeNone = lambda *a, **k: None
	sys.modules["vt_render_pkg"] = pkg
	sys.modules["vt_render_pkg.nvdaCompat"] = compat
	pkg.nvdaCompat = compat
	try:
		spec = importlib.util.spec_from_file_location(
			"vt_render_pkg.renderService",
			ROOT / "addon/globalPlugins/nvdaVisualTools/renderService.py",
		)
		module = importlib.util.module_from_spec(spec)
		sys.modules[spec.name] = module
		pkg.renderService = module
		spec.loader.exec_module(module)
		return module, state
	finally:
		if savedLog is None:
			sys.modules.pop("logHandler", None)
		else:
			sys.modules["logHandler"] = savedLog


module, compatState = _loadRenderService()


class FakeListener:
	def __init__(self):
		self.acquired = []
		self.released = []
		self.releaseThreads = []
		self.dpiChanged = []

	def onRenderLeaseAcquired(self, lease):
		self.acquired.append(lease)

	def onRenderLeaseReleased(self, lease):
		self.released.append(lease)
		self.releaseThreads.append(threading.get_ident())

	def onRenderWindowDpiChanged(self, lease):
		self.dpiChanged.append(lease)


def _makeWindowClass(records):
	class FakeWindow:
		def __init__(self):
			self.handle = 4242
			self.items = ()
			self.shown = False
			records["createThreads"].append(threading.get_ident())
			records["created"].set()

		def update(self, items):
			self.items = items
			records["updateThreads"].append(threading.get_ident())
			records["updated"].set()

		def show(self):
			self.shown = True
			records["showThreads"].append(threading.get_ident())
			records["shown"].set()

		def hide(self):
			self.shown = False
			records["hideThreads"].append(threading.get_ident())

		def destroy(self):
			records["destroyThreads"].append(threading.get_ident())
			records["destroyed"].set()

	return FakeWindow


def _records():
	return {
		"createThreads": [],
		"updateThreads": [],
		"showThreads": [],
		"hideThreads": [],
		"destroyThreads": [],
		"created": threading.Event(),
		"updated": threading.Event(),
		"shown": threading.Event(),
		"destroyed": threading.Event(),
	}


class RenderServiceTests(unittest.TestCase):
	def setUp(self):
		compatState.tokenActive = True
		compatState.available = True
		compatState.initCalls = 0
		compatState.terminateCalls = 0

	def _service(self):
		service = module.RenderService(dispatch_to_main=lambda callback: callback())
		listener = FakeListener()
		service.setListener(listener)
		# Cleanups run LIFO: request shutdown first, then wait for it.
		self.addCleanup(lambda: service.waitForShutdown(2.0))
		self.addCleanup(service.shutdown)
		return service, listener

	def test_lease_lifecycle_uses_render_thread_and_never_terminates_gdiplus(self):
		service, listener = self._service()
		records = _records()
		Window = _makeWindowClass(records)
		lease = service.acquireLease("reading", Window)
		self.assertEqual(listener.acquired, [lease])
		self.assertTrue(lease.update(("snapshot",)))
		self.assertTrue(lease.show())
		self.assertTrue(records["created"].wait(2.0))
		self.assertTrue(records["shown"].wait(2.0))
		self.assertEqual(lease.snapshot, ("snapshot",))
		renderThread = service._threadId
		self.assertIsNotNone(renderThread)
		self.assertNotEqual(renderThread, threading.get_ident())
		for name in ("createThreads", "updateThreads", "showThreads"):
			self.assertTrue(records[name])
			self.assertTrue(all(tid == renderThread for tid in records[name]), name)
		self.assertTrue(lease.release())
		self.assertTrue(lease.waitReleased(2.0))
		self.assertTrue(records["destroyed"].wait(2.0))
		self.assertTrue(all(tid == renderThread for tid in records["destroyThreads"]))
		self.assertIn(lease, listener.released)
		self.assertFalse(service.hasOutstandingLeases)
		service.shutdown()
		self.assertTrue(service.waitForShutdown(2.0))
		self.assertFalse(service.isRunning)
		self.assertEqual(service.gdiPlusTerminateCalls, 0)
		self.assertEqual(compatState.terminateCalls, 0)
		self.assertTrue(compatState.tokenActive)

	def test_update_accepts_immutable_snapshot_object(self):
		from dataclasses import dataclass

		@dataclass(frozen=True)
		class Snapshot:
			sequence: int
			rects: tuple = ()

		service, _listener = self._service()
		records = _records()
		Window = _makeWindowClass(records)
		lease = service.acquireLease("reading", Window)
		snapshot = Snapshot(1, ((1, 2, 3, 4),))
		self.assertTrue(lease.update(snapshot))
		self.assertTrue(records["updated"].wait(2.0))
		self.assertIs(lease.snapshot, snapshot)
		lease.release()
		self.assertTrue(lease.waitReleased(2.0))

	def test_releasing_one_reason_keeps_other_lease_outstanding(self):
		service, listener = self._service()
		records = _records()
		Window = _makeWindowClass(records)
		objectLease = service.acquireLease("object", Window)
		readingLease = service.acquireLease("reading", Window)
		self.assertEqual(service.leaseCount("object"), 1)
		self.assertEqual(service.leaseCount("reading"), 1)
		objectLease.release()
		self.assertTrue(objectLease.waitReleased(2.0))
		self.assertTrue(service.hasOutstandingLeases)
		self.assertEqual(service.leaseCount("reading"), 1)
		readingLease.release()
		self.assertTrue(readingLease.waitReleased(2.0))
		self.assertFalse(service.hasOutstandingLeases)
		self.assertEqual(len(listener.released), 2)

	def test_shutdown_destroys_windows_on_render_thread_and_releases_leases(self):
		service, listener = self._service()
		records = _records()
		Window = _makeWindowClass(records)
		lease = service.acquireLease("reading", Window)
		lease.update((1,))
		lease.show()
		self.assertTrue(records["shown"].wait(2.0))
		renderThread = service._threadId
		service.shutdown()
		self.assertTrue(service.waitForShutdown(2.0))
		self.assertTrue(lease.isReleased)
		self.assertTrue(records["destroyed"].is_set())
		self.assertTrue(all(tid == renderThread for tid in records["destroyThreads"]))
		self.assertIn(lease, listener.released)
		self.assertFalse(service.hasOutstandingLeases)
		# Lease operations after shutdown fail closed without raising.
		self.assertFalse(lease.show())
		self.assertFalse(lease.update(("late",)))
		late = service.acquireLease("reading", Window)
		self.assertTrue(late.isReleased)
		self.assertEqual(late.errorType, "service_shutdown")

	def test_update_tasks_are_coalesced_while_renderer_is_busy(self):
		service, _listener = self._service()
		records = _records()
		entered = threading.Event()
		proceed = threading.Event()
		items = []
		done = threading.Event()

		class BlockingWindow:
			def __init__(self):
				self.handle = 4242
				records["created"].set()

			def update(self, snapshot):
				items.append(snapshot)
				if len(items) == 1:
					entered.set()
					proceed.wait(2.0)
				if snapshot == "three":
					done.set()

			def show(self):
				pass

			def hide(self):
				pass

			def destroy(self):
				records["destroyed"].set()

		try:
			lease = service.acquireLease("reading", BlockingWindow)
			self.assertTrue(lease.update("one"))
			self.assertTrue(entered.wait(2.0))
			self.assertTrue(lease.update("two"))
			self.assertTrue(lease.update("three"))
			proceed.set()
			self.assertTrue(done.wait(2.0))
			self.assertNotIn("two", items)
			self.assertEqual(items[-1], "three")
			self.assertEqual(lease.snapshot, "three")
			lease.release()
			self.assertTrue(lease.waitReleased(2.0))
			self.assertEqual(lease.snapshot, ())
		finally:
			proceed.set()

	def test_thread_start_failure_marks_and_releases_lease(self):
		class FailingThread:
			def __init__(self, *args, **kwargs):
				pass

			def start(self):
				raise RuntimeError("synthetic thread start failure")

			def is_alive(self):
				return False

		with mock.patch.object(module.threading, "Thread", FailingThread):
			service = module.RenderService(dispatch_to_main=lambda callback: callback())
			listener = FakeListener()
			service.setListener(listener)
			lease = service.acquireLease("reading", object)
			self.assertEqual(lease.errorType, "thread_start_failed")
			self.assertTrue(lease.isReleased)
			self.assertFalse(service.hasOutstandingLeases)
			self.assertIn(lease, listener.acquired)
			self.assertIn(lease, listener.released)
			service.shutdown()
			self.assertTrue(service.waitForShutdown(2.0))

	def test_message_loop_error_marks_lease_and_notifies_listener(self):
		callbacks = []
		fakeCompat = SimpleNamespace(
			gdiPlusAvailable=lambda: True,
			gdiPlusTokenActive=lambda: True,
			gdiPlusInitialize=lambda: None,
		)
		fakeWinUser = SimpleNamespace(
			peekMessage=lambda *args: 0,
			getMessage=lambda *args: -1,
			translateMessage=lambda *args: 0,
			dispatchMessage=lambda *args: 0,
		)
		with mock.patch.object(
			module,
			"_loadCompatAndWinApi",
			return_value=(fakeCompat, fakeWinUser),
		), mock.patch.object(
			module,
			"_waitForRenderInput",
			return_value=module._WAIT_OBJECT_0,
		):
			service = module.RenderService(dispatch_to_main=callbacks.append)
			self.addCleanup(lambda: service.waitForShutdown(2.0))
			self.addCleanup(service.shutdown)
			listener = FakeListener()
			service.setListener(listener)
			lease = service.acquireLease("reading", object)
			self.assertTrue(service._done.wait(2.0))
			self.assertEqual(service.threadErrorType, "render_thread_failed")
			self.assertEqual(lease.errorType, "render_thread_failed")
			self.assertTrue(lease.isReleased)
			for callback in callbacks:
				callback()
			self.assertIn(lease, listener.released)

	def test_wake_post_failure_still_drains_tasks_on_timeout(self):
		realUser32 = ctypes.WinDLL("user32", use_last_error=True)
		msgWait = realUser32.MsgWaitForMultipleObjects
		fakeUser32 = SimpleNamespace(
			PostThreadMessageW=lambda *args: 0,
			MsgWaitForMultipleObjects=msgWait,
		)
		with mock.patch.object(module.ctypes, "windll", SimpleNamespace(user32=fakeUser32)):
			service, _listener = self._service()
			records = _records()
			Window = _makeWindowClass(records)
			lease = service.acquireLease("reading", Window)
			self.assertTrue(lease.update(("eventual",)))
			self.assertTrue(records["updated"].wait(2.0))
			self.assertFalse(service._postWake(service._threadId))
			self.assertTrue(lease.release())
			self.assertTrue(lease.waitReleased(2.0))

	def test_window_dpi_notification_is_dispatched_to_listener(self):
		service, listener = self._service()
		records = _records()
		delivered = []

		class WindowWithService(_makeWindowClass(records)):
			def setService(self, renderService, lease=None):
				self.renderService = renderService
				self.lease = lease
				delivered.append(threading.get_ident())

		lease = service.acquireLease("reading", WindowWithService)
		self.assertTrue(lease.update(("frame",)))
		self.assertTrue(records["updated"].wait(2.0))
		self.assertEqual(len(delivered), 1)
		service._notifyWindowDpiChanged(lease)
		self.assertEqual(listener.dpiChanged, [lease])
		lease.release()
		self.assertTrue(lease.waitReleased(2.0))

	def test_when_ready_reports_delayed_window_creation_failure(self):
		service, _listener = self._service()
		received = []
		done = threading.Event()

		class FailingWindow:
			def __init__(self):
				raise RuntimeError("window create failed")

		lease = service.acquireLease("reading", FailingWindow)
		self.assertTrue(lease.update(("snapshot",)))
		self.assertTrue(
			lease.whenReady(
				lambda errorType: (
					received.append(errorType),
					done.set(),
				),
			),
		)
		self.assertTrue(done.wait(2.0))
		self.assertEqual(received, ["window_create_failed"])
		self.assertEqual(lease.errorType, "window_create_failed")
		lease.release()
		self.assertTrue(lease.waitReleased(2.0))

	def test_dispatch_failure_never_runs_listener_synchronously(self):
		service = module.RenderService(
			dispatch_to_main=lambda callback: (_ for _ in ()).throw(RuntimeError("no dispatch")),
		)
		called = []
		savedWx = sys.modules.get("wx", "missing")
		sys.modules["wx"] = None
		try:
			self.assertFalse(service._dispatchMain(lambda: called.append(True)))
		finally:
			if savedWx == "missing":
				sys.modules.pop("wx", None)
			else:
				sys.modules["wx"] = savedWx
		self.assertEqual(called, [])

	def test_gdiplus_recovery_is_capped_at_one_per_active_interval(self):
		service, _listener = self._service()
		compatState.tokenActive = False
		compatState.initCalls = 0
		self.assertTrue(service._ensureGdiPlusForPaint())
		self.assertEqual(compatState.initCalls, 1)
		self.assertEqual(service.gdiPlusRecoveryAttempts, 1)
		self.assertTrue(service.gdiPlusRecovered)
		compatState.tokenActive = False
		self.assertFalse(service._ensureGdiPlusForPaint())
		self.assertTrue(service.gdiPlusFaulted)
		self.assertEqual(compatState.initCalls, 1)
		# Repeated calls stay fail-closed and do not spin on initialization.
		for _ in range(5):
			self.assertFalse(service._ensureGdiPlusForPaint())
		self.assertEqual(compatState.initCalls, 1)
		self.assertEqual(service.gdiPlusTerminateCalls, 0)

	def test_unavailable_gdiplus_fails_closed_without_creating_window(self):
		compatState.available = False
		service, _listener = self._service()
		records = _records()
		Window = _makeWindowClass(records)
		lease = service.acquireLease("reading", Window)
		lease.update(("x",))
		lease.show()
		deadline = time.monotonic() + 2.0
		while lease.errorType is None and time.monotonic() < deadline:
			time.sleep(0.01)
		self.assertEqual(lease.errorType, "gdiplus_unavailable")
		self.assertFalse(records["created"].is_set())
		lease.release()
		self.assertTrue(lease.waitReleased(2.0))


if __name__ == "__main__":
	unittest.main()
