"""M0 compatibility-spike probes.

THROWAWAY CODE. Delete this module and its call sites before starting M1.
Evidence is written to the NVDA log as ``M0PROBE|...`` lines (run NVDA with ``-f`` and ``-l 10``).
"""

import importlib
import os
import sys
import traceback

import config
import globalVars
import logHandler
import ui

log = logHandler.log

PREFIX = "M0PROBE|"


def _scenario_from_disk():
	"""The launcher cannot pass environment variables through the NVDA UIAccess launcher, so the
	scenario is written next to the scratch config (set by tools/m0/run.ps1)."""
	try:
		path = os.path.join(globalVars.appArgs.configPath, "m0-scenario.txt")
		with open(path, encoding="utf-8-sig") as handle:
			return handle.read().strip() or "none"
	except OSError:
		return os.environ.get("NVT_M0_SCENARIO", "none")


_scenario = _scenario_from_disk()
_state = {
	"snapshotMagnifier": None,
	"snapshotHighlighter": None,
	"suppressMagnifier": False,
	"suppressHighlighter": False,
	"saveGuardRegistered": False,
}

# Public import surface used by the design (DESIGN.md 16.2). Everything must import without
# touching _magnifier. Update this list only from the design's table.
PUBLIC_IMPORTS = [
	"winBindings.magnification",
	"winGDI",
	"windowUtils",
	"vision.util",
	"vision.handler",  # module is vision.visionHandler; "vision.handler" is the instance attribute
	"systemUtils",
	"winAPI.secureDesktop",
	"globalCommands",
]


def logp(kind, **fields):
	parts = [PREFIX + kind]
	parts.extend(f"{key}={value}" for key, value in fields.items())
	log.info(" ".join(parts))


# --- config helpers -------------------------------------------------------------------------


def _to_bool(value):
	"""Config values from [vision][[__many__]] can surface as strings; never trust truthiness."""
	if isinstance(value, bool):
		return value
	if isinstance(value, str):
		return value.strip().lower() in ("true", "1", "yes", "on")
	return bool(value)


def _read(path, default=None):
	"""Read a nested config value without raising when the section/key is absent."""
	node = config.conf
	for key in path:
		try:
			if key not in node:
				return default
			node = node[key]
		except Exception:
			return default
	try:
		return node
	except Exception:
		return default


def addon_magnifier_enabled():
	return _to_bool(_read(["nvdaVisualTools", "magnifier", "enabled"], False))


def addon_highlighter_enabled():
	return _to_bool(_read(["vision", "nvdaVisualToolsHighlighter", "enabled"], False))


def builtin_magnifier_enabled():
	return _to_bool(_read(["magnifier", "enabled"], False))


def builtin_highlighter_enabled():
	return _to_bool(_read(["vision", "NVDAHighlighter", "enabled"], False))


# --- save guard -----------------------------------------------------------------------------


def _on_pre_save():
	"""Persist the user's real built-in state, never the session-suppressed value (D5)."""
	if _state["suppressMagnifier"] and _state["snapshotMagnifier"] is not None:
		config.conf["magnifier"]["enabled"] = _state["snapshotMagnifier"]
	if _state["suppressHighlighter"] and _state["snapshotHighlighter"] is not None:
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = _state["snapshotHighlighter"]


def _on_post_save():
	if _state["suppressMagnifier"]:
		config.conf["magnifier"]["enabled"] = False
	if _state["suppressHighlighter"]:
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = False


def _register_save_guard():
	if not _state["saveGuardRegistered"]:
		config.pre_configSave.register(_on_pre_save)
		config.post_configSave.register(_on_post_save)
		_state["saveGuardRegistered"] = True


def _unregister_save_guard():
	if _state["saveGuardRegistered"]:
		config.pre_configSave.unregister(_on_pre_save)
		config.post_configSave.unregister(_on_post_save)
		_state["saveGuardRegistered"] = False


# --- lifecycle ------------------------------------------------------------------------------


def _ensure_vision_specs():
	"""The vision framework only adds the `enabled` spec when provider settings are first
	instantiated, which happens after global-plugin init. Reading a provider's `enabled` leaf
	before that caches the **raw string** (e.g. "False"), and `isEnabledInConfig()` then treats it
	as truthy. Add the boolean spec before any read (same spec the framework would add)."""
	for provider_id in ("NVDAHighlighter", "nvdaVisualToolsHighlighter"):
		try:
			config.conf["vision"][provider_id].spec.update({"enabled": "boolean(default=False)"})
		except Exception as exc:
			logp("vision-spec-error", provider=provider_id, error=f"{type(exc).__name__}: {exc}")


def on_plugin_init(plugin):
	"""Applied before the built-in magnifier and vision providers initialize (core.py order)."""
	_ensure_vision_specs()
	try:
		addon_value = config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"]
		builtin_value = config.conf["vision"]["NVDAHighlighter"]["enabled"]
	except Exception as exc:
		logp("vision-values-error", error=f"{type(exc).__name__}: {exc}")
	else:
		logp(
			"vision-values",
			addon=repr(addon_value),
			builtin=repr(builtin_value),
			addonType=type(addon_value).__name__,
			builtinType=type(builtin_value).__name__,
		)
		logp(
			"scenario",
			name=_scenario,
			env=os.environ.get("NVT_M0_SCENARIO", "MISSING"),
			addonMagnifier=addon_magnifier_enabled(),
		addonHighlighter=addon_highlighter_enabled(),
		builtinMagnifier=builtin_magnifier_enabled(),
		builtinHighlighter=builtin_highlighter_enabled(),
	)
	if addon_magnifier_enabled():
		_state["snapshotMagnifier"] = builtin_magnifier_enabled()
		_state["suppressMagnifier"] = True
		config.conf["magnifier"]["enabled"] = False
		logp("suppress", target="magnifier", snapshot=_state["snapshotMagnifier"])
	if addon_highlighter_enabled():
		_state["snapshotHighlighter"] = builtin_highlighter_enabled()
		_state["suppressHighlighter"] = True
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
		logp("suppress", target="highlighter", snapshot=_state["snapshotHighlighter"])
	if _state["suppressMagnifier"] or _state["suppressHighlighter"]:
		_register_save_guard()


def on_plugin_terminate(plugin):
	"""Restore the built-in state before NVDA saves configuration on exit."""
	_unregister_save_guard()
	if _state["suppressMagnifier"] and _state["snapshotMagnifier"] is not None:
		config.conf["magnifier"]["enabled"] = _state["snapshotMagnifier"]
	if _state["suppressHighlighter"] and _state["snapshotHighlighter"] is not None:
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = _state["snapshotHighlighter"]
	logp(
		"restore",
		magnifier=builtin_magnifier_enabled(),
		highlighter=builtin_highlighter_enabled(),
	)


# --- probes ---------------------------------------------------------------------------------


def recover_failed_highlighter():
	"""Post-start configured-vs-active check (DESIGN.md 6.7): if the add-on highlighter was
	requested but is not active, restore and start the built-in provider, announcing once."""
	if not _state["suppressHighlighter"]:
		return
	try:
		import vision

		handler = vision.handler
		active = [info.providerId for info in handler.getActiveProviderInfos()]
		if "nvdaVisualToolsHighlighter" in active:
			logp("recover-highlighter", needed=False)
			return
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
		_state["suppressHighlighter"] = False
		if "NVDAHighlighter" not in active:
			info = handler.getProviderInfo("NVDAHighlighter")
			handler.initializeProvider(info)
		ui.message(_("Visual Tools highlighting could not start; built-in Visual Highlight restored."))
		logp("recover-highlighter", needed=True, ok=True, restored="NVDAHighlighter")
	except Exception as exc:
		logp("recover-highlighter", needed=True, ok=False, error=f"{type(exc).__name__}: {exc}")


def run_probes():
	try:
		logp("probes-start")
		recover_failed_highlighter()
		probe_imports()
		probe_provider_discovery()
		probe_builtin_state()
		probe_config_roundtrip()
		if _scenario.startswith("routing"):
			probe_routing()
		if _scenario == "config":
			probe_config_nested()
		if _scenario == "profile":
			probe_profile_switch()
		if _scenario == "swap":
			probe_swap()
		if _scenario == "detect":
			probe_windows_magnifier()
		if _scenario == "render":
			probe_render()
		if _scenario == "soak":
			probe_soak_schedule()
		logp("probes-done")
	except Exception:
		log.error(PREFIX + "probes-crashed " + traceback.format_exc())


def probe_imports():
	for name in PUBLIC_IMPORTS:
		try:
			if name == "vision.handler":
				import vision

				handler = getattr(vision, "handler", None)
				if handler is None:
					raise RuntimeError("vision.handler is None")
				logp("import", name=name, ok=True, value=type(handler).__name__)
				continue
			mod = importlib.import_module(name)
			logp("import", name=name, ok=True, value=getattr(mod, "__name__", name))
		except Exception as exc:
			logp("import", name=name, ok=False, error=f"{type(exc).__name__}: {exc}")
	# Criterion #13: prove no _magnifier import exists in our own sources.
	try:
		import addonHandler
		import re

		base = addonHandler.getCodeAddon().path
		import_pattern = re.compile(r"^\s*(?:from\s+_magnifier(?:\b|\.)|import\s+_magnifier\b)")
		module_pattern = re.compile(r"sys\.modules\s*\[\s*['\"]_magnifier['\"]\s*\]")
		hits = []
		for root, _dirs, files in os.walk(base):
			for filename in files:
				if not filename.endswith(".py"):
					continue
				path = os.path.join(root, filename)
				with open(path, encoding="utf-8") as handle:
					for lineno, line in enumerate(handle, 1):
						if import_pattern.search(line) or module_pattern.search(line):
							hits.append(f"{os.path.relpath(path, base)}:{lineno}")
		logp("no-magnifier-import", ok=not hits, hits=",".join(hits) or "none")
	except Exception as exc:
		logp("no-magnifier-import", ok=False, error=f"{type(exc).__name__}: {exc}")


def probe_provider_discovery():
	try:
		import vision

		handler = vision.handler
		infos = handler.getProviderList()
		ids = [info.providerId for info in infos]
		logp("providers-available", ids=",".join(ids))
		configured = [info.providerId for info in handler.getConfiguredProviderInfos()]
		active = [info.providerId for info in handler.getActiveProviderInfos()]
		logp("providers-configured", ids=",".join(configured))
		logp("providers-active", ids=",".join(active))
	except Exception as exc:
		logp("providers-error", error=f"{type(exc).__name__}: {exc}")


def probe_builtin_state():
	"""Observable built-in evidence without importing _magnifier.

	The full-screen magnifier logs "Starting magnifier" at debug level; its absence with config
	disabled is the suppression signal. Highlighter state is public via vision.handler.
	"""
	import vision

	try:
		from winBindings import magnification

		try:
			magnification.MagGetFullscreenColorEffect()
			mag_api_active = True
		except OSError:
			mag_api_active = False
	except Exception as exc:
		mag_api_active = f"error:{type(exc).__name__}:{exc}"
	handler = vision.handler
	active = [info.providerId for info in handler.getActiveProviderInfos()]
	logp(
		"builtin-state",
		configMagnifier=builtin_magnifier_enabled(),
		configHighlighter=builtin_highlighter_enabled(),
		magApiActive=mag_api_active,
		builtinHighlighterActive="NVDAHighlighter" in active,
	)
	if "NVDAHighlighter" in active:
		instance = handler.getProviderInstance(handler.getProviderInfo("NVDAHighlighter"))
		logp("builtin-highlighter-instance", present=instance is not None)


def probe_config_roundtrip():
	"""M0-T6: does the add-on section (incl. nested keys) survive save/load?"""
	try:
		config.conf["nvdaVisualTools"]["magnifier"]["enabled"] = addon_magnifier_enabled()
		config.conf["nvdaVisualTools"]["coordinator"]["suppressBuiltIn"] = addon_magnifier_enabled()
		config.conf.save()
		readback = {
			"magnifier": repr(_read(["nvdaVisualTools", "magnifier", "enabled"], "MISSING")),
			"suppressBuiltIn": repr(
				_read(["nvdaVisualTools", "coordinator", "suppressBuiltIn"], "MISSING"),
			),
		}
		logp("config-roundtrip", **{f"readback_{k}": v for k, v in readback.items()})
	except Exception as exc:
		logp("config-roundtrip", error=f"{type(exc).__name__}: {exc}")


def probe_config_nested():
	"""M0-T6: nested [[[rules]]] storage, or the rulesJson fallback (DESIGN.md 6.6).

	Run the `config` scenario twice (second time without -Fresh) to prove save/load survival.
	"""
	try:
		section = config.conf["vision"]["nvdaVisualToolsHighlighter"]
		if "rules" not in section:
			section["rules"] = {
				"rule1": {
					"priority": "10",
					"role": "BUTTON",
					"appName": "",
					"windowClassName": "",
					"color": "#FF0000",
					"width": "4",
					"style": "dash",
					"margin": "5",
					"enabled": "True",
				},
			}
			config.conf.save()
			logp("config-nested", action="write")
		else:
			logp("config-nested", action="loaded")
		rules = config.conf["vision"]["nvdaVisualToolsHighlighter"]["rules"]
		rule1 = rules["rule1"]
		logp(
			"config-nested-read",
			role=repr(rule1["role"]),
			color=repr(rule1["color"]),
			width=repr(rule1["width"]),
			style=repr(rule1["style"]),
			enabled=repr(rule1["enabled"]),
		)
		path = os.path.join(globalVars.appArgs.configPath, "nvda.ini")
		with open(path, encoding="utf-8") as handle:
			text = handle.read()
		logp(
			"config-nested-file",
			hasRulesSection="[[[rules]]]" in text,
			hasRule1="[[[[rule1]]]]" in text,
			hasColor="#FF0000" in text,
		)
	except Exception as exc:
		logp("config-nested", action="error", error=f"{type(exc).__name__}: {exc}")


def probe_profile_switch():
	"""M0-T16: activating a profile that disables the add-on highlighter must terminate it and
	restore the built-in; returning to the base profile must swap back."""
	try:
		import wx

		import vision

		handler = vision.handler

		def snapshot(label):
			active = [info.providerId for info in handler.getActiveProviderInfos()]
			logp(
				"profile-state",
				when=label,
				active=",".join(active),
				addonEnabled=addon_highlighter_enabled(),
				builtinEnabled=builtin_highlighter_enabled(),
			)

		snapshot("base-before")
		config.conf.createProfile("m0")
		config.conf.manualActivateProfile("m0")
		# Writes now target the active profile.
		config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = False
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
		handler.handleConfigProfileSwitch()
		snapshot("profile-active")

		config.conf.manualActivateProfile(None)
		snapshot("base-returned")
	except Exception as exc:
		logp("profile-switch", error=f"{type(exc).__name__}: {exc}")


def probe_swap():
	"""M0-T5: strict terminate-before-start swap between the built-in and add-on highlighters."""
	try:
		import vision

		handler = vision.handler

		def state(label):
			active = [info.providerId for info in handler.getActiveProviderInfos()]
			logp("swap-state", when=label, active=",".join(active) or "none")

		builtin = handler.getProviderInfo("NVDAHighlighter")
		addon = handler.getProviderInfo("nvdaVisualToolsHighlighter")
		state("builtin-active")
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = False
		handler.terminateProvider(builtin, saveSettings=False)
		state("builtin-terminated")
		config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = True
		handler.initializeProvider(addon)
		state("addon-active")
		handler.terminateProvider(addon, saveSettings=False)
		config.conf["vision"]["nvdaVisualToolsHighlighter"]["enabled"] = False
		config.conf["vision"]["NVDAHighlighter"]["enabled"] = True
		handler.initializeProvider(builtin)
		state("builtin-restored")
	except Exception as exc:
		logp("swap", error=f"{type(exc).__name__}: {exc}")


def probe_render():
	"""M0-T7: magenta color key + SmoothingModeNone on an offscreen GDI+ surface.

	Draws with the real public `winGDI` helpers and samples every pixel. With smoothing disabled
	and a non-black color key, pixels must be exactly the border or key color (no fringe).
	"""
	try:
		import ctypes

		import wx

		import winGDI

		winGDI.gdiPlusInitialize()
		gdiplus = ctypes.windll.gdiplus
		gdiplus.GdipSetSmoothingMode.argtypes = [ctypes.c_void_p, ctypes.c_int]
		gdiplus.GdipSetSmoothingMode.restype = ctypes.c_int

		key = (255, 0, 255)
		border = (0, 0, 0)
		w, h = 160, 80
		results = {}
		for smoothing in ("none", "default"):
			bitmap = wx.Bitmap(w, h, 32)
			dc = wx.MemoryDC(bitmap)
			dc.SetBackground(wx.Brush(wx.Colour(*key)))
			dc.Clear()
			with winGDI.GDIPlusGraphicsContext(dc.GetHandle()) as graphics:
				if smoothing == "none":
					status = gdiplus.GdipSetSmoothingMode(
						ctypes.cast(graphics, ctypes.c_void_p),
						3,  # SmoothingModeNone
					)
				else:
					status = 0
				with winGDI.GDIPlusPen(0xFF000000, 3) as pen:
					winGDI.gdiPlusDrawRectangle(graphics, pen, 10, 10, 100, 50)
			dc.SelectObject(wx.NullBitmap)
			image = bitmap.ConvertToImage()
			exact_border = exact_key = fringe = 0
			for y in range(h):
				for x in range(w):
					pixel = (image.GetRed(x, y), image.GetGreen(x, y), image.GetBlue(x, y))
					if pixel == border:
						exact_border += 1
					elif pixel == key:
						exact_key += 1
					else:
						fringe += 1
			results[smoothing] = (status, exact_border, exact_key, fringe)

		try:
			dpi = int(ctypes.windll.user32.GetDpiForSystem())
		except Exception:
			dpi = -1
		scale = dpi / 96.0 if dpi > 0 else 1.0
		logp(
			"render-result",
			dpi=dpi,
			scale=f"{scale:.3f}",
			none="status=%d,border=%d,key=%d,fringe=%d" % results["none"],
			default="status=%d,border=%d,key=%d,fringe=%d" % results["default"],
			widthPhysical=",".join(f"{px}->{round(px * scale)}" for px in (1, 2, 3, 4)),
		)
	except Exception as exc:
		logp("render-result", error=f"{type(exc).__name__}: {exc}")


def probe_routing():
	"""M0-T4: emulate NVDA+shift+w and confirm the global-plugin script wins."""
	try:
		import inputCore
		import keyboardHandler
		import wx

		gesture = keyboardHandler.KeyboardInputGesture.fromName("NVDA+shift+w")
		logp("routing-emulate", gesture=gesture.displayName)
		before_addon = addon_magnifier_enabled()
		inputCore.manager.emulateGesture(gesture)
		wx.CallLater(1500, _post_routing_check, before_addon)
	except Exception as exc:
		logp("routing-error", error=f"{type(exc).__name__}: {exc}")


def _post_routing_check(before_addon):
	try:
		from winBindings import magnification

		try:
			magnification.MagGetFullscreenColorEffect()
			mag_api_active = True
		except OSError:
			mag_api_active = False
		logp(
			"routing-post",
			mode="active" if before_addon else "inactive",
			builtinConfig=builtin_magnifier_enabled(),
			magApiActive=mag_api_active,
		)
	except Exception as exc:
		logp("routing-post", error=f"{type(exc).__name__}: {exc}")


def probe_windows_magnifier():
	"""M0-T8: layered conflict detection probes (read-only)."""
	try:
		import ctypes
		from ctypes import wintypes

		user32 = ctypes.windll.user32
		results = []
		EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
		class_buf = ctypes.create_unicode_buffer(256)

		def callback(hwnd, _lparam):
			user32.GetClassNameW(hwnd, class_buf, 256)
			name = class_buf.value
			if name == "MagUIClass" or "Magnifier" in name:
				results.append((hwnd, name))
			return True

		user32.EnumWindows(EnumWindowsProc(callback), 0)
		logp("windows-magnifier-scan", matches=",".join(name for _hwnd, name in results) or "none")
	except Exception as exc:
		logp("windows-magnifier-scan", error=f"{type(exc).__name__}: {exc}")


def probe_soak_schedule():
	"""M0-T9: heartbeat every 30 s; 10-minute soak is assessed by the runner."""
	logp("soak-start")
	try:
		import wx

		def beat(count=[0]):
			count[0] += 1
			logp("soak-beat", n=count[0])
			if count[0] < 20:
				wx.CallLater(30000, beat)

		wx.CallLater(30000, beat)
	except Exception as exc:
		logp("soak-error", error=f"{type(exc).__name__}: {exc}")
