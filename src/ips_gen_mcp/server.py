"""MCP server exposing the NBS IPS QR Generator / Validator API."""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
from pathlib import PurePath
from typing import Annotated, Any, Literal

from mcp import types
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.utilities.types import Image
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from .client import NbsClient, NbsError
from .validation import (
    BuildResult,
    build_ips_qr,
)

Lang = Literal["en", "sr_RS", "sr_RS_Latn"]

_client: NbsClient | None = None


def get_client() -> NbsClient:
    global _client
    if _client is None:
        _client = NbsClient.from_env()
    return _client


mcp = MCPServer(
    name="ips-gen-mcp",
    title="NBS IPS QR Generator / Validator",
    version="0.1.1",
    instructions=(
        "Create and validate Serbian NBS IPS QR codes for preparing a payment "
        "order. Scanning an NBS IPS QR code only pre-fills the payment order; "
        "the payer may change the data, including the amount. This is NOT an "
        "IPS QR code for instant payments at a point of sale; merchants need an "
        "acquiring bank for those. "
        "For creation, collect the payee account (tag R), payee name/address "
        "(tag N), amount with RSD currency (tag I, e.g. RSD3596,13), and "
        "three-digit payment code (tag SF). If the payment code is omitted, the "
        "server defaults it to 289 and reports that in defaults_used. "
        "Payer (P), purpose (S), and "
        "reference number (RO) are optional. NBS recommends omitting payer when "
        "the reference identifies the obligation; the bank may change or ignore "
        "payer data. Never emit an empty P tag. "
        "NBS performs detailed format validation. Locally the server only checks "
        "that required inputs are present and that values do not contain '|'. "
        "Missing required data returns an actionable error listing the fields. "
        "The generated QR is returned as MCP image content. Some clients render "
        "it inline; Open WebUI displays it in the tool-call block. Use an image "
        "reference only when the client gives you a renderable one. Never invent "
        "an image URL or emit a placeholder. Then give a short list of the "
        "payment details (account, payee, amount, payment code). "
        "Do not include the NBS validation status, code, service messages, or "
        "JSON in the final response unless the user asks for them. "
        "Format the amount for display with thousands separators and two "
        "decimals in the response language, e.g. RSD 3,596.13 in English or "
        "3.596,13 RSD in Serbian. "
        "If defaults_used is non-empty, mention the defaulted field and value "
        "in the response, e.g. that payment code 289 was used by default. "
        "Do not print the raw K:PR|... payload or a code block unless the user "
        "explicitly asks for it. "
        "Reply in the user's language. For NBS validation messages, set lang "
        "to match the prompt: en for English, sr_RS_Latn for Serbian written in "
        "Latin, and sr_RS for Serbian written in Cyrillic. If NBS errors arrive "
        "in another language, explain them in the user's language. "
        "Use validate_ips_qr for raw QR text and validate_ips_qr_image for a "
        "PNG/JPEG image supplied as base64."
    ),
)


def _tool_error(
    *,
    error: str,
    message: str,
    build: BuildResult | None = None,
    details: Any = None,
    hint: str | None = None,
) -> ToolError:
    payload: dict[str, Any] = {"error": error, "message": message}
    if build is not None:
        missing = [issue.as_dict() for issue in build.issues if issue.code == "missing"]
        invalid = [issue.as_dict() for issue in build.issues if issue.code != "missing"]
        if missing:
            payload["missing_fields"] = missing
        if invalid:
            payload["invalid_fields"] = invalid
    if details is not None:
        payload["details"] = details
    if hint:
        payload["hint"] = hint
    return ToolError(json.dumps(payload, ensure_ascii=False, indent=2))


def _prepare_qr(
    *,
    account: str | None,
    payee: str | None,
    amount: str | None,
    payment_code: str | None,
    payer: str | None,
    purpose: str | None,
    reference: str | None,
) -> BuildResult:
    build = build_ips_qr(
        account=account,
        payee=payee,
        amount=amount,
        payment_code=payment_code,
        payer=payer,
        purpose=purpose,
        reference=reference,
    )
    if build.issues:
        missing = [issue for issue in build.issues if issue.code == "missing"]
        invalid = [issue for issue in build.issues if issue.code != "missing"]
        if missing and not invalid:
            message = (
                "Required payment details are missing. Ask the user for the "
                "missing fields and call the tool again."
            )
            error = "missing_required_fields"
        else:
            message = (
                "A value contains '|', which would corrupt the NBS IPS QR tag "
                "structure. Correct the field and try again."
            )
            error = "invalid_fields"
        raise _tool_error(error=error, message=message, build=build)
    return build


def _api_error(exc: NbsError) -> ToolError:
    return _tool_error(
        error="nbs_api_error",
        message=exc.message,
        details=exc.payload,
        hint="Check the NBS API availability and the supplied QR data, then retry.",
    )


def _normalize_response(payload: dict[str, Any]) -> dict[str, Any]:
    status = payload.get("s")
    ok = isinstance(status, dict) and status.get("code") == 0
    result: dict[str, Any] = {
        "ok": ok,
        "status": status,
        "text": payload.get("t"),
        "fields": payload.get("n"),
        "errors": payload.get("e", []),
    }
    if not ok:
        result["hint"] = (
            "The NBS service rejected the QR data. Show its errors to the user, "
            "correct the fields, and retry."
        )
    return result


def _text_content(payload: dict[str, Any]) -> types.TextContent:
    return types.TextContent(
        type="text",
        text=json.dumps(payload, ensure_ascii=False, indent=2),
    )


AccountArg = Annotated[
    str | None,
    Field(
        description=(
            "Payee account number, tag R. Required. NBS expects 18 digits "
            "without dashes (e.g. 845000000040484987); NBS validates the format."
        )
    ),
]
PayeeArg = Annotated[
    str | None,
    Field(
        description=(
            "Payee name and optional address, tag N. Required. Use newlines "
            "for multiple lines; NBS validates the format and length."
        )
    ),
]
AmountArg = Annotated[
    str | None,
    Field(
        description=(
            "Amount with currency, tag I. Required. NBS expects RSD with a "
            "decimal comma, e.g. RSD3596,13 or RSD1025,."
        )
    ),
]
PaymentCodeArg = Annotated[
    str | None,
    Field(
        description=(
            "Payment code, tag SF. Optional; defaults to 289 when omitted, and "
            "the result then reports it in defaults_used. NBS expects three "
            "digits, e.g. 189 or 289."
        )
    ),
]
PayerArg = Annotated[
    str | None,
    Field(
        description=(
            "Optional payer name and address, tag P. NBS recommends omitting "
            "it when the reference number identifies the obligation. Banks may "
            "change or ignore payer data. When absent, tag P is omitted "
            "entirely (never |P:|)."
        )
    ),
]
PurposeArg = Annotated[
    str | None,
    Field(
        description=(
            "Optional payment purpose, tag S. NBS expects a single line up to "
            "35 characters."
        )
    ),
]
ReferenceArg = Annotated[
    str | None,
    Field(
        description=(
            "Optional reference number, tag RO. NBS expects up to 25 "
            "characters using digits and dashes."
        )
    ),
]
LangArg = Annotated[
    Lang,
    Field(
        description=(
            "Language of returned NBS validation errors. Match the user's "
            "language: en, sr_RS_Latn (Serbian Latin), or sr_RS (Serbian "
            "Cyrillic). Default: en."
        )
    ),
]
SizeArg = Annotated[
    int | None,
    Field(
        gt=0,
        le=10000,
        description="Optional QR image size in pixels, used as /{size}.",
    ),
]


@mcp.tool()
def build_ips_qr_text(
    account: AccountArg = None,
    payee: PayeeArg = None,
    amount: AmountArg = None,
    payment_code: PaymentCodeArg = None,
    payer: PayerArg = None,
    purpose: PurposeArg = None,
    reference: ReferenceArg = None,
) -> dict[str, Any]:
    """Build the text form of an NBS IPS QR code.

    This does not call the NBS API and is not a format validator. It only
    checks that required inputs are present and that values do not contain '|'.
    If payment_code is omitted, 289 is used and reported in defaults_used.
    The exact K:PR|V:01|... payload is returned. Call create_ips_qr for NBS
    format validation and QR generation.
    """

    build = _prepare_qr(
        account=account,
        payee=payee,
        amount=amount,
        payment_code=payment_code,
        payer=payer,
        purpose=purpose,
        reference=reference,
    )
    return {
        "ok": True,
        "text": build.text,
        "fields": build.fields,
        "defaults_used": build.defaults_used,
    }


@mcp.tool()
async def create_ips_qr(
    account: AccountArg = None,
    payee: PayeeArg = None,
    amount: AmountArg = None,
    payment_code: PaymentCodeArg = None,
    payer: PayerArg = None,
    purpose: PurposeArg = None,
    reference: ReferenceArg = None,
    size: SizeArg = None,
    lang: LangArg = "en",
) -> list[types.ContentBlock]:
    """Create an NBS IPS QR code and return validation details plus the image.

    Calls the NBS /generate endpoint, which performs the authoritative format
    validation. On success the result includes the canonical text, parsed
    fields, and a PNG image. If NBS rejects the data, its validation errors are
    returned. Missing required details produce a tool error.
    If payment_code is omitted, 289 is used and reported in defaults_used.

    This creates an NBS IPS QR code for payment-order preparation, not an IPS QR
    code for instant payment at a point of sale. The payer may change the
    pre-filled payment order in the banking app. The QR is returned as MCP image
    content. If the client gives you no renderable image reference (for example,
    Open WebUI shows it in the tool-call block), do not invent a URL or emit a
    placeholder; just provide concise payment details. Do not include the
    validation status/code or service JSON in the response, and format the
    amount with thousands separators and two decimals in the response language.
    If defaults_used is non-empty, mention the defaulted field and value.
    Omit the raw payload and code block unless the user asks for them.
    """

    build = _prepare_qr(
        account=account,
        payee=payee,
        amount=amount,
        payment_code=payment_code,
        payer=payer,
        purpose=purpose,
        reference=reference,
    )
    try:
        payload = await get_client().generate(build.text, size=size, lang=lang)
    except NbsError as exc:
        raise _api_error(exc) from exc

    result = _normalize_response(payload)
    result["defaults_used"] = build.defaults_used
    content: list[types.ContentBlock] = []
    image_b64 = payload.get("i")
    if result["ok"] and image_b64:
        try:
            image_bytes = base64.b64decode(
                "".join(str(image_b64).split()), validate=True
            )
        except (binascii.Error, ValueError):
            result.setdefault("warnings", []).append(
                "NBS returned an image that was not valid base64."
            )
        else:
            result["image"] = {
                "mime_type": "image/png",
                "bytes": len(image_bytes),
                "returned_as": "MCP image content",
            }
            content.append(Image(data=image_bytes, format="png").to_image_content())
    content.append(_text_content(result))
    return content


@mcp.tool()
async def validate_ips_qr(
    qr_text: Annotated[
        str | None,
        Field(
            description=(
                "Raw NBS IPS QR text in TAG:value|TAG:value form, e.g. "
                "K:PR|V:01|C:1|R:...|N:...|I:...|SF:..."
            )
        ),
    ] = None,
    lang: LangArg = "en",
) -> dict[str, Any]:
    """Validate raw NBS IPS QR text using the NBS /validate endpoint.

    The remote service performs the authoritative validation, including
    point-of-sale PT/EK codes. The result contains the parsed fields and any
    detailed error messages. This does not generate point-of-sale codes.
    """

    if qr_text is None or not qr_text.strip():
        payload = {
            "error": "missing_required_fields",
            "message": "Required QR text is missing.",
            "missing_fields": [
                {
                    "field": "qr_text",
                    "tag": "",
                    "code": "missing",
                    "message": "Required raw NBS IPS QR text.",
                }
            ],
            "hint": "Provide the raw QR text in TAG:value|TAG:value form.",
        }
        raise ToolError(json.dumps(payload, ensure_ascii=False, indent=2))

    assert qr_text is not None
    try:
        payload = await get_client().validate(qr_text, lang=lang)
    except NbsError as exc:
        raise _api_error(exc) from exc
    return _normalize_response(payload)


@mcp.tool()
async def validate_ips_qr_image(
    image_base64: Annotated[
        str | None,
        Field(
            description=(
                "PNG or JPEG QR image encoded as base64. A data:image/... "
                "prefix is accepted and stripped."
            )
        ),
    ] = None,
    filename: Annotated[
        str | None,
        Field(description="Optional upload filename, e.g. invoice-qr.png."),
    ] = None,
    lang: LangArg = "en",
) -> dict[str, Any]:
    """Validate a QR code from a PNG/JPEG image using NBS /upload.

    Provide the image as base64 because the server may run remotely in a
    container. The remote service extracts the QR text and validates it.
    """

    if image_base64 is None or not image_base64.strip():
        payload = {
            "error": "missing_required_fields",
            "message": "Required image data is missing.",
            "missing_fields": [
                {
                    "field": "image_base64",
                    "tag": "",
                    "code": "missing",
                    "message": "Required base64 PNG or JPEG image.",
                }
            ],
            "hint": "Provide the QR image as base64.",
        }
        raise ToolError(json.dumps(payload, ensure_ascii=False, indent=2))

    encoded = image_base64.strip()
    if encoded.startswith("data:"):
        marker = ";base64,"
        if marker not in encoded:
            raise _tool_error(
                error="invalid_image",
                message="Data URL must contain ';base64,'.",
            )
        encoded = encoded.split(marker, 1)[1]
    encoded = "".join(encoded.split())
    try:
        image_bytes = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise _tool_error(
            error="invalid_image",
            message="image_base64 is not valid base64.",
            details=str(exc),
        ) from exc

    if image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        mime_type, extension = "image/png", "png"
    elif image_bytes.startswith(b"\xff\xd8\xff"):
        mime_type, extension = "image/jpeg", "jpg"
    else:
        raise _tool_error(
            error="invalid_image",
            message="Only PNG and JPEG images are supported.",
        )

    upload_name = (
        PurePath(filename.strip()).name
        if filename and filename.strip()
        else f"qr.{extension}"
    )
    try:
        payload = await get_client().upload(
            image_bytes,
            filename=upload_name,
            mime_type=mime_type,
            lang=lang,
        )
    except NbsError as exc:
        raise _api_error(exc) from exc
    return _normalize_response(payload)


@mcp.custom_route("/health", methods=["GET"])
async def health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok"})


def _csv_env(name: str) -> list[str] | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    return [entry.strip() for entry in raw.split(",") if entry.strip()]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="MCP server for NBS IPS QR generation and validation."
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default=os.getenv("MCP_TRANSPORT", "stdio"),
        help="Transport to use (default: MCP_TRANSPORT or stdio).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("MCP_HOST", "127.0.0.1"),
        help="HTTP bind address (streamable-http only).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("MCP_PORT", "8000")),
        help="HTTP port (streamable-http only).",
    )
    parser.add_argument(
        "--path",
        default=os.getenv("MCP_PATH", "/mcp"),
        help="Streamable HTTP endpoint path.",
    )
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
        return

    http_kwargs: dict[str, Any] = {
        "host": args.host,
        "port": args.port,
        "streamable_http_path": args.path,
    }
    allowed_hosts = _csv_env("MCP_ALLOWED_HOSTS")
    if allowed_hosts:
        allowed_origins = _csv_env("MCP_ALLOWED_ORIGINS") or []
        http_kwargs["transport_security"] = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )
    mcp.run(transport="streamable-http", **http_kwargs)


if __name__ == "__main__":
    main()
