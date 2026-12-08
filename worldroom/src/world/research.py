"""Fetch an explicitly allowed public source, retaining exact bytes and readable text."""

import http.client
from html.parser import HTMLParser
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit, urlunsplit

from .application import now, stable
from .domain import fail


class PassageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "template"}:
            self.ignored += 1
        if not self.ignored and tag in {"p", "h1", "h2", "h3", "br", "li", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "template"}:
            self.ignored = max(0, self.ignored - 1)
        if tag in {"p", "h1", "h2", "h3", "li"}:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.ignored:
            self.parts.append(data)


def fetch_source(store, url, hosts, title, limit=2_000_000):
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        fail("BAD_URL", "Choose a valid HTTPS URL.")
    if (
        not isinstance(hosts, list)
        or not 1 <= len(hosts) <= 16
        or not all(isinstance(h, str) for h in hosts)
    ):
        fail("BAD_ORIGINS", "Choose the source hosts allowed for this request.")
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username
        or parts.password
        or port not in {443, None}
    ):
        fail("BAD_URL", "Use a public HTTPS source URL without credentials.")
    if host not in {h.casefold() for h in hosts}:
        fail("EGRESS_DENIED", "The source host is outside the approved list.", 403)
    try:
        addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        fail("SOURCE_UNAVAILABLE", "Could not resolve the source host.", 502)
    if not addresses or any(not ipaddress.ip_address(a[4][0]).is_global for a in addresses):
        fail("EGRESS_DENIED", "Only public source addresses may be fetched.", 403)
    connection = http.client.HTTPSConnection(host, timeout=12, context=ssl.create_default_context())
    sock = None
    try:
        # Connect to the checked address, then authenticate the original hostname.
        sock = socket.create_connection(addresses[0][4][:2], timeout=12)
        connection.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
        connection.request(
            "GET",
            path,
            headers={
                "Accept": "text/html,text/plain,application/json",
                "User-Agent": "Worldroom-Source/1",
            },
        )
        response = connection.getresponse()
        if 300 <= response.status < 400:
            fail(
                "REDIRECT_REVIEW",
                "The source redirects. Review the destination URL before fetching it.",
                422,
            )
        if response.status != 200:
            fail("SOURCE_UNAVAILABLE", f"Source HTTP status {response.status}.", 502)
        media = response.headers.get_content_type()
        if media not in {"text/html", "text/plain", "application/json", "text/markdown"}:
            fail("UNSUPPORTED_SOURCE", "Import non-text source files locally instead.")
        data = response.read(limit + 1)
        if len(data) > limit:
            fail("SOURCE_LIMIT", "Source exceeds the approved download limit.", 413)
        raw = data.decode(response.headers.get_content_charset() or "utf-8")
    except (OSError, LookupError, UnicodeError, ValueError, http.client.HTTPException):
        fail("SOURCE_UNAVAILABLE", "Could not retrieve and decode the source.", 502)
    finally:
        connection.close()
        if sock:
            sock.close()
    text = raw
    if media == "text/html":
        parser = PassageText()
        parser.feed(raw)
        parser.close()
        text = "\n".join(
            line.strip() for line in "".join(parser.parts).splitlines() if line.strip()
        )
    digest = store.stage_blob(data)
    return {
        "id": stable(url, digest),
        "kind": "Source",
        "title": title or host,
        "text": text[:40000],
        "locator": url,
        "retrievedAt": now(),
        "mediaType": media,
        "blob": digest,
        "rights": "unknown",
        "originalBytes": len(data),
        "truncatedText": len(text) > 40000,
        "visibility": "author",
    }
