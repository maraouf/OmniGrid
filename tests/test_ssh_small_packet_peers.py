"""OmniGrid can open a session on a device that advertises a tiny maximum
packet size — the Cisco SG300 says `rmax 128`.

asyncssh 2.24.2 began rejecting any peer max-packet size under 1024 bytes,
which drops the connection right after a successful login. A cache-less image
rebuild picked that version up and every bounce / reboot / command against
the SG300 failed with "ChannelOpenError: SSH connection closed".
`logic/ssh.py` lowers the floor back; these tests run a REAL local asyncssh
server that advertises 128 bytes, the switch's own value, and connect to it.
"""
from __future__ import annotations

import asyncio
import inspect

import asyncssh
import pytest

from logic import ssh  # importing it applies the floor  # noqa: F401

SWITCH_RMAX = 128   # from `ssh -vv` against the SG300: "open confirm ... rmax 128"


class _Server(asyncssh.SSHServer):
    def begin_auth(self, username):
        return True

    def password_auth_supported(self):
        return True

    def validate_password(self, username, password):
        return password == "pw"


async def _session(process):
    process.stdout.write("switch52mp01#")
    process.exit(0)


async def _connect_and_read() -> str:
    key = asyncssh.generate_private_key("ssh-ed25519")
    server = await asyncssh.create_server(
        _Server, "127.0.0.1", 0, server_host_keys=[key],
        process_factory=_session, max_pktsize=SWITCH_RMAX,
    )
    port = server.sockets[0].getsockname()[1]
    try:
        async with asyncssh.connect("127.0.0.1", port, username="admin", password="pw",
                                    known_hosts=None, client_keys=None) as conn:
            proc = await conn.create_process(term_type="xterm")
            return await asyncio.wait_for(proc.stdout.read(), 10)
    finally:
        server.close()
        await server.wait_closed()


def test_a_session_opens_on_a_device_advertising_128_bytes():
    assert asyncio.run(_connect_and_read()) == "switch52mp01#"


def test_without_the_fix_the_same_device_is_refused(monkeypatch):
    """Proves the test above exercises the real check: restore 2.24.2's
    floor and the identical connection fails the way production did."""
    if not hasattr(asyncssh.connection, "_MIN_ACCEPTED_MAX_PKTSIZE"):
        pytest.skip("this asyncssh has no minimum peer packet size")
    monkeypatch.setattr(asyncssh.connection, "_MIN_ACCEPTED_MAX_PKTSIZE", 1024)
    with pytest.raises(asyncssh.ChannelOpenError, match="SSH connection closed"):
        asyncio.run(_connect_and_read())


def test_the_floor_is_the_one_asyncssh_actually_checks():
    """If a release renames or moves the constant, lowering it does nothing
    and the switches go dark again — fail here instead."""
    assert ssh.accept_small_peer_packets() is True, (
        "asyncssh no longer has _MIN_ACCEPTED_MAX_PKTSIZE — re-check how it "
        "validates a peer's max packet size before upgrading")
    assert asyncssh.connection._MIN_ACCEPTED_MAX_PKTSIZE <= SWITCH_RMAX
    src = inspect.getsource(asyncssh.connection.SSHConnection._process_channel_open_confirmation)
    assert "_MIN_ACCEPTED_MAX_PKTSIZE" in src
