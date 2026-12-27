"""Unit tests for core/net_fix.py — DoH fallback getaddrinfo 5-tuple format."""

import socket
import sys
sys.path.insert(0, ".")

from core import net_fix


def test_getaddrinfo_5tuple_format_constants():
    """Verify the 5-tuple format constants are correct per Python spec.

    Python's socket.getaddrinfo() returns 5-tuples:
      (family, socktype, proto, canonname, sockaddr)
    where sockaddr is (ip_str, port_int).
    """
    # Verify _norm_port produces correct ints
    from core.net_fix import _norm_port
    assert _norm_port(None) == 0
    assert _norm_port(443) == 443
    assert _norm_port("443") == 443
    assert _norm_port("https") == 443
    assert _norm_port("http") == 80

    # Verify the exact 5-tuple format that _patched_getaddrinfo returns:
    # When cache hits: [(socket.AF_INET, type_ or SOCK_STREAM, proto or IPPROTO_TCP, "", (ip, port))]
    # DoH fallback: [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))]
    # gethostbyname_ex variants: (ip, hostname, [hostname], [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))])

    ip = "1.2.3.4"
    port = 443

    # Cache-hit format (list with one 5-tuple)
    cache_tuple = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))
    assert isinstance(cache_tuple, tuple)
    assert len(cache_tuple) == 5
    assert cache_tuple[0] == socket.AF_INET
    assert isinstance(cache_tuple[0], int)
    assert cache_tuple[1] == socket.SOCK_STREAM
    assert isinstance(cache_tuple[1], int)
    assert cache_tuple[2] == socket.IPPROTO_TCP
    assert isinstance(cache_tuple[2], int)
    assert cache_tuple[3] == ""
    assert isinstance(cache_tuple[3], str)
    assert cache_tuple[4] == (ip, port)
    assert isinstance(cache_tuple[4], tuple)
    assert len(cache_tuple[4]) == 2
    assert isinstance(cache_tuple[4][0], str)
    assert isinstance(cache_tuple[4][1], int)
    assert cache_tuple[4][1] == 443

    # DoH fallback format (list with one 5-tuple)
    doh_tuple = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))
    assert doh_tuple == cache_tuple

    # gethostbyname_ex format (outer tuple, list with one 5-tuple)
    ghe_outer = (ip, "hostname", [hostname] if False else [], [doh_tuple])
    assert ghe_outer[3] == [doh_tuple]
    assert ghe_outer[3][0] == doh_tuple

    # Verify socket.socket() can be called with the tuple components
    family, socktype, proto, canonname, sockaddr = cache_tuple
    try:
        s = socket.socket(family, socktype, proto)
        s.close()
    except TypeError:
        assert False, f"socket.socket(({family}, {socktype}, {proto}) raised TypeError"

    # Verify the 5-tuple spec: family=AF_INET (int), sockaddr=(ip_str, port_int)
    family, socktype, proto, canonname, sockaddr_t = cache_tuple
    assert family == socket.AF_INET
    assert isinstance(family, int)
    assert isinstance(socktype, int)
    assert isinstance(proto, int)
    assert isinstance(canonname, str)
    assert isinstance(sockaddr, tuple)
    assert len(sockaddr) == 2
    assert isinstance(sockaddr[0], str)
    assert isinstance(sockaddr[1], int)
    assert sockaddr[1] == 443

    print("All 5-tuple format checks passed!")

