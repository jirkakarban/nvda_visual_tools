# SPDX-License-Identifier: GPL-2.0-or-later
"""Release bundle build checks.

Builds the real .nvda-addon with tools/build.ps1 into a temporary directory and verifies that
the artifact matches the release contract: required runtime files, compiled Czech catalog,
license/help files, manifest metadata, and no development/generated files.
"""

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD_SCRIPT = ROOT / "tools" / "build.ps1"
MANIFEST = ROOT / "addon" / "manifest.ini"
POWERSHELL = shutil.which("powershell") or shutil.which("pwsh")


def _manifest_values():
	values = {}
	for line in MANIFEST.read_text(encoding="utf-8").splitlines():
		if "=" not in line or line.lstrip().startswith("#"):
			continue
		key, value = line.split("=", 1)
		values[key.strip()] = value.strip().strip('"')
	return values


@unittest.skipUnless(sys.platform == "win32", "requires Windows and a PowerShell host")
class BundleBuildTests(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		if not POWERSHELL:
			raise unittest.SkipTest("PowerShell is not available")
		cls._tempDir = tempfile.TemporaryDirectory(prefix="vt-bundle-test-")
		cls.version = _manifest_values()["version"]
		cls.bundlePath = Path(cls._tempDir.name) / f"nvdaVisualTools-{cls.version}.nvda-addon"
		result = subprocess.run(
			[
				POWERSHELL,
				"-NoProfile",
				"-ExecutionPolicy",
				"Bypass",
				"-File",
				str(BUILD_SCRIPT),
				"-Version",
				cls.version,
				"-Output",
				str(cls.bundlePath),
			],
			cwd=str(ROOT),
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=120,
		)
		cls.buildResult = result
		cls.zipNames = []
		cls.zipFiles = []
		if result.returncode == 0 and cls.bundlePath.is_file():
			with zipfile.ZipFile(cls.bundlePath) as zf:
				cls.zipNames = zf.namelist()
				cls.zipFiles = [name for name in cls.zipNames if not name.endswith("/")]

	@classmethod
	def tearDownClass(cls):
		if hasattr(cls, "_tempDir"):
			cls._tempDir.cleanup()

	def _requireBundle(self):
		self.assertEqual(
			self.buildResult.returncode,
			0,
			f"build.ps1 failed:\n{self.buildResult.stdout}\n{self.buildResult.stderr}",
		)
		self.assertTrue(self.bundlePath.is_file(), "bundle output was not created")

	def test_bundle_builds_with_required_runtime_files(self):
		self._requireBundle()
		expected = {
			"manifest.ini",
			"installTasks.py",
			"COPYING.txt",
			"locale/cs/manifest.ini",
			"locale/cs/LC_MESSAGES/nvda.mo",
		}
		for folder in ("globalPlugins", "visionEnhancementProviders"):
			for path in (ROOT / "addon" / folder).rglob("*.py"):
				if "__pycache__" in path.parts:
					continue
				expected.add(path.relative_to(ROOT / "addon").as_posix())
		for path in (ROOT / "addon" / "doc").rglob("*.html"):
			expected.add(path.relative_to(ROOT / "addon").as_posix())
		missing = sorted(expected - set(self.zipFiles))
		self.assertEqual(missing, [], "bundle is missing runtime files")

	def test_bundle_excludes_development_and_generated_files(self):
		self._requireBundle()
		problems = []
		for name in self.zipFiles:
			parts = name.split("/")
			if name.startswith("/") or ".." in parts or ":" in name:
				problems.append(f"unsafe path: {name}")
				continue
			for forbiddenPart in ("tests", "tools", "docs", ".git", "__pycache__"):
				if forbiddenPart in parts:
					problems.append(f"development directory in bundle: {name}")
			if name.endswith((".po", ".pot", ".pyc", ".pyo", ".bak", ".orig", ".po~", ".mo~")):
				problems.append(f"generated/source catalog file in bundle: {name}")
		self.assertEqual(problems, [])
		self.assertIn("COPYING.txt", self.zipFiles, "GPL license file must be bundled")

	def test_bundle_manifest_and_compiled_catalog(self):
		self._requireBundle()
		with zipfile.ZipFile(self.bundlePath) as zf:
			bundledManifest = zf.read("manifest.ini").decode("utf-8")
			self.assertEqual(bundledManifest.replace("\r\n", "\n"), MANIFEST.read_text(encoding="utf-8").replace("\r\n", "\n"))
			mo = zf.read("locale/cs/LC_MESSAGES/nvda.mo")
			self.assertGreater(len(mo), 1000)
			# GNU gettext .mo magic (0x950412de, little-endian).
			self.assertEqual(mo[:4], b"\xde\x12\x04\x95")
			enHelp = zf.read("doc/en/readme.html").decode("utf-8")
			csHelp = zf.read("doc/cs/readme.html").decode("utf-8")
			self.assertIn('lang="en"', enHelp)
			self.assertIn('lang="cs"', csHelp)
		values = _manifest_values()
		self.assertEqual(values["name"], "nvdaVisualTools")
		self.assertEqual(values["version"], self.version)
		self.assertRegex(values["minimumNVDAVersion"], r"^\d{4}\.\d+\.\d+$")
		self.assertRegex(values["lastTestedNVDAVersion"], r"^\d{4}\.\d+\.\d+$")
		self.assertTrue(values["docFileName"])

	def test_build_rejects_version_mismatch(self):
		if not POWERSHELL:
			self.skipTest("PowerShell is not available")
		badVersion = "9.9.9" if self.version != "9.9.9" else "8.8.8"
		badOutput = Path(self._tempDir.name) / "bad-version.nvda-addon"
		result = subprocess.run(
			[
				POWERSHELL,
				"-NoProfile",
				"-ExecutionPolicy",
				"Bypass",
				"-File",
				str(BUILD_SCRIPT),
				"-Version",
				badVersion,
				"-Output",
				str(badOutput),
			],
			cwd=str(ROOT),
			capture_output=True,
			text=True,
			encoding="utf-8",
			errors="replace",
			timeout=120,
		)
		self.assertNotEqual(result.returncode, 0)
		self.assertFalse(badOutput.exists(), "mismatched version must not produce a bundle")


if __name__ == "__main__":
	unittest.main()
