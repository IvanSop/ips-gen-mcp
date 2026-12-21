import asyncio
import json

import httpx2
import pytest

from ips_gen_mcp.client import NbsClient, NbsError


def run(coro):
    return asyncio.run(coro)


def test_validate_posts_text_and_language():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.method == "POST"
        assert str(request.url) == (
            "https://example.test/qr/v1/validate?lang=en"
        )
        assert request.content == b"K:PR|V:01"
        assert request.headers["content-type"].startswith("text/plain")
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR|V:01",
                "n": {"K": "PR", "V": "01"},
            },
        )

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    result = run(client.validate("K:PR|V:01", lang="en"))
    assert result["s"]["code"] == 0


def test_generate_uses_size_path_and_returns_error_object():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/qr/v1/generate/300"
        assert request.url.params["lang"] == "sr_RS"
        return httpx2.Response(
            200,
            json={
                "s": {"code": 620, "desc": "Bad input"},
                "e": ["Text cannot end with | character."],
            },
        )

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    result = run(client.generate("K:PR|", size=300, lang="sr_RS"))
    assert result["s"]["code"] == 620
    assert result["e"]


def test_generate_image_returns_binary_png():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/qr/v1/gen/500"
        body = json.loads(request.content)
        assert body["K"] == "PR"
        return httpx2.Response(
            200,
            content=b"\x89PNG\r\n\x1a\nfake",
            headers={"Content-Type": "image/png"},
        )

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    image, mime = run(
        client.generate_image(
            {"K": "PR", "V": "01", "C": "1"}, size=500
        )
    )
    assert image.startswith(b"\x89PNG")
    assert mime == "image/png"


def test_generate_image_json_error_raises():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "s": {"code": 500, "desc": "Validation failed."},
                "e": ["Invalid account."],
            },
        )

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    with pytest.raises(NbsError) as exc:
        run(client.generate_image({"K": "PR"}))
    assert exc.value.payload["s"]["code"] == 500


def test_upload_sends_multipart_file():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/qr/v1/upload"
        assert request.headers["content-type"].startswith("multipart/form-data")
        assert b'name="file"' in request.content
        assert b"filename=\"qr.png\"" in request.content
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR",
                "n": {"K": "PR"},
            },
        )

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    result = run(
        client.upload(
            b"\x89PNG\r\n\x1a\nfake",
            filename="qr.png",
            mime_type="image/png",
        )
    )
    assert result["s"]["code"] == 0


def test_http_error_includes_payload():
    async def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(503, json={"s": {"code": "down"}})

    client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )
    with pytest.raises(NbsError) as exc:
        run(client.validate("K:PR|V:01"))
    assert exc.value.status_code == 503
    assert exc.value.payload == {"s": {"code": "down"}}
