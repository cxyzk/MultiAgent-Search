"""Read a bounded excerpt from a public web page."""

import asyncio
import ipaddress
import socket
from contextlib import asynccontextmanager
from html.parser import HTMLParser

import httpx
from pydantic import ValidationError

from app.core.tool_schema import tool_schema
from .schemas import FetchUrlArgs

FETCH_URL_TOOL_SCHEMA = tool_schema(
    "fetch_url", "读取公开网页的文本或已知公开接口的 JSON，用于查看指定链接或核对来源。",
    FetchUrlArgs,
)

MAX_BYTES = 512 * 1024
MAX_TEXT = 8000
MAX_REDIRECTS = 3
REDIRECTS = {301, 302, 303, 307, 308}


class PageText(HTMLParser):
    OMIT = {"script", "style", "template", "noscript", "svg", "nav", "footer"}
    BLOCKS = {"p", "div", "article", "section", "main", "li", "br", "tr",
              "h1", "h2", "h3", "h4", "h5", "h6"}

    def __init__(self) -> None:
        super().__init__()
        self.hidden: list[str] = []
        self.in_title = False
        self.has_script = False
        self.title: list[str] = []
        self.body: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag == "script":
            self.has_script = True
        if tag in self.OMIT:
            self.hidden.append(tag)
        elif not self.hidden:
            if tag == "title":
                self.in_title = True
            elif tag in self.BLOCKS:
                self.body.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag == "title":
            self.in_title = False
        elif tag in self.BLOCKS:
            self.body.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            (self.title if self.in_title else self.body).append(data)


def parse_url(value: str) -> httpx.URL:
    url = httpx.URL(FetchUrlArgs(url=value).url)
    default_port = {"http": 80, "https": 443}.get(url.scheme)
    if not default_port or not url.host or url.userinfo or url.port not in (None, default_port):
        raise ValueError("仅支持公开 HTTP/HTTPS 网页地址")
    return url.copy_with(fragment=None)


async def public_addresses(host: str, port: int) -> list[str]:
    addresses = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM,
    )
    for _, _, _, _, endpoint in addresses:
        address = ipaddress.ip_address(endpoint[0])
        if not address.is_global or address.is_multicast:
            raise ValueError("网页地址未解析到公开网络")
        if isinstance(address, ipaddress.IPv6Address) and (
            address.ipv4_mapped or address.sixtofour or address.teredo
            or address in ipaddress.IPv6Network("64:ff9b::/96")
            or address in ipaddress.IPv6Network("64:ff9b:1::/48")
        ):
            raise ValueError("网页地址未解析到公开网络")
    if not addresses:
        raise ValueError("网页地址未解析到公开网络")
    return list(dict.fromkeys(endpoint[0] for _, _, _, _, endpoint in addresses))


@asynccontextmanager
async def open_public_page(client: httpx.AsyncClient, target: httpx.URL):
    hostname = target.raw_host.decode("ascii")
    port = target.port or (443 if target.scheme == "https" else 80)
    addresses = await public_addresses(hostname, port)
    primary = addresses[0]
    # Prefer a different address family for fallback when available.
    fallback = next(
        (ip for ip in addresses[1:] if (":" in ip) != (":" in primary)),
        addresses[1] if len(addresses) > 1 else None,
    )
    # Connect only to validated IPs and verify TLS against the original hostname.
    # Cookies are keyed by IP, so clear them before following a redirect.
    client.cookies.clear()
    for index, ip in enumerate((primary, fallback or primary)):
        request = client.build_request(
            "GET", target.copy_with(host=ip),
            headers={"Host": target.netloc.decode("ascii"), "Accept-Encoding": "identity"},
            extensions={"sni_hostname": hostname},
        )
        try:
            response = await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
            if index == 0:
                continue
            raise
        break
    try:
        yield response
    finally:
        await response.aclose()


async def fetch_url(url: str) -> dict:
    try:
        target = parse_url(url)
    except (ValidationError, httpx.InvalidURL, ValueError):
        return {"error": "仅支持公开 HTTP/HTTPS 网页地址"}

    try:
        async with httpx.AsyncClient(
            trust_env=False, timeout=httpx.Timeout(8, connect=3),
            limits=httpx.Limits(max_keepalive_connections=0),
        ) as client:
            for hop in range(MAX_REDIRECTS + 1):
                async with open_public_page(client, target) as response:
                    location = response.headers.get("location")
                    if response.status_code in REDIRECTS and location:
                        if hop == MAX_REDIRECTS:
                            return {"error": "网页重定向次数过多"}
                        target = parse_url(str(target.join(location)))
                        continue
                    if not response.is_success:
                        return {"error": f"网页请求失败（HTTP {response.status_code}）"}
                    media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    is_html = media_type in {"text/html", "application/xhtml+xml"}
                    is_json = media_type == "application/json" or media_type.endswith("+json")
                    if not (is_html or is_json or media_type == "text/plain"):
                        return {"error": "内容类型暂不支持，当前支持 HTML、纯文本和 JSON"}
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        return {"error": "网页返回了不支持的压缩格式"}
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk[:MAX_BYTES + 1 - len(body)])
                        if len(body) > MAX_BYTES:
                            break
                    content = body[:MAX_BYTES].decode(response.encoding or "utf-8", errors="replace")
                    title = ""
                    if is_html:
                        page = PageText()
                        try:
                            page.feed(content)
                            page.close()
                        except AssertionError:
                            return {"error": "网页 HTML 无法解析"}
                        title = " ".join("".join(page.title).split())[:200]
                        content = "\n".join(
                            line for raw in "".join(page.body).splitlines() if (line := " ".join(raw.split()))
                        )
                        if not content and page.has_script:
                            return {"error": "服务端 HTML 无正文，网站可能依赖 JavaScript 渲染。可读取已知的公开 JSON 接口。",
                                    "code": "render_required"}
                    if not content.strip():
                        return {"error": "网页未返回可读取的文本"}
                    return {"url": str(target), "title": title, "content": content[:MAX_TEXT],
                            "truncated": len(body) > MAX_BYTES or len(content) > MAX_TEXT}
    except httpx.TimeoutException:
        raise TimeoutError("读取网页超时") from None
    except (ValueError, httpx.InvalidURL):
        return {"error": "网页地址未指向可访问的公开站点"}
    except (OSError, httpx.HTTPError):
        return {"error": "无法连接网页"}
