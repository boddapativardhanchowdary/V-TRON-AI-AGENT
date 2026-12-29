"""Canonical 128-bit IP & URL SSRF guard ([PY-04])."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from vtron.errors import ErrorCode, VtronError

IPAddr = ipaddress.IPv4Address | ipaddress.IPv6Address

_METADATA_HOSTNAMES: frozenset[str] = frozenset(
    {
        "metadata.google.internal",
        "metadata.azure.internal",
        "metadata",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)

_WILDCARD_DNS_SUFFIXES: tuple[str, ...] = (
    ".nip.io",
    ".sslip.io",
    ".xip.io",
    ".localtest.me",
    ".local",
    ".internal",
)

_IPV4_ALWAYS_BLOCKED: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.IPv4Network("0.0.0.0/8"),
    ipaddress.IPv4Network("100.64.0.0/10"),  # CGNAT
    ipaddress.IPv4Network("169.254.0.0/16"),  # link-local / AWS/GCP/Azure IMDS
    ipaddress.IPv4Network("192.0.0.0/24"),
    ipaddress.IPv4Network("192.0.2.0/24"),
    ipaddress.IPv4Network("198.18.0.0/15"),  # benchmark
    ipaddress.IPv4Network("198.51.100.0/24"),
    ipaddress.IPv4Network("203.0.113.0/24"),
    ipaddress.IPv4Network("224.0.0.0/4"),  # multicast
    ipaddress.IPv4Network("240.0.0.0/4"),  # reserved / broadcast
)

_IPV4_BLOCKED_EXACT: frozenset[ipaddress.IPv4Address] = frozenset(
    {
        ipaddress.IPv4Address("100.100.100.200"),  # Alibaba Cloud metadata
        ipaddress.IPv4Address("255.255.255.255"),
    }
)

_IPV4_RFC1918: tuple[ipaddress.IPv4Network, ...] = (
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)

_IPV4_LOOPBACK = ipaddress.IPv4Network("127.0.0.0/8")

# IPv6 special/transition ranges
_NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
_NAT64_LOCAL_USE = ipaddress.IPv6Network("64:ff9b:1::/48")
_IPV4_TRANSLATED = ipaddress.IPv6Network("::ffff:0:0:0/96")  # RFC 2765
_IPV4_COMPATIBLE = ipaddress.IPv6Network("::/96")
_DISCARD_ONLY = ipaddress.IPv6Network("100::/64")  # RFC 6666
_BENCHMARK_IPV6 = ipaddress.IPv6Network("2001:2::/48")  # RFC 5180
_ORCHID_V1 = ipaddress.IPv6Network("2001:10::/28")
_ORCHID_V2 = ipaddress.IPv6Network("2001:20::/28")
_DOCUMENTATION_IPV6 = ipaddress.IPv6Network("2001:db8::/32")
_SIX_TO_FOUR = ipaddress.IPv6Network("2002::/16")
_TEREDO = ipaddress.IPv6Network("2001:0000::/32")
_IPV6_ULA = ipaddress.IPv6Network("fc00::/7")
_IPV6_LINK_LOCAL = ipaddress.IPv6Network("fe80::/10")
_IPV6_MULTICAST = ipaddress.IPv6Network("ff00::/8")
_AWS_IPV6_IMDS = ipaddress.IPv6Address("fd00:ec2::254")

_IPV6_ALWAYS_BLOCKED_NETS: tuple[ipaddress.IPv6Network, ...] = (
    _NAT64_WELL_KNOWN,
    _NAT64_LOCAL_USE,
    _IPV4_TRANSLATED,
    _DISCARD_ONLY,
    _BENCHMARK_IPV6,
    _ORCHID_V1,
    _ORCHID_V2,
    _DOCUMENTATION_IPV6,
    _SIX_TO_FOUR,
    _TEREDO,
    _IPV6_LINK_LOCAL,
    _IPV6_MULTICAST,
)

_DECIMAL_INT_RE = re.compile(r"^\d+$")
_HEX_TOKEN_RE = re.compile(r"^0x[0-9a-f]+$", re.IGNORECASE)
_OCTAL_PART_RE = re.compile(r"^0[0-7]+$")
_IPV4_LIKE_RE = re.compile(r"^[0-9a-fx.]+$", re.IGNORECASE)
_CONTROL_OR_SPACE_RE = re.compile(r"[\x00-\x1f\x7f\s]")


@dataclass(frozen=True, slots=True)
class CanonicalOrigin:
    scheme: str
    host: str
    port: int

    def as_tuple(self) -> tuple[str, str, int]:
        return (self.scheme, self.host, self.port)

    def to_str(self) -> str:
        default_port = 443 if self.scheme == "https" else 80
        host_fmt = f"[{self.host}]" if ":" in self.host else self.host
        if self.port == default_port:
            return f"{self.scheme}://{host_fmt}"
        return f"{self.scheme}://{host_fmt}:{self.port}"


@dataclass(frozen=True, slots=True)
class ValidatedTarget:
    url: str
    origin: CanonicalOrigin
    host: str
    port: int
    scheme: str
    path_and_query: str


def _reject(msg: str, hint: str = "Use a canonical http:// or https:// URL.") -> VtronError:
    return VtronError(ErrorCode.SSRF_BLOCKED, msg, hint)


def canonicalize_host(raw_host: str) -> str:
    """Lowercase, IDNA/punycode canonicalize, reject scope_id, trailing dot, and weird IPv4."""
    if not raw_host:
        raise _reject("Target URL is missing a hostname.")
    if _CONTROL_OR_SPACE_RE.search(raw_host):
        raise _reject("Hostname contains illegal whitespace or control characters.")
    if "\\" in raw_host or "/" in raw_host or "@" in raw_host:
        raise _reject("Hostname contains illegal separator or userinfo characters.")
    if "%" in raw_host:
        raise _reject("IPv6 zone/scope_id is not permitted.")

    # Reject trailing FQDN dot (e.g., localhost., metadata.google.internal.)
    if raw_host.endswith("."):
        raise _reject("Trailing FQDN dot in hostname is not permitted.")

    stripped = raw_host.strip("[]")
    if not stripped:
        raise _reject("Target URL hostname is empty.")

    # Check if literal IPv6
    if ":" in stripped:
        try:
            addr6 = ipaddress.IPv6Address(stripped)
        except ipaddress.AddressValueError as exc:
            raise _reject(f"Invalid IPv6 address literal: {stripped!r}") from exc
        return str(addr6)

    # ASCII / IDNA canonicalization
    try:
        ascii_host = stripped.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise _reject("Hostname failed IDNA/punycode canonicalization.") from exc

    if ascii_host.endswith(".") or "%" in ascii_host or "\\" in ascii_host:
        raise _reject("Canonicalized hostname failed validation.")

    # Reject non-standard decimal/octal/hex/shorthand IPv4 encodings
    if _IPV4_LIKE_RE.match(ascii_host):
        if _DECIMAL_INT_RE.match(ascii_host):
            raise _reject("Integer decimal IPv4 encoding is not permitted.")
        if ascii_host.lower().startswith("0x"):
            raise _reject("Hexadecimal IPv4 encoding is not permitted.")
        parts = ascii_host.split(".")
        if len(parts) != 4:
            raise _reject("Shorthand IPv4 encoding is not permitted.")
        for part in parts:
            if not part:
                raise _reject("Malformed IPv4 literal.")
            if _HEX_TOKEN_RE.match(part):
                raise _reject("Hexadecimal IPv4 octet is not permitted.")
            if len(part) > 1 and _OCTAL_PART_RE.match(part):
                raise _reject("Octal IPv4 octet is not permitted.")
            if not part.isdigit():
                raise _reject("Invalid IPv4 octet.")
        try:
            return str(ipaddress.IPv4Address(ascii_host))
        except ipaddress.AddressValueError as exc:
            raise _reject("IPv4 literal out of range.") from exc

    return ascii_host


def _check_blocked_hostname(host: str) -> None:
    if host in _METADATA_HOSTNAMES:
        raise _reject(f"Blocked metadata or internal hostname: {host}")
    if host == "localhost" or host.endswith(".localhost"):
        return  # handled by loopback policy
    for suffix in _WILDCARD_DNS_SUFFIXES:
        if host.endswith(suffix) or host == suffix.lstrip("."):
            raise _reject(f"Blocked wildcard/local DNS hostname: {host}")


def parse_and_validate_url(
    raw_url: str,
    *,
    allow_ws: bool = False,
) -> ValidatedTarget:
    """Strictly parse and canonicalize a URL before any DNS or network operation."""
    if not raw_url or not isinstance(raw_url, str):
        raise _reject("URL must be a non-empty string.")
    if _CONTROL_OR_SPACE_RE.search(raw_url):
        raise _reject("URL contains control characters or whitespace.")
    if "\\" in raw_url:
        raise _reject("URL must not contain backslashes.")

    parts = urlsplit(raw_url)
    scheme = parts.scheme.lower()
    allowed_schemes = {"http", "https"} | ({"ws", "wss"} if allow_ws else set())
    if scheme not in allowed_schemes:
        raise _reject(
            f"Unsupported URL scheme {scheme!r}.",
            "Use an http:// or https:// URL.",
        )

    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise _reject("Userinfo (@) in URLs is not permitted.")

    if not parts.netloc:
        raise _reject("URL is missing host authority.")

    # Reject raw IPv6 zone indicator before urlsplit strips/encodes
    if "%" in parts.netloc:
        raise _reject("Percent-encoding or IPv6 scope_id in URL authority is not permitted.")

    raw_hostname = parts.hostname
    if raw_hostname is None:
        raise _reject("URL hostname could not be parsed.")

    # Preserve bracketed raw IPv6 literal for trailing-dot/scope checks
    bracket_match = re.match(r"^\[([^\]]+)\](?::\d+)?$", parts.netloc)
    raw_host_for_canon = bracket_match.group(1) if bracket_match else parts.netloc.split(":", 1)[0]
    host = canonicalize_host(raw_host_for_canon)
    _check_blocked_hostname(host)

    try:
        parsed_port = parts.port
    except ValueError as exc:
        raise _reject("URL port is invalid.") from exc

    default_port = 443 if scheme in {"https", "wss"} else 80
    port = parsed_port if parsed_port is not None else default_port
    if not (1 <= port <= 65535):
        raise _reject(f"URL port out of range: {port}")

    origin = CanonicalOrigin(scheme=scheme, host=host, port=port)
    path = parts.path or "/"
    path_and_query = f"{path}?{parts.query}" if parts.query else path
    canonical_url = f"{origin.to_str()}{path_and_query}"
    return ValidatedTarget(
        url=canonical_url,
        origin=origin,
        host=host,
        port=port,
        scheme=scheme,
        path_and_query=path_and_query,
    )


def unwrap_ipv4_embedded(addr: IPAddr) -> list[IPAddr]:
    """Return canonical forms including all embedded IPv4 addresses from IPv6 transitions."""
    results: list[IPAddr] = [addr]
    if isinstance(addr, ipaddress.IPv4Address):
        return results

    raw_int = int(addr)
    if addr.ipv4_mapped is not None:
        results.append(addr.ipv4_mapped)

    # NAT64 well-known (64:ff9b::/96) and local-use (64:ff9b:1::/48)
    if addr in _NAT64_WELL_KNOWN:
        results.append(ipaddress.IPv4Address(raw_int & 0xFFFFFFFF))
    if addr in _NAT64_LOCAL_USE:
        # RFC 8215: embedded IPv4 may sit at bits 64..95 or low 32; check both
        results.append(ipaddress.IPv4Address(raw_int & 0xFFFFFFFF))
        results.append(ipaddress.IPv4Address((raw_int >> 32) & 0xFFFFFFFF))

    # RFC 2765 IPv4-translated (::ffff:0:0:0/96)
    if addr in _IPV4_TRANSLATED:
        results.append(ipaddress.IPv4Address(raw_int & 0xFFFFFFFF))

    # ISATAP interface identifier (0:5efe:x.x.x.x / 200:5efe:x.x.x.x)
    if ((raw_int >> 32) & 0xFFFFFFFF) in {0x00005EFE, 0x02005EFE}:
        results.append(ipaddress.IPv4Address(raw_int & 0xFFFFFFFF))

    # IPv4-compatible deprecated (::/96), excluding :: and ::1
    if addr in _IPV4_COMPATIBLE and addr not in {
        ipaddress.IPv6Address("::"),
        ipaddress.IPv6Address("::1"),
    }:
        results.append(ipaddress.IPv4Address(raw_int & 0xFFFFFFFF))

    # 6to4 (2002::/16) -> bits 16..47
    if addr in _SIX_TO_FOUR:
        results.append(ipaddress.IPv4Address((raw_int >> 80) & 0xFFFFFFFF))

    # Teredo (2001:0000::/32) -> client IPv4 is XOR-inverted low 32 bits; server is bits 32..63
    if addr in _TEREDO:
        results.append(ipaddress.IPv4Address((raw_int & 0xFFFFFFFF) ^ 0xFFFFFFFF))
        results.append(ipaddress.IPv4Address((raw_int >> 32) & 0xFFFFFFFF))

    return results


def _is_loopback_ip(addr: IPAddr) -> bool:
    if isinstance(addr, ipaddress.IPv4Address):
        return addr in _IPV4_LOOPBACK
    return addr == ipaddress.IPv6Address("::1")


def _is_rfc1918_or_ula(addr: IPAddr) -> bool:
    if isinstance(addr, ipaddress.IPv4Address):
        return any(addr in net for net in _IPV4_RFC1918)
    return addr in _IPV6_ULA and addr != _AWS_IPV6_IMDS


class SSRFGuard:
    """Validates URLs and resolved IPs against V-TRON SSRF & self-port policies."""

    def __init__(
        self,
        *,
        blocked_self_ports: Iterable[int] = (),
        registered_origins: Iterable[CanonicalOrigin] = (),
        allow_unregistered_public: bool = True,
    ) -> None:
        self._blocked_self_ports: frozenset[int] = frozenset(blocked_self_ports)
        self._registered_origins: frozenset[CanonicalOrigin] = frozenset(registered_origins)
        self._registered_hosts: frozenset[str] = frozenset(o.host for o in registered_origins)
        self._allow_unregistered_public = allow_unregistered_public

    def with_blocked_port(self, port: int) -> SSRFGuard:
        return SSRFGuard(
            blocked_self_ports=self._blocked_self_ports | {port},
            registered_origins=self._registered_origins,
            allow_unregistered_public=self._allow_unregistered_public,
        )

    @property
    def allow_unregistered_public(self) -> bool:
        return self._allow_unregistered_public

    def is_registered_host_port(self, host: str, port: int) -> bool:
        return any(reg.host == host and reg.port == port for reg in self._registered_origins)

    def registered_connect_scheme(self, host: str, port: int) -> str:
        """Return registered origin scheme for (host, port) (preferring https) or 'https'."""
        schemes = {
            {"ws": "http", "wss": "https"}.get(reg.scheme, reg.scheme)
            for reg in self._registered_origins
            if reg.host == host and reg.port == port
        }
        if "https" in schemes:
            return "https"
        if "http" in schemes:
            return "http"
        return "https"

    def _origin_matches_registered(self, scheme: str, host: str, port: int) -> bool:
        norm_scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
        if not self._registered_origins:
            return False
        for reg in self._registered_origins:
            reg_scheme = {"ws": "http", "wss": "https"}.get(reg.scheme, reg.scheme)
            if reg_scheme == norm_scheme and reg.host == host and reg.port == port:
                return True
        return False

    def validate_url(
        self,
        raw_url: str,
        *,
        require_registered_origin: bool = False,
        allow_ws: bool = False,
    ) -> ValidatedTarget:
        target = parse_and_validate_url(raw_url, allow_ws=allow_ws)

        # Self-port protection across ALL loopback/unspecified aliases
        is_loopback_alias = target.host in {"localhost", "0.0.0.0", "::"} or target.host.endswith(
            ".localhost"
        )
        if not is_loopback_alias:
            try:
                parsed_ip = ipaddress.ip_address(target.host)
                for candidate in unwrap_ipv4_embedded(parsed_ip):
                    if _is_loopback_ip(candidate) or candidate in {
                        ipaddress.IPv4Address("0.0.0.0"),
                        ipaddress.IPv6Address("::"),
                    }:
                        is_loopback_alias = True
                        break
            except ValueError:
                pass

        if is_loopback_alias and target.port in self._blocked_self_ports:
            raise _reject(
                f"Target port {target.port} is reserved by V-TRON (self-SSRF blocked).",
                "Register your target application running on a different port.",
            )

        # Validate literal IP immediately if present
        try:
            literal_ip = ipaddress.ip_address(target.host)
        except ValueError:
            literal_ip = None

        if literal_ip is not None:
            self.validate_ip(literal_ip, host=target.host, port=target.port, scheme=target.scheme)

        if require_registered_origin and not self._origin_matches_registered(
            target.scheme, target.host, target.port
        ):
            raise _reject(
                f"Origin {target.origin.to_str()} is not in this project's allowed origins.",
                "Register the origin explicitly in the environment's allowed_origins list.",
            )

        if (
            not require_registered_origin
            and not self._allow_unregistered_public
            and not self._origin_matches_registered(target.scheme, target.host, target.port)
        ):
            raise _reject(
                f"Outbound origin {target.origin.to_str()} is not allowed by project policy."
            )

        return target

    def validate_ip(
        self,
        addr: IPAddr,
        *,
        host: str,
        port: int,
        scheme: str = "http",
    ) -> None:
        """Validate a resolved IP and every embedded transition address against SSRF rules."""
        # Always block raw IPv6 transition/reserved prefixes explicitly
        if isinstance(addr, ipaddress.IPv6Address):
            if addr == _AWS_IPV6_IMDS:
                raise _reject(f"Blocked AWS IPv6 metadata address: {addr}")
            raw_int = int(addr)
            if ((raw_int >> 32) & 0xFFFFFFFF) in {0x00005EFE, 0x02005EFE}:
                raise _reject(f"Blocked ISATAP transition IPv6 address: {addr}")
            if any(addr in net for net in _IPV6_ALWAYS_BLOCKED_NETS):
                raise _reject(f"Blocked reserved/transition IPv6 address: {addr}")
            if addr in _IPV4_COMPATIBLE and addr != ipaddress.IPv6Address("::1"):
                raise _reject(f"Blocked deprecated IPv4-compatible IPv6 address: {addr}")
            if addr.ipv4_mapped is not None:
                # Validate unwrapped IPv4 strictly; never silently permit mapped loopback/metadata
                inner = addr.ipv4_mapped
                self.validate_ip(inner, host=host, port=port, scheme=scheme)
                return
            if addr == ipaddress.IPv6Address("::"):
                raise _reject("Blocked unspecified IPv6 address ::.")

        candidates = unwrap_ipv4_embedded(addr)
        for cand in candidates:
            if isinstance(cand, ipaddress.IPv4Address):
                if cand in _IPV4_BLOCKED_EXACT:
                    raise _reject(f"Blocked cloud metadata/broadcast address: {cand}")
                if any(cand in net for net in _IPV4_ALWAYS_BLOCKED):
                    raise _reject(f"Blocked reserved/metadata/link-local IPv4 range: {cand}")
            else:
                if cand == _AWS_IPV6_IMDS:
                    raise _reject(f"Blocked AWS IPv6 metadata address: {cand}")
                if cand in _IPV6_LINK_LOCAL or cand in _IPV6_MULTICAST:
                    raise _reject(f"Blocked IPv6 link-local/multicast address: {cand}")

            # Self-port block on any loopback alias
            if _is_loopback_ip(cand) and port in self._blocked_self_ports:
                raise _reject(
                    f"Loopback target {cand}:{port} matches V-TRON's own listening port."
                )

            # Loopback and RFC1918/ULA allowed ONLY for explicitly registered origin tuples
            if _is_loopback_ip(cand) or _is_rfc1918_or_ula(cand):
                if not self._origin_matches_registered(scheme, host, port):
                    raise _reject(
                        f"Private/loopback address {cand} is blocked unless explicitly registered "
                        f"for exact origin ({scheme}, {host}, {port})."
                    )

    async def resolve_and_pin(
        self,
        raw_url: str,
        *,
        require_registered_origin: bool = False,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> tuple[ValidatedTarget, str]:
        """Single-resolution DNS lookup returning (ValidatedTarget, pinned_ip_str)."""
        target = self.validate_url(
            raw_url, require_registered_origin=require_registered_origin
        )
        return target, await self.resolve_host_and_pin(
            target.host, target.port, scheme=target.scheme, loop=loop
        )

    async def resolve_host_and_pin(
        self,
        host: str,
        port: int,
        *,
        scheme: str = "http",
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> str:
        """Resolve host once via loop.getaddrinfo(), validate EVERY IP, return first pinned IP."""
        canon_host = canonicalize_host(host)
        _check_blocked_hostname(canon_host)

        # Literal IP — validate directly without DNS
        try:
            literal = ipaddress.ip_address(canon_host)
        except ValueError:
            literal = None
        if literal is not None:
            self.validate_ip(literal, host=canon_host, port=port, scheme=scheme)
            return str(literal)

        active_loop = loop if loop is not None else asyncio.get_running_loop()
        try:
            infos = await active_loop.getaddrinfo(
                canon_host,
                port,
                family=socket.AF_UNSPEC,
                type=socket.SOCK_STREAM,
            )
        except OSError as exc:
            raise VtronError(
                ErrorCode.ENV_UNREACHABLE,
                f"DNS resolution failed for {canon_host}: {exc}",
                "Verify the hostname and local network DNS configuration.",
            ) from exc

        if not infos:
            raise VtronError(
                ErrorCode.ENV_UNREACHABLE,
                f"DNS returned no addresses for {canon_host}.",
                "Verify the hostname resolves to a reachable IP address.",
            )

        pinned: list[str] = []
        for info in infos:
            sockaddr = info[4]
            raw_ip = str(sockaddr[0])
            if "%" in raw_ip:
                raise _reject(f"Resolved IPv6 address contains forbidden scope_id: {raw_ip}")
            addr = ipaddress.ip_address(raw_ip)
            self.validate_ip(addr, host=canon_host, port=port, scheme=scheme)
            if raw_ip not in pinned:
                pinned.append(raw_ip)

        return pinned[0]
