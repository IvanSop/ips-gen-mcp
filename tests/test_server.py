import asyncio
import base64
import json

import httpx2
import pytest

import ips_gen_mcp.server as server_module
from ips_gen_mcp.client import NbsClient
from mcp.server.mcpserver.exceptions import ToolError


def run(coro):
    return asyncio.run(coro)


def set_client(handler):
    server_module._client = NbsClient(
        base_url="https://example.test/qr/v1",
        transport=httpx2.MockTransport(handler),
    )


@pytest.fixture(autouse=True)
def reset_client():
    old = server_module._client
    yield
    server_module._client = old


def test_missing_fields_produce_actionable_tool_error():
    with pytest.raises(ToolError) as exc:
        server_module.build_ips_qr_text(
            account="845000000040484987",
            payee="JP EPS",
            payment_code="189",
        )
    payload = json.loads(str(exc.value))
    assert payload["error"] == "missing_required_fields"
    assert [item["field"] for item in payload["missing_fields"]] == [
        "amount"
    ]
    assert payload["missing_fields"][0]["tag"] == "I"


def test_create_qr_returns_text_and_image():
    png = b"\x89PNG\r\n\x1a\nfake"

    async def handler(request):
        assert request.url.path == "/qr/v1/generate"
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR|V:01|C:1",
                "n": {"K": "PR"},
                "i": base64.b64encode(png).decode(),
            },
        )

    set_client(handler)
    content = run(
        server_module.create_ips_qr(
            account="845000000040484987",
            payee="JP EPS",
            amount="RSD10,00",
            payment_code="189",
        )
    )
    assert content[0].type == "image"
    assert content[0].mime_type == "image/png"
    assert base64.b64decode(content[0].data) == png
    text = json.loads(content[1].text)
    assert text["ok"] is True
    assert text["fields"] == {"K": "PR"}


def test_create_qr_returns_nbs_validation_errors_without_image():
    async def handler(request):
        assert request.content == (
            b"K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|"
            b"I:RSD10.00|SF:189"
        )
        return httpx2.Response(
            200,
            json={
                "s": {"code": 608, "desc": "Invalid field format."},
                "t": "K:PR|V:01",
                "e": ["Amount is invalid."],
            },
        )

    set_client(handler)
    content = run(
        server_module.create_ips_qr(
            account="845000000040484987",
            payee="JP EPS",
            amount="RSD10.00",
            payment_code="189",
        )
    )
    assert len(content) == 1
    payload = json.loads(content[0].text)
    assert payload["ok"] is False
    assert payload["errors"] == ["Amount is invalid."]
    assert payload["defaults_used"] == {}


def test_create_qr_uses_default_payment_code_and_reports_it():
    async def handler(request):
        assert request.content == (
            b"K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|"
            b"I:RSD10,00|SF:289"
        )
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD10,00|SF:289",
                "n": {"K": "PR", "SF": "289"},
            },
        )

    set_client(handler)
    content = run(
        server_module.create_ips_qr(
            account="845000000040484987",
            payee="JP EPS",
            amount="RSD10,00",
        )
    )
    payload = json.loads(content[0].text)
    assert payload["ok"] is True
    assert payload["defaults_used"] == {"payment_code": "289"}


def test_validate_raw_text_calls_nbs():
    async def handler(request):
        assert request.url.path == "/qr/v1/validate"
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD10,00|SF:189",
                "n": {"K": "PR"},
            },
        )

    set_client(handler)
    result = run(
        server_module.validate_ips_qr(
            "K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD10,00|SF:189"
        )
    )
    assert result["ok"] is True


def test_validate_raw_text_is_sent_to_nbs_without_structural_precheck():
    async def handler(request):
        assert request.content == (
            b"K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|"
            b"I:RSD10,00|SF:189|"
        )
        return httpx2.Response(
            200,
            json={
                "s": {"code": 620, "desc": "String cannot end with | character."},
                "t": "K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD10,00|SF:189|",
                "e": ["Text cannot end with | character."],
            },
        )

    set_client(handler)
    result = run(
        server_module.validate_ips_qr(
            "K:PR|V:01|C:1|R:845000000040484987|N:JP EPS|I:RSD10,00|SF:189|"
        )
    )
    assert result["ok"] is False
    assert result["errors"] == ["Text cannot end with | character."]


def test_validate_empty_qr_text_fails_before_network():
    async def handler(request):
        raise AssertionError("NBS must not be called for empty QR text")

    set_client(handler)
    with pytest.raises(ToolError) as exc:
        run(server_module.validate_ips_qr("  "))
    payload = json.loads(str(exc.value))
    assert payload["error"] == "missing_required_fields"


def test_tool_list_no_longer_exposes_gen_tool():
    tools = run(server_module.mcp.list_tools())
    names = {tool.name for tool in tools}
    assert names == {
        "build_ips_qr_text",
        "create_ips_qr",
        "validate_ips_qr",
        "validate_ips_qr_image",
    }


def test_validate_image_rejects_missing_data():
    with pytest.raises(ToolError) as exc:
        run(server_module.validate_ips_qr_image())
    payload = json.loads(str(exc.value))
    assert payload["error"] == "missing_required_fields"


def test_validate_image_rejects_non_image_bytes():
    with pytest.raises(ToolError) as exc:
        run(
            server_module.validate_ips_qr_image(
                base64.b64encode(b"not an image").decode()
            )
        )
    payload = json.loads(str(exc.value))
    assert payload["error"] == "invalid_image"


def test_validate_image_uploads_png():
    png = b"\x89PNG\r\n\x1a\nfake"

    async def handler(request):
        assert request.url.path == "/qr/v1/upload"
        return httpx2.Response(
            200,
            json={
                "s": {"code": 0, "desc": "Ok."},
                "t": "K:PR",
                "n": {"K": "PR"},
            },
        )

    set_client(handler)
    result = run(
        server_module.validate_ips_qr_image(
            "data:image/png;base64," + base64.b64encode(png).decode()
        )
    )
    assert result["ok"] is True
