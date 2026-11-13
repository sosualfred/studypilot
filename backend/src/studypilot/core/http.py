"""Outbound HTTP (AUTH_SECURITY.md 13). `safe_fetch` reaches public addresses only: it resolves
the host itself, checks every address, then connects to the one it checked while TLS still
verifies the host name. Each redirect is checked the same way. No cookies, credentials, proxies
or .netrc are used, and links are never logged, since a signed link is a credential."""

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from email.message import Message

import httpx

from studypilot.core.errors import FieldError, PayloadTooLarge, ValidationFailed

MB = 1024 * 1024
MAX_REDIRECTS = 3
TIMEOUT = 10  # seconds for each connect and read
USER_AGENT = "Mozilla/5.0 (compatible; file-fetch/1.0)"
STATUS = {
    401: "That link needs a sign-in or has expired.",
    403: "That link needs a sign-in or has expired.",
    404: "Nothing was found at that link.",
    410: "Nothing was found at that link.",
}


@dataclass(frozen=True)
class Fetched:
    url: str  # after redirects; keep it out of logs
    content_type: str | None  # without parameters
    filename: str | None  # from Content-Disposition
    data: bytes


def bad_link(message: str) -> ValidationFailed:
    return ValidationFailed(message, errors=[FieldError(field="url", message=message)])


def is_public(ip: str) -> bool:
    """Not private, loopback, link-local (cloud metadata included), CGNAT, reserved or
    multicast. An IPv4 address inside IPv6 is judged as IPv4."""
    address = ipaddress.ip_address(ip.split("%")[0])  # an IPv6 zone ID is not part of it
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


async def resolve(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


async def _address(host: str, port: int) -> str:
    """The host's first address, once every address it has is public."""
    try:
        ips = await resolve(host, port)
    except (socket.gaierror, UnicodeError):
        raise bad_link("That link's site could not be found.") from None
    if not ips or not all(is_public(ip) for ip in ips):
        raise bad_link("That link points to a private or local address.")
    return ips[0]


def _filename(disposition: str | None) -> str | None:
    if not disposition:
        return None
    header = Message()
    header["content-disposition"] = disposition
    return header.get_filename()  # quoted names and RFC 2231 `filename*` both


async def _hop(url: httpx.URL, max_bytes: int) -> httpx.URL | Fetched:
    """One request: the next URL for a redirect, else the file."""
    if url.scheme != "https" or not url.raw_host:
        raise bad_link("Only https links can be imported.")
    host = url.raw_host.decode("ascii")  # IDNA-encoded
    ip = await _address(host, url.port or 443)
    async with httpx.AsyncClient(trust_env=False, timeout=TIMEOUT) as client:
        request = client.build_request(
            "GET",
            url.copy_with(host=ip),
            headers={"Host": url.netloc.decode("ascii"), "User-Agent": USER_AGENT},
            extensions={"sni_hostname": host},
        )
        response = await client.send(request, stream=True)
        try:
            if response.is_redirect:
                return url.join(response.headers["location"])
            if response.status_code != 200:
                code = response.status_code
                raise bad_link(STATUS.get(code, f"That link answered with an error ({code})."))
            too_big = f"That file is over {max_bytes // MB} MB."
            length = response.headers.get("content-length", "")
            if length.isdigit() and int(length) > max_bytes:
                raise PayloadTooLarge(too_big)
            data = bytearray()
            async for chunk in response.aiter_bytes():  # decompressed, so the cap holds for gzip
                data += chunk
                if len(data) > max_bytes:
                    raise PayloadTooLarge(too_big)
            content_type = response.headers.get("content-type", "").split(";")[0].strip()
            return Fetched(
                url=str(url),
                content_type=content_type.lower() or None,
                filename=_filename(response.headers.get("content-disposition")),
                data=bytes(data),
            )
        finally:
            await response.aclose()


async def safe_fetch(url: str, *, max_bytes: int = 5 * MB, deadline: float = 120) -> Fetched:
    """GET an https link, following up to 3 redirects. 422 (field `url`) for a link it will not
    or cannot fetch, 413 past `max_bytes`."""
    try:
        target = httpx.URL(url.strip())
    except httpx.InvalidURL:
        raise bad_link("That is not a valid link.") from None
    try:
        async with asyncio.timeout(deadline):
            for _ in range(MAX_REDIRECTS + 1):
                result = await _hop(target, max_bytes)
                if isinstance(result, Fetched):
                    return result
                target = result
    except TimeoutError:
        raise bad_link("That link took too long to answer.") from None
    except (httpx.HTTPError, httpx.InvalidURL):  # the connection, TLS or a redirect failed
        raise bad_link("Could not reach that link. Check it and try again.") from None
    raise bad_link("That link redirects too many times.")
