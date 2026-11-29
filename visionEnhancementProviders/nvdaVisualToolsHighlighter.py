# NVDA Visual Tools highlighter provider.
# M0 compatibility-spike stub: no drawing and no event handling yet. Replaced by the real
# provider in M3 (DESIGN.md 6).

import os

import addonHandler

addonHandler.initTranslation()

from vision import providerBase

from logHandler import log

PROBE = "M0PROBE|"


class NVTProviderSettings(providerBase.VisionEnhancementProviderSettings):
	@classmethod
	def getId(cls) -> str:
		return "nvdaVisualToolsHighlighter"

	@classmethod
	def getDisplayName(cls) -> str:
		# Translators: Name of the Visual Tools outline highlighting provider.
		return _("Visual Tools Highlight")

	def _get_supportedSettings(self):
		return []


class VisionEnhancementProvider(providerBase.VisionEnhancementProvider):
	"""No-op M0 provider used to verify discovery, lifecycle, and exclusivity mechanics."""

	@classmethod
	def getSettings(cls) -> NVTProviderSettings:
		return NVTProviderSettings()

	@classmethod
	def canStart(cls) -> bool:
		return True

	def __init__(self):
		log.info(PROBE + "provider-init")
		import globalVars

		if os.path.exists(os.path.join(globalVars.appArgs.configPath, "m0-fail-provider")):
			raise RuntimeError("M0 forced provider __init__ failure")
		self._active = True

	def terminate(self):
		log.info(PROBE + "provider-terminate")
		self._active = False

	def registerEventExtensionPoints(self, extensionPoints):
		log.info(PROBE + "provider-register-extension-points")
