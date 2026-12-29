# SPDX-License-Identifier: GPL-2.0-or-later
"""Screen Curtain fail-closed semantics of nvdaCompat with an isolated logHandler stub.

nvdaCompat guards every NVDA import with try/except, so the real module loads standalone
with only a logHandler stub; just read-only DLL prototypes are bound at import time. Each
test loads a fresh module instance so the module-global warn-once flag starts clean.
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
_MODULE_PATH = ROOT / "addon/globalPlugins/nvdaVisualTools/nvdaCompat.py"
_UNAVAILABLE_WARNING = "Visual Tools: screenCurtain module unavailable"


class _RecordingLog:
	def __init__(self):
		self.calls = []

	def namespace(self):
		recorder = self

		def record(level):
			return lambda message, *args, **kwargs: recorder.calls.append((level, message))

		return SimpleNamespace(
			debug=lambda *args, **kwargs: None,
			debugWarning=record("debugWarning"),
			info=lambda *args, **kwargs: None,
			warning=record("warning"),
			error=lambda *args, **kwargs: None,
			exception=lambda *args, **kwargs: None,
		)

	def warnings(self, prefix):
		return [call for call in self.calls if call[0] == "warning" and call[1].startswith(prefix)]


def _loadNvdaCompat():
	"""Load the real nvdaCompat standalone, recording log calls via a logHandler stub."""
	recorder = _RecordingLog()
	logHandler = types.ModuleType("logHandler")
	logHandler.log = recorder.namespace()
	saved = sys.modules.get("logHandler")
	sys.modules["logHandler"] = logHandler
	try:
		spec = importlib.util.spec_from_file_location("vt_test_nvdaCompat", _MODULE_PATH)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	finally:
		if saved is None:
			sys.modules.pop("logHandler", None)
		else:
			sys.modules["logHandler"] = saved
	return module, recorder


class ScreenCurtainTests(unittest.TestCase):
	def setUp(self):
		self.module, self.log = _loadNvdaCompat()

	def _unavailabilityWarnings(self):
		return self.log.warnings(_UNAVAILABLE_WARNING)

	def test_missing_module_fails_closed_and_warns_only_once(self):
		self.assertIsNone(self.module.screenCurtainModule)
		self.assertTrue(self.module.screenCurtainEnabled())
		self.assertTrue(self.module.screenCurtainEnabled())
		self.assertTrue(self.module.screenCurtainEnabled())
		warnings = self._unavailabilityWarnings()
		self.assertEqual(len(warnings), 1)
		self.assertIn("treating Screen Curtain as active", warnings[0][1])

	def test_warned_flag_is_sticky_for_the_loaded_instance(self):
		# After the first unavailability warning, later unavailability on the same module
		# instance must stay silent even when a valid state was read in between.
		self.assertTrue(self.module.screenCurtainEnabled())
		self.module.screenCurtainModule = SimpleNamespace(screenCurtain=SimpleNamespace(enabled=False))
		self.assertFalse(self.module.screenCurtainEnabled())
		self.module.screenCurtainModule = None
		self.assertTrue(self.module.screenCurtainEnabled())
		self.assertEqual(len(self._unavailabilityWarnings()), 1)

	def test_enabled_property_error_fails_closed(self):
		class ExplodingCurtain:
			@property
			def enabled(self):
				raise RuntimeError("synthetic curtain state failure")

		self.module.screenCurtainModule = SimpleNamespace(screenCurtain=ExplodingCurtain())
		self.assertTrue(self.module.screenCurtainEnabled())
		# Reading the state failed; the unavailability warning stays unrelated to it.
		self.assertEqual(self._unavailabilityWarnings(), [])

	def test_uninitialized_controller_cannot_be_active(self):
		# The module loaded but no controller instance exists, so the curtain cannot be on.
		self.module.screenCurtainModule = SimpleNamespace(screenCurtain=None)
		self.assertFalse(self.module.screenCurtainEnabled())
		self.assertEqual(self._unavailabilityWarnings(), [])

	def test_controller_state_is_reported_faithfully(self):
		self.module.screenCurtainModule = SimpleNamespace(screenCurtain=SimpleNamespace(enabled=True))
		self.assertTrue(self.module.screenCurtainEnabled())
		self.module.screenCurtainModule.screenCurtain.enabled = False
		self.assertFalse(self.module.screenCurtainEnabled())

	def test_guarded_surface_reports_unavailable_without_real_nvda(self):
		# Loading in isolation leaves every guarded NVDA import unavailable; the
		# availability probes must degrade quietly instead of raising.
		self.assertFalse(self.module.magnificationAvailable())
		self.assertFalse(self.module.gdiPlusAvailable())
		self.assertFalse(self.module.gdiPlusTokenActive())
		self.assertFalse(self.module.hasUiAccess())


if __name__ == "__main__":
	unittest.main()
