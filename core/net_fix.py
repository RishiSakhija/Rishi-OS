"""Automatic DNS-over-HTTPS fallback for Windows hosts that fail standard getaddrinfo.

When the OS cannot resolve hostnames (e.g., *.supabase.co, LLM API endpoints),
this module patches `socket.getaddrinfo` via HTTPS queries to Cloudflare (1.1.1.1)
or Google (8.8.8.8) DNS-over-HTTPS resolvers, caches results in memory, and
returns standard `getaddrinfo` tuples so that supabase, httpx, requests, and
TLS SNI verification all work seamlessly without changing Windows DNS settings.

AGENTS.md Rule 1 — plain code only. No new runtime dependencies. Uses only
stdlib: socket, urllib.request, json, ssl.
"""

from __future__ import annotations

import json
import ssl
import socket
import urllib.request
import urllib.error
from typing import Optional

# In-memory cache: hostname -> (resolved_ip, )
_CACHED: dict[str, str] = {}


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
_GOOGLE_DOH = "https://8.8.8.8/resolve?name={typeA}&type=A"

_DEFAULT_TIMEOUT = 8  # seconds — short enough to not block startup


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
            req, timeout=_DEFAULT_TIMEOUT, context=ssl.create_default_context()
        ) as resp:
            data = json.load(resp)
        # Parse Cloudflare/Google DNS-over-HTTPS response
        # Both Cloudflare and Google return results under .Answer[0].data or .Status
        answer = data.get("Answer", [])
        for entry in answer:
            if entry.get("type") == 1:  # A record
                data_val = entry.get("data")
                if data_val and isinstance(data_val, str):
                    # data_val may be like "1.2.3.4" or a base64-encoded rdata block
                    # Cloudflare returns raw IPv4 string; Google may wrap it.
                    ip = data_val.split(",")[0] if "," in data_val else data_val
                    # Basic validation
                    parts = ip.split(".")
                    if len(parts) == 4 and all(0 <= int(p) <= 255 for p in parts):
                        return ip
        return None
    except Exception:  # broad — we never want the DNS fallback to raise
        return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def install_dns_fallback() -> None:
    """Patch socket.getaddrinfo so that failed lookups fall back to DoH.

    This function is idempotent — calling it multiple times is safe; the patch
    only needs to be applied once. It is best called as early as possible in the
    application startup, before any code that may resolve supabase.co or LLM hosts.

    The patch:
      1. Wraps the original socket.getaddrinfo.
      2. If the OS raises socket.gaierror, it falls back to DNS-over-HTTPS
         (Cloudflare first, then Google).
      3. The resolved IPv4 is cached in memory so subsequent lookups are instant.
      4. Returns a standard getaddrinfo tuple so callers see no difference.
    """

    global _CACHED  # noqa: PLC0424 — intentional mutation of module-level cache

    # Idempotency: already patched
    if getattr(install_dns_fallback, "_patched", False):
        return
    install_dns_fallback._patched = True  # type: ignore[attr-defined]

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

        # Check in-memory cache first
        if norm_host in _CACHED:
            ip = _CACHED[norm_host]
            # Return standard getaddrinfo tuple with int port
            # 5-tuple: (family, socktype, proto, canonname, sockaddr)
            # family = socket.AF_INET, socktype = type_ or SOCK_STREAM, proto = proto or IPPROTO_TCP
            # sockaddr = (ip, port) — 2-tuple with str ip and int port
            return [(socket.AF_INET, type_ or socket.SOCK_STREAM, proto or socket.IPPROTO_TCP, "", (ip, port))]

        # Step 1: try the OS normally
        try:
            result = original_getaddrinfo(host, port, family, type_, proto, flags)
            # Cache successful resolution
            if result:
                ip = result[0][4][0]  # IP from the tuple
                _CACHED[norm_host] = ip
            return result
        except socket.gaierror:
            pass  # OS failed — fall through to DoH

        # Step 2: try Cloudflare DNS-over-HTTPS
        ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", host))

        # Step 3: fallback to Google DNS-over-HTTPS
        if ip is None:
            ip = _doh_query(_GOOGLE_DOH.replace("{name}", host))

        # Step 4: if we got an IP, cache it and return a standard tuple
        if ip is not None:
            _CACHED[norm_host] = ip
            # Return a minimal getaddrinfo-compatible 5-tuple
            # 5-tuple: (family, socktype, proto, canonname, sockaddr)
            # family = socket.AF_INET, socktype = SOCK_STREAM, proto = IPPROTO_TCP
            # sockaddr = (ip, port) — 2-tuple with str ip and int port
            return [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))]

        # Step 5: all attempts failed — call original and let it raise
        return original_getaddrinfo(host, port, family, type_, proto, flags)

    # Install the patch
    socket.getaddrinfo = _patched_getaddrinfo

    # Also patch socket.gethostbyname so gethostbyname / gethostbyname_ex benefit
    original_gethostbyname = socket.gethostbyname

    def _patched_gethostbyname(hostname: str) -> str:
        norm = hostname.split(":")[0].lower()
        if norm in _CACHED:
            return _CACHED[norm]
        try:
            ip = original_gethostbyname(hostname)
            _CACHED[norm] = ip
            return ip
        except socket.gaierror:
            # Fall through to manual resolution below
            pass

        # Try manual DoH
        ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", hostname))
        if ip is None:
            ip = _doh_query(_GOOGLE_DOH.replace("{name}", hostname))

        if ip is not None:
            _CACHED[norm] = ip
            return ip

        # Last resort: original
        return original_gethostbyname(hostname)

    socket.gethostbyname = _patched_gethostbyname

    # Also patch gethostbyname_ex for completeness
    original_gethostbyname_ex = socket.gethostbyname_ex

    def _patched_gethostbyname_ex(hostname: str):
        norm = hostname.split(":")[0].lower()
        if norm in _CACHED:
            ip = _CACHED[norm]
            # sockaddr inside the list must be (ip, port), and outer 5-tuple must have socket.AF_INET at index 0
            return (ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))])

        try:
            result = original_gethostbyname_ex(hostname)
            _CACHED[norm] = result[0]
            return result
        except socket.gaierror:
            pass

        ip = _doh_query(_CLOUDFLARE_DOH.replace("{name}", hostname))
        if ip is None:
            ip = _doh_query(_GOOGLE_DOH.replace("{name}", hostname))

        if ip is not None:
            _CACHED[norm] = ip
            # sockaddr inside the list must be (ip, port), and outer 5-tuple must have socket.AF_INET at index 0
            return (ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))])

        # Last resort: original
        try:
            return original_gethostbyname_ex(hostname)
        except socket.gaierror:
            raise

    socket.gethostbyname_ex = _patched_gethostbyname_ex


# ---------------------------------------------------------------------------
# Convenience: early-initialise for the Supabase client
# ---------------------------------------------------------------------------

def patch_before_supabase() -> None:
    """Call this once before the Supabase client is instantiated.

    Ensures that any DNS resolution for `*.supabase.co` or `*.supabase.com`
    will succeed even when the Windows DNS client cannot resolve them.
    """
    install_dns_fallback()
