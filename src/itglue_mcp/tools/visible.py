# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Organization-bound JSON:API detail projections."""

from typing import Annotated

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .. import _json, api
from ..config import Settings
from ._common import READ, PageNumber, PageSize, ToolInputError, locate, run

RecordId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,18}$", description="Numeric ID, as decimal text.")]


async def _visible(
    client: api.ITGlueClient,
    org: str,
    key: str,
    resource: str,
    direct: bool,
    page_size: int | None,
    page_number: int | None,
) -> dict:
    size, number, params, start = locate(page_size, page_number, None)
    root = f"/organizations/{org}/relationships/{resource}"
    if resource == "contacts":
        params["filter[organization_id]"] = org
        collection = "/contacts"
    else:
        collection = root
    payload = await client.get(collection, params)
    original = api.page(payload, number, size, start=start)
    if len(_json.compact(original)) > _json.MAX_CHARS:
        raise ToolInputError("Reduce page_size to read a complete page.")

    def matches(row):
        if not isinstance(row, dict) or row.get("type") != resource.replace("_", "-"):
            return False
        attrs = row.get("attributes")
        return (
            str(row.get("id")) == key
            and isinstance(attrs, dict)
            and "id" not in attrs
            and "organization_id" not in attrs
            and str(attrs.get("organization-id")) == org
        )

    for row in payload.get("data", []):
        if not matches(row):
            continue
        path = f"{collection if direct else root}/{key}"
        detail = (await client.get(path) or {}).get("data")
        if not matches(detail):
            break
        src, dst = row["attributes"], detail["attributes"]
        result = {"id": key, "organization_id": org}
        for field in ("name", "first-name", "last-name", "city", "title"):
            if type(dst.get(field)) is str and dst[field] == src.get(field):
                result[field.replace("-", "_")] = dst[field]
        return result
    raise ToolInputError("Record unavailable on this organization page.")


def register(mcp: FastMCP, settings: Settings) -> None:

    @mcp.tool(
        name="itglue_get_contact",
        description="Read a contact summary from the visible organization-filtered contact page.",
        annotations=READ,
        structured_output=False,
        meta={"category": "contacts", "tags": ["summary"], "requiresExplicitGrant": False},
    )
    async def itglue_get_contact(
        organization_id: RecordId, id: RecordId, page_size: PageSize = None, page_number: PageNumber = None
    ) -> str:
        async def handler(client: api.ITGlueClient):
            return await _visible(client, organization_id, id, "contacts", True, page_size, page_number)

        return await run(settings, handler)

    @mcp.tool(
        name="itglue_get_organization_contact",
        description="Verify a visible contact through its organization relationship.",
        annotations=READ,
        structured_output=False,
        meta={"category": "contacts", "tags": ["summary"], "requiresExplicitGrant": False},
    )
    async def itglue_get_organization_contact(
        organization_id: RecordId, id: RecordId, page_size: PageSize = None, page_number: PageNumber = None
    ) -> str:
        async def handler(client: api.ITGlueClient):
            return await _visible(client, organization_id, id, "contacts", False, page_size, page_number)

        return await run(settings, handler)

    @mcp.tool(
        name="itglue_get_organization_location",
        description="Read a location summary from the visible organization page.",
        annotations=READ,
        structured_output=False,
        meta={"category": "locations", "tags": ["summary"], "requiresExplicitGrant": False},
    )
    async def itglue_get_organization_location(
        organization_id: RecordId, id: RecordId, page_size: PageSize = None, page_number: PageNumber = None
    ) -> str:
        async def handler(client: api.ITGlueClient):
            return await _visible(client, organization_id, id, "locations", False, page_size, page_number)

        return await run(settings, handler)

    @mcp.tool(
        name="itglue_get_document_folder",
        description="Verify a visible document folder and return its name without any document content.",
        annotations=READ,
        structured_output=False,
        meta={"category": "document_folders", "tags": ["summary"], "requiresExplicitGrant": False},
    )
    async def itglue_get_document_folder(
        organization_id: RecordId, id: RecordId, page_size: PageSize = None, page_number: PageNumber = None
    ) -> str:
        async def handler(client: api.ITGlueClient):
            return await _visible(client, organization_id, id, "document_folders", False, page_size, page_number)

        return await run(settings, handler)
