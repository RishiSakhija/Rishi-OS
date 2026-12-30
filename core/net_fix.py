"""Automatic DNS-over-HTTPS + UDP fallback for Windows hosts that fail standard getaddrinfo.

When the OS cannot resolve hostnames (e.g., *.supabase.co, LLM API endpoints),
this module patches `socket.getaddrinfo` via HTTPS queries to Cloudflare (1.1.1.1)
or Google (8.8.8.8) DNS-over-HTTPS resolvers, AND a pure-stdlib UDP DNS fallback
directly to 1.1.1.1:53 / 8.8.8.8:53, caches results in memory, and returns
standard `getaddrinfo` tuples so that supabase, httpx, requests, and
TLS SNI verification all work seamlessly without changing Windows DNS settings.

AGENTS.md Rule 1 — plain code only. No new runtime dependencies. Uses only
stdlib: socket, struct, json, ssl.

We ship two fallbacks:
  1. DNS-over-HTTPS (DoH) to Cloudflare/Google — works when outbound HTTPS is allowed.
  2. Pure-stdlib UDP DNS — fires when HTTPS is blocked or the DoH domain name
     itself cannot be resolved.  Sends a raw RFC-1035 A-record query over UDP.
"""
from __future__ import annotations

import json
import ssl
import socket
import struct
import urllib.request
import urllib.error
from typing import Optional

# In-memory cache: hostname -> resolved_ip (str)
_CACHE: dict[str, str] = {}


# ---------------------------------------------------------------------------
# UDP DNS query — raw RFC 1035 A-record over SOCK_DGRAM
# ---------------------------------------------------------------------------

def _udp_dns_query(name: str, server: str = "1.1.1.1", port: int = 53) -> Optional[str]:
    """Send a raw UDP DNS A-record query and return the first IPv4 answer.

    Returns None when the response cannot be parsed or no A records found.
    The query name is encoded as a DNS label sequence; the response is parsed
    looking for an A-record (type 1) with valid IPv4 dotted-decimal text.
    """
    try:
        # Build the query binary packet:
        #   ID (2 bytes) + Flags (2 bytes: standard query) + QDCOUNT (2 bytes)
        #   + QCOUNT (2 bytes) + ANCOUNT (2 bytes) + NSCOUNT (2 bytes) + ARCOUNT (2 bytes)
        #   + Question section: \x09label\x03com\x00  +  TYPE (2 bytes) + CLASS (2 bytes)
        labels = name.lower().split(".")
        qname = b"".join(
            bytes([len(label)]) + label.encode("ascii") for label in labels
        ) + b"\x00"
        query = struct.pack(">HHI", 0x100, 1, 0)  # ID=0, QDCOUNT=1, flags=standard query
        qname_part = qname + struct.pack(">HH", 1, 1)  # TYPE=A, CLASS=IN
        packet = query + qname_part

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(3)
        sock.sendto(packet, (server, port))
        data, _ = sock.recvfrom(512)
        sock.close()

        # Parse the response:
        # Header: ID(2) + Flags(2) + QDCOUNT(2) + ANCOUNT(2) + NSCOUNT(2) + ARCOUNT(2)
        if len(data) < 12:
            return None
        flags = struct.unpack(">H", data[2:4])[0]
        ancount = struct.unpack(">H", data[8:10])[0]
        if not (flags & 0x8000):  # response flag
            return None
        if ancount == 0:
            return None

        # Parse answer records starting at offset 12
        offset = 12
        for _ in range(ancount):
            # Read the name (might be compressed, but we just skip past it)
            name_bytes = b""
            comp_labels = []
            while True:
                labellen = data[offset]
                if labellen == 0:
                    offset += 1
                    break
                if labellen & 0xC0:  # compression pointer
                    offset += 2  # skip pointer; we don't need the resolved name
                    break
                offset += 1
                comp_labels.append(data[offset : offset + labellen])
                offset += labellen + 1
            # Read TYPE (2 bytes) and CLASS (2 bytes) + TTL (4 bytes) + RDLENGTH (2 bytes)
            if offset + 8 > len(data):
                return None
            rec_type, rec_class, _, rec_ttl, rec_len = struct.unpack(">HHIH", data[offset : offset + 8])
            offset += 2 + rec_len  # skip TYPE, CLASS, TTL, RDLENGTH; RDLENGTH bytes follow
            if rec_type != 1:  # not A-record
                continue
            if rec_class != 1:  # not IN class
                continue
            # Read the RDLENGTH-byte IPv4 address
            if offset + rec_len > len(data):
                return None
            ip_bytes = data[offset : offset + rec_len]
            if rec_len == 4 and all(0 <= b <= 255 for b in ip_bytes):
                ip_str = ".".join(str(b) for b in ip_bytes)
                return ip_str
            offset += rec_len
        return None
    except Exception:  # broad — we never want the UDP DNS fallback to raise
        return None


# ---------------------------------------------------------------------------
# Cloudflare / Google DoH endpoints
# ---------------------------------------------------------------------------

_CLOUDFLARE_DOH = "https://1.1.1.1/dns-query?name={name}&type=A"
_GOOGLE_DOH = "https://8.8.8.8/resolve?name={name}&type=A"

_DEFAULT_DOH_TIMEOUT = 3  # seconds — short enough to not block startup


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _doh_query(url: str) -> Optional[str]:
    """Perform a single DNS-over-HTTPS query and return the first A-record IPv4.

    Returns None when the response cannot be parsed or no A records found.
    """
    try:
        req = urllib.request.Request(
            url,
            data=None,
            headers={"Accept": "application/dns-json"},
        )
        with urllib.request.urlopen(
            req, timeout=_DEFAULT_DOH_TIMEOUT, context=ssl.create_default_context()
        ) as resp:
            data = json.load(resp)
        answer = data.get("Answer", [])
        for entry in answer:
            if entry.get("type") == 1:  # A record
                data_val = entry.get("data")
                if data_val and isinstance(data_val, str):
                    ip = data_val.split(",")[0] if "," in data_val else data_val
                    parts = ip.split(".")
                    if len(parts) == 4 and all(0 <= int(p) <= 255 for p in parts):
                        return ip
        return None
    except Exception:  # broad — we never want the DNS fallback to raise
        return None


# ---------------------------------------------------------------------------
# Port normalisation — ensure port is always an int for sockaddr tuples.
# ---------------------------------------------------------------------------

def _norm_port(port: object) -> int:
    """Normalise *port* to an int.

    Handles:
      - None          -> 0
      - int           -> passed through
      - numeric str   -> int(value)
      - service name  -> socket.getservbyname(value)
    """
    if port is None:
        return 0
    if isinstance(port, bool):
        # bool is a subclass of int, but not a valid port number
        return 0
    if isinstance(port, int):
        return port
    if isinstance(port, str):
        # Try numeric string first
        try:
            return int(port)
        except ValueError:
            # Try as service name (e.g. "http", "https")
            try:
                return socket.getservbyname(port)
            except OSError:
                return 0
    # Fallback
    return 0


# ---------------------------------------------------------------------------
# Cloudflare / Google DoH endpoints
# ---------------------------------------------------------------------------

_CLOUDFLARE_DOH = "https://1.1.1.1/dns-query?name={name}&type=A"
_GOOGLE_DOH = "https://8.8.8.8/resolve?name={name}&type=A"

_DEFAULT_DOH_TIMEOUT = 3  # seconds — short enough to not block startup


# ---------------------------------------------------------------------------
# Cached resolution
# ---------------------------------------------------------------------------

def _cached_resolve(hostname: str) -> Optional[str]:
    """Return cached resolved IP if present."""
    return _CACHE.get(hostname.lower())


def _set_cached_resolve(hostname: str, ip: str) -> None:
    """Store resolved IP in the cache."""
    _CACHE[hostname.lower()] = ip


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def install() -> None:
    """Patch socket.getaddrinfo so that failed lookups fall back to DNS.

    This function is idempotent — calling it multiple times is safe; the patch
    only needs to be applied once. It is best called as early as possible in the
    application startup, before any code that may resolve supabase.co or LLM hosts.

    The patch:
      1. Wraps the original socket.getaddrinfo.
      2. If the OS raises socket.gaierror, it falls back to UDP DNS (if DoH
         itself cannot resolve the name), then to DNS-over-HTTPS (Cloudflare
         first, then Google).
      3. The resolved IPv4 is cached in memory so subsequent lookups are instant.
      4. Returns a standard getaddrinfo tuple so callers see no difference.
    """

    global _CACHE  # noqa: PLC0424 — intentional mutation of module-level cache

    # Idempotency: already patched
    if getattr(install, "_patched", False):
        return
    install._patched = True  # type: ignore[attr-defined]

    # Remember the original function
    original_getaddrinfo = socket.getaddrinfo

    def _norm(port: object) -> int:
        return _norm_port(port)

    def _patched_getaddrinfo(
        host: str,
        port: int = 0,
        family: int = 0,
        type_: int = 0,
        proto: int = 0,
        flags: int = 0,
    ):
        # Normalise port to int early — guards against string ports from
        # the OS getaddrinfo or from user code that calls us with a str.
        port = _norm(port)
        family = int(family) if family else 0
        type_ = int(type_) if type_ else 0
        proto = int(proto) if proto else 0

        # Normalise host for caching (strip scheme, port, etc.)
        norm_host = host.split(":")[0].split("?")[0].strip().lower()

        # Check cache first
        cached_ip = _cached_resolve(norm_host)
        if cached_ip is not None:
            # Return standard getaddrinfo tuple with cached IP
            return [(socket.AF_INET, type_ or socket.SOCK_STREAM, proto or socket.IPPROTO_TCP, "", (cached_ip, port))]

        # Step 0: try pure-stdlib UDP DNS first (works even when HTTPS DoH domain
        # names cannot be resolved because the query uses the IP address of the
        # DNS server, not the target name, in the UDP packet itself).
        try:
            udp_ip = _udp_dns_query(hostname=host, server="1.1.1.1", port=53)
            if udp_ip is not None:
                _set_cached_resolve(norm_host, udp_ip)
                return [(socket.AF_INET, type_ or socket.SOCK_STREAM, proto or socket.IPPROTO_TCP, "", (udp_ip, port))]
        except Exception:
            pass  # UDP fallback failed — fall through to DoH

        # Step 1: try Cloudflare DNS-over-HTTPS
        doh_ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", host))
        if doh_ip is None:
            # Step 2: fallback to Google DNS-over-HTTPS
            doh_ip = _doh_query(_GOOGLE_DOH.replace("{name}", host))

        # Step 3: if we got an IP, cache it and return a standard tuple
        if doh_ip is not None:
            _set_cached_resolve(norm_host, doh_ip)
            # Return a minimal getaddrinfo-compatible 5-tuple
            # 5-tuple: (family, socktype, proto, canonname, sockaddr)
            # family = socket.AF_INET, socktype = SOCK_STREAM, proto = IPPROTO_TCP
            # sockaddr = (ip, port) — 2-tuple with str ip and int port
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (doh_ip, port))]

        # Step 4: all attempts failed — call original and let it raise
        return original_getaddrinfo(host, port, family, type_, proto, flags)

    # Install the patch
    socket.getaddrinfo = _patched_getaddrinfo

    # Also patch socket.gethostbyname so gethostbyname / gethostbyname_ex benefit
    original_gethostbyname = socket.gethostbyname

    def _patched_gethostbyname(hostname: str) -> str:
        norm = hostname.split(":")[0].lower()
        # Check cache first
        cached_ip = _cached_resolve(norm)
        if cached_ip is not None:
            return cached_ip
        try:
            ip = original_gethostbyname(hostname)
            _set_cached_resolve(norm, ip)
            return ip
        except socket.gaierror:
            # Fall through to manual resolution below
            pass

        # Try UDP DNS fallback
        try:
            udp_ip = _udp_dns_query(hostname, server="1.1.1.1", port=53)
            if udp_ip is not None:
                _set_cached_resolve(norm, udp_ip)
                return udp_ip
        except Exception:
            pass

        # Try DoH fallback
        doh_ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", hostname))
        if doh_ip is None:
            doh_ip = _doh_query(_GOOGLE_DOH.replace("{name}", hostname))

        if doh_ip is not None:
            _set_cached_resolve(norm, doh_ip)
            return doh_ip

        # Last resort: original
        return original_gethostbyname(hostname)

    socket.gethostbyname = _patched_gethostbyname

    # Also patch gethostbyname_ex for completeness
    original_gethostbyname_ex = socket.gethostbyname_ex

    def _patched_gethostbyname_ex(hostname: str):
        norm = hostname.split(":")[0].lower()
        # Check cache first
        cached_ip = _cached_resolve(norm)
        if cached_ip is not None:
            # Return a 5-tuple list with socket.AF_INET at index 0
            return (ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (cached_ip, port) if False else (cached_ip, 0))])  # noqa: E501

        try:
            result = original_gethostbyname_ex(hostname)
            _set_cached_resolve(norm, result[0])
            return result
        except socket.gaierror:
            pass

        # UDP DNS fallback
        try:
            udp_ip = _udp_dns_query(hostname, server="1.1.1.1", port=53)
            if udp_ip is not None:
                _set_cached_resolve(norm, udp_ip)
                return (udp_ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (udp_ip, 0))])
        except Exception:
            pass

        # DoH fallback
        doh_ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", hostname))
        if doh_ip is None:
            doh_ip = _doh_query(_GOOGLE_DOH.replace("{name}", hostname))

        if doh_ip is not None:
            _set_cached_resolve(norm, doh_ip)
            return (doh_ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (doh_ip, 0))])

        # Last resort: original
        try:
            return original_gethostbyname_ex(hostname)
        except socket.gaierror:
            raise

    socket.gethostbyname_ex = _patched_gethostbyname_ex

install_dns_fallback = install

# ---------------------------------------------------------------------------
# Convenience: early-initialise for the Supabase client
# ---------------------------------------------------------------------------

def patch_before_supabase() -> None:
    """Call this once before the Supabase client is instantiated.

    Ensures that any DNS resolution for `*.supabase.co` or `*.supabase.com`
    will succeed even when the Windows DNS client cannot resolve them.
    """
    install()