import os
from ipaddress import IPv4Address, ip_address, ip_network

from fastapi import Header, HTTPException, Request
from limits import RateLimitItemPerMinute
from slowapi import Limiter
from slowapi.util import get_remote_address

API_KEY = os.getenv("API_KEY", "")
CLIENT_IP_HEADER = os.getenv("CLIENT_IP_HEADER", "")
FAILED_AUTH_LIMIT = RateLimitItemPerMinute(10)


def _bucket(address: str) -> str:
    ip = ip_address(address)
    if isinstance(ip, IPv4Address):
        return str(ip)
    # One IPv6 client usually controls a whole /64.
    return str(ip.ipv4_mapped or ip_network((ip, 64), strict=False))


def _client_ip(request: Request) -> str:
    if CLIENT_IP_HEADER:
        values = request.headers.getlist(CLIENT_IP_HEADER)
        if len(values) == 1 and "%" not in values[0]:
            try:
                return _bucket(values[0])
            except ValueError:
                pass
    peer = get_remote_address(request)
    try:
        return _bucket(peer)
    except ValueError:
        return peer


def _rate_limit_key(request: Request) -> str:
    # SlowAPI logs bucket names. There is only one configured write key.
    if getattr(request.state, "authenticated", False):
        return "authenticated"
    return _client_ip(request)


limiter = Limiter(key_func=_rate_limit_key, key_style="endpoint")


async def require_api_key(
    request: Request, x_api_key: str = Header(default="")
) -> None:
    bucket = ("failed-auth", _client_ip(request))
    # Checked before the key, or a guesser past the limit could still find it.
    if not limiter.limiter.test(FAILED_AUTH_LIMIT, *bucket):
        raise HTTPException(status_code=429, detail="Too many failed API key attempts")
    if not API_KEY or x_api_key != API_KEY:
        limiter.limiter.hit(FAILED_AUTH_LIMIT, *bucket)
        raise HTTPException(status_code=401, detail="Invalid or missing API key")
    request.state.authenticated = True
