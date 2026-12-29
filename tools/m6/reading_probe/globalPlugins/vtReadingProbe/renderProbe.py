# SPDX-License-Identifier: GPL-2.0-or-later
"""M6-T4 renderer compatibility probe. Never bundled with the add-on."""

import collections
import ctypes
from ctypes import wintypes
import threading
import time

import wx

import winGDI
import winUser
import windowUtils
from logHandler import log


class RenderSnapshot(collections.namedtuple("RenderSnapshot", ("sequence", "rects", "textRun", "style"))):
	__slots__ = ()


class _RenderWindow(windowUtils.CustomWindow):
	className = "NVDAVisualToolsM6RenderProbe"
	windowName = "Visual Tools M6 render probe"
	windowStyle = getattr(winUser, "WS_POPUP", 0x80000000) | getattr(winUser, "WS_DISABLED", 0x08000000)
	extendedWindowStyle = (
		getattr(winUser, "WS_EX_TOPMOST", 0x00000008)
		| getattr(winUser, "WS_EX_LAYERED", 0x00080000)
		| getattr(winUser, "WS_EX_NOACTIVATE", 0x08000000)
		| getattr(winUser, "WS_EX_TRANSPARENT", 0x00000020)
		| getattr(winUser, "WS_EX_TOOLWINDOW", 0x00000080)
	)

	def __init__(self, service):
		self.service = service
		super().__init__(
			windowName=self.windowName,
			windowStyle=self.windowStyle,
			extendedWindowStyle=self.extendedWindowStyle,
		)

	def windowProc(self, hwnd, msg, wParam, lParam):
		if msg == 0x000F:  # WM_PAINT
			self.service.onPaint(hwnd)
		elif msg == 0x0002:  # WM_DESTROY
			ctypes.windll.user32.PostQuitMessage(0)


class _RenderService:
	COLOR_KEY_RGB = 0x00FF00FF
	COLOR_KEY_ARGB = 0xFFFF00FF
	RDW_INVALIDATE = 0x0001
	RDW_ERASE = 0x0004
	WM_QUIT = 0x0012

	def __init__(self, probe, offscreen=False):
		self.probe = probe
		self.offscreen = offscreen
		self.thread = None
		self.threadId = None
		self.mainThreadId = threading.get_ident()
		self.window = None
		self.windowHandle = None
		self.ready = False
		self.done = False
		self.snapshot = None
		self.submittedSequences = []
		self.paintedSequences = []
		self.paintThreadIds = []
		self.paintSuccessCount = 0
		self.paintFailureCount = 0
		self.lastPaintErrorType = None
		self.gdiPlusInitiallyActive = None
		self.gdiPlusInitCount = 0
		self.faultDetected = False
		self.recoveryAttempts = 0
		self.recovered = False
		self.serviceTerminateCallCount = 0
		self.lock = threading.Lock()
		self.measurements = {}
		self.gdiTextRender = {}
		self.gdi32 = None
		self.hFont = None
		self.hMeasureDc = None
		self.windowCreated = False
		self.windowLayered = False
		self.windowDestroyed = False
		self.threadErrorType = None
		self.startedAt = time.monotonic()
		self.threadStoppedAt = None

	def startThread(self):
		self.thread = threading.Thread(
			target=self._threadMain,
			name="vtM6RenderProbe",
			daemon=True,
		)
		self.thread.start()

	def _ensureGdiPlusAtStart(self):
		self.gdiPlusInitiallyActive = bool(getattr(winGDI, "gdipToken", None))
		if not self.gdiPlusInitiallyActive:
			winGDI.gdiPlusInitialize()
			self.gdiPlusInitCount += 1

	def _ensureGdiPlusForPaint(self):
		if getattr(winGDI, "gdipToken", None):
			return True
		self.faultDetected = True
		if self.recoveryAttempts >= 1:
			return False
		self.recoveryAttempts += 1
		try:
			winGDI.gdiPlusInitialize()
			self.gdiPlusInitCount += 1
			self.recovered = True
			return True
		except Exception as exc:
			self.lastPaintErrorType = type(exc).__name__
			return False

	def _setupGdiText(self):
		gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
		self.gdi32 = gdi32
		gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
		gdi32.CreateCompatibleDC.restype = wintypes.HDC
		gdi32.CreateFontW.argtypes = [
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			ctypes.c_int,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.DWORD,
			wintypes.LPCWSTR,
		]
		gdi32.CreateFontW.restype = wintypes.HFONT
		gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
		gdi32.SelectObject.restype = wintypes.HGDIOBJ
		gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
		gdi32.DeleteObject.restype = wintypes.BOOL
		gdi32.DeleteDC.argtypes = [wintypes.HDC]
		gdi32.DeleteDC.restype = wintypes.BOOL
		gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
		gdi32.SetBkMode.restype = ctypes.c_int
		gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
		gdi32.SetTextColor.restype = wintypes.COLORREF
		gdi32.GetTextExtentPoint32W.argtypes = [
			wintypes.HDC,
			wintypes.LPCWSTR,
			ctypes.c_int,
			ctypes.POINTER(wintypes.SIZE),
		]
		gdi32.GetTextExtentPoint32W.restype = wintypes.BOOL
		gdi32.TextOutW.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.LPCWSTR, ctypes.c_int]
		gdi32.TextOutW.restype = wintypes.BOOL
		self.hFont = gdi32.CreateFontW(
			-32,
			0,
			0,
			0,
			400,
			0,
			0,
			0,
			1,
			0,
			0,
			5,
			0,
			"Segoe UI",
		)
		self.hMeasureDc = gdi32.CreateCompatibleDC(None)

	def _measureTexts(self):
		texts = (
			("czech", "P\u0159\u00edli\u0161 \u017elu\u0165ou\u010dk\u00fd k\u016f\u0148 \u00fap\u011bl \u010f\u00e1belsk\u00e9 \u00f3dy."),
			("emoji", "Emoji \U0001F600 test"),
			("combining", "e\u0301 a\u0308"),
			("rtl", "\u05e9\u05dc\u05d5\u05dd \u05e2\u05d5\u05dc\u05dd"),
			("longWord", "Supercalifragilisticexpialidocious" * 2),
			("empty", ""),
		)
		gdi32 = self.gdi32
		if not self.hFont or not self.hMeasureDc:
			self.measurements = {"setupOk": False}
			return
		oldFont = gdi32.SelectObject(self.hMeasureDc, self.hFont)
		try:
			for label, text in texts:
				utf16Length = len(text.encode("utf-16-le")) // 2
				entry = {"utf16Length": utf16Length, "pythonLength": len(text)}
				size = wintypes.SIZE()
				try:
					ok = bool(
						gdi32.GetTextExtentPoint32W(
							self.hMeasureDc,
							text,
							utf16Length,
							ctypes.byref(size),
						),
					)
					entry["ok"] = ok
					entry["width"] = int(size.cx)
					entry["height"] = int(size.cy)
				except Exception as exc:
					entry["ok"] = False
					entry["errorType"] = type(exc).__name__
				self.measurements[label] = entry
		finally:
			if oldFont:
				gdi32.SelectObject(self.hMeasureDc, oldFont)
			self.measurements["setupOk"] = True

	def _drawNativeText(self, hdc):
		if not self.gdi32 or not self.hFont:
			return
		gdi32 = self.gdi32
		text = "P\u0159\u00edli\u0161 \U0001F600 \u05e9\u05dc\u05d5\u05dd"
		utf16Length = len(text.encode("utf-16-le")) // 2
		oldFont = gdi32.SelectObject(hdc, self.hFont)
		try:
			gdi32.SetBkMode(hdc, 1)
			gdi32.SetTextColor(hdc, 0x00000000)
			ok = bool(gdi32.TextOutW(hdc, 20, 170, text, utf16Length))
			self.gdiTextRender = {
				"ok": ok,
				"utf16Length": utf16Length,
				"threadIsRenderThread": threading.get_ident() == self.threadId,
			}
		except Exception as exc:
			self.gdiTextRender = {
				"ok": False,
				"errorType": type(exc).__name__,
			}
		finally:
			if oldFont:
				gdi32.SelectObject(hdc, oldFont)

	def _threadMain(self):
		self.threadId = threading.get_ident()
		self.startedAt = time.monotonic()
		try:
			self._ensureGdiPlusAtStart()
			self._setupGdiText()
			self._measureTexts()
			window = _RenderWindow(self)
			self.window = window
			self.windowHandle = window.handle
			self.windowThreadId = threading.get_ident()
			self.windowCreated = True
			try:
				self.windowLayered = bool(
					winUser.SetLayeredWindowAttributes(
						window.handle,
						self.COLOR_KEY_RGB,
						0,
						getattr(winUser, "LWA_COLORKEY", 1),
					),
				)
			except Exception:
				self.windowLayered = False
			x = -3200 if self.offscreen else 30
			y = -3200 if self.offscreen else 30
			ctypes.windll.user32.SetWindowPos(
				window.handle,
				getattr(winUser, "HWND_TOPMOST", -1),
				x,
				y,
				460,
				230,
				getattr(winUser, "SWP_NOACTIVATE", 0x10),
			)
			ctypes.windll.user32.ShowWindow(window.handle, getattr(winUser, "SW_SHOWNA", 8))
			ctypes.windll.user32.RedrawWindow(
				window.handle,
				None,
				None,
				self.RDW_INVALIDATE | self.RDW_ERASE,
			)
			self.ready = True
			message = wintypes.MSG()
			while winUser.getMessage(ctypes.byref(message), None, 0, 0) > 0:
				winUser.translateMessage(ctypes.byref(message))
				winUser.dispatchMessage(ctypes.byref(message))
		except Exception as exc:
			self.threadErrorType = type(exc).__name__
		finally:
			if self.window is not None:
				try:
					self.window.destroy()
					self.windowDestroyed = True
				except Exception:
					pass
				self.window = None
				self.windowHandle = None
			if self.gdi32 is not None:
				try:
					if self.hFont:
						self.gdi32.DeleteObject(self.hFont)
						self.hFont = None
					if self.hMeasureDc:
						self.gdi32.DeleteDC(self.hMeasureDc)
						self.hMeasureDc = None
				except Exception:
					pass
			self.threadStoppedAt = time.monotonic()
			self.done = True

	def submit(self, snapshot):
		with self.lock:
			self.snapshot = snapshot
			self.submittedSequences.append(snapshot.sequence)

	def requestRedraw(self):
		hwnd = self.windowHandle
		if not hwnd:
			return False
		try:
			return bool(
				ctypes.windll.user32.RedrawWindow(
					hwnd,
					None,
					None,
					self.RDW_INVALIDATE | self.RDW_ERASE,
				),
			)
		except Exception:
			return False

	def onPaint(self, hwnd):
		threadId = threading.get_ident()
		self.paintThreadIds.append(threadId)
		with self.lock:
			snapshot = self.snapshot
		if snapshot is not None and snapshot.sequence not in self.paintedSequences:
			self.paintedSequences.append(snapshot.sequence)
		try:
			if not self._ensureGdiPlusForPaint():
				self.paintFailureCount += 1
				return
			with winUser.paint(hwnd) as hdc:
				with winGDI.GDIPlusGraphicsContext(hdc) as graphics:
					gdiplus = ctypes.WinDLL("gdiplus", use_last_error=True)
					clearFunc = gdiplus.GdipGraphicsClear
					clearFunc.argtypes = [ctypes.c_void_p, ctypes.c_uint]
					clearFunc.restype = ctypes.c_int
					smoothingFunc = gdiplus.GdipSetSmoothingMode
					smoothingFunc.argtypes = [ctypes.c_void_p, ctypes.c_int]
					smoothingFunc.restype = ctypes.c_int
					clearFunc(ctypes.cast(graphics, ctypes.c_void_p), 0xFFFF00FF)
					smoothingFunc(ctypes.cast(graphics, ctypes.c_void_p), 3)
					with winGDI.GDIPlusPen(0xFF000000, 3, 0) as pen:
						winGDI.gdiPlusDrawRectangle(graphics, pen, 20.0, 20.0, 120.0, 60.0)
					if snapshot is not None:
						for rect in snapshot.rects:
							left, top, width, height = rect
							with winGDI.GDIPlusPen(0xFF0000FF, 2, 0) as pen:
								winGDI.gdiPlusDrawRectangle(graphics, pen, left, top, width, height)
				self._drawNativeText(hdc)
			self.paintSuccessCount += 1
		except Exception as exc:
			self.paintFailureCount += 1
			self.lastPaintErrorType = type(exc).__name__

	def stopAndJoin(self, timeout=2.0):
		if self.thread is not None and self.thread.is_alive():
			try:
				ctypes.windll.user32.PostThreadMessageW(self.thread.ident, self.WM_QUIT, 0, 0)
			except Exception:
				pass
			self.thread.join(timeout=timeout)
		return self.thread is None or not self.thread.is_alive()


class RenderProbe:
	def __init__(self, doneCallback):
		self._done = doneCallback
		self._finished = False
		self._start = time.monotonic()
		self._service = None
		self._timers = []
		self._attempts = 0
		self._faultInjectedAt = None
		self._paintSuccessBeforeFault = 0
		self._redrawAsyncOnly = True
		self._result = {
			"scenario": "render",
			"render": {},
			"measurements": {},
			"gdiTextRender": {},
		}
		try:
			import versionInfo

			self._result["environment"] = {
				"nvdaVersion": getattr(versionInfo, "version", None),
			}
		except Exception:
			self._result["environment"] = {}

	def start(self):
		self._service = _RenderService(self)
		self._service.startThread()
		self._later(50, self._awaitReady)

	def cancel(self):
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		if self._service is not None:
			self._service.stopAndJoin(timeout=1.0)

	def _later(self, milliseconds, callback):
		timer = wx.CallLater(milliseconds, self._timed, callback)
		self._timers.append(timer)
		return timer

	def _timed(self, callback):
		if self._finished:
			return
		try:
			callback()
		except Exception as exc:
			self._result["errorType"] = type(exc).__name__
			self._finish()

	def _elapsedMs(self):
		return round((time.monotonic() - self._start) * 1000, 1)

	def _awaitReady(self):
		if self._finished:
			return
		service = self._service
		if service.threadErrorType is not None:
			self._result["threadErrorType"] = service.threadErrorType
			self._finish()
			return
		if not service.ready:
			self._attempts += 1
			if self._attempts < 100:
				self._later(50, self._awaitReady)
			else:
				self._result["errorType"] = "RenderWindowNotReady"
				self._finish()
			return
		self._submitSnapshot(1)
		self._later(50, self._awaitFirstPaint)

	def _submitSnapshot(self, sequence):
		service = self._service
		snapshot = RenderSnapshot(
			sequence=sequence,
			rects=((30 + sequence, 90, 80, 40),),
			textRun="Visible run %d" % sequence,
			style=("solid", 3, 0xFFFF0000),
		)
		service.submit(snapshot)
		service.requestRedraw()
		return snapshot

	def _awaitFirstPaint(self):
		if self._finished:
			return
		service = self._service
		if 1 in service.paintedSequences and service.paintSuccessCount >= 1:
			self._paintSuccessBeforeFault = service.paintSuccessCount
			self._injectFaultAndSubmit()
			return
		self._attempts += 1
		if self._attempts < 120:
			self._later(50, self._awaitFirstPaint)
		else:
			self._result["errorType"] = "FirstPaintTimeout"
			self._finish()

	def _injectFaultAndSubmit(self):
		service = self._service
		self._faultInjectedAt = self._elapsedMs()
		self._result["render"]["faultInjected"] = True
		try:
			# Probe-only simulation of an unrelated GDI+ consumer terminating the shared token.
			winGDI.gdiPlusTerminate()
		except Exception as exc:
			self._result["render"]["faultInjectionErrorType"] = type(exc).__name__
		self._result["render"]["tokenAfterFaultInjection"] = bool(getattr(winGDI, "gdipToken", None))
		self._submitSnapshot(2)
		self._later(50, self._awaitRecoveryPaint)

	def _awaitRecoveryPaint(self):
		if self._finished:
			return
		service = self._service
		if (
			2 in service.paintedSequences
			and service.recoveryAttempts >= 1
			and service.paintSuccessCount > self._paintSuccessBeforeFault
		):
			self._submitRapidQueue()
			return
		self._attempts += 1
		if self._attempts < 140:
			self._later(50, self._awaitRecoveryPaint)
		else:
			self._result["errorType"] = "RecoveryPaintTimeout"
			self._finish()

	def _submitRapidQueue(self):
		for sequence in (3, 4):
			self._submitSnapshot(sequence)
		self._later(50, self._awaitRapidPaint)

	def _awaitRapidPaint(self):
		if self._finished:
			return
		service = self._service
		if 4 in service.paintedSequences and service.paintSuccessCount >= 3:
			self._finish()
			return
		self._attempts += 1
		if self._attempts < 100:
			self._later(50, self._awaitRapidPaint)
		else:
			self._result["errorType"] = "RapidQueuePaintTimeout"
			self._finish()

	def _finish(self):
		if self._finished:
			return
		self._finished = True
		for timer in self._timers:
			try:
				timer.Stop()
			except Exception:
				pass
		service = self._service
		if service is None:
			self._result["ok"] = False
			self._done(self._result)
			return
		threadStopped = service.stopAndJoin(timeout=2.0)
		joinMs = None
		if service.threadStoppedAt is not None and service.startedAt is not None:
			joinMs = round((service.threadStoppedAt - service.startedAt) * 1000, 1)
		snapshot = service.snapshot
		self._result["render"].update(
			{
				"windowCreated": service.windowCreated,
				"windowLayered": service.windowLayered,
				"windowDestroyed": service.windowDestroyed,
				"renderThreadId": service.threadId,
				"mainThreadId": service.mainThreadId,
				"windowThreadIsRenderThread": service.windowCreated
				and getattr(service, "windowThreadId", None) == service.threadId,
				"allPaintsOnRenderThread": bool(service.paintThreadIds)
				and all(threadId == service.threadId for threadId in service.paintThreadIds),
				"paintThreadIds": list(service.paintThreadIds),
				"paintCount": len(service.paintThreadIds),
				"paintSuccessCount": service.paintSuccessCount,
				"paintFailureCount": service.paintFailureCount,
				"lastPaintErrorType": service.lastPaintErrorType,
				"gdiPlusInitiallyActive": service.gdiPlusInitiallyActive,
				"gdiPlusInitCount": service.gdiPlusInitCount,
				"gdiPlusTokenActiveAfterStop": bool(getattr(winGDI, "gdipToken", None)),
				"serviceGdiPlusTerminateCalls": service.serviceTerminateCallCount,
				"faultDetected": service.faultDetected,
				"recoveryAttempts": service.recoveryAttempts,
				"recovered": service.recovered,
				"paintSuccessBeforeFault": self._paintSuccessBeforeFault,
				"paintSuccessAfterFault": service.paintSuccessCount - self._paintSuccessBeforeFault,
				"faultInjectedAtMs": self._faultInjectedAt,
				"submittedSequences": list(service.submittedSequences),
				"paintedSequences": list(service.paintedSequences),
				"latestSnapshotType": type(snapshot).__name__ if snapshot is not None else None,
				"snapshotIsTuple": isinstance(snapshot, tuple) if snapshot is not None else False,
				"snapshotContainsOnlyPrimitives": self._onlyPrimitives(snapshot),
				"usedSynchronousCrossThreadRedraw": not self._redrawAsyncOnly,
				"usedTextInfoInPaint": False,
				"threadStopped": threadStopped,
				"threadErrorType": service.threadErrorType,
				"renderThreadLifetimeMs": joinMs,
			},
		)
		self._result["measurements"] = service.measurements
		self._result["gdiTextRender"] = service.gdiTextRender
		self._result["ok"] = service.threadErrorType is None
		self._done(self._result)

	@staticmethod
	def _onlyPrimitives(value):
		if value is None or isinstance(value, (str, int, float, bool)):
			return True
		if isinstance(value, (tuple, list)):
			return all(RenderProbe._onlyPrimitives(item) for item in value)
		return False
