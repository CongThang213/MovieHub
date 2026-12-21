import ipaddress
from typing import Iterable, List, Optional

from fastapi import Request


def parse_trusted_proxies(value: str) -> List[ipaddress._BaseNetwork]:
    networks = []
    for item in (value or "").split(","):
        item = item.strip()
        if item:
            networks.append(ipaddress.ip_network(item, strict=False))
    return networks


def _to_ip(text: str) -> Optional[ipaddress._BaseAddress]:
    try:
        return ipaddress.ip_address(text.strip())
    except ValueError:
        return None


def _is_trusted(ip, trusted: Iterable) -> bool:
    return any(ip in net for net in trusted)


def client_ip(request: Request, trusted_proxies: List) -> str:
    """The real client IP.

    ``X-Forwarded-For`` is only believed when the direct peer is a trusted proxy.
    The header is read from right to left, skipping trusted proxies; the first
    untrusted address is the client. Anything the client put at the left of the
    header can therefore not be used to dodge rate limits.
    """
    peer = request.client.host if request.client else None
    peer_ip = _to_ip(peer) if peer else None
    if peer_ip is None:
        return "unknown"
    if not trusted_proxies or not _is_trusted(peer_ip, trusted_proxies):
        return str(peer_ip)

    forwarded = request.headers.get("x-forwarded-for", "")
    for hop in reversed([h for h in forwarded.split(",") if h.strip()]):
        ip = _to_ip(hop)
        if ip is None:
            return str(peer_ip)  # garbage header: fall back to the peer
        if not _is_trusted(ip, trusted_proxies):
            return str(ip)
    return str(peer_ip)
