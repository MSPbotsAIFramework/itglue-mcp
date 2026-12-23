# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Thin async client for the IT Glue REST API (JSON:API).

Reference: IT Glue developer documentation (https://api.itglue.com/developer/).
- Auth header ``x-api-key``; ``Content-Type: application/vnd.api+json`` on requests with a body.
- Paging via ``page[size]`` / ``page[number]``; filters via ``filter[...]``; sorting via ``sort``.
- Rate limit: 3000 requests per 5 minutes, 429 when exceeded.
"""

import asyncio
import email.utils
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

from .config import Settings
from .credentials import Credentials

JSONAPI = "application/vnd.api+json"
RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_BACKOFF = 20.0


@dataclass
class ApiError(Exception):
    code: str
    message: str
    retryable: bool = False
    status: int | None = None

    def __str__(self) -> str:
        return self.message


def unclear(why: str, status: int | None = None) -> ApiError:
    """A write was sent and its outcome is unknown: say so, and never invite a blind repeat."""
    return ApiError(
        "upstream_error",
        f"Result unknown: {why}. The change may already have been carried out. "
        "Check in IT Glue first; do not run it again before that.",
        False,
        status,
    )


def is_unclear(exc: ApiError) -> bool:
    """True when a write failed in a way that does not show whether it was carried out."""
    return exc.status is None or exc.status >= 500 or 300 <= exc.status < 400 or exc.status == 408


def require_id(payload: dict[str, Any] | None, what: str) -> dict[str, Any]:
    """The answer to a write that must return a record; an empty answer leaves the outcome unknown."""
    data = (payload or {}).get("data")
    if isinstance(data, list):
        data = data[0] if data else None
    if not isinstance(data, dict) or not data.get("id"):
        raise unclear(f"IT Glue answered {what} with an empty response")
    return payload  # type: ignore[return-value]


def step_failure(exc: Exception, step: str, finish: str) -> str:
    """Text for a follow-up step that failed after an earlier step had succeeded."""
    if isinstance(exc, ApiError) and exc.status == 429:
        state = "was not carried out (rate limit, 429); it can be sent again shortly"
    elif isinstance(exc, ApiError) and is_unclear(exc):
        state = "may or may not have been carried out; check in IT Glue first, do not repeat it blindly"
    else:
        detail = str(exc) or type(exc).__name__
        state = f"was refused: {detail}"
    return f"The earlier step succeeded, but {step} {state}. To finish: {finish}"


def _status_to_error(status: int, detail: str) -> ApiError:
    if status in (401, 403):
        return ApiError(
            "unauthorized",
            f"IT Glue rejected the API key ({status}). Check the key and its permissions. {detail}".strip(),
            False,
            status,
        )
    if status == 404:
        return ApiError("not_found", f"Not found in IT Glue. {detail}".strip(), False, status)
    if status in (400, 405, 409, 415, 422):
        return ApiError("invalid_argument", f"IT Glue refused the request ({status}). {detail}".strip(), False, status)
    if status == 423:
        return ApiError(
            "invalid_argument", f"Record is locked by an integration sync (423). {detail}".strip(), False, status
        )
    if status == 429:
        return ApiError("rate_limited", "IT Glue rate limit reached. Try again shortly.", True, status)
    return ApiError("upstream_error", f"IT Glue returned {status}. {detail}".strip(), status >= 500, status)


def _text_snippet(response: httpx.Response) -> str:
    """A short, tag-free piece of a non-JSON error body (a proxy or gateway page), so the reason is not lost."""
    try:
        text = response.text
    except Exception:  # undecodable body
        return ""
    text = re.sub(r"<(script|style)\b.*?</\1>", " ", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:200]


def _error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return _text_snippet(response)
    errors = body.get("errors") if isinstance(body, dict) else None
    if not isinstance(errors, list):
        return ""
    parts = []
    for err in errors[:3]:
        if isinstance(err, dict):
            text = err.get("detail") or err.get("title")
            if text:
                parts.append(str(text))
    return "; ".join(parts)[:500]


def _retry_after(response: httpx.Response, attempt: int) -> float:
    value = response.headers.get("retry-after")
    if value:
        try:
            return min(float(value), MAX_BACKOFF)
        except ValueError:
            parsed = email.utils.parsedate_to_datetime(value)
            if parsed is not None:
                return max(0.0, min(parsed.timestamp() - time.time(), MAX_BACKOFF))
    return min(2.0**attempt, MAX_BACKOFF)


class ITGlueClient:
    """One instance per tool call; wraps a single httpx client for that call."""

    def __init__(self, creds: Credentials, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self.write_sent = False  # True once a write got a success answer
        self._http = httpx.AsyncClient(
            base_url=creds.base_url,
            headers={"x-api-key": creds.api_key, "Accept": JSONAPI, "User-Agent": "mspbots-itglue-mcp/1.0"},
            timeout=httpx.Timeout(settings.read_timeout, connect=settings.connect_timeout),
            transport=transport,
            follow_redirects=False,
        )

    async def __aenter__(self) -> "ITGlueClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any = None,
        retry: bool = True,
        strict_write: bool = False,
    ) -> dict[str, Any] | None:
        deadline = time.monotonic() + self._settings.call_budget_seconds
        write = method.upper() not in ("GET", "HEAD")
        retry = retry and not write  # a write is sent once; resending could repeat it
        headers = {"Content-Type": JSONAPI} if body is not None else None
        clean = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        attempt = 0
        while True:
            try:
                response = await self._http.request(method, path, params=clean, json=body, headers=headers)
            except httpx.TimeoutException as exc:
                if retry and attempt < self._settings.max_retries and time.monotonic() + 1 < deadline:
                    attempt += 1
                    await asyncio.sleep(min(2.0**attempt, MAX_BACKOFF))
                    continue
                if write:
                    raise unclear("IT Glue did not respond in time") from exc
                raise ApiError("upstream_error", "IT Glue did not respond in time.", True) from exc
            except httpx.HTTPError as exc:
                if write and not isinstance(exc, httpx.ConnectError):
                    raise unclear(f"the connection failed ({type(exc).__name__})") from exc
                raise ApiError("upstream_error", f"Could not reach IT Glue: {type(exc).__name__}.", True) from exc

            if retry and response.status_code in RETRY_STATUSES and attempt < self._settings.max_retries:
                wait = _retry_after(response, attempt + 1)
                if time.monotonic() + wait < deadline:
                    attempt += 1
                    await asyncio.sleep(wait)
                    continue

            if write and response.status_code == 429:
                raise ApiError(
                    "rate_limited",
                    "Not carried out: IT Glue rate limit reached (429). Nothing was changed. "
                    "Wait a moment, then it can be sent again.",
                    True,
                    429,
                )
            if write and (response.status_code >= 500 or response.status_code == 408 or 300 <= response.status_code < 400):
                raise unclear(f"IT Glue returned {response.status_code}", response.status_code)
            if response.status_code >= 400:
                raise _status_to_error(response.status_code, _error_detail(response))
            if write:
                self.write_sent = True
            if write and response.status_code != 204 and not response.content:
                raise unclear(f"IT Glue answered {response.status_code} with an empty response")
            if response.status_code == 204 or not response.content:
                if write and method.upper() != "DELETE" and not strict_write:
                    raise unclear(f"IT Glue answered {response.status_code} with an empty response")
                return None
            try:
                parsed = response.json()
            except ValueError as exc:
                if write:
                    raise unclear("IT Glue answered with a response that is not JSON") from exc
                raise ApiError("upstream_error", "IT Glue returned a response that is not JSON.", True) from exc
            if write and not isinstance(parsed, dict):
                raise unclear("IT Glue answered with a response that is not a JSON object")
            if write and not strict_write and method.upper() != "DELETE":
                data = parsed.get("data")
                if isinstance(data, list):
                    data = data[0] if data else None
                if not isinstance(data, dict):
                    raise unclear("IT Glue answered without the changed record")
            return parsed

    async def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        return await self.request("GET", path, params=params)

    async def post(self, path: str, body: Any, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        return await self.request("POST", path, body=body, params=params)

    async def patch(self, path: str, body: Any = None, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        return await self.request("PATCH", path, body=body, params=params)

    async def delete(self, path: str, body: Any = None) -> dict[str, Any] | None:
        return await self.request("DELETE", path, body=body)


class GeneratedOpsError(Exception):
    """Error carrier for spec-generated tools (they read ``status_code``)."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class GeneratedOpsClient:
    """Adapter used by the spec-generated tools: one short-lived ITGlueClient per call; only GET is retried."""

    def __init__(self, creds: Credentials, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._creds, self._settings, self._transport = creds, settings, transport

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        strict_write: bool = False,
        **_: Any,
    ):
        if self._creds.header_error:
            raise GeneratedOpsError(400, self._creds.header_error)
        redact_vals = _body_secrets(json_body)
        try:
            async with ITGlueClient(self._creds, self._settings, self._transport) as client:
                return await client.request(
                    method, path, params=params, body=json_body, retry=method.upper() == "GET", strict_write=strict_write
                )
        except ApiError as exc:
            msg = exc.message
            for v in redact_vals:
                msg = msg.replace(v, "[redacted]")
            raise GeneratedOpsError(exc.status or 502, msg) from exc


_SECRET_KEY = re.compile(r"pass|secret|otp|token|key|pin|psk|credential", re.I)


def _body_secrets(body: Any, key: str = "") -> list[str]:
    """String values under secret-looking keys of a request body, to mask them if the vendor echoes them in an error."""
    if isinstance(body, dict):
        return [v for k, x in body.items() for v in _body_secrets(x, str(k))]
    if isinstance(body, list):
        return [v for x in body for v in _body_secrets(x, key)]
    if isinstance(body, str) and len(body) >= 4 and _SECRET_KEY.search(key):
        return [body]
    return []


# ---- JSON:API helpers -------------------------------------------------------


def flatten(resource: dict[str, Any] | None, drop: set[str] | None = None) -> dict[str, Any]:
    """``{"id", "type", "attributes": {...}}`` -> ``{"id": ..., <attributes with snake_case keys>}``."""
    if not resource:
        return {}
    out: dict[str, Any] = {"id": resource.get("id")}
    for key, value in (resource.get("attributes") or {}).items():
        name = key.replace("-", "_")
        if drop and name in drop:
            continue
        out[name] = value
    return out


def item(payload: dict[str, Any] | None, drop: set[str] | None = None) -> dict[str, Any]:
    data = (payload or {}).get("data")
    if isinstance(data, list):
        data = data[0] if data else None
    return flatten(data, drop)


def included(payload: dict[str, Any] | None, type_: str | None = None) -> list[dict[str, Any]]:
    """Flattened `included` sideload resources from a JSON:API response that used `?include=`."""
    rows = (payload or {}).get("included") or []
    if type_:
        rows = [r for r in rows if r.get("type") == type_]
    return [flatten(r) for r in rows]


def page(
    payload: dict[str, Any] | None,
    page_number: int,
    page_size: int,
    drop: set[str] | None = None,
    start: int | None = None,
) -> dict[str, Any]:
    payload = payload or {}
    rows = payload.get("data") or []
    first = (page_number - 1) * page_size
    skip = max((start if start is not None else first) - first, 0)
    items = [flatten(r, drop) for r in rows[skip:]]
    meta = payload.get("meta") or {}
    total = meta.get("total-count")
    total_pages = meta.get("total-pages")
    if meta.get("next-page") is not None:
        has_more = True
    elif total_pages is not None:
        has_more = page_number < int(total_pages)
    elif total is not None:
        has_more = page_number * page_size < int(total)
    else:
        has_more = len(rows) >= page_size
    result: dict[str, Any] = {
        "items": items,
        "count": len(items),
        "page_number": page_number,
        "page_size": page_size,
        "has_more": has_more,
    }
    if total is not None:
        result["total_count"] = total
    # offset / next_offset continue exactly, also after a page is cut to fit the size limit.
    result["offset"] = first + skip
    if has_more:
        result["next_offset"] = first + len(rows)
    result["_resume"] = {"key": "next_offset", "start": first + skip}
    return result


def keep_matching(result: dict[str, Any], match: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    """Filter a page locally; a cut result then continues after the last match it returned."""
    start = result["offset"]
    kept = [(i, item) for i, item in enumerate(result["items"]) if match(item)]
    result["items"] = [item for _, item in kept]
    result["count"] = len(kept)
    result["_resume"] = {"key": "next_offset", "positions": [start + i + 1 for i, _ in kept]}
    return result


def attributes(
    type_: str,
    values: dict[str, Any],
    resource_id: Any = None,
    relationships: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """Build a JSON:API request document, dropping unset values and dasherizing keys.

    ``relationships`` (optional) nests a compound-create document: each key is a relationship
    name, each value a list of ``{"type": ..., "attributes": {...}}`` items already shaped by the
    caller (this helper does not dasherize inside them, since a related resource's own attribute
    keys are the caller's responsibility). Omitted (``None``, the default) or empty, no
    ``relationships`` key is added at all -- today's output is unchanged byte-for-byte.
    """
    attrs = {k.replace("_", "-"): v for k, v in values.items() if v is not None}
    data: dict[str, Any] = {"type": type_, "attributes": attrs}
    if resource_id is not None:
        data["id"] = str(resource_id)
    if relationships:
        data["relationships"] = {key: {"data": items} for key, items in relationships.items()}
    return {"data": data}
