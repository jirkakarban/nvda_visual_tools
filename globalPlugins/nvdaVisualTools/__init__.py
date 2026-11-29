# NVDA Visual Tools add-on
# M0 compatibility spike package. This module is throwaway code: it is replaced by the real
# implementation in M1 after every M0 exit criterion passes (DESIGN.md 13/15).

import os

import addonHandler

addonHandler.initTranslation()

import config  # noqa: E402
import globalPluginHandler  # noqa: E402
import logHandler  # noqa: E402
import ui  # noqa: E402
import wx  # noqa: E402
from scriptHandler import script  # noqa: E402

from . import m0probes  # noqa: E402

log = logHandler.log

# Translators: Script category shown in NVDA's Input Gestures dialog.
SCRCAT_VISUAL_TOOLS = _("Visual Tools")

# M0: register the add-on config section early, before reading it. The real settings schema
# arrives in M1 (DESIGN.md 8). Registered as a plain dict section; M0 verifies that it survives
# config save/load and profile switches.
config.conf.spec["nvdaVisualTools"] = {
	"magnifier": {
		"enabled": "boolean(default=false)",
	},
	"coordinator": {
		"suppressBuiltIn": "boolean(default=false)",
		"builtInMagnifierSnapshot": "boolean(default=false)",
		"builtInHighlighterSnapshot": "boolean(default=false)",
	},
}


class GlobalPlugin(globalPluginHandler.GlobalPlugin):
	scriptCategory = SCRCAT_VISUAL_TOOLS

	def __init__(self):
		super().__init__()
		log.info("M0PROBE|plugin-init")
		m0probes.on_plugin_init(self)
		# Probes run once the vision framework has finished postGuiInit and providers are active.
		wx.CallLater(8000, m0probes.run_probes)

	def terminate(self):
		log.info("M0PROBE|plugin-terminate")
		m0probes.on_plugin_terminate(self)
		super().terminate()

	@script(
		description=_("Toggles the Visual Tools magnifier"),
		category=SCRCAT_VISUAL_TOOLS,
		gesture="kb:NVDA+shift+w",
	)
	def script_toggleMagnifier(self, gesture):
		if m0probes.addon_magnifier_enabled():
			m0probes.logp("route", target="addon", action="toggle")
			ui.message(_("Visual Tools magnifier"))
		else:
			m0probes.logp("route", target="builtin", action="delegate")
			# Public delegation path (DESIGN.md 7.7): no _magnifier import.
			from globalCommands import commands

			commands.script_toggleMagnifier(gesture)
