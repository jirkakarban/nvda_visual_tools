# Security policy

## Supported versions

| Version | Supported |
| --- | --- |
| 1.0.x (current development line and release candidates) | Yes |
| Older or untagged snapshots | No |

## Reporting a vulnerability

Please do **not** open a public GitHub issue, discussion, or pull request for a suspected
vulnerability. Report it privately using GitHub's private vulnerability reporting:

1. Open the repository's **Security** tab.
2. Select **Advisories** and **Report a vulnerability**
   (or go directly to <https://github.com/jirkakarban/nvda_visual_tools/security/advisories/new>).
3. If private reporting is unavailable, contact the maintainer at
   <jirka.karban@gmail.com> with the subject `Visual Tools security`.

Please include:

- the affected commit, version, or release, plus NVDA and Windows versions;
- clear reproduction steps and expected versus observed behavior;
- your assessment of the impact and, if possible, a suggested fix.

Do **not** include screen content, window titles, document text, clipboard data, speech output,
personal information, credentials, or other sensitive data in reports, logs, or proof-of-concept
files. Use synthetic or minimal test data instead. This preserves the add-on's privacy model and
avoids exposing unrelated information.

We will acknowledge the report as soon as practical, keep you informed while investigating, and
coordinate disclosure and credit with you. Please allow time for a fix before public disclosure.

## Security properties and scope

Visual Tools is an independent add-on and is not affiliated with or endorsed by NV Access. In
scope are the add-on's Python sources under `addon/`, including its magnifier, highlighter,
settings panels, coordinator, and uninstall tasks.

Intended security properties:

- public NVDA and Windows APIs only (no private `_magnifier` imports or internal NVDA hooks);
- no network access, telemetry, auto-update, clipboard access, input synthesis, or screen capture
  written to disk;
- configuration is treated as untrusted input and fails soft without `eval`/`exec`/`pickle`;
- highlight overlay windows are click-through and never take focus;
- magnification and outlines pause/suspend on the secure desktop and Screen Curtain;
- diagnostics and logs contain only static identifiers, feature states, booleans, coordinates, and
  rectangle/context names — never application content, object names, titles, text, speech, or file
  paths.

Out of scope:

- bugs or vulnerabilities in NVDA core, Windows, or third-party applications;
- unsupported NVDA versions or modified add-on builds;
- social-engineering or physical-access scenarios;
- reports consisting only of missing features or accessibility requests (use the issue tracker).

More detail on the security model and audit evidence is in `docs/SECURITY_AUDIT.md` and
`docs/DESIGN.md` §17. The patent/IP research notes in `docs/` are documentation, not legal advice.
