"""SSH console — admin-only, one-shot remote command runner.

MVP scope is a single fire-and-forget command per request. Interactive
terminals are explicitly out of scope for V1 (see the project conventions "SSH runs are
admin-only, dry-run-by-default, audit-logged" bullet); this module makes
"run one command, show me stdout/stderr/exit" cheap and auditable without
opening a full PTY channel or multiplexed stream API.

Concrete use case that drove the design: edit a Beszel agent's env to set
NICS=eth0 and restart it without leaving the OmniGrid UI. All other
remote-exec workflows should fit the same "preview → confirm → run"
shape.

Why ``asyncssh`` and not ``subprocess`` + openssh:
  - Async-native, so it slots into the existing httpx / asyncio stack
    without a thread pool or blocking I/O.
  - First-class control of known-hosts, key material, ciphers, and the
    host-key check. ``ssh`` CLI would require temp files for the key +
    a ``UserKnownHostsFile`` override, and still leaves the cipher
    negotiation + TOFU confirmation up to the shipped ``ssh_config``.
  - Key fingerprints are reachable programmatically (``get_fingerprint``
    on the server host key) which the UI wants to display.
  - Per-algorithm control lets us widen the negotiation floor for legacy
    devices (old switches / PDUs / BMCs) WITHOUT downgrading modern hosts
    — see the ``_LEGACY_*`` constants. asyncssh's hardened defaults reject
    the SHA-1 KEX / CBC ciphers those devices speak; we append them so the
    same admin console reaches both a fresh Debian box and a Cisco SG300.

Credentials storage model:
  - **Global** defaults live in the ``settings`` table under
    ``ssh_default_*``. Secret fields (``ssh_default_private_key``,
    ``ssh_default_private_key_passphrase``) follow the suffix + ``_set``
    flag convention from the project conventions — the browser only ever learns
    "is it set", never the material.
  - **Per-host** overrides live in ``hosts_config[].ssh`` as a JSON
    sub-dict with optional ``user`` / ``port`` / ``enabled`` keys
    (post-fix, opt-in semantics — `enabled=true` is the explicit gate;
    no flag at all means SSH is OFF for this host). V1
    intentionally keeps key material GLOBAL only — per-host user + port
    is enough for the current use case without adding a named-keys
    table. Operators who need multiple keys can revisit this when the
    actual need arises (see the project conventions "solve when needed" ethos).

Safety rails:
  - Every write operation runs **admin-only** at the route layer.
  - Every run is **dry-run-first** by default. The UI always preflights
    with ``dry_run: true`` before executing so the operator can see the
    resolved connection (user@host:port, key fingerprint) + the exact
    command that would run. Only after an explicit confirm does the
    second call with ``dry_run: false`` actually execute.
  - Commands matching ``ssh_destructive_patterns`` (``rm `` / ``mkfs`` /
    ``dd `` / ``>/`` / ``systemctl stop`` / ``reboot`` / ``poweroff`` by
    default) require a typed-hostname confirmation on the client side.
    The list is editable from Admin → SSH.
  - Commands are **length-capped** at 4 KiB to block API callers from
    stuffing a megabyte of shell into a JSON payload.
  - Per-``(host_id, user)`` cool-down mirrors ``logic/webmin.py`` —
    five minutes after any connect-time auth failure, keyed by the
    resolved identity. Stops a broken key + scheduled loop from
    brute-force-signing the target over and over.
  - Every run persists an **audit row** in the ``history`` table via
    :func:`main._ssh_write_audit_row` with ``op_type='ssh_run'`` plus
    the actor / host / command / exit code.

Host-key handling:
  - When ``ssh_default_known_hosts`` is populated, asyncssh's
    ``known_hosts`` parameter is fed the blob directly and any unknown
    host key fails the connection. This is the recommended production
    mode.
  - When blank, the module falls into **TOFU** mode: the first
    connection succeeds but the UI surfaces the returned key fingerprint
    so the operator can confirm it out-of-band. Subsequent connections
    do not re-check — adding a persisted known_hosts file lifecycle is
    a V2 nice-to-have. An operator who wants strict first-use control
    should paste the expected line into ``ssh_default_known_hosts``
    BEFORE the first connect.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, Optional

import asyncssh

# ---------------------------------------------------------------------------
# Config + defaults
# ---------------------------------------------------------------------------
# Hard ceiling for a single command payload. 4 KiB is generous for one
# shell line (sed/sudo/systemctl calls rarely exceed a few hundred bytes)
# and small enough to reject obvious shell-heredoc dumps at the gate.
MAX_COMMAND_LEN = 4096

# Default destructive-pattern list. Matched case-insensitively against
# the full command string. The operator can override via the
# ``ssh_destructive_patterns`` setting — one pattern per line / CSV.
# Compiled lazily per-call so setting edits take effect immediately
# without a server restart.
DEFAULT_DESTRUCTIVE_PATTERNS = (
    r"\brm\s",  # rm / rm -rf / etc.
    r"\bmkfs\b",  # any mkfs.* invocation
    r"\bdd\s",  # dd if=.. of=..
    r">\s*/",  # truncating redirect to an absolute path
    r"\bsystemctl\s+stop\b",
    r"\breboot\b",
    r"\bpoweroff\b",
    r"\bshutdown\b",
)

# Legacy-device algorithm compatibility.
# ---------------------------------------------------------------------------
# asyncssh ships a hardened DEFAULT set that deliberately omits the SHA-1
# key-exchanges, CBC ciphers, SHA-1/MD5 MACs and DSA/ssh-rsa-only host keys
# that modern OpenSSH also disabled years ago. That's correct for a fresh
# Linux box, but home-lab network gear (Cisco SG300 / older switches, PDUs,
# IPMI/iDRAC/iLO BMCs, ESXi shells, some NAS firmwares) frequently offers
# ONLY those legacy algorithms — so the connect fails before auth with a
# bare ``KeyExchangeFailed: No matching key exchange algorithm found``.
#
# We pass these via asyncssh's ``+``-prefix "append to defaults" syntax
# (supported since 2.7; requirements.txt pins the exact version). The append form keeps every modern
# algorithm FIRST in the negotiation order, so a capable host still settles
# on curve25519 / aes-gcm / ed25519 — the legacy entries are only ever
# selected when the peer offers nothing better. Each name below must exist
# in asyncssh's "possible" set (it's implemented, just off by default); a
# typo'd / unknown name would raise ValueError at connect time, so this
# list is the single audited source of truth.
#
# Security note: this is a deliberate, scoped widening of the negotiation
# FLOOR for reaching legacy management interfaces on a trusted LAN. It does
# NOT downgrade any connection that can do better. If a future deployment
# needs to forbid legacy fallback entirely, gate these behind a per-host /
# global toggle — but the home-lab default is "make the old switch reachable".
_LEGACY_KEX_ALGS = (
    "+diffie-hellman-group-exchange-sha1,"
    "diffie-hellman-group14-sha1,"
    "diffie-hellman-group1-sha1,"
    "rsa1024-sha1"
)
_LEGACY_ENCRYPTION_ALGS = (
    "+aes256-cbc,aes192-cbc,aes128-cbc,3des-cbc"
)
_LEGACY_MAC_ALGS = (
    "+hmac-sha1,hmac-sha1-96,hmac-md5"
)
# Accept legacy host-key types from the peer (``ssh-rsa`` is already in the
# default set; ``ssh-dss``/DSA is not — old Cisco / network gear still
# presents DSA host keys).
_LEGACY_HOST_KEY_ALGS = (
    "+ssh-rsa,ssh-dss"
)

# Old network gear advertises a tiny per-channel maximum packet size: a Cisco
# SG300 answers a session request with `rmax 128`. asyncssh 2.24.2 started
# refusing any peer value under 1024 bytes (hardening against a hostile server
# forcing a flood of tiny packets) by raising a ProtocolError, which drops the
# connection right after a successful login and surfaces as
# "ChannelOpenError: SSH connection closed". Every interface bounce, reboot
# and command against such a switch failed from the day a cache-less rebuild
# picked 2.24.2 up. OmniGrid only ever connects to devices an admin configured,
# so the floor goes back to what it was before 2.24.2.
#
# The floor is a module-private asyncssh constant read at check time, so
# lowering it here covers every connection in the process (logic.ssh is the
# only SSH entry point; docker_direct imports it). `requirements.txt` pins
# asyncssh to an exact version so this is re-checked on every upgrade, and
# tests/test_ssh_small_packet_peers.py fails if a release renames or moves it.
_MIN_PEER_MAX_PKTSIZE = 1


def accept_small_peer_packets() -> bool:
    """Lower asyncssh's minimum accepted peer max-packet size to
    :data:`_MIN_PEER_MAX_PKTSIZE`. Returns True when the floor exists (and is
    now low enough), False on an asyncssh that has no such floor."""
    mod = getattr(asyncssh, "connection", None)
    if mod is None or not hasattr(mod, "_MIN_ACCEPTED_MAX_PKTSIZE"):
        return False
    if getattr(mod, "_MIN_ACCEPTED_MAX_PKTSIZE") > _MIN_PEER_MAX_PKTSIZE:
        setattr(mod, "_MIN_ACCEPTED_MAX_PKTSIZE", _MIN_PEER_MAX_PKTSIZE)
    return True


accept_small_peer_packets()


# Auth cool-down — keyed by (host_id, user). Mirrors logic/webmin.py.
# Centralised in `logic/cooldown.py` per . duration is
# now operator-tunable via `tuning_auth_failure_cooldown_seconds`,
# shared with Webmin so a single Save propagates to both consumers.
from logic.cooldown import Cooldown
from logic import tuning as _tuning
from logic.tuning import Tunable as _Tunable
from logic.settings_keys import Settings

_auth_cooldown_timer = Cooldown(
    seconds_fn=lambda: _tuning.tuning_int(_Tunable.AUTH_FAILURE_COOLDOWN_SECONDS)
)
# Public alias for cross-module use (main.py's resume-sampling endpoint
# walks the cooldown's internal map to clear per-host entries).
auth_cooldown_timer = _auth_cooldown_timer


def _in_cooldown(host_id: str, user: str) -> Optional[float]:
    """Remaining auth cool-down seconds for a ``(host_id, user)``, or ``None`` when not cooling down."""
    return _auth_cooldown_timer.remaining(host_id or "", user or "")


def _arm_cooldown(host_id: str, user: str) -> None:
    """Arm the per-(host_id, user) SSH auth-failure cool-down."""
    _auth_cooldown_timer.arm(host_id or "", user or "")


# ---------------------------------------------------------------------------
# Settings helpers — thin wrappers over logic.db.get_setting so the
# module stays self-contained and testable without a running FastAPI app.
# ---------------------------------------------------------------------------
def get_global_ssh_settings() -> dict:
    """Read every ``ssh_default_*`` key into one dict.

    Secret values (the private key + passphrase) are returned in the
    clear — this helper is called from the runner, not the /api/settings
    shaper. The API layer redacts per the project's ``_set`` flag pattern.
    """
    from logic.db import get_setting
    return {
        "user": (get_setting(Settings.SSH_DEFAULT_USER) or "").strip(),
        "port": _tuning.tuning_int(_Tunable.SSH_DEFAULT_PORT),
        "private_key": get_setting(Settings.SSH_DEFAULT_PRIVATE_KEY) or "",
        "passphrase": get_setting(Settings.SSH_DEFAULT_PRIVATE_KEY_PASSPHRASE) or "",
        # Password auth fallback — used when private_key is blank, or
        # when the per-host override specifies a password. Returned in
        # the clear here (consumed by run_command); the /api/settings
        # shaper redacts via the ``password_set`` flag pattern.
        "password": get_setting(Settings.SSH_DEFAULT_PASSWORD) or "",
        # FQDN suffix appended to bare hostnames during resolve.
        # Normalised on save to include the leading dot.
        "fqdn_suffix": get_setting(Settings.SSH_FQDN_SUFFIX) or "",
        "known_hosts": get_setting(Settings.SSH_DEFAULT_KNOWN_HOSTS) or "",
        "destructive_patterns": (
            get_setting(Settings.SSH_DESTRUCTIVE_PATTERNS) or ""
        ).strip(),
        # Fleet-wide default reboot verb for the Telegram /restart command.
        # Per-host ``ssh.restart_command`` overrides this; this overrides the
        # built-in ``sudo reboot`` fallback. See resolve_restart().
        "restart_command": (
            get_setting(Settings.SSH_DEFAULT_RESTART_COMMAND) or ""
        ).strip(),
        # Fleet-wide "save the running config before rebooting" verb
        # (e.g. `write memory` on Cisco). BLANK = do not save, which is
        # the default and the previous behaviour. Per-host
        # ``ssh.restart_save_command`` overrides this. See
        # resolve_restart() for why this exists rather than relying on
        # the device's unsaved-changes prompt.
        "restart_save_command": (
            get_setting(Settings.SSH_DEFAULT_RESTART_SAVE_COMMAND) or ""
        ).strip(),
    }


# Built-in reboot verb — used when neither the per-host override nor the
# global ``ssh_default_restart_command`` is set. `sudo reboot` is correct
# for a Linux host; sudoers typically grants it password-less to the SSH
# user, and it also works when the SSH user IS root.
DEFAULT_RESTART_COMMAND = "sudo reboot"

# OS package-update script run by :func:`update_host`. Auto-detects the package
# manager (apt-get vs yum), then also refreshes Pi-hole + snap when present, and
# optionally the Raspberry Pi firmware (gated on the `-firmware` arg passed as
# $1). The REBOOT is deliberately NOT in this script — update_host runs it as a
# separate step via reboot_host() so update-success and reboot are decoupled
# (and the reboot reuses the device-aware verb). Every command keeps its own
# `sudo` prefix (matching a bare-user SSH login with password-less sudo — the
# same assumption reboot_host's `sudo reboot` already makes); on a root SSH
# login the sudo is a harmless no-op. Delivered to the host base64-encoded +
# piped into `bash -s` so no quoting/escaping of this multi-line body crosses
# the wire. `set -u` only — NOT `set -e`, so one failing optional step (e.g. a
# transient mirror error) doesn't abort the whole run.
UPDATE_SCRIPT = r"""set -u
FIRMWARE="${1:-}"
echo "==== OmniGrid host update ===="
if command -v apt-get >/dev/null 2>&1; then
  echo "-------- apt-get update --------";       sudo apt-get -y update
  echo "-------- apt-get upgrade --------";      sudo apt-get -y upgrade
  echo "-------- apt-get dist-upgrade --------"; sudo apt-get -y dist-upgrade
  echo "-------- apt-get autoremove --------";   sudo apt-get -y autoremove --purge
elif command -v yum >/dev/null 2>&1; then
  echo "-------- yum update --------";  sudo yum -y update
  echo "-------- yum upgrade --------"; sudo yum -y upgrade
else
  echo "!! no supported package manager (apt-get / yum) found"
fi
if command -v pihole >/dev/null 2>&1; then
  echo "-------- pihole -up --------"; sudo PIHOLE_SKIP_OS_CHECK=true pihole -up
fi
if command -v snap >/dev/null 2>&1; then
  echo "-------- snap refresh --------"; sudo snap refresh
fi
if [ "$FIRMWARE" = "-firmware" ]; then
  if command -v rpi-update >/dev/null 2>&1; then
    echo "-------- rpi-update (firmware) --------"; uname -a; sudo SKIP_WARNING=1 rpi-update
  else
    echo "-------- firmware requested but rpi-update not present — skipping --------"
  fi
fi
echo "==== host update complete ===="
"""

# Phrases a device prints once it has ACCEPTED a reboot and started going
# down. Matching any of these in the shell transcript means the reboot
# fired — even if the SSH session hasn't dropped yet (a Cisco SG300 prints
# "Shutting down ..." and then takes a while to actually close the channel,
# which would otherwise trip the "didn't reboot in time" timeout). These
# appear only AFTER the Y/N confirmation is answered, so they don't false-
# positive on the prompt text itself.
_REBOOT_IN_PROGRESS_RE = re.compile(
    r"shutting down"
    r"|rebooting"
    r"|restarting now"
    r"|reload(?:ing)? in progress"
    r"|reboot in progress"
    r"|system (?:is going down|will (?:now )?(?:restart|reboot))"
    r"|the system is going down",
    re.IGNORECASE,
)


def resolve_restart(host_id: str, hosts_config: list[dict]) -> dict:
    """Resolve the reboot command + optional stdin for ``host_id``.

    Precedence (most specific wins):
      1. per-host ``hosts_config[].ssh.restart_command`` / ``restart_input``
      2. global ``ssh_default_restart_command`` setting (input has no global
         default — auto-answering a prompt is inherently device-specific)
      3. built-in :data:`DEFAULT_RESTART_COMMAND` (``sudo reboot``)

    Returns ``{"command": str, "input": Optional[str], "shell": bool}``.
    ``input`` is ``None`` when no auto-answer is configured (the normal
    Linux path); when set it's written to the command to answer interactive
    device prompts (a Cisco SG300 ``reload`` Y/N). ``shell`` is ``True`` when
    a per-host override is present (command OR input) — those signal a
    non-Unix device that needs an interactive SHELL channel rather than an
    SSH exec request (network switches commonly refuse exec). Network gear
    isn't a Unix shell — this is what lets the same /restart verb reach a
    Debian box AND a switch.
    """
    per_host: dict = {}
    for h in hosts_config or []:
        if isinstance(h, dict) and str(h.get("id") or "") == str(host_id):
            ssh = h.get("ssh")
            if isinstance(ssh, dict):
                per_host = ssh
            break
    per_host_cmd = str(per_host.get("restart_command") or "").strip()
    per_host_has_input = per_host.get("restart_input") not in (None, "")
    # A per-host command OR answer means "this host is a non-Unix device" —
    # use an interactive shell channel (exec requests are commonly refused
    # by network switches). The global default / built-in `sudo reboot` is
    # the Linux exec path (shell=False).
    shell = bool(per_host_cmd) or per_host_has_input
    command = per_host_cmd
    if not command:
        g = get_global_ssh_settings()
        command = (g.get("restart_command") or "").strip() or DEFAULT_RESTART_COMMAND
    # restart_input may be intentionally whitespace (a bare newline), so
    # only treat a genuinely-absent / empty value as "no auto-answer".
    raw_input = per_host.get("restart_input")
    stdin_input: Optional[str] = None
    if raw_input not in (None, ""):
        stdin_input = str(raw_input)
        # The editor field is single-line, so an operator types "Y" — but a
        # device prompt expects the answer followed by Enter. Append a
        # newline when the value doesn't already end with one so the typed
        # "Y" actually submits. A value already ending in \n (set via the
        # raw per-host JSON) is left as-is.
        if not stdin_input.endswith(("\n", "\r")):
            stdin_input += "\n"
    # OPTIONAL save-before-reboot. Answering "Y" to a switch's "You haven't
    # saved your changes. Are you sure you want to continue ?" prompt does
    # NOT save anything — it means "continue anyway", i.e. proceed and LOSE
    # them. The only way to keep unsaved running-config across a reboot is to
    # write it to startup-config FIRST, which is what this command does.
    # Blank (the default) preserves the previous behaviour: reboot without
    # saving, so the device comes back on its last known-good startup-config.
    save_cmd = str(per_host.get("restart_save_command") or "").strip()
    if not save_cmd:
        save_cmd = (get_global_ssh_settings().get("restart_save_command")
                    or "").strip()
    return {"command": command, "input": stdin_input, "shell": shell,
            "save": save_cmd or None}


# Interface names we'll put into a switch config line. STRICT whitelist rather
# than an escape pass: this value reaches a shell on network gear and is
# reachable from the AI, so anything that isn't plainly an interface name
# (letters/digits and the / . : - _ separators real names use — e.g.
# `gigabitethernet37`, `gi1/0/12`, `Te1/1`, `Port-channel3`) is refused
# outright. A name is never quoted or escaped into safety here; it either
# matches this shape or the command is not built at all.
_INTERFACE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9/._:-]{0,62}$")

# Built-in bounce sequence — Cisco IOS / small-business (SG300 etc.) syntax.
# `{iface}` is substituted with the validated interface name. Overridable
# per-host via `hosts_config[].ssh.interface_down_commands` /
# `interface_up_commands`, or fleet-wide via the matching global settings, so
# non-Cisco gear (or a switch wanting `configure terminal`) can differ without
# touching code. Split into two halves because the operator-visible behaviour
# is "down, wait, up" and the wait happens between them.
DEFAULT_INTERFACE_DOWN_COMMANDS = ("configure", "interface {iface}", "shutdown", "end")
DEFAULT_INTERFACE_UP_COMMANDS = ("configure", "interface {iface}", "no shutdown", "end")

# Asking the switch which port a MAC is on. One read-only command, and the
# answer is what the bounce below needs as its `{iface}` — the two are meant to
# be used together. Templates rather than a hardcoded command because the
# command AND the MAC format both vary by vendor: a small-business Cisco wants
# `6c:63:f8:53:bd:1f`, classic IOS wants `6c63.f853.bd1f`. Every rendering is
# offered as a placeholder so switching vendor is a settings edit, not a code
# change. Placeholders: {mac} colon, {mac_dot} Cisco dotted, {mac_dash},
# {mac_bare}.
# Paging OFF first, then the query. The pager is why this feature did not
# work: a Cisco SG300 answers `show mac address-table` one screen at a time
# and then waits at `More: <space>`, so the read ended — on the quiet timer —
# with the table's HEADER captured and the row underneath it still unsent.
# The address was reported as absent from a switch it was plainly on. Nothing
# upstream could see this, because the bounce commands next to it print no
# output at all and so never meet the pager.
#
# Both spellings are sent because the two Cisco CLI families disagree and the
# device is not known ahead of time: `terminal datadump` is the small-business
# one, `terminal length 0` the classic-IOS one. Whichever does not apply is
# rejected as an unrecognised command and costs a line of output that carries
# no MAC and is therefore invisible to the parser.
DEFAULT_MAC_LOOKUP_COMMANDS = (
    "terminal datadump",
    "terminal length 0",
    "show mac address-table address {mac}",
)

# Words that appear on a MAC-table row but are never a port. Checked
# case-insensitively against whole tokens, so a port genuinely named e.g.
# "dynamic1" would not be filtered.
_MAC_TABLE_NOISE = frozenset({
    "dynamic", "static", "self", "secure", "management", "mgmt", "permanent",
    "learnt", "learned", "cpu", "drop", "vlan", "mac", "address", "port",
    "ports", "type", "age", "aging",
})


# --- Dead-man switch -------------------------------------------------------
# Bouncing the port that carries OmniGrid's own path to the switch kills the
# session at `shutdown`, so `no shutdown` never runs and the port stays down —
# recoverable only from the console. The standard mitigation is a scheduled
# reload armed BEFORE the change and cancelled after: if we lose the session we
# can't cancel, the switch reboots, and because the change was never written to
# startup-config it boots with the port UP again. An automatic undo.
#
# Two things make this dangerous to do naively, and both are handled below:
#
#  1. An arm that didn't take is WORSE than no failsafe, because the operator
#     proceeds believing they're covered. So the arm is VERIFIED against the
#     device's own response and the bounce is ABORTED if it can't be confirmed.
#  2. A device that doesn't understand `reload in <n>` may fall back to parsing
#     a bare `reload` and prompt "continue? (y/n)" — at which point our NEXT
#     line ("configure") could be read as the answer and reboot the switch
#     immediately. So a confirmation prompt is explicitly answered "N" and
#     treated as a failure to arm, never as success.
DEFAULT_FAILSAFE_ARM_COMMAND = "reload in {minutes}"
DEFAULT_FAILSAFE_CANCEL_COMMAND = "reload cancel"

# The device confirming a SCHEDULED reload (not an immediate one).
_FAILSAFE_ARMED_RE = re.compile(
    r"reload\s+scheduled|scheduled\s+reload|will\s+reload\s+in|"
    r"reload\s+.*\bin\s+\d|shutdown\s+scheduled",
    re.IGNORECASE,
)
# A yes/no confirmation prompt — means the device is about to do something NOW.
_FAILSAFE_CONFIRM_PROMPT_RE = re.compile(
    r"\(y/n\)|\[yes/no\]|\(yes/no\)|continue\s*\?|are\s+you\s+sure|confirm\b",
    re.IGNORECASE,
)
# The device confirming the scheduled reload was cancelled/aborted.
_FAILSAFE_CANCELLED_RE = re.compile(
    r"reload\s+cancel|cancell?ed|aborted|no\s+reload\s+is\s+scheduled",
    re.IGNORECASE,
)


def resolve_interface_failsafe(host_id: str, hosts_config: list[dict]) -> dict:
    """Resolve the dead-man-switch config for ``host_id``.

    OFF unless the operator explicitly enables it per host
    (``hosts_config[].ssh.interface_bounce_failsafe = {enabled, minutes,
    arm_command, cancel_command}``). Opt-in on purpose: arming it sends a
    reload-scheduling command, and the exact syntax differs across vendors and
    even between Cisco IOS and the small-business firmware. It should only be
    switched on for a switch whose syntax the operator has actually confirmed.
    """
    per_host = _per_host_ssh(host_id, hosts_config).get("interface_bounce_failsafe") or {}
    if not isinstance(per_host, dict) or not per_host.get("enabled"):
        return {"enabled": False, "minutes": 0, "arm": "", "cancel": ""}
    try:
        minutes = int(per_host.get("minutes") or 5)
    except (TypeError, ValueError):
        minutes = 5
    minutes = max(1, min(60, minutes))
    arm = str(per_host.get("arm_command") or DEFAULT_FAILSAFE_ARM_COMMAND).strip()
    cancel = str(per_host.get("cancel_command") or DEFAULT_FAILSAFE_CANCEL_COMMAND).strip()
    return {
        "enabled": True,
        "minutes": minutes,
        "arm": arm.replace("{minutes}", str(minutes)),
        "cancel": cancel,
    }


def normalize_interface(name: str) -> str:
    """Return the interface name if it's a plausible one, else ``""``.

    Callers MUST treat an empty return as "refuse" — see :data:`_INTERFACE_RE`.
    """
    v = str(name or "").strip()
    return v if _INTERFACE_RE.match(v) else ""


def _per_host_ssh(host_id: str, hosts_config: list[dict]) -> dict:
    """The ``hosts_config[].ssh`` sub-dict for ``host_id`` (``{}`` when absent)."""
    for h in hosts_config or []:
        if isinstance(h, dict) and str(h.get("id") or "") == str(host_id):
            ssh_cfg = h.get("ssh")
            return ssh_cfg if isinstance(ssh_cfg, dict) else {}
    return {}


def resolve_interface_bounce(host_id: str, hosts_config: list[dict]) -> dict:
    """Resolve the down/up command templates for ``host_id``.

    Precedence mirrors :func:`resolve_restart`: per-host
    ``hosts_config[].ssh.interface_down_commands`` / ``interface_up_commands``
    (newline- or comma-separated) → the global
    ``ssh_default_interface_down_commands`` / ``_up_commands`` settings →
    the built-in Cisco defaults.
    """
    per_host = _per_host_ssh(host_id, hosts_config)

    # `get_setting` is imported per-function throughout this module (it is not
    # a module-level name here) — a bare reference would NameError at call time.
    from logic.db import get_setting  # noqa: PLC0415

    def _pick(per_host_key: str, global_key, builtin: tuple) -> tuple:
        raw = str(per_host.get(per_host_key) or "").strip()
        if not raw:
            # A settings read can fail (DB locked / unavailable). Falling back
            # to the built-in default keeps bounce_interface's never-raises
            # contract — an unreachable DB must not turn into an exception
            # halfway through a switch operation.
            try:
                raw = str(get_setting(global_key, "") or "").strip()
            except Exception as e:  # noqa: BLE001
                # "skipped" not "failed" — this is a benign degradation to the
                # built-in default, and `failed` would bucket it as ERROR in
                # Admin -> Logs (logic/logs.py:_severity_for matches the verb).
                print(f"[ssh] interface-bounce settings read skipped, "
                      f"using built-in default ({global_key}): {e}")
                raw = ""
        if not raw:
            return builtin
        parts = [p.strip() for p in re.split(r"[\n,]+", raw) if p.strip()]
        return tuple(parts) if parts else builtin

    return {
        "down": _pick("interface_down_commands",
                      Settings.SSH_DEFAULT_INTERFACE_DOWN_COMMANDS,
                      DEFAULT_INTERFACE_DOWN_COMMANDS),
        "up": _pick("interface_up_commands",
                    Settings.SSH_DEFAULT_INTERFACE_UP_COMMANDS,
                    DEFAULT_INTERFACE_UP_COMMANDS),
    }


def normalize_mac(mac: str) -> str:
    """Reduce any written form of a MAC to twelve lowercase hex digits.

    Accepts every separator in common use (``:``, ``-``, ``.``, spaces, or
    none at all) because the address reaches us from wherever the person
    copied it — a DHCP lease, a label, a vendor UI, another switch. Returns
    "" when the input is not a MAC, which every caller treats as "refuse",
    so a malformed value can never reach a device command.
    """
    raw = re.sub(r"[^0-9A-Fa-f]", "", str(mac or ""))
    return raw.lower() if len(raw) == 12 else ""


def mac_renderings(mac: str) -> dict:
    """Every spelling of one MAC, for the lookup command's placeholders.

    A vendor accepts the form its own CLI prints and often rejects the
    others, so the template picks; see DEFAULT_MAC_LOOKUP_COMMANDS.
    """
    h = normalize_mac(mac)
    if not h:
        return {}
    pairs = [h[i:i + 2] for i in range(0, 12, 2)]
    quads = [h[i:i + 4] for i in range(0, 12, 4)]
    return {
        "mac": ":".join(pairs),
        "mac_dash": "-".join(pairs),
        "mac_dot": ".".join(quads),
        "mac_bare": h,
    }


def resolve_mac_lookup(host_id: str, hosts_config: list[dict]) -> tuple:
    """Resolve the MAC-table query commands for ``host_id``.

    Precedence mirrors :func:`resolve_interface_bounce`: per-host
    ``hosts_config[].ssh.mac_lookup_commands`` → the global
    ``ssh_default_mac_lookup_commands`` setting → the built-in Cisco default.
    """
    per_host = _per_host_ssh(host_id, hosts_config)
    from logic.db import get_setting  # noqa: PLC0415

    raw = str(per_host.get("mac_lookup_commands") or "").strip()
    if not raw:
        try:
            raw = str(get_setting(
                Settings.SSH_DEFAULT_MAC_LOOKUP_COMMANDS, "") or "").strip()
        except Exception as e:  # noqa: BLE001
            # "skipped" not "failed" — a benign degradation to the built-in
            # default, and `failed` would bucket this as ERROR in Admin → Logs.
            print(f"[ssh] mac-lookup settings read skipped, using built-in "
                  f"default: {e}")
            raw = ""
    if not raw:
        return DEFAULT_MAC_LOOKUP_COMMANDS
    parts = [p.strip() for p in re.split(r"[\n,]+", raw) if p.strip()]
    return tuple(parts) if parts else DEFAULT_MAC_LOOKUP_COMMANDS


def parse_mac_table(output: str, mac: str) -> list:
    """Pull the port names out of a MAC-address-table listing.

    Deliberately format-agnostic rather than per-vendor: every switch prints
    one row per place it has seen the address, and the only two things worth
    knowing about a row are that it mentions the address and which of its
    columns is the port. So this looks at rows mentioning the address in any
    spelling, and takes the tokens that could be an interface name — starting
    with a letter, containing a digit, and not one of the words that appear in
    these tables as a type or a heading. That reads a small-business Cisco's
    ``gi12`` and a classic IOS ``Gi1/0/12`` without knowing which it is
    talking to.

    Returns the distinct ports in the order found. A MAC on more than one port
    is a real situation (a trunk, or a genuinely duplicated address) and the
    caller is expected to refuse to guess between them.
    """
    forms = mac_renderings(mac)
    if not forms or not output:
        return []
    needles = [v.lower() for v in forms.values()]
    found: list = []
    for line in str(output).splitlines():
        low = line.lower()
        if not any(n in low for n in needles):
            continue
        for token in re.split(r"[\s,]+", line.strip()):
            t = token.strip()
            if not t or t.lower() in _MAC_TABLE_NOISE:
                continue
            if t.lower() in needles:              # the address column itself
                continue
            if not re.match(r"^[A-Za-z][A-Za-z0-9/._:-]*$", t):
                continue
            if not re.search(r"\d", t):          # a bare word, not a port
                continue
            if normalize_interface(t) and t not in found:
                found.append(t)
    return found


async def find_mac_interface(host_id: str, mac: str, hosts_config: list[dict], *,
                             timeout: float = 30.0) -> dict:
    """Ask a switch which of its ports has seen ``mac``.

    Read-only: it runs the resolved query command and parses the reply. It is
    the missing first half of "bounce whatever port this device is on" — the
    ``interface`` it returns is what :func:`bounce_interface` takes.

    Refuses to pick when the address appears on more than one port. That is a
    real situation (a trunk toward another switch, or a duplicated address),
    and the two cases want opposite responses from a person: bouncing the
    trunk because a device behind it misbehaved would take out everything else
    behind it too. So it reports the candidates and leaves the choice.

    Returns ``{ok, mac, interface, interfaces, commands, output, error}``.
    Never raises (mirrors run_command's contract).
    """
    forms = mac_renderings(mac)
    if not forms:
        return {"ok": False, "mac": str(mac or ""), "interface": "",
                "interfaces": [], "commands": [], "output": "",
                "error": (f"refusing {mac!r}: not a MAC address "
                          f"(expected twelve hex digits)")}
    cmds = [c.format(**forms) if "{" in c else c
            for c in resolve_mac_lookup(host_id, hosts_config)]
    # Interactive shell, not an SSH exec request. The devices this asks are
    # switches, and the small-business Cisco this was built against refuses
    # exec outright — which is why the bounce this feeds runs its commands
    # through a shell too. Sending a read-only `show` down the exec path
    # would fail on exactly the hardware the feature exists for.
    # One command per line, NOT `; `-joined. These are typed into an
    # interactive shell verbatim, and a switch CLI has no statement separator
    # — `a; b` is one unrecognised command, not two. It only looked correct
    # while the default was a single command.
    result = await run_command(host_id, "\n".join(cmds), hosts_config,
                               timeout=timeout, shell_query=True)
    out = str(result.get("stdout") or "")
    # Every outcome below is logged. This ran silent until a lookup failed in
    # production and the only trace anywhere was the AI audit row's truncated
    # "-> error" — the reason had nowhere to be read from, so the switch's own
    # answer is what these lines carry. `INFO` is explicit on the two
    # not-found paths because the tag-level prefix outranks the body scan, and
    # an address that is simply absent from a table is an ordinary answer, not
    # a fault to colour red in Admin -> Logs.
    if not result.get("ok"):
        err = result.get("error") or "the lookup command failed"
        print(f"[ssh] mac lookup on {host_id} could not run: {err} "
              f"(commands={cmds!r})")
        return {"ok": False, "mac": forms["mac"], "interface": "",
                "interfaces": [], "commands": cmds, "output": out,
                "error": err}
    ports = parse_mac_table(out, mac)
    if not ports:
        print(f"[ssh] INFO mac lookup on {host_id}: {forms['mac']} not present "
              f"in the table read by {cmds!r} — {len(out)} bytes came back, "
              f"first 200: {out[:200]!r}")
        return {"ok": False, "mac": forms["mac"], "interface": "",
                "interfaces": [], "commands": cmds, "output": out,
                "error": (f"{forms['mac']} is not in {host_id}'s MAC table — "
                          f"the device may be off, on another switch, or "
                          f"aged out")}
    if len(ports) > 1:
        print(f"[ssh] INFO mac lookup on {host_id}: {forms['mac']} seen on "
              f"{len(ports)} ports ({', '.join(ports)}) — not choosing")
        return {"ok": False, "mac": forms["mac"], "interface": "",
                "interfaces": ports, "commands": cmds, "output": out,
                "error": (f"{forms['mac']} appears on {len(ports)} ports "
                          f"({', '.join(ports)}) — refusing to choose, since "
                          f"one of them is likely a trunk toward another "
                          f"switch")}
    print(f"[ssh] INFO mac lookup on {host_id}: {forms['mac']} is on {ports[0]}")
    return {"ok": True, "mac": forms["mac"], "interface": ports[0],
            "interfaces": ports, "commands": cmds, "output": out, "error": ""}


async def bounce_interface(host_id: str, interface: str, hosts_config: list[dict], *,
                           down_seconds: float = 30.0,
                           timeout: float = 120.0) -> dict:
    """Shut an interface, hold it down, then bring it back up — over ONE SSH
    session on the switch.

    The whole sequence runs inside a single interactive shell on purpose. The
    obvious alternative (shut, disconnect, reconnect, no-shut) is strictly
    worse: the reconnect can fail exactly when it matters, and if the bounced
    port is the one carrying the management path there would be nothing left to
    reconnect over. Holding one session open means the bring-up half has already
    been "posted" to the same channel that issued the shut.

    That footgun still exists in the case where the switch drops us the instant
    the port goes down — the result then reports ok=False with the actionable
    "still DOWN, recover out-of-band" error rather than pretending it worked.

    Returns ``{ok, interface, down_seconds, commands, transcript, error}``.
    Never raises (mirrors run_command's contract)."""
    iface = normalize_interface(interface)
    if not iface:
        return {"ok": False, "interface": str(interface or ""), "down_seconds": 0,
                "commands": [], "transcript": "",
                "error": (f"refusing {interface!r}: not a valid interface name "
                          f"(letters, digits and / . : - _ only)")}
    tmpl = resolve_interface_bounce(host_id, hosts_config)
    down = [c.replace("{iface}", iface) for c in tmpl["down"]]
    up = [c.replace("{iface}", iface) for c in tmpl["up"]]
    # (line, pause_after) — the hold lands after the LAST down command so the
    # port is actually down for the full window before the bring-up starts.
    steps: list = [(c, 0.0) for c in down[:-1]]
    steps.append((down[-1], max(0.0, float(down_seconds))))
    steps += [(c, 0.0) for c in up]
    # Pass the real sequence as the "command" so the audit row + the [ssh] log
    # line say exactly what was typed into the switch, rather than a blank.
    failsafe = resolve_interface_failsafe(host_id, hosts_config)
    result = await run_command(
        host_id, "; ".join(down + up), hosts_config,
        timeout=timeout,
        bounce_plan={"steps": steps, "failsafe": failsafe},
    )
    return {
        "ok": bool(result.get("ok")),
        "interface": iface,
        "down_seconds": down_seconds,
        "commands": down + up,
        "failsafe": {
            "enabled": bool(failsafe.get("enabled")),
            "minutes": failsafe.get("minutes") or 0,
            "armed": bool(result.get("failsafe_armed")),
            "cancelled": bool(result.get("failsafe_cancelled")),
        },
        "transcript": str(result.get("stdout") or "").strip(),
        "error": "" if result.get("ok") else (result.get("error") or "bounce did not complete"),
    }


def get_destructive_patterns() -> tuple[str, ...]:
    """Return the active destructive-command regexes.

    Operator's ``ssh_destructive_patterns`` setting wins when non-empty;
    otherwise the hard-coded defaults. One pattern per line or CSV.
    Patterns are raw regex — the UI editor shows them verbatim.
    """
    s = get_global_ssh_settings()["destructive_patterns"]
    if not s:
        return DEFAULT_DESTRUCTIVE_PATTERNS
    # Accept newlines or commas as the separator so the textarea UX
    # works either way.
    parts = [p.strip() for p in re.split(r"[\n,]+", s) if p.strip()]
    return tuple(parts) if parts else DEFAULT_DESTRUCTIVE_PATTERNS


def command_is_destructive(command: str) -> list[str]:
    """Return the list of destructive-pattern matches in ``command``.

    Empty list = safe by this heuristic. Multiple hits are preserved so
    the UI can show every reason the command tripped the gate.
    """
    if not command:
        return []
    hits: list[str] = []
    for pat in get_destructive_patterns():
        try:
            if re.search(pat, command, re.IGNORECASE):
                hits.append(pat)
        except re.error:
            # Malformed operator-supplied regex — treat as a no-op so
            # one bad entry doesn't brick the whole gate. The Settings
            # UI should validate up-front, but never trust it.
            continue
    return hits


# ---------------------------------------------------------------------------
# Host resolution + per-host settings
# ---------------------------------------------------------------------------
def _find_host_record(host_id: str, hosts_config: list[dict]) -> Optional[dict]:
    """Find a curated host record by id in the ``hosts_config`` list; ``None`` when absent."""
    if not host_id:
        return None
    hid = host_id.strip()
    for h in hosts_config or []:
        if (h or {}).get("id") == hid:
            return h
    return None


# Module-level dedupe for the verbose resolve / status diagnostics.
# `resolve_ssh_params` and `ssh_status` are called on every drawer
# status poll — one click into the Hosts view can fire 30+ resolutions,
# each emitting 9+ trace lines. Without dedupe, Admin → Logs fills with
# the same trace over and over. We stash a signature of the inputs per
# host_id; repeat calls with IDENTICAL inputs print nothing (the result
# hasn't changed, so the trace would be identical). Any input change
# (hosts_config edit, group SSH update, global default flip) mints a
# new signature and the full trace re-emits so operators can diagnose
# the new state.
_resolve_input_sig: dict[str, str] = {}
_status_output_sig: dict[str, str] = {}


def _compute_resolve_signature(
    record: Optional[dict],
    g_settings: dict,
    host_groups_raw: str,
) -> str:
    """Stable one-line signature of the inputs that feed
    ``resolve_ssh_params``. Any change ⇒ different signature ⇒
    the resolve trace re-emits on the next call.
    """
    import hashlib, json
    # Non-security cache key: this digest only fingerprints the resolve
    # inputs to decide whether to re-emit the verbose trace — it's never
    # stored, compared for auth, or transmitted. ``usedforsecurity=False``
    # says so (and clears the weak-MD5 algorithm alert); the speed of MD5 is
    # exactly what we want for a per-call signature.
    m = hashlib.md5(usedforsecurity=False)
    # `json.dumps(..., sort_keys=True, default=str)` produces a
    # stable serialisation regardless of dict key insertion order
    # (`repr(dict)` was sensitive to that — a hosts_config copy
    # with re-inserted keys would blow the cache and re-emit the
    # full verbose trace). in the code review.
    m.update(json.dumps(record, sort_keys=True, default=str).encode(errors="ignore"))
    # Only the fields that actually influence resolution — drops
    # known_hosts + fingerprint etc. which don't change auth path.
    relevant = (
        g_settings.get("user"),
        g_settings.get("port"),
        bool(g_settings.get("private_key")),
        bool(g_settings.get("password")),
        g_settings.get("fqdn_suffix"),
    )
    m.update(json.dumps(relevant, default=str).encode(errors="ignore"))
    m.update(host_groups_raw.encode(errors="ignore"))
    return m.hexdigest()


def _stamp_server_fingerprint(conn, resolved: dict) -> None:
    """Extract the connected server's SHA256 host-key fingerprint and
    record it under ``resolved["server_key_fingerprint"]``. Shared
    between ``run_command`` and ``_open_connection`` so the audit row
    + TOFU diagnostic see the same shortened fingerprint format
    regardless of which path established the connection.
    """
    try:
        server_key = conn.get_server_host_key()
        fp = server_key.get_fingerprint() if server_key else ""
        if fp and ":" in fp:
            fp = fp.split(":", 1)[1]
        resolved["server_key_fingerprint"] = fp[:16]
    except (AttributeError, ValueError, TypeError, asyncssh.Error):
        resolved["server_key_fingerprint"] = ""


def _resolve_password_for_host(
    host_id: str,
    hosts_config: list,
    resolved: dict,
    global_password: str,
) -> tuple[Optional[str], str]:
    """Resolve the actual SSH password used for ``host_id`` AND the
    audit-source label.

    Shared between ``run_command`` and ``_open_connection`` so both go
    through one source-of-truth for "did this connection authenticate
    via per_host / sub_group / main_group / global". Honours the
    downgrade rule: if ``resolved["password_source"]`` is per_host /
    sub_group / main_group but the matching record's password is empty,
    falls back to the global password and reports source ``"global"``.
    Returns ``(password, source_label)``.
    """
    ssh_password: Optional[str] = None
    record = _find_host_record(host_id, hosts_config)
    src = resolved.get("password_source") or ""
    if src == "per_host":
        if record and isinstance(record.get("ssh"), dict):
            ssh_password = (record["ssh"].get("password") or "").strip() or None
    elif src in ("sub_group", "main_group"):
        main_group, sub_group = _groups_for_host(record)
        target = sub_group if src == "sub_group" else main_group
        if target and isinstance(target.get("ssh"), dict):
            ssh_password = (target["ssh"].get("password") or "").strip() or None
    if ssh_password is None and global_password:
        ssh_password = global_password
        if src and src != "global":
            print(f"[ssh] {host_id!r} password_source downgraded "
                  f"from {src!r} to 'global' (no password at recorded source)")
            return ssh_password, "global"
    return ssh_password, src


def _safe_int(v: Any) -> Optional[int]:
    """Best-effort ``int(v)`` that returns ``None`` instead of raising.

    Used wherever we read a numeric field out of operator-authored JSON
    (host_groups, hosts_config, asset_inventory rows) — the field MAY
    be missing, MAY be a string, MAY be a JSON number, and a typo
    shouldn't crash the resolver.
    """
    if v is None:
        return None
    try:
        return int(v)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _groups_for_host(record: Optional[dict], *, verbose: bool = True) -> tuple[Optional[dict], Optional[dict]]:
    """Match a host_config record against the persisted ``host_groups``
    setting and return ``(main_group, sub_group)`` — either may be
    ``None`` when no match. Sub-group is the most-specific match
    (host's custom_number sits inside the sub-group's range AND that
    sub-group is a child of the matched main_group).

    Loaded directly from settings so this works in contexts that
    don't already have the parsed groups list (the SSH runner is one
    such caller). Tolerant — malformed JSON / missing setting return
    ``(None, None)``.
    """

    def _log(msg: str) -> None:
        if verbose:
            print(msg)

    rid = (record or {}).get("id") if isinstance(record, dict) else None
    if record is None:
        _log("[ssh] _groups_for_host: record is None")
        return None, None
    cn = record.get("custom_number")
    if cn is None:
        _log(f"[ssh] _groups_for_host id={rid!r}: custom_number is None — no group match possible")
        return None, None
    cn_int = _safe_int(cn)
    if cn_int is None:
        _log(f"[ssh] _groups_for_host id={rid!r}: custom_number={cn!r} not int-parseable")
        return None, None
    from logic.db import get_setting
    raw = get_setting(Settings.HOST_GROUPS) or ""
    if not raw.strip():
        _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: host_groups setting is empty — no groups defined")
        return None, None
    try:
        groups = json.loads(raw)
    except (TypeError, ValueError) as e:
        _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: host_groups JSON parse failed: {e}")
        return None, None
    if not isinstance(groups, list):
        _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: host_groups is not a list (got {type(groups).__name__})")
        return None, None
    _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: scanning {len(groups)} group(s)")

    def _group_range(g: dict) -> Optional[tuple[int, int]]:
        rs = _safe_int(g.get("range_start"))
        re_ = _safe_int(g.get("range_end"))
        if rs is None or re_ is None:
            return None
        return rs, re_

    # Capture cn_int as a non-None local so the closure below sees a
    # narrowed ``int`` — pyright doesn't carry outer-scope narrowing
    # into nested function bodies.
    cn_target: int = cn_int

    def _scan(filt, label: str) -> Optional[dict]:
        """Walk ``groups``, return the first dict whose ``filt(g)`` is
        true AND whose ``range_start..range_end`` covers ``cn_target``."""
        for g in groups:
            if not isinstance(g, dict):
                continue
            if not filt(g):
                continue
            rng = _group_range(g)
            if rng is None:
                continue
            rs, re_ = rng
            if rs <= cn_target <= re_:
                _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_target}: matched {label} "
                     f"name={g.get('name')!r} range={rs}-{re_} "
                     f"ssh_keys={list((g.get('ssh') or {}).keys())}")
                return g
        return None

    main_group = _scan(lambda g: not g.get("parent_name"), "main_group")
    if main_group is None:
        _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: NO main_group whose range covers cn — "
             f"check Admin → Host Groups (top-level group's range_start..range_end must include {cn_int})")
    sub_group: Optional[dict] = None
    if main_group is not None:
        parent = main_group.get("name")
        sub_group = _scan(lambda g: g.get("parent_name") == parent, "sub_group")
        if sub_group is None:
            _log(f"[ssh] _groups_for_host id={rid!r} cn={cn_int}: no sub_group matched (main only)")
    return main_group, sub_group


def _asset_fqdn_for_record(record: Optional[dict]) -> str:
    """Look up the asset-inventory row matching a host's custom_number
    and return its LAST hostname (most-specific FQDN by upstream
    convention). Returns "" when no match / no hostnames.

    Used by `resolve_ssh_params` as a fallback target when the host
    record's id is bare (no dot) and no `ssh_fqdn_suffix` is set —
    saves the operator from having to manually enter the FQDN in
    each per-host SSH override when the asset already knows it.
    """
    if not isinstance(record, dict):
        return ""
    cn_int = _safe_int(record.get("custom_number"))
    if cn_int is None:
        return ""
    try:
        from logic import asset_inventory as _ai
        cache = _ai.load_cache()
        idx = _ai.index_by_custom_number(cache.get("assets") or [])
        raw = idx.get(cn_int)
        if not isinstance(raw, dict):
            return ""
        _hn_raw = raw.get("Hostname") or raw.get("hostname") or ""
        hostname_str = (_hn_raw if isinstance(_hn_raw, str) else "").strip()
        if not hostname_str:
            return ""
        # Pick the LAST entry — by <asset-api-host> convention the CSV is
        # ordered least-specific → most-specific (raw IP first,
        # canonical FQDN last). Skip any entry that looks like an
        # IP address — those aren't valid SSH targets.
        parts = [p.strip() for p in hostname_str.split(",") if p.strip()]
        # Walk from the end backwards, pick the first non-IP entry.
        ip_pat = re.compile(r"^\d+\.\d+\.\d+\.\d+$")
        for p in reversed(parts):
            if ip_pat.match(p):
                continue
            return p
        return ""
    except (AttributeError, TypeError, ValueError):
        return ""


def _group_ssh(group: Optional[dict]) -> dict:
    """Extract a {user, port, password} dict from a group's ``ssh``
    sub-block. Returns empty dict for missing/malformed inputs so
    callers can iterate uniformly across all four credential layers.
    """
    if not isinstance(group, dict):
        return {}
    s = group.get("ssh")
    return s if isinstance(s, dict) else {}


def resolve_ssh_params(host_id: str, hosts_config: list[dict], *,
                       bypass_master_gate: bool = False) -> dict:
    """Merge global defaults + group + per-host overrides into one
    connect spec.

    Credentials priority ladder (most specific wins):
      1. per-host (``hosts_config[].ssh``)
      2. per-sub-group (``host_groups[].ssh`` on a group with a parent)
      3. per-main-group (``host_groups[].ssh`` on a top-level group)
      4. global default (``ssh_default_*`` settings)

    Returns ``{host, user, port, disabled, key_set, password_set,
    known_hosts_set, key_fingerprint, password_source, error}``.
    ``password_source`` is one of ``"per_host"`` / ``"sub_group"`` /
    ``"main_group"`` / ``"global"`` / ``""`` — used by ``run_command``
    to pick the matching password value, and surfaced to the UI for
    operator transparency.

    ``bypass_master_gate=True`` skips ONLY the global ``ssh_enabled``
    master-switch short-circuit — used by the explicit admin Test path so
    the operator can verify a host's SSH connection BEFORE enabling +
    saving the master switch (the Test click authorises this one probe,
    mirroring the Weather / public_ip tests). The PER-HOST opt-in
    (``hosts_config[].ssh.enabled``) is STILL enforced below — a host the
    operator hasn't SSH-enabled is never testable.
    """
    record = _find_host_record(host_id, hosts_config)
    g = get_global_ssh_settings()
    # Dedupe the verbose trace — compute a signature from the inputs
    # that actually influence resolution. Matching signature means the
    # result hasn't changed since the last call for this host_id, so
    # re-printing the 9+ trace lines would be pure noise. First call
    # ever (or first after ANY input change) emits the full trace.
    from logic.db import get_setting as _get_setting
    # Per-service master switch. When SSH is globally disabled
    # in Admin → SSH, force every resolution to "disabled" with a
    # clear error. The stored creds + per-host overrides STAY in the
    # settings table — flipping the switch back on resumes service
    # without re-typing. Note this short-circuits BEFORE the heavier
    # per-host walk, so the cost stays at one DB read. The explicit admin
    # Test path passes bypass_master_gate=True so it can probe before the
    # master switch is saved on (per-host opt-in below still applies).
    if (not bypass_master_gate
        and (_get_setting(Settings.SSH_ENABLED, "true") or "true").lower() != "true"):
        return {
            "host": "",
            "user": g["user"],
            "port": g["port"],
            "disabled": True,
            "key_set": bool(g["private_key"]),
            "password_set": bool(g["password"]),
            "known_hosts_set": bool(g["known_hosts"]),
            "key_fingerprint": "",
            "password_source": "",
            "error": "SSH disabled in Admin → SSH (master switch off)",
        }
    _groups_raw = _get_setting(Settings.HOST_GROUPS) or ""
    _new_sig = _compute_resolve_signature(record, g, _groups_raw)
    verbose = _resolve_input_sig.get(host_id) != _new_sig
    _resolve_input_sig[host_id] = _new_sig

    def _log(msg: str) -> None:
        if verbose:
            print(msg)

    _log(f"[ssh] resolve_ssh_params start id={host_id!r} record_found={record is not None} "
         f"global_user={g.get('user')!r} global_port={g.get('port')} "
         f"global_key_set={bool(g.get('private_key'))} global_password_set={bool(g.get('password'))} "
         f"global_fqdn_suffix={g.get('fqdn_suffix')!r}")
    resolved: dict[str, Any] = {
        "host": "",
        "user": g["user"],
        "port": g["port"],
        "disabled": False,
        "key_set": bool(g["private_key"]),
        "password_set": bool(g["password"]),
        "known_hosts_set": bool(g["known_hosts"]),
        "key_fingerprint": _key_fingerprint(g["private_key"], g["passphrase"]),
        "password_source": "global" if g["password"] else "",
        "error": None,
    }
    if record is None:
        resolved["error"] = f"unknown host_id: {host_id!r}"
        _log(f"[ssh] resolve_ssh_params id={host_id!r}: NO matching hosts_config record — "
             f"the host must exist in Admin → Hosts before SSH can resolve")
        return resolved

    main_group, sub_group = _groups_for_host(record, verbose=verbose)
    # Diagnostic — operators reported "Not configured" even after
    # saving group SSH creds. Logs which groups matched and what SSH
    # fields were on each, so root cause (custom_number missing /
    # group range mismatch / password not persisted) is visible in
    # Admin → Logs without further code changes.
    _log(
        f"[ssh] groups_for_host id={host_id!r} cn={record.get('custom_number')!r} "
        f"main={(main_group or {}).get('name')!r} "
        f"main_ssh_keys={list((main_group or {}).get('ssh', {}).keys()) if isinstance((main_group or {}).get('ssh'), dict) else None} "
        f"sub={(sub_group or {}).get('name')!r} "
        f"sub_ssh_keys={list((sub_group or {}).get('ssh', {}).keys()) if isinstance((sub_group or {}).get('ssh'), dict) else None}"
    )
    # Walk layers least-specific → most-specific so later overrides win.
    layer_specs = [
        ("main_group", _group_ssh(main_group)),
        ("sub_group", _group_ssh(sub_group)),
    ]
    for source_name, s in layer_specs:
        if not s:
            _log(f"[ssh] layer {source_name}: empty (no SSH overrides on this group)")
            continue
        applied = []
        u = str(s.get("user") or "").strip()
        if u:
            resolved["user"] = u
            applied.append(f"user={u!r}")
        if s.get("port") not in (None, "", 0):
            try:
                pi = int(s["port"])
                if 1 <= pi <= 65535:
                    resolved["port"] = pi
                    applied.append(f"port={pi}")
            except (TypeError, ValueError):
                pass
        if (s.get("password") or "").strip():
            resolved["password_set"] = True
            resolved["password_source"] = source_name
            applied.append("password=<set>")
        _log(f"[ssh] layer {source_name}: applied {applied or '<nothing — all fields blank>'}")

    per_host = (record.get("ssh") or {}) if isinstance(record.get("ssh"), dict) else {}
    # Target hostname resolution priority:
    # 1. per-host ssh.host override (operator pasted the full FQDN)
    # 2. per-host ssh.fqdn (alias for 1)
    # 3. curated `address` field (dedicated probe target — same field
    #    port-scan / ping / SNMP fall back to. Lets the operator set
    #    ONE address that every probe uses; SSH inherits it as the
    #    default when no SSH-specific override is set)
    # 4. record.id as-is (last resort — typically not what the
    #    operator wants, but the function must always return SOME
    #    target string for the caller's logging path)
    #
    # User-flagged: legacy `id + ssh_fqdn_suffix` and asset-inventory
    # FQDN fallbacks were dropped to avoid inconsistency between
    # what the operator typed in the editor and what SSH actually
    # connects to. Single source of truth: per-host SSH override
    # OR the curated address field. If neither is set, the resolver
    # falls through to the bare id — SSH won't connect (id is rarely
    # routable) but the explicit-set-the-address contract is what
    # the user wants over a clever auto-derive that "almost works".
    ssh_host_override = (per_host.get("host") or per_host.get("fqdn") or "").strip()
    curated_address = (record.get("address") or "").strip()
    base_id = record.get("id") or ""
    host_resolution_path: str
    if ssh_host_override:
        resolved["host"] = ssh_host_override
        host_resolution_path = "per_host_override"
    elif curated_address:
        resolved["host"] = curated_address
        host_resolution_path = "curated_address"
    else:
        resolved["host"] = base_id
        host_resolution_path = "id_as_is"
    _log(f"[ssh] host_resolution id={host_id!r}: target={resolved['host']!r} via {host_resolution_path}")
    per_host_applied = []
    u_override = (per_host.get("user") or "").strip()
    if u_override:
        resolved["user"] = u_override
        per_host_applied.append(f"user={u_override!r}")
    # Per-host password override trumps every layer above.
    if (per_host.get("password") or "").strip():
        resolved["password_set"] = True
        resolved["password_source"] = "per_host"
        resolved["_per_host_password"] = True
        per_host_applied.append("password=<set>")
    try:
        if per_host.get("port") not in (None, "", 0):
            resolved["port"] = int(per_host["port"])
            per_host_applied.append(f"port={resolved['port']}")
    except (TypeError, ValueError):
        pass
    # Per-host SSH is OPT-IN: the operator
    # must explicitly tick "Enable SSH for this host" in Admin → Hosts
    # for the row to inherit the global Admin → SSH master switch.
    # Hosts without the flag stay disabled even when SSH is globally on.
    # Computes `disabled` (the legacy output key consumed by every
    # caller and downstream UI) from the new positive flag so the
    # function's return shape stays stable.
    per_host_enabled = bool(per_host.get("enabled"))
    resolved["disabled"] = not per_host_enabled
    if per_host_enabled:
        per_host_applied.append("enabled=True")
    else:
        per_host_applied.append("enabled=False (default — host opt-in via Admin → Hosts)")
    _log(f"[ssh] layer per_host: applied {per_host_applied or '<nothing — no per-host overrides>'}")
    _log(f"[ssh] resolve_ssh_params done id={host_id!r}: "
         f"host={resolved['host']!r} user={resolved['user']!r} port={resolved['port']} "
         f"key_set={resolved['key_set']} password_set={resolved['password_set']} "
         f"password_source={resolved.get('password_source')!r} "
         f"disabled={resolved['disabled']}")
    return resolved


def resolve_ssh_connect_spec(host_id: str, hosts_config: list[dict]) -> dict:
    """Full SSH connect spec for a curated host — the resolved params from
    :func:`resolve_ssh_params` PLUS the actual password (via the
    per_host/sub_group/main_group/global ladder) and the global key material —
    ready to hand to an SSH client (e.g. the direct-Docker stats fallback).

    Honours the global SSH master switch + the per-host ``ssh.enabled`` opt-in
    (both surfaced as ``disabled``), so a host the operator hasn't SSH-enabled
    yields ``disabled=True`` and the caller skips it. Returns ``{host, user,
    port, password, private_key, passphrase, known_hosts, disabled, error}``."""
    resolved = resolve_ssh_params(host_id, hosts_config)
    g = get_global_ssh_settings()
    password, _src = _resolve_password_for_host(
        host_id, hosts_config, resolved, g.get("password") or "")
    return {
        "host": resolved.get("host") or "",
        "user": resolved.get("user") or g.get("user") or "root",
        "port": resolved.get("port") or g.get("port") or 22,
        "password": password or "",
        "private_key": g.get("private_key") or "",
        "passphrase": g.get("passphrase") or "",
        "known_hosts": g.get("known_hosts") or "",
        "disabled": bool(resolved.get("disabled")),
        "error": resolved.get("error"),
    }


def _key_fingerprint(private_key_pem: str, passphrase: str) -> str:
    """Return the SHA-256 fingerprint (last 16 hex chars) of the key's
    PUBLIC half, or '' when no key is configured / parsing fails.

    Cheap, cached per-process would be even cheaper; skipped for V1 —
    operators don't test-connect thousands of times per minute.
    """
    if not private_key_pem:
        return ""
    try:
        key = asyncssh.import_private_key(
            private_key_pem,
            passphrase=passphrase or None,
        )
        # AsyncSSH public-key objects expose ``get_fingerprint()`` in
        # openssh format (``SHA256:abc…``). Trim to 16 chars after the
        # prefix so the UI doesn't have to handle a long string.
        fp = key.get_fingerprint() or ""
        if ":" in fp:
            fp = fp.split(":", 1)[1]
        return fp[:16]
    except Exception as e:  # noqa: BLE001
        return f"parse-error: {type(e).__name__}"


# ---------------------------------------------------------------------------
# Core runner
# ---------------------------------------------------------------------------
async def _run_exec(conn, command: str, stdin_input: Optional[str],
                    base_result: dict, resolved: dict, started: float) -> None:
    """Run ``command`` as a single SSH exec request (the Linux path).

    ``request_pty='force'`` allocates a pseudo-TTY so interactive-ish tools
    like sudo detect a terminal (without a PTY sudo can silently no-op).
    ``input`` (when set) is written to the command's stdin then EOF.
    """
    _run_kwargs: dict[str, Any] = {"request_pty": "force"}
    if stdin_input is not None:
        _run_kwargs["input"] = stdin_input
    base_result["command_sent"] = True
    proc = await conn.run(command, **_run_kwargs)
    base_result["ok"] = True
    base_result["exit_code"] = proc.exit_status
    base_result["stdout"] = (proc.stdout or "")[: 256 * 1024]
    base_result["stderr"] = (proc.stderr or "")[: 256 * 1024]
    # asyncssh's run() (default str encoding) returns str stdout/stderr; the
    # stubs widen to ``bytes | str | None`` so coerce to str for .replace().
    stdout_preview = str(proc.stdout or "")[:400].replace("\n", " | ")
    stderr_preview = str(proc.stderr or "")[:400].replace("\n", " | ")
    print(
        f"[ssh] run DONE host={resolved.get('host')!r} "
        f"user={resolved.get('user')!r} exit={proc.exit_status} "
        f"duration_ms={int((time.time() - started) * 1000)} "
        f"len_out={len(proc.stdout or '')} len_err={len(proc.stderr or '')}"
    )
    if stdout_preview:
        print(f"[ssh] run stdout: {stdout_preview}")
    if stderr_preview:
        print(f"[ssh] run stderr: {stderr_preview}")
    # Non-zero exit with empty stderr is a classic silent-sudo signature.
    if proc.exit_status and proc.exit_status != 0 and not proc.stderr:
        print(
            f"[ssh] run WARN exit={proc.exit_status} but stderr was empty — "
            f"possible silent-sudo / permission failure"
        )


# noinspection DuplicatedCode
async def _run_bounce_shell(conn, plan: dict, base_result: dict) -> None:
    """Arm the dead-man switch (verified), bounce the port, cancel the switch.

    Ordering is the whole point: the reload is scheduled and CONFIRMED before
    the interface is touched, so if the shut cuts our own session the switch
    still reboots itself back to a working config. See the module-level
    dead-man-switch notes for why the arm is verified rather than assumed.
    """
    proc = await conn.create_process(term_type="xterm", term_size=(120, 40))
    chunks: list[str] = []
    dropped = False

    async def _drain(seconds: float) -> str:
        """Read for up to ``seconds``; return just what arrived in this call."""
        nonlocal dropped
        got: list[str] = []
        end = time.time() + max(0.0, seconds)
        while True:
            remaining = end - time.time()
            if remaining <= 0:
                break
            try:
                data = await asyncio.wait_for(proc.stdout.read(4096), timeout=remaining)
            except (asyncio.TimeoutError, TimeoutError):
                break
            except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
                dropped = True
                break
            if not data:
                dropped = True
                break
            text = data if isinstance(data, str) else str(data)
            got.append(text)
            chunks.append(text)
        return "".join(got)

    def _say(text: str) -> bool:
        nonlocal dropped
        try:
            proc.stdin.write(text if text.endswith(("\n", "\r")) else text + "\n")
            return True
        except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
            dropped = True
            return False

    fs = plan.get("failsafe") or {}
    base_result["failsafe_armed"] = False
    base_result["failsafe_cancelled"] = False

    # 1. Arm + VERIFY. Abort before touching the port if we can't confirm it.
    if fs.get("enabled"):
        if not _say(fs["arm"]):
            base_result["ok"] = False
            base_result["error"] = "lost the session before the failsafe could be armed"
            base_result["stdout"] = "".join(chunks)[: 256 * 1024]
            return
        reply = await _drain(3.0)
        if _FAILSAFE_CONFIRM_PROMPT_RE.search(reply) and not _FAILSAFE_ARMED_RE.search(reply):
            # The device wants to reload NOW, not schedule one. Decline
            # explicitly — leaving this unanswered would let the next line be
            # taken as the confirmation and reboot the switch.
            _say("N")
            await _drain(1.0)
            base_result["ok"] = False
            base_result["error"] = (
                f"failsafe NOT armed: the switch treated {fs['arm']!r} as an "
                f"immediate reload and asked for confirmation (declined). "
                f"The port was NOT touched. Fix the arm command for this host "
                f"or disable the failsafe.")
            base_result["stdout"] = "".join(chunks)[: 256 * 1024]
            return
        if not _FAILSAFE_ARMED_RE.search(reply):
            base_result["ok"] = False
            base_result["error"] = (
                f"failsafe NOT armed: no scheduled-reload confirmation from the "
                f"switch after {fs['arm']!r}. The port was NOT touched — "
                f"proceeding would have meant believing you had an automatic "
                f"undo that does not exist.")
            base_result["stdout"] = "".join(chunks)[: 256 * 1024]
            return
        base_result["failsafe_armed"] = True

    # 2. The bounce itself.
    for line, pause in plan["steps"]:
        if dropped or not _say(line):
            break
        await _drain(0.6)
        if pause > 0:
            await asyncio.sleep(pause)
            await _drain(0.4)

    # 3. Cancel the failsafe — only reachable if we still have the session,
    #    which is exactly the case where we no longer need the reboot.
    if fs.get("enabled") and base_result["failsafe_armed"] and not dropped:
        if _say(fs["cancel"]):
            reply = await _drain(3.0)
            base_result["failsafe_cancelled"] = bool(_FAILSAFE_CANCELLED_RE.search(reply))

    transcript = "".join(chunks)
    base_result["stdout"] = transcript[: 256 * 1024]
    base_result["ok"] = not dropped
    if dropped:
        base_result["error"] = (
            "the switch closed the SSH session part-way through the sequence — "
            "if you bounced the port carrying this management connection it is "
            "still DOWN"
            + (f", but the failsafe is armed: the switch reboots in "
               f"{fs.get('minutes')} min and comes back with the port UP "
               f"(the change was never saved to startup-config)."
               if base_result["failsafe_armed"] else
               ". No failsafe was armed, so it must be brought back up "
               "out-of-band (console, or another path to the switch)."))
    elif base_result["failsafe_armed"] and not base_result["failsafe_cancelled"]:
        base_result["error"] = (
            f"the port bounced, but the scheduled reload could NOT be confirmed "
            f"cancelled — this switch will REBOOT in ~{fs.get('minutes')} min "
            f"unless you run {fs.get('cancel')!r} on it now.")
        base_result["ok"] = False


async def _run_shell_query(conn, command: str, timeout: float,
                           base_result: dict, resolved: dict,
                           started: float) -> None:
    """Type a read-only command into an interactive shell and read the reply.

    Separate from :func:`_run_shell_sequence`, which shares the interactive
    shell but not the question it is asking. That one drives a reboot, so it
    treats the channel dropping as success and waits out the whole budget
    otherwise. A `show` command never drops the channel, so running one
    through it would report failure after the full timeout with the answer
    sitting in the transcript.

    What ends a query instead is the device going quiet: it prints its reply
    and returns to a prompt. So this reads until nothing has arrived for
    QUIET_S, which is the only end-of-output signal available without knowing
    the device's prompt string.

    Needed at all because the switches this asks refuse SSH exec requests, so
    the ordinary exec path is not available for them.
    """
    QUIET_S = 1.2
    # Let the device finish its login banner before typing into it. These
    # switches print a multi-line welcome on connect, and the command was
    # being written into the middle of it — seen live as
    # `Server Room / Rackshow mac address-table ...`, the banner's last line
    # and the command run together on one line. It was accepted every time,
    # but only because this device echoes and buffers; one that discards input
    # while printing would swallow the command, and the result would look like
    # a device that answered nothing rather than one that was never asked.
    #
    # Bounded from both ends so a quiet device costs nothing: give up waiting
    # after BANNER_SILENT_S if NOTHING has arrived (a device that says nothing
    # until spoken to is normal), and stop as soon as a banner that did arrive
    # has been quiet for BANNER_QUIET_S. BANNER_MAX_S caps the whole wait.
    BANNER_QUIET_S = 0.4
    BANNER_SILENT_S = 0.8
    BANNER_MAX_S = 3.0
    proc = await conn.create_process(term_type="xterm", term_size=(200, 4000))
    banner_chunks: list[str] = []
    _b_start = time.time()
    _b_last = _b_start
    while (time.time() - _b_start) < BANNER_MAX_S:
        try:
            data = await asyncio.wait_for(proc.stdout.read(4096), timeout=0.2)
        except (asyncio.TimeoutError, TimeoutError):
            if banner_chunks:
                if (time.time() - _b_last) >= BANNER_QUIET_S:
                    break
            elif (time.time() - _b_start) >= BANNER_SILENT_S:
                break
            continue
        except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
            break
        if not data:
            break
        banner_chunks.append(data if isinstance(data, str)
                             else data.decode("utf-8", "replace"))
        _b_last = time.time()
    banner = "".join(banner_chunks)

    chunks: list[str] = []
    try:
        proc.stdin.write(command if command.endswith(("\n", "\r"))
                         else command + "\n")
    except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError) as e:
        base_result["error"] = f"could not send the query: {e}"
        return
    deadline = time.time() + max(2.0, timeout)
    last = time.time()
    while time.time() < deadline:
        try:
            data = await asyncio.wait_for(proc.stdout.read(4096), timeout=0.4)
        except (asyncio.TimeoutError, TimeoutError):
            # Quiet for long enough: the device has finished answering. Only
            # counts once something has actually arrived, so a slow device
            # is not mistaken for a finished one.
            if chunks and (time.time() - last) >= QUIET_S:
                break
            continue
        except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
            break
        if not data:
            break
        chunks.append(data if isinstance(data, str)
                      else data.decode("utf-8", "replace"))
        last = time.time()
    # Leave the shell rather than dropping the connection under the device.
    try:
        proc.stdin.write("exit\n")
    except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
        pass
    out = "".join(chunks)[: 256 * 1024]
    # `stdout` is now the reply to the COMMAND, with the login banner drained
    # separately above rather than sitting in front of it. That makes `ok`
    # mean what it says: previously any connection that printed a welcome
    # satisfied `bool(out.strip())`, so a command that returned nothing at all
    # still reported success on the strength of the banner. The banner stays
    # in `transcript`, which is the field for reading afterwards.
    base_result["ok"] = bool(out.strip())
    base_result["stdout"] = out
    base_result["transcript"] = (banner + out) if banner else out
    if not base_result["ok"]:
        base_result["error"] = (
            "the device returned nothing before the timeout — it may be "
            "sitting at a prompt this command did not answer")
    print(f"[ssh] query DONE host={resolved.get('host')!r} "
          f"user={resolved.get('user')!r} "
          f"duration_ms={int((time.time() - started) * 1000)} "
          f"len_out={len(out)} len_banner={len(banner)}")
    # 800, not 400. These devices open with a multi-line welcome banner, so
    # the first few hundred characters are furniture and the answer starts
    # after it. At 400 a truncated MAC-table reply ended one character into
    # the word "Port", which read as a complete-looking header and hid that
    # the rows under it had never arrived.
    preview = out[:800].replace("\n", " | ")
    if preview:
        print(f"[ssh] query stdout: {preview}")


async def _run_shell_sequence(conn, command: str, stdin_input: Optional[str],
                              timeout: float, base_result: dict,
                              resolved: dict, started: float) -> None:
    """Type ``command`` (+ ``stdin_input`` as the prompt answer) into an
    interactive PTY shell and read until the channel closes or ``timeout``
    elapses.

    Used for network gear (Cisco SG300 and similar) whose SSH server only
    offers an interactive shell and refuses exec requests — an exec-mode
    reboot just hangs. Success is signalled EITHER by the connection
    dropping (the box went down) OR by a reboot-in-progress phrase appearing
    in the transcript (``_REBOOT_IN_PROGRESS_RE`` — a switch prints
    "Shutting down ..." and only drops the session seconds later, which
    would otherwise trip the timeout). A genuine timeout means the device is
    still waiting at a prompt, and the full transcript is captured + logged
    so the operator can see which prompt and set the host's
    'Reboot prompt answer'.
    """
    proc = await conn.create_process(term_type="xterm", term_size=(120, 40))
    chunks: list[str] = []
    closed = False
    rebooting = False
    # The answer is typed PER PROMPT, as each prompt appears — never written
    # ahead of time.
    #
    # A Cisco SG300 with unsaved changes asks TWO questions:
    #   1. "You haven't saved your changes. Are you sure ... ? (Y/N)[N]"
    #   2. "This command will reset the whole system ... ? (Y/N)[N]"
    # Each takes a single keypress, and a bare Enter takes the bolded
    # DEFAULT (N). The previous code wrote the whole answer once, 0.4s after
    # the command: its "Y" answered question 1, and its trailing newline was
    # still in the input buffer when question 2 appeared, so the switch read
    # that as "take the default" and ABORTED its own reload — surfacing to
    # the operator as "device did not reboot within 15s".
    #
    # So: write the answer WITHOUT its terminator each time a prompt is seen,
    # and send Enter only if the device then sits silent (gear that needs
    # Enter to commit). A terminator can never leak into the next question.
    answer = (stdin_input or "").rstrip("\r\n")
    answered = 0
    scan_from = 0           # only hunt for a prompt in not-yet-answered output
    commit_pending = False  # a bare answer went out; Enter may be needed
    commit_at = 0.0         # ...and this is when we give up waiting
    blind_sent = False      # last-resort fallback for an unrecognised prompt
    max_answers = 8         # a device looping on prompts must not loop us
    # Commands to type, in order. A configured save command runs FIRST so the
    # running-config reaches startup-config before the box goes down — see
    # resolve_restart for why answering "Y" to the unsaved-changes prompt is
    # NOT a way to save. The save's own confirmation prompt (an SG300 asks
    # "Overwrite file [startup-config] ... (Y/N)") is answered by the same
    # per-prompt loop below.
    queue = [c for c in ((resolved or {}).get("save"), command) if c]

    def _type(cmd: str) -> None:
        proc.stdin.write(cmd if cmd.endswith(("\n", "\r")) else cmd + "\n")

    try:
        _type(queue.pop(0))
    except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
        closed = True
    deadline = time.time() + max(2.0, timeout)
    blind_after = time.time() + 2.0
    while not closed:
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        # Poll briefly while expecting something (a prompt to answer, an Enter
        # to commit, or a queued command to send once the device goes idle);
        # otherwise wait out the whole remaining budget.
        waiting = (commit_pending or bool(queue)
                   or (answer and answered == 0 and not blind_sent))
        try:
            data = await asyncio.wait_for(
                proc.stdout.read(4096),
                timeout=min(remaining, 0.6) if waiting else remaining,
            )
        except (asyncio.TimeoutError, TimeoutError):
            try:
                if commit_pending:
                    if time.time() < commit_at:
                        continue   # not quiet for long enough yet
                    # The device took our keypress and has stayed quiet
                    # since — gear that wants Enter to commit an answer.
                    # Deliberately NOT triggered by "some output
                    # arrived": such a device echoes the keypress
                    # instantly and only then waits, so an echo proves
                    # nothing. The wait is long enough that a switch
                    # which simply moves to its next question (that is
                    # milliseconds, not seconds) has already been
                    # answered by the prompt branch below, so this Enter
                    # can not leak into a later question.
                    proc.stdin.write("\n")
                    commit_pending = False
                    continue
                if queue:
                    # Previous command finished (device idle at its prompt) —
                    # type the next one. This is how the save runs to
                    # completion BEFORE the reboot command is sent.
                    _type(queue.pop(0))
                    blind_after = time.time() + 2.0
                    continue
                if (answer and answered == 0 and not blind_sent
                        and time.time() >= blind_after):
                    # No prompt we recognise ever appeared. Fall back to the
                    # old blind write so an unusual prompt shape still gets
                    # answered instead of silently timing out.
                    proc.stdin.write(answer + "\n")
                    blind_sent = True
                    continue
            except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
                closed = True
            break
        except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
            closed = True
            break
        if not data:  # "" / None == EOF == channel closed (reboot fired)
            closed = True
            break
        chunks.append(data if isinstance(data, str) else str(data))
        seen = "".join(chunks)
        # The device may ACK the reboot ("Shutting down ...") well before it
        # actually drops the SSH session. Once we see that, the reboot has
        # fired — stop waiting + report success instead of timing out.
        if _REBOOT_IN_PROGRESS_RE.search(seen):
            rebooting = True
            break
        # Answer any confirmation prompt in output we haven't scanned yet.
        # `scan_from` moves past everything seen at answer time, so each
        # prompt is answered exactly once and the echo of our own keypress
        # can't be mistaken for a fresh question.
        if (answer and answered < max_answers
                and _FAILSAFE_CONFIRM_PROMPT_RE.search(seen[scan_from:])):
            try:
                proc.stdin.write(answer)
            except (BrokenPipeError, ConnectionResetError, asyncssh.Error, OSError):
                closed = True
                break
            answered += 1
            scan_from = len(seen)
            commit_pending = True
            commit_at = time.time() + 1.5
    transcript = "".join(chunks)
    base_result["stdout"] = transcript[: 256 * 1024]
    base_result["ok"] = bool(closed or rebooting)
    if not base_result["ok"]:
        base_result["error"] = (
            f"device did not reboot within {timeout:.0f}s — it may be waiting "
            f"at a prompt. Check the captured output below and set the host's "
            f"'Reboot prompt answer' (Admin → Hosts → SSH) accordingly."
        )
    try:
        proc.close()
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception:  # noqa: BLE001
        pass
    # Always log the device transcript — the whole point of shell mode is
    # that "what the device said" is visible even when it didn't reboot.
    outcome = "REBOOTING(ok)" if rebooting else ("CLOSED(ok)" if closed else "TIMEOUT")
    preview = transcript[:600].replace("\r", "").replace("\n", " | ")
    print(
        f"[ssh] reboot-shell {outcome} "
        f"host={resolved.get('host')!r} user={resolved.get('user')!r} "
        f"duration_ms={int((time.time() - started) * 1000)} "
        f"len_out={len(transcript)}"
    )
    if preview:
        print(f"[ssh] reboot-shell output: {preview}")


async def run_command(
    host_id: str,
    command: str,
    hosts_config: list[dict],
    timeout: float = 30.0,
    dry_run: bool = False,
    bypass_master_gate: bool = False,
    stdin_input: Optional[str] = None,
    shell_mode: bool = False,
    shell_query: bool = False,
    bounce_plan: Optional[dict] = None,
) -> dict:
    """Execute ``command`` over SSH on the host resolved from ``host_id``.

    ``stdin_input`` (when set) is written to the remote command's stdin —
    used to auto-answer interactive prompts on network gear whose reboot
    verb prompts ``Y/N`` (e.g. a Cisco SG300 ``reload``). Leave ``None``
    for the normal "run and read stdout" path.

    ``shell_mode`` opens an interactive PTY SHELL instead of an SSH exec
    request: the ``command`` is TYPED into the shell (followed by
    ``stdin_input`` as the prompt answer) and output is read until the
    channel closes or ``timeout`` elapses. Network switches (Cisco SG300)
    commonly refuse exec requests, so a reboot via exec just hangs; shell
    mode reaches them. The full device transcript is captured + logged
    even on timeout (so the prompt the device is waiting at is visible),
    and the channel closing is treated as reboot-success.

    Returns a dict with ``ok``, ``exit_code``, ``stdout``, ``stderr``,
    ``duration_ms``, ``dry_run``, ``resolved``. On any error (bad
    credentials, unreachable host, timeout) returns ``ok: False`` with
    an ``error`` field populated — the function never raises so the
    caller can turn the result straight into an audit row + JSON
    response without a try/except wrapper at every call site.

    ``dry_run=True`` validates the resolved connection spec without
    actually executing. It exercises enough of the setup to catch the
    common configuration problems (missing key, host disabled, bad
    port, auth cool-down) while guaranteeing nothing runs on the box.

    ``bypass_master_gate=True`` skips ONLY the global ssh_enabled
    master-switch gate (used by the explicit admin Test path so a
    connection can be verified before the master switch is saved on); the
    per-host opt-in (``hosts_config[].ssh.enabled``) is still enforced.
    """
    started = time.time()
    base_result: dict[str, Any] = {
        "ok": False,
        "exit_code": None,
        "stdout": "",
        "stderr": "",
        "duration_ms": 0,
        "dry_run": bool(dry_run),
        "resolved": {},
        "error": None,
    }
    if not isinstance(command, str):
        base_result["error"] = "command must be a string"
        return base_result
    if len(command) > MAX_COMMAND_LEN:
        base_result["error"] = (
            f"command too long: {len(command)} bytes (max {MAX_COMMAND_LEN})"
        )
        return base_result

    resolved = resolve_ssh_params(host_id, hosts_config,
                                  bypass_master_gate=bypass_master_gate)
    base_result["resolved"] = resolved
    if resolved.get("error"):
        base_result["error"] = resolved["error"]
        return base_result
    if resolved.get("disabled"):
        base_result["error"] = "SSH is disabled for this host (per-host override)"
        return base_result
    if not resolved.get("host") or not resolved.get("user"):
        base_result["error"] = "SSH not configured (host + global user both required)"
        return base_result
    # Either a private key OR a password must be available — auth
    # proceeds via whichever is set. Per-host password overrides win
    # over the global one; global key wins over global password.
    if not resolved.get("key_set") and not resolved.get("password_set"):
        base_result["error"] = (
            "No SSH credentials configured — set a private key OR a "
            "password in Admin → SSH (or set ssh.password on this host "
            "row in Admin → Hosts)."
        )
        return base_result

    cd = _in_cooldown(host_id, resolved["user"])
    if cd is not None:
        base_result["error"] = (
            f"auth cool-down ({int(cd)}s remaining) — fix credentials "
            f"and wait before retrying"
        )
        return base_result

    if dry_run:
        # Compute and report as though we'd run the command, but
        # without opening a channel. The resolved block tells the UI
        # exactly where we would have connected.
        base_result["ok"] = True
        base_result["duration_ms"] = int((time.time() - started) * 1000)
        base_result["stdout"] = "(dry-run — no command executed)"
        return base_result

    g = get_global_ssh_settings()
    # Parse the private key ONLY if one is configured. With password-
    # only auth we skip this entirely so a bare-install operator who
    # never pasted a key isn't blocked from running commands.
    client_keys_arg: Any = None
    if g["private_key"]:
        try:
            client_keys_arg = [asyncssh.import_private_key(
                g["private_key"], passphrase=g["passphrase"] or None,
            )]
        except Exception as e:  # noqa: BLE001
            # If the key is bad but we also have a password (any
            # layer of the priority ladder), fall through silently
            # to password auth. Otherwise fail.
            if not resolved.get("password_set"):
                base_result["error"] = f"bad SSH key: {type(e).__name__}: {e}"
                return base_result
            client_keys_arg = None

    # Resolve password using the same priority ladder
    # `resolve_ssh_params` recorded via `password_source`. We re-read
    # the source's actual password value here (not stashed on
    # resolved[] — keeps secrets out of audit logs) and fall through
    # to global on a miss. fix : if the recorded source
    # has no password (operator deleted the field but didn't flip the
    # classification), downgrade `password_source` to `"global"` in
    # both `resolved` and `base_result` so the audit row reflects what
    # actually authenticated, not the stale classification.
    ssh_password, downgraded_src = _resolve_password_for_host(
        host_id, hosts_config, resolved, g["password"],
    )
    if downgraded_src == "global" and (resolved.get("password_source") or "") != "global":
        # Stamp the audit accordingly so incident review can trust the
        # recorded source.
        resolved["password_source"] = "global"
        if isinstance(base_result, dict) and "resolved" in base_result and isinstance(base_result["resolved"], dict):
            base_result["resolved"]["password_source"] = "global"

    # Known-hosts handling — see module docstring's "Host-key handling"
    # section. asyncssh accepts:
    # - a known_hosts file path
    # - a tuple of (known_hosts, hashed_known_hosts) buffers
    # - ``None`` to skip verification (TOFU-ish for V1)
    known_hosts_arg: Any = None
    if g["known_hosts"]:
        try:
            known_hosts_arg = asyncssh.import_known_hosts(g["known_hosts"])
        except Exception as e:  # noqa: BLE001
            base_result["error"] = (
                f"bad known_hosts blob: {type(e).__name__}: {e}"
            )
            return base_result

    # Auth preference: key first when both are set; else whichever is
    # available. asyncssh picks the first viable method from the list.
    preferred: list[str] = []
    if client_keys_arg:
        preferred.append("publickey")
    if ssh_password:
        preferred.append("password")
    if not preferred:
        base_result["error"] = "No SSH credentials available at connect time"
        return base_result

    # Entry log — one line at the start of every run so operators can
    # correlate "clicked Run" with "saw output" even when exceptions
    # happen BEFORE the result diagnostic lands. Command is truncated
    # via `sanitize_command_for_audit` so secrets in flags don't land
    # in the log; host/user/port/auth-methods plus dry_run flag are
    # always in the clear.
    sanitized = sanitize_command_for_audit(command)
    print(
        f"[ssh] run START host_id={host_id!r} "
        f"target={resolved.get('user')}@{resolved.get('host')}:{resolved.get('port')} "
        f"preferred_auth={preferred!r} key_set={resolved.get('key_set')} "
        f"password_set={resolved.get('password_set')} dry_run={bool(dry_run)} "
        f"cmd={sanitized[:200]!r}"
    )
    try:
        conn_ctx = asyncssh.connect(
            host=resolved["host"],
            port=resolved["port"],
            username=resolved["user"],
            client_keys=client_keys_arg,
            known_hosts=known_hosts_arg,
            # Don't let agent forwarding surprise the operator — explicit
            # "only the key we just loaded" is the least-surprising model.
            agent_path=None,
            password=ssh_password,
            preferred_auth=",".join(preferred),
            # Append legacy algorithms so old network gear (Cisco SG300 /
            # PDUs / BMCs) that only speaks SHA-1 KEX, CBC ciphers, SHA-1/MD5
            # MACs or DSA host keys can still be reached. Modern hosts stay
            # on modern algorithms — see _LEGACY_* constants above.
            kex_algs=_LEGACY_KEX_ALGS,
            encryption_algs=_LEGACY_ENCRYPTION_ALGS,
            mac_algs=_LEGACY_MAC_ALGS,
            server_host_key_algs=_LEGACY_HOST_KEY_ALGS,
            connect_timeout=max(5.0, min(timeout, 30.0)),
            login_timeout=max(5.0, min(timeout, 30.0)),
        )
        # Shell mode manages its own read deadline (== timeout); give the
        # outer guard headroom so the inner loop's clean break wins the race
        # instead of the outer raising TimeoutError and discarding the
        # captured device transcript.
        # A config sequence holds the session open for its own pauses, so its
        # wall-clock is the caller's timeout plus that hold — not the plain
        # command timeout.
        if bounce_plan:
            _outer_timeout = (timeout
                              + sum(float(p or 0) for _, p in bounce_plan["steps"])
                              + 25.0)
        else:
            _outer_timeout = (timeout + 10.0) if (shell_mode or shell_query) else timeout
        async with asyncio.timeout(_outer_timeout) if hasattr(asyncio, "timeout") else _NoopTimeout(_outer_timeout):
            async with conn_ctx as conn:
                # Pull the server host-key fingerprint into the result
                # so the UI can display what we trusted (especially
                # important in the no-known-hosts TOFU path).
                _stamp_server_fingerprint(conn, resolved)
                if bounce_plan:
                    await _run_bounce_shell(conn, bounce_plan, base_result)
                elif shell_query:
                    await _run_shell_query(
                        conn, command, timeout, base_result, resolved, started,
                    )
                elif shell_mode:
                    await _run_shell_sequence(
                        conn, command, stdin_input, timeout,
                        base_result, resolved, started,
                    )
                else:
                    await _run_exec(
                        conn, command, stdin_input,
                        base_result, resolved, started,
                    )
    except asyncssh.PermissionDenied as e:
        _arm_cooldown(host_id, resolved["user"])
        base_result["error"] = f"permission denied: {e} — cool-down armed"
        print(f"[ssh] run ERROR PermissionDenied host={resolved.get('host')!r}: {e} — cool-down armed")
    except asyncssh.HostKeyNotVerifiable as e:
        base_result["error"] = (
            f"host key not trusted: {e}. Paste the expected line into "
            f"Admin → SSH → Known hosts, or clear that field to accept "
            f"on first use (TOFU)."
        )
        print(f"[ssh] run ERROR HostKeyNotVerifiable host={resolved.get('host')!r}: {e}")
    except (asyncio.TimeoutError, TimeoutError):
        base_result["error"] = f"timeout after {timeout:.1f}s"
        print(f"[ssh] run ERROR timeout host={resolved.get('host')!r} after {timeout:.1f}s")
    except asyncssh.KeyExchangeFailed as e:
        # The peer offered NOTHING in our (already legacy-widened) algorithm
        # sets — so it's even older / more exotic than the _LEGACY_* lists
        # cover. Surface an actionable message naming the algorithm classes
        # rather than the raw asyncssh dump. (Caught BEFORE the generic
        # DisconnectError branch — KeyExchangeFailed subclasses it.)
        base_result["error"] = (
            f"SSH algorithm negotiation failed: {e}. The device offers only "
            f"algorithms OmniGrid can't enable even in legacy-compat mode. "
            f"If it's very old network gear, check its SSH/crypto firmware "
            f"settings — or reach it over Telnet/serial."
        )
        print(f"[ssh] run ERROR KeyExchangeFailed host={resolved.get('host')!r}: {e}")
    except asyncssh.ChannelOpenError as e:
        # Caught BEFORE the generic asyncssh.Error branch, which used to turn
        # this into a bare "ChannelOpenError: SSH connection closed". It means
        # something specific: the device accepted the login and then refused
        # (or dropped) the session OmniGrid asked for — so credentials, DNS
        # and reachability are all fine, and the cause is on the device.
        base_result["error"] = describe_channel_open_error(resolved.get("host") or host_id, e)
        base_result["command_sent"] = False  # no session, so it never ran
        print(f"[ssh] run ERROR ChannelOpenError host={resolved.get('host')!r}: "
              f"code={getattr(e, 'code', '?')} reason={getattr(e, 'reason', '') or e!s}")
    except (OSError, asyncssh.DisconnectError, asyncssh.Error) as e:
        # Classify into the shared error catalog so the frontend can
        # localise it + recognise unreachable hosts distinctly from
        # generic network errors. OSError 113 (EHOSTUNREACH), 101
        # (ENETUNREACH), 111 (ECONNREFUSED) etc. all route through
        # logic.errors.classify_exception → specific OG#### code.
        from logic import errors as _err
        og = _err.classify_exception(e)
        base_result["error"] = og.message
        base_result["error_code"] = og.code
        base_result["error_params"] = og.params
        print(f"[ssh] run ERROR {type(e).__name__} ({og.code}) "
              f"host={resolved.get('host')!r}: {e}")
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        base_result["error"] = f"unexpected: {type(e).__name__}: {e}"
        print(f"[ssh] run ERROR unexpected {type(e).__name__} host={resolved.get('host')!r}: {e}")

    base_result["duration_ms"] = int((time.time() - started) * 1000)
    return base_result


def describe_channel_open_error(host: str, exc: BaseException) -> str:
    """Operator-readable text for an asyncssh ``ChannelOpenError``: the login
    succeeded, then no session opened. Pure (no I/O) so it can be tested
    without a device.

    Two different things end this way, and the exception alone cannot tell
    them apart. Either the DEVICE refused the session (a full SSH session
    table, changed SSH settings) and said so, or the connection was CLOSED
    while the session was being opened — which is also how asyncssh reports
    rejecting a device's reply itself: since 2.24.2 it drops a connection
    whose session reply advertises a maximum packet size under 1024 bytes,
    and the waiting session then fails with "SSH connection closed". So a
    device's own reason is quoted as the device's; a bare close names both
    possibilities rather than blaming the device.
    """
    reason = str(getattr(exc, "reason", "") or exc or "").strip()
    hung_up = (not reason) or "connection closed" in reason.lower()
    if not hung_up:
        return (
            f"{host} accepted the SSH login, then refused to open a session "
            f"({reason}). The password and network path are fine; check the "
            f"device's SSH session limit and settings (`show users`, `show ip ssh` "
            f"on Cisco gear)."
        )
    return (
        f"{host} accepted the SSH login, but the connection closed before a "
        f"session opened. The password and network path are fine. Either the "
        f"device dropped the session (check `show users` / `show ip ssh` for a full "
        f"session table or changed SSH settings), or OmniGrid's SSH library "
        f"rejected the device's reply — newer versions refuse devices that "
        f"advertise very small packet sizes, which some older switches do."
    )


class _NoopTimeout:
    """Fallback for Python 3.10 which lacks ``asyncio.timeout``.

    We never actually hit this branch on 3.11+, but keeping the
    fallback keeps the runner importable in dev venvs that still run
    3.10. Real enforcement happens via asyncssh's own
    ``connect_timeout`` / ``login_timeout`` in that case.
    """

    def __init__(self, _seconds: float):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


async def reboot_host(host_id: str, hosts_config: list[dict], *,
                      timeout: float = 15.0) -> dict:
    """Reboot a curated host over SSH using its RESOLVED reboot verb.

    The single shared reboot path behind the Telegram ``/restart`` command, the
    Telegram-AI ``reboot_host`` action, AND the web AI / Cmd-K ``reboot_host``
    action — so all three behave identically. Reuses :func:`resolve_restart`
    (per-host ``ssh.restart_command`` / ``restart_input`` → global
    ``ssh_default_restart_command`` → built-in ``sudo reboot``) and
    :func:`run_command` (shell-mode for non-Unix gear like a Cisco SG300, whose
    SSH server refuses exec requests).

    A successful reboot drops the SSH session before an exit code can be read,
    so ``ok`` is inferred: from run_command's shell-mode success (channel closed /
    reboot-in-progress phrase), or in exec mode from a connection that was lost
    AFTER the command went out. A connection that failed before that, and a
    command that came back with an error (no sudo rights, not found), are
    failures. Returns ``{ok, command, error, transcript}`` — ``error`` is an
    actionable string on failure (incl. the "SSH not enabled / no credentials"
    message run_command returns when the host has no SSH channel). Never raises
    (mirrors run_command's contract)."""
    resolved = resolve_restart(host_id, hosts_config)
    cmd = resolved["command"]
    result = await run_command(
        host_id, cmd, hosts_config, timeout=timeout,
        stdin_input=resolved.get("input"),
        shell_mode=bool(resolved.get("shell")),
    )
    err = (result.get("error") or "").lower()
    # 128 and up: the command was killed by a signal, which is what a machine
    # going down does to it.
    code = result.get("exit_code")
    refused = isinstance(code, int) and 0 < code < 128
    dropped = bool(result.get("command_sent")) and "connection" in err and any(
        w in err for w in ("closed", "reset", "broken", "lost"))
    looks_ok = (bool(result.get("ok")) and not refused) or dropped
    said = " ".join(str(result.get("stderr") or result.get("stdout") or "").split())[:200]
    return {
        "ok": looks_ok,
        "command": cmd,
        "error": "" if looks_ok else (
            result.get("error")
            or (f"the command failed with exit code {code}" + (f": {said}" if said else "")
                if refused else "reboot command did not fire")),
        "transcript": str(result.get("stdout") or "").strip(),
    }


def write_reboot_audit(host_id: str, label: str, result: dict, actor: str) -> None:
    """Persist one ``host_reboot`` row in ``history`` for a :func:`reboot_host`
    call. Shared by the web ``POST /api/hosts/{id}/reboot`` route AND the
    Telegram-AI reboot branch so every reboot surface audits identically
    (the assert_op_type choke-point lives here, not at each caller). Best-effort
    — a write failure never breaks the reboot response. ``actor`` should encode
    the surface (e.g. ``telegram-ai:<user>`` / the web username)."""
    ok = bool(result.get("ok"))
    cmd = result.get("command") or ""
    try:
        from logic import ops as _ops
        from logic.db import db_conn as _dbc
        _ops.assert_op_type("host_reboot")
        events = [{
            "ts": time.time(),
            "level": "info" if ok else "error",
            "msg": (f"reboot cmd={cmd!r} ok={ok} "
                    f"err={result.get('error') or ''}")[:500],
        }]
        with _dbc() as c:
            c.execute(
                "INSERT INTO history "
                "(ts, op_type, target_kind, target_name, target_id, "
                " target_stack, status, duration, events, error, actor) "
                "VALUES (?, ?, 'host', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    int(time.time()), "host_reboot",
                    label or host_id, host_id, None,
                    "success" if ok else "error", 0.0,
                    json.dumps(events),
                    None if ok else (result.get("error") or "reboot did not fire"),
                    actor or "unknown",
                ),
            )
    except Exception as e:  # noqa: BLE001
        print(f"[ssh] reboot audit-row write failed for {host_id}: {e}")


async def update_host(host_id: str, hosts_config: list[dict], *,
                      firmware: bool = False, reboot: bool = False,
                      timeout: float = 1800.0) -> dict:
    """Run the OS package-update script (:data:`UPDATE_SCRIPT`) on ``host_id``
    over SSH, then optionally reboot.

    LONG-RUNNING (minutes) — callers MUST run this in the background (an
    Operation / lifespan task), never inline on a request that a proxy would
    time out. The script is delivered base64-encoded + piped into ``bash -s``
    (no wire-side quoting of the multi-line body), executed via the forced-PTY
    exec path so ``sudo`` behaves. ``exit_code == 0`` is success (unlike
    reboot_host, an update does NOT drop the session).

    ``firmware`` passes ``-firmware`` so the script runs ``rpi-update`` on a
    Raspberry Pi (no-op elsewhere). ``reboot`` reboots the host AFTER a
    successful update via :func:`reboot_host` (decoupled from update success,
    and device-aware). Returns ``{ok, output, error, rebooted, reboot_error,
    command, duration_ms, firmware, reboot}``. Never raises (mirrors
    run_command's contract)."""
    import base64  # noqa: PLC0415
    b64 = base64.b64encode(UPDATE_SCRIPT.encode()).decode("ascii")
    flag = "-firmware" if firmware else ""
    # base64 alphabet is single-quote-safe; the flag is a fixed literal.
    cmd = f"echo '{b64}' | base64 -d | bash -s -- {flag}".strip()
    t0 = time.time()
    result = await run_command(host_id, cmd, hosts_config, timeout=timeout)
    duration_ms = (time.time() - t0) * 1000.0
    ok = bool(result.get("ok")) and result.get("exit_code") == 0
    out = {
        "ok": ok,
        "output": str(result.get("stdout") or "").strip(),
        "error": "" if ok else (result.get("error")
                                 or f"update exited {result.get('exit_code')}"),
        "rebooted": False,
        "reboot_error": "",
        "command": "os-update"
        + (" -firmware" if firmware else "") + (" -reboot" if reboot else ""),
        "duration_ms": duration_ms,
        "firmware": firmware,
        "reboot": reboot,
    }
    # Reboot only AFTER a clean update — never reboot a box whose update failed.
    if ok and reboot:
        rb = await reboot_host(host_id, hosts_config)
        out["rebooted"] = bool(rb.get("ok"))
        if not rb.get("ok"):
            out["reboot_error"] = rb.get("error") or "reboot did not fire"
    return out


async def test_connection(host_id: str, hosts_config: list[dict]) -> dict:
    """Short-lived ``whoami`` probe. Thin wrapper around run_command()
    so the UI's Test button shares every safety rail (cool-down, key
    resolution, known-hosts handling) with the real runner.

    Passes ``bypass_master_gate=True`` so the operator can verify a host's
    SSH connection BEFORE flipping + saving the global ssh_enabled master
    switch (the explicit Test click authorises this one probe). The
    per-host ``ssh.enabled`` opt-in is still enforced — a host the operator
    hasn't SSH-enabled stays untestable.
    """
    r = await run_command(
        host_id, "whoami", hosts_config, timeout=10.0,
        bypass_master_gate=True,
    )
    return r


def ssh_status(host_id: str, hosts_config: list[dict]) -> dict:
    """Lightweight "what would happen if I tried to connect" probe.

    Returns the resolved params + flags the UI needs to render the
    drawer card WITHOUT initiating a TCP connection. Safe to call on
    every drawer open.
    """
    resolved = resolve_ssh_params(host_id, hosts_config)
    # A host is "configured" when we have the bare minimum to attempt a
    # connection: host + user + EITHER a key OR a password. Password-
    # only auth is a valid path (some operators prefer it for ad-hoc
    # targets that don't yet have an OmniGrid public key pushed).
    configured = bool(
        resolved.get("host")
        and resolved.get("user")
        and (resolved.get("key_set") or resolved.get("password_set"))
        and not resolved.get("disabled")
        and not resolved.get("error")
    )
    # Diagnostic print so Admin → Logs shows exactly WHY a host reads
    # as "Not configured" — the status pill doesn't distinguish
    # between "host id unknown", "user blank", "no auth material",
    # and "ssh.enabled missing/false". Operators have reported false negatives
    # here; redacted dump of the resolved dict makes the root cause
    # visible without exposing secrets. Deduped against the last
    # emitted status for this host — if nothing changed, stay silent.
    status_sig = (
        f"{configured}|{resolved.get('host')}|{resolved.get('user')}|"
        f"{resolved.get('port')}|{resolved.get('key_set')}|"
        f"{resolved.get('password_set')}|{resolved.get('password_source')}|"
        f"{bool(resolved.get('_per_host_password'))}|{resolved.get('disabled')}|"
        f"{resolved.get('error')}"
    )
    if _status_output_sig.get(host_id) != status_sig:
        _status_output_sig[host_id] = status_sig
        print(
            f"[ssh] status host_id={host_id!r} configured={configured} "
            f"resolved_host={resolved.get('host')!r} "
            f"user={resolved.get('user')!r} "
            f"port={resolved.get('port')} "
            f"key_set={resolved.get('key_set')} "
            f"password_set={resolved.get('password_set')} "
            f"password_source={resolved.get('password_source')!r} "
            f"per_host_password={bool(resolved.get('_per_host_password'))} "
            f"disabled={resolved.get('disabled')} "
            # The field key here is `detail` rather than `error` so the
            # persistent-log severity classifier (logic/logs.py:_severity_for)
            # doesn't regex-match `\berror\b` on benign status snapshots
            # where the value is None and stamp them as ERROR severity.
            # The word `error` in the line text was painting these
            # informational reports red in Admin → Logs even though
            # `configured=True` and the value was None — exactly the
            # drift class the project conventions flags ("pick verbs carefully").
            f"detail={resolved.get('error')!r}"
        )
    # Strip every underscore-prefixed key from the resolved dict
    # before handing it to the API — those are internal-only
    # bookkeeping fields (in the code review). Today
    # `_per_host_password` is the only one, but the strip is generic
    # so future internal flags don't leak by default.
    public_resolved = {k: v for k, v in resolved.items() if not str(k).startswith("_")}
    return {
        "enabled": not resolved.get("disabled"),
        "configured": configured,
        "resolved": public_resolved,
    }


def sanitize_command_for_audit(command: str) -> str:
    """Truncate + redact obvious secrets from a command before it lands
    in the history table. We don't try to be clever — just chop long
    strings so an audit row stays legible, and stamp ``***`` over
    anything that looks like ``--password`` / ``--token`` / env-style
    assignments.

    Full sanitisation is a losing game; the aim is "don't make it worse
    than necessary" — raw commands still appear in the sshd logs of the
    target host either way.
    """
    if not command:
        return ""
    out = command.strip()
    # Redact obvious secret-bearing flags. Keep the flag name so the
    # intent is still readable.
    out = re.sub(
        r"(?P<flag>--?(?:password|token|secret|api[-_]?key)[= ]\s*)\S+",
        r"\g<flag>***",
        out,
        flags=re.IGNORECASE,
    )
    # Collapse excessive whitespace so one-liner heredocs don't bloat
    # the history view.
    out = re.sub(r"\s+", " ", out)
    if len(out) > 512:
        out = out[:509] + "…"
    return out


# ---------------------------------------------------------------------------
# Interactive shell
# ---------------------------------------------------------------------------
# Live PTY-backed shell for the host-drawer Terminal modal. Bridges a
# WebSocket coming from the SPA (binary frames = shell I/O, JSON text
# frames = control messages) to an asyncssh interactive process.
#
# Reuses every safety rail the one-shot ``run_command`` already enforces:
# - ``request_pty="force"`` so sudo behaves correctly (the project conventions
#   "SSH runs need ``request_pty='force'``" rule).
# - per-(host_id, user) ``_arm_cooldown`` on auth failure.
# - same credential-resolution ladder + ``password_source`` lookup.
#
# Out of scope here: keystroke logging (privacy + audit volume — see
# the route handler in main.py for the start/end-only history rows),
# multi-host fan-out (one shell per WebSocket only), and SFTP.
# ---------------------------------------------------------------------------
class TerminalAuthError(Exception):
    """Raised by :func:`open_shell` when the connection is rejected for
    auth reasons (bad key / bad password / cool-down). The route layer
    surfaces a localised reason via the WS close-frame and still writes
    an audit row before the socket goes away.
    """

    def __init__(self, message: str, *, code: str = "auth_failed", cooldown_armed: bool = False):
        super().__init__(message)
        self.code = code
        self.cooldown_armed = cooldown_armed


class TerminalConfigError(Exception):
    """Raised when the resolved SSH params are insufficient (no host,
    no user, no credentials, host disabled, ...). Distinct from
    :class:`TerminalAuthError` so the route can return a different
    close code + close reason.
    """

    def __init__(self, message: str, *, code: str = "not_configured"):
        super().__init__(message)
        self.code = code


# noinspection DuplicatedCode
async def open_shell(
    host_id: str,
    hosts_config: list[dict],
    *,
    term_cols: int = 80,
    term_rows: int = 24,
):
    """Open an interactive PTY-backed shell on the host resolved from
    ``host_id``.

    Returns a tuple ``(connection, process, resolved)``:
      - ``connection`` — the live ``asyncssh.SSHClientConnection``. The
        caller MUST close it (``connection.close()`` + ``await
        connection.wait_closed()``) when the WebSocket goes away.
      - ``process`` — an ``asyncssh.SSHClientProcess`` running an
        interactive login shell. ``stdin.write(bytes)`` /
        ``stdout.read(...)`` for I/O,
        ``connection.change_terminal_size(cols, rows, ...)`` is hidden
        behind :func:`resize_shell` for the route layer.
      - ``resolved`` — the same dict :func:`resolve_ssh_params` returns,
        for the caller to stamp on the audit row + status footer.

    Raises :class:`TerminalConfigError` when nothing was tried (missing
    host, missing creds, ssh disabled, cool-down active).
    Raises :class:`TerminalAuthError` when asyncssh rejected the auth
    handshake (cool-down is armed in this case).
    Bubbles every other ``asyncssh`` / ``OSError`` straight through —
    the caller's ``try/finally`` must still close the WS gracefully.
    """
    resolved = resolve_ssh_params(host_id, hosts_config)
    if resolved.get("error"):
        raise TerminalConfigError(resolved["error"], code="resolve_error")
    if resolved.get("disabled"):
        raise TerminalConfigError(
            "SSH is disabled for this host (per-host override)",
            code="disabled",
        )
    if not resolved.get("host") or not resolved.get("user"):
        raise TerminalConfigError(
            "SSH not configured (host + user both required)",
        )
    if not resolved.get("key_set") and not resolved.get("password_set"):
        raise TerminalConfigError(
            "No SSH credentials configured — set a key or password in "
            "Admin → SSH",
            code="no_credentials",
        )

    cd = _in_cooldown(host_id, resolved["user"])
    if cd is not None:
        raise TerminalConfigError(
            f"auth cool-down ({int(cd)}s remaining) — fix credentials "
            f"and wait before retrying",
            code="cooldown",
        )

    g = get_global_ssh_settings()
    client_keys_arg: Any = None
    if g["private_key"]:
        try:
            client_keys_arg = [asyncssh.import_private_key(
                g["private_key"], passphrase=g["passphrase"] or None,
            )]
        except Exception as e:  # noqa: BLE001
            if not resolved.get("password_set"):
                raise TerminalConfigError(
                    f"bad SSH key: {type(e).__name__}: {e}",
                    code="bad_key",
                )
            client_keys_arg = None

    # Mirror run_command's password-source lookup so per-host /
    # per-group / global passwords are honoured. Source-classification
    # downgrade isn't echoed back to the WS client here (the audit log
    # row only fires on the command path), so we discard the second
    # tuple element.
    ssh_password, _ = _resolve_password_for_host(
        host_id, hosts_config, resolved, g["password"],
    )

    known_hosts_arg: Any = None
    if g["known_hosts"]:
        try:
            known_hosts_arg = asyncssh.import_known_hosts(g["known_hosts"])
        except Exception as e:  # noqa: BLE001
            raise TerminalConfigError(
                f"bad known_hosts blob: {type(e).__name__}: {e}",
                code="bad_known_hosts",
            )

    preferred: list[str] = []
    if client_keys_arg:
        preferred.append("publickey")
    if ssh_password:
        preferred.append("password")
    if not preferred:
        raise TerminalConfigError(
            "No SSH credentials available at connect time",
            code="no_credentials",
        )

    # Bound the requested terminal size — operators have been seen
    # passing wildly large numbers from scripted callers; clamp here so
    # asyncssh's PTY allocation doesn't refuse the request and tear the
    # whole connection down.
    cols = max(1, min(int(term_cols or 80), 500))
    rows = max(1, min(int(term_rows or 24), 200))

    print(
        f"[ssh] terminal OPEN host_id={host_id!r} "
        f"target={resolved.get('user')}@{resolved.get('host')}:{resolved.get('port')} "
        f"preferred_auth={preferred!r} term_size={cols}x{rows}"
    )
    # Operator-tunable wall-clocks. Per-call read so
    # Admin → Config edits take effect on the next session.
    from logic.tuning import Tunable, tuning_int as _tuning_int
    _conn_timeout = float(_tuning_int(Tunable.SSH_TERMINAL_CONNECT_TIMEOUT_SECONDS))
    _login_timeout = float(_tuning_int(Tunable.SSH_TERMINAL_LOGIN_TIMEOUT_SECONDS))
    try:
        conn = await asyncssh.connect(
            host=resolved["host"],
            port=resolved["port"],
            username=resolved["user"],
            client_keys=client_keys_arg,
            known_hosts=known_hosts_arg,
            agent_path=None,
            password=ssh_password,
            preferred_auth=",".join(preferred),
            # Legacy-device compatibility (see _LEGACY_* constants) so the
            # interactive terminal can also reach old switches / BMCs.
            kex_algs=_LEGACY_KEX_ALGS,
            encryption_algs=_LEGACY_ENCRYPTION_ALGS,
            mac_algs=_LEGACY_MAC_ALGS,
            server_host_key_algs=_LEGACY_HOST_KEY_ALGS,
            connect_timeout=_conn_timeout,
            login_timeout=_login_timeout,
            # Keepalive on the SSH side mirrors `tuning_ssh_ws_heartbeat_seconds`
            # (the WS-ping cadence in the route handler). Both default to ~25s
            # but live on independent knobs — keep these coupled when tuning
            # one, audit the other. Keeps idle proxies + NATs from killing
            # an otherwise-healthy session. Kept as a coupled constant
            # rather than a separate tunable — operators who need to retune
            # this should bump the WS heartbeat too (the two are coupled).
            keepalive_interval=15,
        )
    except asyncssh.PermissionDenied as e:
        _arm_cooldown(host_id, resolved["user"])
        print(f"[ssh] terminal ERROR PermissionDenied host={resolved.get('host')!r}: {e} — cool-down armed")
        # Name the credential that was offered: "permission denied" alone
        # leaves the operator guessing whether the per-host, group or
        # global password was the one tried.
        offered = []
        if resolved.get("key_set"):
            offered.append("key")
        if resolved.get("password_set"):
            offered.append(f"{resolved.get('password_source') or 'configured'} password")
        raise TerminalAuthError(
            f"{resolved.get('host')} refused the SSH login for "
            f"{resolved.get('user')!r} (tried: {', '.join(offered) or 'no credential'}). "
            f"Check the credential, and that the host allows this user to log "
            f"in over SSH. Retries are paused for a few minutes.",
            code="permission_denied",
            cooldown_armed=True,
        )
    except asyncssh.HostKeyNotVerifiable as e:
        print(f"[ssh] terminal ERROR HostKeyNotVerifiable host={resolved.get('host')!r}: {e}")
        raise TerminalConfigError(
            f"host key not trusted: {e}. Paste the expected line into "
            f"Admin → SSH → Known hosts.",
            code="host_key",
        )

    succeeded = False
    try:
        # Server host-key fingerprint — surface the same way run_command
        # does so the audit row / drawer status footer stays consistent.
        _stamp_server_fingerprint(conn, resolved)
        # request_pty='force' — same reasoning as run_command. sudo
        # without a TTY behaves badly in piped contexts.
        proc = await conn.create_process(
            request_pty="force",
            term_type="xterm-256color",
            term_size=(cols, rows),
            encoding=None,  # raw bytes both ways — don't transcode
        )
        succeeded = True
        return conn, proc, resolved
    finally:
        # If the shell open failed AFTER auth (or the task was cancelled),
        # drop the connection so we don't leak a TCP socket. The route
        # layer's own raise/cancel still propagates because `finally`
        # doesn't swallow exceptions.
        if not succeeded:
            try:
                conn.close()
                await conn.wait_closed()
            except (asyncssh.Error, OSError):
                pass


def resize_shell(proc: Any, cols: int, rows: int) -> None:
    """Forward an xterm.js resize event to the live SSH PTY.

    Wraps asyncssh's ``change_terminal_size``. Bounded the same way
    :func:`open_shell` clamps the initial size so a runaway client
    can't push an unsupported geometry. Silently no-ops on a closed
    process so the route handler doesn't have to special-case the race
    between "client sends resize" and "shell already exited."
    """
    try:
        c = max(1, min(int(cols or 0), 500))
        r = max(1, min(int(rows or 0), 200))
    except (TypeError, ValueError):
        return
    try:
        proc.change_terminal_size(c, r)
    except (asyncssh.Error, OSError, AttributeError) as e:
        # Don't let a bad resize tear the session down. Log + continue.
        print(f"[ssh] terminal resize ignored ({type(e).__name__}: {e})")
