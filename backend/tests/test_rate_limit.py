from starlette.requests import Request

from rate_limit import client_ip


def _request(headers: dict[str, str], peer: str = "172.20.0.5") -> Request:
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 5000),
    }
    return Request(scope)


def test_client_ip_uses_cloudflare_header_over_proxy_peer():
    assert client_ip(_request({"CF-Connecting-IP": "203.0.113.7"})) == "203.0.113.7"


def test_client_ip_falls_back_to_socket_peer_without_header():
    assert client_ip(_request({})) == "172.20.0.5"


def test_client_ip_ignores_blank_cloudflare_header():
    assert client_ip(_request({"CF-Connecting-IP": "  "})) == "172.20.0.5"
