"""HTTP client for the NBS IPS QR Generator / Validator API."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

import httpx2

DEFAULT_BASE_URL = "https://nbs.rs/QRcode/api/qr/v1"


@dataclass(frozen=True)
class Settings:
    base_url: str = DEFAULT_BASE_URL
    timeout: float = 20.0

    @classmethod
    def from_env(cls) -> "Settings":
        base_url = os.getenv("NBS_IPS_API_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        timeout_raw = os.getenv("NBS_IPS_TIMEOUT", "20")
        try:
            timeout = float(timeout_raw)
        except ValueError as exc:
            raise ValueError("NBS_IPS_TIMEOUT must be a number.") from exc
        if timeout <= 0:
            raise ValueError("NBS_IPS_TIMEOUT must be greater than zero.")
        return cls(base_url=base_url, timeout=timeout)


class NbsError(Exception):
    """Raised when the NBS API cannot be reached or returns an error object."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.payload = payload


class NbsClient:
    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 20.0,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport

    @classmethod
    def from_env(cls) -> "NbsClient":
        settings = Settings.from_env()
        return cls(base_url=settings.base_url, timeout=settings.timeout)

    def _url(self, method: str, size: int | None = None) -> str:
        suffix = f"/{size}" if size is not None else ""
        return f"{self.base_url}/{method}{suffix}"

    async def _post(
        self,
        method: str,
        *,
        size: int | None = None,
        lang: str | None = None,
        **kwargs: Any,
    ) -> httpx2.Response:
        params = {"lang": lang} if lang else None
        try:
            async with httpx2.AsyncClient(
                timeout=self.timeout,
                transport=self._transport,
                follow_redirects=True,
            ) as client:
                response = await client.post(
                    self._url(method, size),
                    params=params,
                    **kwargs,
                )
        except httpx2.HTTPError as exc:
            raise NbsError(f"Could not reach the NBS API: {exc}") from exc

        if response.status_code >= 400:
            payload = _maybe_json(response)
            raise NbsError(
                f"NBS API returned HTTP {response.status_code}.",
                status_code=response.status_code,
                payload=payload,
            )
        return response

    async def validate(self, text: str, *, lang: str | None = "en") -> dict[str, Any]:
        response = await self._post(
            "validate",
            lang=lang,
            content=text.encode("utf-8"),
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )
        return _json_object(response)

    async def generate(
        self,
        text: str,
        *,
        size: int | None = None,
        lang: str | None = "en",
    ) -> dict[str, Any]:
        response = await self._post(
            "generate",
            size=size,
            lang=lang,
            content=text.encode("utf-8"),
            headers={"Content-Type": "text/plain; charset=utf-8"},
        )
        return _json_object(response)

    async def generate_image(
        self,
        fields: dict[str, str],
        *,
        size: int | None = None,
        lang: str | None = "en",
    ) -> tuple[bytes, str]:
        response = await self._post(
            "gen",
            size=size,
            lang=lang,
            json=fields,
            headers={"Content-Type": "application/json; charset=utf-8"},
        )
        content_type = response.headers.get("content-type", "").split(";")[0].strip()
        if content_type.startswith("image/"):
            return response.content, content_type.lower()

        payload = _maybe_json(response)
        if isinstance(payload, dict):
            status = payload.get("s", {})
            if isinstance(status, dict) and status.get("code") not in (None, 0):
                raise NbsError(
                    f"NBS API rejected the QR data: {status.get('desc', 'validation failed')}",
                    status_code=response.status_code,
                    payload=payload,
                )
        raise NbsError(
            "NBS API did not return an image.",
            status_code=response.status_code,
            payload=payload,
        )

    async def upload(
        self,
        image_bytes: bytes,
        *,
        filename: str,
        mime_type: str,
        lang: str | None = "en",
    ) -> dict[str, Any]:
        response = await self._post(
            "upload",
            lang=lang,
            files={"file": (filename, image_bytes, mime_type)},
        )
        return _json_object(response)


def _maybe_json(response: httpx2.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _json_object(response: httpx2.Response) -> dict[str, Any]:
    payload = _maybe_json(response)
    if not isinstance(payload, dict):
        raise NbsError(
            "NBS API returned a non-JSON response.",
            status_code=response.status_code,
            payload=payload,
        )
    return payload
