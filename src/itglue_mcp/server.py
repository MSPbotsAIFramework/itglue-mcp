# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""FastMCP server and HTTP app."""

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from ._arguments import EnvelopeFastMCP
from .config import Settings
from .credentials import CredentialMiddleware
from .tools import (
    attachments,
    configurations,
    contacts,
    documents,
    explicit,
    flexible_assets,
    locations,
    organizations,
    passwords,
    user_metrics,
    users,
    visible,
)

INSTRUCTIONS = (
    "IT Glue is the IT documentation platform MSPs use to record everything about their clients: "
    "organizations (clients), configurations (devices and assets), locations (sites), passwords, "
    "documents and flexible assets (custom record types such as Active Directory or Wireless). "
    "Almost everything belongs to an organization, so start with search_organizations to get the "
    "organization ID. Typical flows: devices -> search_configurations; client address or phone -> "
    "search_locations; credentials -> search_passwords (metadata, never secrets); knowledge articles -> "
    "search_documents then get_document; custom records -> list_flexible_asset_types then "
    "search_flexible_assets, then get/create/update_flexible_asset to read or change one; call "
    "get_flexible_asset_type first to learn a type's field names before creating or updating one. "
    "To edit a document body: list_document_sections, then "
    "create/update/delete_document_section, then publish_document. Prefer archive over delete. "
    "Ask the user before archiving, unarchiving or deleting anything."
)


def create_mcp(settings: Settings, check_grant=None) -> FastMCP:
    mcp = EnvelopeFastMCP(
        name="itglue-mcp",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        # The gateway forwards requests with its own Host header; DNS-rebinding
        # protection would reject them with 421.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    for module in (
        organizations,
        configurations,
        locations,
        passwords,
        documents,
        attachments,
        flexible_assets,
        user_metrics,
        users,
        contacts,
        visible,
    ):
        module.register(mcp, settings)

    from .api import GeneratedOpsClient
    from .credentials import current
    from .tools import generated

    def client_factory():
        creds = current()
        return GeneratedOpsClient(creds, settings) if creds is not None else None

    # Spec-generated tools and the one that returns stored secrets ship switched off: listed and run only for
    # requests that ask for them (tools/explicit.py).
    generated.register(mcp, client_factory, check_grant=check_grant, existing={t.name for t in mcp._tool_manager.list_tools()})
    explicit.install(mcp, ["get_password"])
    return mcp


def create_app(settings: Settings) -> Starlette:
    mcp = create_mcp(settings, check_grant=explicit.opened)
    mcp_app = mcp.streamable_http_app()

    async def health(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    # Mount() does not run a sub-app's lifespan; without forwarding it the
    # session manager never starts and /mcp fails while /health still passes.
    return Starlette(
        routes=[Route("/health", health), Mount("/", app=CredentialMiddleware(mcp_app))],
        lifespan=lambda app: mcp_app.router.lifespan_context(app),
    )
