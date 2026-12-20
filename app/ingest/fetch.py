"""Fetching outside URLs safely.

Links come from admins and from students, so every request is treated as untrusted:
only http(s), only public internet addresses (no localhost, private ranges or cloud
metadata endpoints), redirects re-checked at every hop, a hard size cap and a timeout.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Optional
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from app.config import get_settings

MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_REDIRECTS = 4


class FetchError(Exception):
    """A URL could not be fetched; the message is safe to show to the person who asked."""


def _is_public_ip(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return addr.is_global and not addr.is_multicast


def check_public_url(url: str) -> str:
    """Return the URL if it is http(s) and every address its host resolves to is public."""
    parts = urlsplit((url or "").strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("Only http:// and https:// links can be used.")
    if parts.username or parts.password:
        raise FetchError("Links with a username or password are not allowed.")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    try:
        infos = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise FetchError("That website could not be found.")
    if not infos or not all(_is_public_ip(info[4][0]) for info in infos):
        raise FetchError("That address is not on the public internet.")
    return parts.geturl()


def fetch(
    url: str,
    *,
    headers: Optional[dict] = None,
    auth: Optional[tuple[str, str]] = None,
    max_bytes: int = MAX_BYTES,
) -> tuple[str, str, str]:
    """GET a public URL. Returns (final_url, content_type, text)."""
    hdrs = {"User-Agent": get_settings().INGEST_USER_AGENT, "Accept": "*/*"}
    hdrs.update(headers or {})
    current = url
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, headers=hdrs, auth=auth) as client:
        for _ in range(MAX_REDIRECTS + 1):
            check_public_url(current)
            try:
                with client.stream("GET", current) as resp:
                    if resp.is_redirect:
                        location = resp.headers.get("location")
                        if not location:
                            raise FetchError("The website sent an empty redirect.")
                        current = urljoin(current, location)
                        continue
                    if resp.status_code >= 400:
                        raise FetchError(f"The website answered with error {resp.status_code}.")
                    chunks, size = [], 0
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > max_bytes:
                            raise FetchError("That page is too large to read.")
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    ctype = resp.headers.get("content-type", "")
                    encoding = resp.encoding or "utf-8"
                    return current, ctype, body.decode(encoding, errors="replace")
            except httpx.TimeoutException:
                raise FetchError("The website took too long to answer.")
            except httpx.HTTPError:
                raise FetchError("The website could not be reached.")
    raise FetchError("The link redirects too many times.")


def fetch_json(url: str, **kwargs):
    import json

    _, _, text = fetch(url, **kwargs)
    try:
        return json.loads(text)
    except ValueError:
        raise FetchError("The source did not return valid JSON.")


def robots_allows(url: str) -> bool:
    """Scheduled page scraping honours robots.txt. A missing or unreadable file allows."""
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        _, _, text = fetch(robots_url, max_bytes=256 * 1024)
    except FetchError:
        return True
    rp = RobotFileParser()
    rp.parse(text.splitlines())
    return rp.can_fetch(get_settings().INGEST_USER_AGENT.split("/")[0], url)
