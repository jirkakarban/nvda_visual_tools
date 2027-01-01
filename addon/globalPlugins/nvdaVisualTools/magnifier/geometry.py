# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure geometry for the full-screen magnifier (no NVDA imports; unit-testable)."""


def _clamp(value, low, high):
	if high < low:
		return low
	return max(low, min(value, high))


def centerSourceRect(centerX, centerY, displayWidth, displayHeight, zoomPercent, clamp=True):
	"""Return (left, top, width, height) of the source rectangle centered on a point."""
	ratio = max(1.0, zoomPercent / 100.0)
	width = int(round(displayWidth / ratio))
	height = int(round(displayHeight / ratio))
	left = int(round(centerX - width / 2))
	top = int(round(centerY - height / 2))
	if clamp:
		left = _clamp(left, 0, displayWidth - width)
		top = _clamp(top, 0, displayHeight - height)
	return left, top, width, height


def relativeSourceRect(mouseX, mouseY, displayWidth, displayHeight, zoomPercent, margin=None):
	"""Return the source rectangle preserving the pointer's relative position inside the view."""
	ratio = max(1.0, zoomPercent / 100.0)
	width = int(round(displayWidth / ratio))
	height = int(round(displayHeight / ratio))
	if margin is None:
		margin = int(ratio * 10)
	left = int(round(mouseX - (mouseX / displayWidth) * (width - margin)))
	top = int(round(mouseY - (mouseY / displayHeight) * (height - margin)))
	left = _clamp(left, 0, displayWidth - width)
	top = _clamp(top, 0, displayHeight - height)
	return left, top, width, height


def panSourceRect(left, top, width, height, displayWidth, displayHeight, dxPercent, dyPercent):
	"""Move the source rectangle by a percentage of its own size, clamped to the display."""
	dx = int(round(width * dxPercent / 100.0))
	dy = int(round(height * dyPercent / 100.0))
	newLeft = _clamp(left + dx, 0, displayWidth - width)
	newTop = _clamp(top + dy, 0, displayHeight - height)
	return newLeft, newTop, width, height


def includeSourceRect(x, y, left, top, width, height, displayWidth, displayHeight):
	"""Shift the source rectangle minimally so it contains a point, clamped to the display.

	Used for scroll drift: when a tracked position that moved without any NVDA event (for
	example the focused item of a wheel-scrolled list) reaches the edge of the magnified
	view, the view follows with the smallest shift that keeps the position visible instead
	of jumping to re-center it.
	"""
	newLeft = left
	newTop = top
	if x < left:
		newLeft = x
	elif x >= left + width:
		newLeft = x - width + 1
	if y < top:
		newTop = y
	elif y >= top + height:
		newTop = y - height + 1
	newLeft = _clamp(newLeft, 0, displayWidth - width)
	newTop = _clamp(newTop, 0, displayHeight - height)
	return newLeft, newTop, width, height


def edgeSourceRect(edge, width, height, displayWidth, displayHeight):
	"""Return the source rectangle aligned to a display edge."""
	left = 0
	top = 0
	if edge == "right":
		left = max(0, displayWidth - width)
	elif edge == "bottom":
		top = max(0, displayHeight - height)
	elif edge == "left":
		left = 0
	elif edge == "top":
		top = 0
	return left, top, width, height
