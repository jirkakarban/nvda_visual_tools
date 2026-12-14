"""Pure-logic tests for the magnifier (no NVDA imports).

Run from the repo root:  python -m unittest discover -s tests
"""

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name, relativePath):
	import importlib.util

	spec = importlib.util.spec_from_file_location(name, ROOT / relativePath)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


geometry = _load("vt_geometry", "addon/globalPlugins/nvdaVisualTools/magnifier/geometry.py")
filters = _load("vt_filters", "addon/globalPlugins/nvdaVisualTools/magnifier/filterHandler.py")
trackingHealth = _load(
	"vt_trackingHealth",
	"addon/globalPlugins/nvdaVisualTools/magnifier/trackingHealth.py",
)


class GeometryTests(unittest.TestCase):
	def test_center_source_rect(self):
		self.assertEqual(geometry.centerSourceRect(960, 540, 1920, 1080, 200), (480, 270, 960, 540))

	def test_center_clamps_at_edges(self):
		self.assertEqual(geometry.centerSourceRect(0, 0, 1920, 1080, 200), (0, 0, 960, 540))
		self.assertEqual(geometry.centerSourceRect(1920, 1080, 1920, 1080, 200), (960, 540, 960, 540))

	def test_center_no_clamp(self):
		left, top, width, height = geometry.centerSourceRect(0, 0, 1920, 1080, 200, clamp=False)
		self.assertLess(left, 0)
		self.assertLess(top, 0)
		self.assertEqual((width, height), (960, 540))

	def test_relative_source_preserves_pointer_position(self):
		left, top, width, height = geometry.relativeSourceRect(960, 540, 1920, 1080, 200)
		self.assertEqual((width, height), (960, 540))
		self.assertGreaterEqual(left, 0)
		self.assertGreaterEqual(top, 0)

	def test_pan_source_rect(self):
		left, top, width, height = geometry.panSourceRect(480, 270, 960, 540, 1920, 1080, 10, 0)
		self.assertEqual((left, top, width, height), (576, 270, 960, 540))
		left, top, _, _ = geometry.panSourceRect(480, 270, 960, 540, 1920, 1080, -100, -100)
		self.assertEqual((left, top), (0, 0))

	def test_edge_source_rect(self):
		self.assertEqual(geometry.edgeSourceRect("right", 960, 540, 1920, 1080), (960, 0, 960, 540))
		self.assertEqual(geometry.edgeSourceRect("bottom", 960, 540, 1920, 1080), (0, 540, 960, 540))


class FilterTests(unittest.TestCase):
	def test_matrices_are_5x5(self):
		for name in filters.ORDER:
			self.assertEqual(len(filters.matrixFor(name)), 25, name)

	def test_cycle_order(self):
		self.assertEqual(filters.nextFilter("normal"), "grayscale")
		self.assertEqual(filters.nextFilter("grayscale"), "inverted")
		self.assertEqual(filters.nextFilter("inverted"), "normal")
		self.assertEqual(filters.nextFilter("unknown"), "normal")

	def test_unknown_matrix_falls_back(self):
		self.assertEqual(filters.matrixFor("unknown"), filters.NORMAL)

	def test_filter_change_rate_limit(self):
		self.assertEqual(filters.PREVENT_THREE_HZ_FLASH_MS, 200)
		self.assertTrue(filters.filterChangeAllowed(None, 10.0))
		self.assertFalse(filters.filterChangeAllowed(10.0, 10.199))
		self.assertTrue(filters.filterChangeAllowed(10.0, 10.2))
		self.assertTrue(filters.filterChangeAllowed(10.0, 10.5))


class TrackingHealthTests(unittest.TestCase):
	def test_announces_once_after_continuous_unavailability(self):
		health = trackingHealth.TrackingHealth()
		self.assertFalse(health.update(False, 0.0))
		self.assertFalse(health.update(False, 0.9))
		self.assertTrue(health.update(False, 1.0))
		self.assertFalse(health.update(False, 5.0))

	def test_available_sample_resets_failure_period(self):
		health = trackingHealth.TrackingHealth()
		self.assertFalse(health.update(False, 0.0))
		self.assertTrue(health.update(False, 1.0))
		self.assertFalse(health.update(True, 1.1))
		self.assertFalse(health.update(False, 1.2))
		self.assertFalse(health.update(False, 2.1))
		self.assertTrue(health.update(False, 2.2))

	def test_reset_clears_pending_period(self):
		health = trackingHealth.TrackingHealth()
		self.assertFalse(health.update(False, 0.0))
		health.reset()
		self.assertFalse(health.update(False, 5.0))
		self.assertTrue(health.update(False, 6.0))


if __name__ == "__main__":
	unittest.main()
