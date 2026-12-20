# SPDX-License-Identifier: GPL-2.0-or-later
"""Full-screen color-effect matrices for the Magnification API."""

NORMAL = (
	1.0, 0.0, 0.0, 0.0, 0.0,
	0.0, 1.0, 0.0, 0.0, 0.0,
	0.0, 0.0, 1.0, 0.0, 0.0,
	0.0, 0.0, 0.0, 1.0, 0.0,
	0.0, 0.0, 0.0, 0.0, 1.0,
)

# Luminance weights (ITU-R BT.601) applied to each output channel.
GRAYSCALE = (
	0.299, 0.587, 0.114, 0.0, 0.0,
	0.299, 0.587, 0.114, 0.0, 0.0,
	0.299, 0.587, 0.114, 0.0, 0.0,
	0.0, 0.0, 0.0, 1.0, 0.0,
	0.0, 0.0, 0.0, 0.0, 1.0,
)

INVERTED = (
	-1.0, 0.0, 0.0, 0.0, 1.0,
	0.0, -1.0, 0.0, 0.0, 1.0,
	0.0, 0.0, -1.0, 0.0, 1.0,
	0.0, 0.0, 0.0, 1.0, 0.0,
	0.0, 0.0, 0.0, 0.0, 1.0,
)

MATRICES = {
	"normal": NORMAL,
	"grayscale": GRAYSCALE,
	"inverted": INVERTED,
}

ORDER = ("normal", "grayscale", "inverted")

#: Minimum time between visual color-filter changes. Mirrors NVDA's own three-flash limiter
#: (utils.debounce.PREVENT_THREE_HZ_FLASH_MS) to avoid rapid full-screen flashing.
PREVENT_THREE_HZ_FLASH_MS = 200


def nextFilter(name):
	try:
		index = ORDER.index(name)
	except ValueError:
		return "normal"
	return ORDER[(index + 1) % len(ORDER)]


def matrixFor(name):
	return MATRICES.get(name, NORMAL)


def filterChangeAllowed(lastChangeSeconds, nowSeconds, minIntervalMs=PREVENT_THREE_HZ_FLASH_MS):
	"""Return True when a new full-screen color-filter change is allowed."""
	if lastChangeSeconds is None:
		return True
	# Small tolerance for binary floating-point representation of the monotonic timestamps.
	return (nowSeconds - lastChangeSeconds) * 1000.0 >= minIntervalMs - 1e-6
