"""Negotiated encoding for immutable, packaged dashboard and Favorites assets."""

from __future__ import annotations

import gzip
import re
from collections.abc import Mapping
from functools import lru_cache

from fastapi import Request
from fastapi.responses import Response
from starlette.datastructures import Headers

_QUALITY = re.compile(r"q\s*=\s*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)")


def _preferred_encoding(headers: Headers) -> str | None:
    preferences: dict[str, float] = {}
    for value in headers.getlist("accept-encoding"):
        for member in value.split(","):
            coding, *parameters = (part.strip().lower() for part in member.split(";"))
            if not coding:
                continue
            weight = _QUALITY.fullmatch(parameters[0]) if len(parameters) == 1 else None
            quality = float(weight[1]) if weight else (0.0 if parameters else 1.0)
            preferences[coding] = min(quality, preferences.get(coding, 1.0))

    gzip_quality = preferences.get("gzip", preferences.get("*", 0.0))
    identity = preferences.get("identity")
    if gzip_quality > 0 and (identity is None or gzip_quality >= identity):
        return "gzip"
    if identity == 0 or (identity is None and preferences.get("*") == 0):
        return None
    return "identity"


@lru_cache(maxsize=64)
def _gzip_stock_body(content: bytes) -> bytes:
    return gzip.compress(content, compresslevel=6, mtime=0)


def packaged_asset_response(
    request: Request,
    content: str | bytes,
    *,
    media_type: str,
    headers: Mapping[str, str],
) -> Response:
    """Encode successful packaged CSS and JavaScript after route admission."""
    coding = _preferred_encoding(request.headers)
    response_headers = dict(headers)
    status_code = 200
    if coding == "gzip":
        body = content.encode("utf-8") if isinstance(content, str) else content
        content = _gzip_stock_body(body)
        response_headers["Content-Encoding"] = "gzip"
    elif coding is None:
        status_code = 406
        content = b""
    response = Response(
        content=content,
        status_code=status_code,
        media_type=media_type,
        headers=response_headers,
    )
    response.headers.add_vary_header("Accept-Encoding")
    return response
