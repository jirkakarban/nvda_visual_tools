# SPDX-License-Identifier: GPL-2.0-or-later
"""Thread-confined GDI font ownership and bounded text measurement.

Instances never cross threads: the main thread owns one for Ticker clock measurement
and the render thread owns one for Ticker painting. Both use the same font/DPI
parameters and UTF-16 measurement rules so word widths agree.
"""

from collections import OrderedDict
import ctypes
from ctypes import wintypes

DEFAULT_WIDTH_CACHE_LIMIT = 4096


class _TextMetricW(ctypes.Structure):
	_fields_ = [
		("tmHeight", wintypes.LONG),
		("tmAscent", wintypes.LONG),
		("tmDescent", wintypes.LONG),
		("tmInternalLeading", wintypes.LONG),
		("tmExternalLeading", wintypes.LONG),
		("tmAveCharWidth", wintypes.LONG),
		("tmMaxCharWidth", wintypes.LONG),
		("tmWeight", wintypes.LONG),
		("tmOverhang", wintypes.LONG),
		("tmDigitizedAspectX", wintypes.LONG),
		("tmDigitizedAspectY", wintypes.LONG),
		("tmFirstChar", wintypes.WCHAR),
		("tmLastChar", wintypes.WCHAR),
		("tmDefaultChar", wintypes.WCHAR),
		("tmBreakChar", wintypes.WCHAR),
		("tmItalic", wintypes.BYTE),
		("tmUnderlined", wintypes.BYTE),
		("tmStruckOut", wintypes.BYTE),
		("tmPitchAndFamily", wintypes.BYTE),
		("tmCharSet", wintypes.BYTE),
	]


class GdiFontMetrics:
	"""Owns one compatible DC and font with a bounded LRU width cache."""

	def __init__(self, cacheLimit=DEFAULT_WIDTH_CACHE_LIMIT):
		self._gdi32 = None
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache = OrderedDict()
		self._cacheLimit = max(1, int(cacheLimit))
		self._spaceWidth = 0
		self._fontHeight = 0
		self._measureCalls = 0
		self._drawCalls = 0

	@property
	def fontKey(self):
		return self._fontKey

	@property
	def widthCacheSize(self):
		return len(self._widthCache)

	@property
	def measureCalls(self):
		return self._measureCalls

	@property
	def drawCalls(self):
		return self._drawCalls

	@property
	def spaceWidth(self):
		return self._spaceWidth

	@property
	def fontHeight(self):
		return self._fontHeight

	def _load(self):
		if self._gdi32 is not None:
			return self._gdi32
		gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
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
		gdi32.TextOutW.argtypes = [
			wintypes.HDC,
			ctypes.c_int,
			ctypes.c_int,
			wintypes.LPCWSTR,
			ctypes.c_int,
		]
		gdi32.TextOutW.restype = wintypes.BOOL
		gdi32.GetTextMetricsW.argtypes = [wintypes.HDC, ctypes.POINTER(_TextMetricW)]
		gdi32.GetTextMetricsW.restype = wintypes.BOOL
		self._gdi32 = gdi32
		return gdi32

	def _ensureDc(self):
		gdi32 = self._load()
		if self._hDc:
			return True
		self._hDc = gdi32.CreateCompatibleDC(None)
		return bool(self._hDc)

	def _utf16Length(self, text):
		try:
			return len(text.encode("utf-16-le")) // 2
		except Exception:
			return None

	def _measureUncached(self, text):
		gdi32 = self._gdi32
		if gdi32 is None or not self._hDc or not self._hFont:
			return None
		length = self._utf16Length(text)
		if length is None:
			return None
		size = wintypes.SIZE()
		try:
			if not gdi32.GetTextExtentPoint32W(self._hDc, text, length, ctypes.byref(size)):
				return None
		except Exception:
			return None
		width = int(size.cx)
		height = int(size.cy)
		if width < 0 or height < 0:
			return None
		return width, height

	def _afterFontSelected(self):
		"""Subclass hook run after selecting a font and measuring its space width."""
		return True

	def _restorePreviousFont(self, oldSelectedFont, hFont, previousFont, previousKey):
		gdi32 = self._gdi32
		try:
			if oldSelectedFont:
				gdi32.SelectObject(self._hDc, oldSelectedFont)
		except Exception:
			pass
		try:
			gdi32.DeleteObject(hFont)
		except Exception:
			pass
		self._hFont = previousFont
		self._fontKey = previousKey

	def setFont(self, fontFamily, fontSizePt, dpi):
		key = (str(fontFamily), int(fontSizePt), int(dpi))
		if key == self._fontKey and self._hFont:
			return True
		if not self._ensureDc():
			return False
		gdi32 = self._gdi32
		height = -max(1, int(round(float(fontSizePt) * float(dpi) / 72.0)))
		hFont = gdi32.CreateFontW(
			height,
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
			str(fontFamily),
		)
		if not hFont:
			return False
		oldFont = gdi32.SelectObject(self._hDc, hFont)
		if oldFont == 0 or oldFont == -1:
			gdi32.DeleteObject(hFont)
			return False
		previousFont = self._hFont
		previousKey = self._fontKey
		self._hFont = hFont
		self._fontKey = key
		probe = self._measureUncached(" ")
		if probe is None:
			self._restorePreviousFont(oldFont, hFont, previousFont, previousKey)
			return False
		spaceWidth, textHeight = int(probe[0]), int(probe[1])
		if textHeight <= 0:
			try:
				textHeight = max(1, int(round(float(key[1]) * float(key[2]) / 72.0)))
			except Exception:
				textHeight = max(1, spaceWidth)
		if spaceWidth <= 0:
			spaceWidth = max(1, textHeight // 4)
		self._spaceWidth = max(0, spaceWidth)
		self._fontHeight = textHeight
		if not self._afterFontSelected():
			self._restorePreviousFont(oldFont, hFont, previousFont, previousKey)
			self._spaceWidth = 0
			self._fontHeight = 0
			return False
		if previousFont:
			try:
				gdi32.DeleteObject(previousFont)
			except Exception:
				pass
		self._widthCache.clear()
		return True

	def measure(self, text, *, cache=True):
		if not isinstance(text, str) or not text:
			return None
		if self._gdi32 is None or not self._hDc or not self._hFont:
			return None
		if cache and text in self._widthCache:
			value = self._widthCache.pop(text)
			self._widthCache[text] = value
			return value
		self._measureCalls += 1
		value = self._measureUncached(text)
		if value is None:
			return None
		if cache:
			self._widthCache[text] = value
			while len(self._widthCache) > self._cacheLimit:
				self._widthCache.popitem(last=False)
		return value

	def width(self, text):
		value = self.measure(text)
		if value is None:
			return None
		return int(value[0])

	def drawRun(self, hdc, items, y, colorRef):
		gdi32 = self._gdi32
		if gdi32 is None or not self._hFont or not self._hDc:
			return False
		oldFont = gdi32.SelectObject(hdc, self._hFont)
		if oldFont == 0 or oldFont == -1:
			return False
		ok = True
		try:
			gdi32.SetBkMode(hdc, 1)
			gdi32.SetTextColor(hdc, colorRef)
			for text, x in items:
				length = self._utf16Length(text)
				if length is None:
					ok = False
					break
				self._drawCalls += 1
				if not gdi32.TextOutW(hdc, int(round(x)), int(y), text, length):
					ok = False
					break
		finally:
			try:
				gdi32.SelectObject(hdc, oldFont)
			except Exception:
				pass
		return ok

	def invalidateFont(self):
		if self._fontKey is None and self._hFont is None and self._hDc is None:
			return
		gdi32 = self._gdi32
		if gdi32 is not None:
			if self._hDc:
				try:
					gdi32.DeleteDC(self._hDc)
				except Exception:
					pass
			if self._hFont:
				try:
					gdi32.DeleteObject(self._hFont)
				except Exception:
					pass
		self._hDc = None
		self._hFont = None
		self._fontKey = None
		self._widthCache.clear()
		self._spaceWidth = 0
		self._fontHeight = 0

	def close(self):
		self.invalidateFont()
		self._widthCache.clear()
