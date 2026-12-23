"""Shared rate limiter instance used by main.py and routers."""

from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address


def client_ip(request: Request) -> str:
    """Real visitor address. Production sits behind Cloudflare, then nginx: the socket peer is
    always the proxy, so the visitor's address comes from CF-Connecting-IP."""
    cf_ip = request.headers.get("cf-connecting-ip", "").strip()
    return cf_ip or get_remote_address(request)


limiter = Limiter(key_func=client_ip)
