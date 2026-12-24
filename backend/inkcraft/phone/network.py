"""Addresses under which phones can reach this computer, and the socket they connect to."""

from __future__ import annotations

import ipaddress
import os
import platform
import socket
import struct

# Virtual networks that no phone is in
_VIRTUAL_INTERFACES = ("lo", "docker", "br-", "veth", "virbr")
# Proxy software uses the benchmarking range for its virtual network card
_PROXY_RANGE = ipaddress.ip_network("198.18.0.0/15")
_SIOCGIFADDR = 0x8915


def is_lan_client(host: str) -> bool:
    """True for addresses of local networks; the page must not be reachable from the internet."""
    try:
        return ipaddress.ip_address(host).is_private
    except ValueError:
        return False


def is_address_host(host: str | None) -> bool:
    """True if a ``Host`` header names an IPv4 address.

    The page is only ever opened by address. A name could belong to a website that points it here
    (DNS rebinding).
    """
    try:
        ipaddress.IPv4Address((host or "").partition(":")[0])
        return True
    except ValueError:
        return False


def runs_in_wsl() -> bool:
    """Under WSL the program usually sits behind a network of its own, out of reach for phones."""
    return "microsoft" in platform.release().lower()


def lan_addresses() -> list[str]:
    """IPv4 addresses of this computer in local networks, the most likely one first."""
    primary = _outgoing_address()
    found = {primary, *_host_addresses(), *_interface_addresses()}
    return sorted(
        (a for a in found if a is not None and _is_usable(a)),
        key=lambda a: (a != primary, not a.startswith("192.168."), not a.startswith("10."), a),
    )


def _is_usable(address: str) -> bool:
    ip = ipaddress.IPv4Address(address)
    return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip in _PROXY_RANGE)


def _outgoing_address() -> str | None:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))  # chooses a route; sends nothing
            return s.getsockname()[0]
        except OSError:
            return None


def _host_addresses() -> set[str]:
    try:
        return {str(info[4][0]) for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        return set()


def _interface_addresses() -> set[str]:
    """Linux only, where the host name often resolves to nothing but 127.0.1.1."""
    if platform.system() != "Linux":
        return set()
    import fcntl

    found: set[str] = set()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for _, name in socket.if_nameindex():
            if name.startswith(_VIRTUAL_INTERFACES):
                continue
            try:
                reply = fcntl.ioctl(s.fileno(), _SIOCGIFADDR, struct.pack("256s", name.encode()[:15]))
            except OSError:
                continue  # no IPv4 address
            found.add(socket.inet_ntoa(reply[20:24]))
    return found


def listen_on_free_port(first: int, tries: int = 20) -> socket.socket:
    """A socket for all network cards, at the first free port."""
    error: OSError | None = None
    for port in range(first, min(first + tries, 65536)):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name == "nt":
            # Otherwise Windows lets another program take over the port
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)  # type: ignore[attr-defined]
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("0.0.0.0", port))
            sock.listen(64)
            return sock
        except OSError as exc:
            sock.close()
            error = exc
    raise error or OSError("no port left")
