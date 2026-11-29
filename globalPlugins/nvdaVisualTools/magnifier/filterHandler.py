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


def nextFilter(name):
	try:
		index = ORDER.index(name)
	except ValueError:
		return "normal"
	return ORDER[(index + 1) % len(ORDER)]


def matrixFor(name):
	return MATRICES.get(name, NORMAL)
