import asyncio
import importlib
import socket

import httpx
import pytest

from app.modules.agent import main

webpage = importlib.import_module("app.modules.agent.tools.fetch_url")


def mock_web(monkeypatch, handler, public_ips=("93.184.215.14",)):
    async def resolve(host, port, **kwargs):
        ips = public_ips if host == "example.org" else ("127.0.0.1",)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port)) for ip in ips]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
    monkeypatch.setattr(webpage.httpx, "AsyncClient", lambda **kwargs: client)


async def test_fetch_url_extracts_text_and_keeps_original_host(monkeypatch):
    def respond(request):
        assert request.url.host == "93.184.215.14"
        assert request.headers["Host"] == "example.org"
        assert request.extensions["sni_hostname"] == "example.org"
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/article"})
        return httpx.Response(
            200, headers={"Content-Type": "text/html; charset=utf-8"},
            text="<title>城市旅行</title><nav>导航</nav><h1>旅游报告</h1>"
                 "<script>hidden()</script><p>游客增长 <b>12%</b>。</p>",
        )

    mock_web(monkeypatch, respond)
    result = await webpage.fetch_url("https://example.org/start#section")
    assert result == {
        "url": "https://example.org/article", "title": "城市旅行",
        "content": "旅游报告\n游客增长 12%。", "truncated": False,
    }


async def test_fetch_url_blocks_non_public_redirect(monkeypatch):
    calls = []

    def respond(request):
        calls.append(request.url)
        return httpx.Response(302, headers={"Location": "http://internal.example/"})

    mock_web(monkeypatch, respond)
    assert "error" in await webpage.fetch_url("https://example.org/")
    assert len(calls) == 1


async def test_fetch_url_bounds_plain_text(monkeypatch):
    def respond(request):
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, content=b"x" * 20000)

    mock_web(monkeypatch, respond)
    result = await webpage.fetch_url("https://example.org/")
    assert result["truncated"] and len(result["content"]) == webpage.MAX_TEXT


@pytest.mark.parametrize("failure", [httpx.ConnectTimeout, httpx.ReadTimeout])
async def test_fetch_url_falls_back_before_response_headers(monkeypatch, failure):
    calls = []

    def respond(request):
        calls.append(request.url.host)
        if len(calls) == 1:
            raise failure("first address timed out", request=request)
        return httpx.Response(200, headers={"Content-Type": "text/plain"}, text="Recovered")

    ips = ("93.184.215.14", "93.184.215.15")
    mock_web(monkeypatch, respond, public_ips=ips)
    assert (await webpage.fetch_url("https://example.org/"))["content"] == "Recovered"
    assert calls == list(ips)


async def test_fetch_url_identifies_script_only_page(monkeypatch):
    def respond(request):
        return httpx.Response(
            200, headers={"Content-Type": "text/html"},
            text='<title>SPA</title><div id="app"></div><script src="/app.js"></script>',
        )

    mock_web(monkeypatch, respond)
    assert (await webpage.fetch_url("https://example.org/"))["code"] == "render_required"


async def test_fetch_url_keeps_json_string_whitespace(monkeypatch):
    def respond(request):
        return httpx.Response(200, headers={"Content-Type": "application/json"}, text='{"text": "a  b"}')

    mock_web(monkeypatch, respond)
    assert (await webpage.fetch_url("https://example.org/"))["content"] == '{"text": "a  b"}'


@pytest.mark.parametrize("allowed", [True, False])
async def test_main_registers_fetch_url_as_a_plain_online_tool(monkeypatch, allowed):
    async def run_graph(**kwargs):
        assert ("fetch_url" in kwargs["tool_map"]) == allowed
        assert ("fetch_url" in {tool["function"]["name"] for tool in kwargs["tools"]}) == allowed
        for name in ("tavily_search", "search_agent"):
            assert (name in kwargs["tool_map"]) == allowed
            assert (name in {tool["function"]["name"] for tool in kwargs["tools"]}) == allowed
        assert "search_agent" in kwargs["delegating_tools"]
        assert "tavily_search" not in kwargs["delegating_tools"]
        assert "fetch_url" not in kwargs["delegating_tools"]
        return "ok"

    monkeypatch.setattr(main, "run_agent_graph", run_graph)
    assert await main.run_main_agent("read a page", allow_search=allowed) == "ok"
