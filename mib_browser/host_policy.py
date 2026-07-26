"""SNMP target host policy: config allowlist + always reject public Internet.

Public / globally-routable addresses are never allowed, even if listed in the
config file. Only loopback, private, link-local, and other non-global scopes
may be used, and only when they match the configured allowlist.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple, Union

Network = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
Address = Union[ipaddress.IPv4Address, ipaddress.IPv6Address]

# Default allowlist when no config file is found (non-global only).
_DEFAULT_ALLOW_LINES = (
    "127.0.0.1",
    "::1",
    "10.0.0.0/8",
    "172.16.0.0/12",
    "192.168.0.0/16",
    "169.254.0.0/16",
    "fc00::/7",
    "fe80::/10",
)


@dataclass
class HostPolicy:
    """Loaded allowlist rules."""

    networks: List[Network] = field(default_factory=list)
    hostnames: List[str] = field(default_factory=list)  # lowercased exact names
    source_path: Optional[Path] = None
    errors: List[str] = field(default_factory=list)

    def describe(self) -> str:
        src = str(self.source_path) if self.source_path else "(built-in defaults)"
        return (
            f"{len(self.networks)} network(s), {len(self.hostnames)} hostname(s) "
            f"from {src}"
        )


def config_search_paths(project_root: Optional[Path] = None) -> List[Path]:
    """Ordered list of config locations to try."""
    paths: List[Path] = []
    env = os.environ.get("MIB_BROWSER_CONFIG", "").strip()
    if env:
        paths.append(Path(env).expanduser())
    paths.append(Path.cwd() / "mib_browser.conf")
    if project_root is not None:
        paths.append(project_root / "mib_browser.conf")
    paths.append(Path.home() / ".config" / "mib-browser" / "mib_browser.conf")
    # De-dupe while preserving order
    seen = set()
    out: List[Path] = []
    for p in paths:
        key = str(p.resolve()) if p.exists() else str(p)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def load_host_policy(project_root: Optional[Path] = None) -> HostPolicy:
    """Load allowlist from the first existing config file, else defaults."""
    for path in config_search_paths(project_root):
        if path.is_file():
            return parse_config_file(path)
    return parse_allow_lines(_DEFAULT_ALLOW_LINES, source=None)


def parse_config_file(path: Path) -> HostPolicy:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        policy = parse_allow_lines(_DEFAULT_ALLOW_LINES, source=None)
        policy.errors.append(f"Could not read {path}: {exc}; using defaults")
        return policy
    lines = text.splitlines()
    policy = parse_allow_lines(lines, source=path)
    if not policy.networks and not policy.hostnames:
        # Empty file → fall back to safe defaults rather than "deny everything"
        fallback = parse_allow_lines(_DEFAULT_ALLOW_LINES, source=path)
        fallback.errors.append(
            f"{path} had no allow entries; using built-in private/loopback defaults"
        )
        return fallback
    return policy


def parse_allow_lines(
    lines: Iterable[str],
    *,
    source: Optional[Path],
) -> HostPolicy:
    policy = HostPolicy(source_path=source)
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        # Optional "allow " prefix
        if line.lower().startswith("allow "):
            line = line[6:].strip()
        if line.lower().startswith("allow="):
            line = line[6:].strip()
        # Strip inline comments
        if "#" in line:
            line = line.split("#", 1)[0].strip()
        if not line:
            continue
        try:
            # CIDR or single IP → network
            net = ipaddress.ip_network(line, strict=False)
            policy.networks.append(net)
            continue
        except ValueError:
            pass
        # Hostname (no spaces)
        host = line.rstrip(".").lower()
        if host and " " not in host and "/" not in host:
            policy.hostnames.append(host)
        else:
            policy.errors.append(f"Ignored invalid allow entry: {raw!r}")
    return policy


def is_public_internet_address(addr: Address) -> bool:
    """True if the address is a globally routable public Internet address.

    Uses ``ipaddress`` scope flags: global unicast is rejected. Loopback,
    private, link-local, ULA, multicast, unspecified, reserved, etc. are not
    treated as public Internet targets for this policy.
    """
    return bool(addr.is_global)


def resolve_host_addresses(host: str) -> Tuple[List[Address], Optional[str]]:
    """Resolve *host* to IP addresses. Returns (addrs, error_message)."""
    host = host.strip()
    if not host:
        return [], "Host is empty"

    # Literal IP?
    try:
        return [ipaddress.ip_address(host)], None
    except ValueError:
        pass

    # Strip brackets from [IPv6]
    if host.startswith("[") and host.endswith("]"):
        try:
            return [ipaddress.ip_address(host[1:-1])], None
        except ValueError:
            return [], f"Invalid IPv6 literal: {host}"

    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_DGRAM)
    except socket.gaierror as exc:
        return [], f"Cannot resolve hostname {host!r}: {exc}"
    addrs: List[Address] = []
    seen = set()
    for info in infos:
        raw = info[4][0]
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            continue
        key = str(addr)
        if key not in seen:
            seen.add(key)
            addrs.append(addr)
    if not addrs:
        return [], f"No addresses resolved for {host!r}"
    return addrs, None


def address_matches_allowlist(addr: Address, policy: HostPolicy) -> bool:
    for net in policy.networks:
        try:
            if addr in net:
                return True
        except TypeError:
            # IPv4 vs IPv6 mismatch
            continue
    return False


def check_snmp_target(
    host: str,
    policy: HostPolicy,
    *,
    resolve: bool = True,
) -> Tuple[bool, str]:
    """Validate an SNMP target host against public-Internet ban + allowlist.

    Returns ``(ok, message)``. On success message is a short confirmation.
    """
    host = (host or "").strip()
    if not host:
        return False, "Host is empty — enter an allowed target"

    if resolve:
        addrs, err = resolve_host_addresses(host)
        if err:
            return False, err
    else:
        try:
            addrs = [ipaddress.ip_address(host)]
        except ValueError:
            return False, f"Not an IP address: {host}"

    # 1) Never allow public Internet addresses
    public = [str(a) for a in addrs if is_public_internet_address(a)]
    if public:
        return (
            False,
            f"Public Internet target blocked: {host} → {', '.join(public)}. "
            f"Only non-global addresses are permitted.",
        )

    # 2) Every resolved address must match the allowlist
    hostname_ok = host.rstrip(".").lower() in policy.hostnames
    for addr in addrs:
        if address_matches_allowlist(addr, policy):
            continue
        if hostname_ok:
            # Hostname explicitly listed; address is non-global already.
            continue
        return (
            False,
            f"Host {host} ({addr}) is not on the allowlist "
            f"({policy.describe()}). Add it to mib_browser.conf.",
        )

    return True, f"Target allowed: {host}"


def is_broad_walk_oid(oid: str) -> bool:
    """True if walking this OID is likely to traverse a huge portion of the tree."""
    o = oid.strip().strip(".")
    if not o:
        return True
    # Very high roots — walking these can pull large parts of the agent MIB.
    broad = {
        "1",
        "1.3",
        "1.3.6",
        "1.3.6.1",
        "0",
        "2",
    }
    return o in broad
