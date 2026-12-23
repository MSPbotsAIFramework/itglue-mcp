"""Withholding corner cases: page positions, secret-named fields, file bodies, bulk calls, descriptions, error snippets."""

import json

import httpx
import pytest

from itglue_mcp.tools import generated, generated_notes
from itglue_mcp.tools.generated_ops import OPS

from test_generated_all_classes import BY, args_for, make, run

BULK = [o for o in OPS if generated_notes._is_bulk(o)]


def serve(answer, name, **more):
    return run(make(lambda r: httpx.Response(200, json=answer)), name, args_for(BY[name], **more))


async def test_dropped_rows_take_links_and_page_positions_with_them():
    rows = [{"id": "1", "type": "user-metrics", "attributes": {"resource-type": "Password", "viewed": 3}}]
    answer = {"data": rows, "links": {"first": "/x?page[number]=1", "last": "/x?page[number]=9", "next": "/x?page[number]=2"},
              "meta": {"current-page": 1, "next-page": 2, "prev-page": None, "total-pages": 9, "total-count": 9, "note": "kept"}}
    text = json.loads(await serve(answer, "itglue_get_user_metrics"))
    assert "links" not in text and text.get("meta") == {"note": "kept"} and "data" not in text


async def test_a_list_without_dropped_rows_keeps_links_and_meta():
    answer = {"data": [{"id": "1", "type": "user-metrics", "attributes": {"viewed": 3}}], "links": {"next": "/x?page[number]=2"},
              "meta": {"next-page": 2, "total-pages": 3}}
    text = json.loads(await serve(answer, "itglue_get_user_metrics"))
    assert text["links"] and text["meta"]["total-pages"] == 3


async def test_traits_of_a_password_kind_field_are_hidden_by_the_field_definition():
    answer = {"data": {"id": "1", "type": "flexible-assets", "attributes": {"traits": {"admin-console": "HELD", "site": "ok"}}},
              "included": [{"id": "5", "type": "flexible-asset-fields",
                            "attributes": {"name": "Admin Console", "name-key": "admin-console", "kind": "Password", "default-value": "HELD2"}},
                           {"id": "6", "type": "flexible-asset-fields", "attributes": {"name": "Site", "name-key": "site", "kind": "Text"}}]}
    text = await serve(answer, "itglue_get_flexible_asset_full")
    assert "HELD" not in text and '"site":"ok"' in text


@pytest.mark.parametrize("name", ["BitLocker Recovery", "Recovery key ID", "Admin PIN", "OTP seed", "Wi-Fi pass", "Login code",
                                  "Bearer", "Authorization header", "Access Key", "Two-factor seed", "Remote login secret"])
async def test_secret_looking_trait_names_are_withheld_inside_and_outside_traits(name):
    inside = {"data": {"id": "1", "type": "flexible-assets", "attributes": {"traits": {name.lower().replace(" ", "-"): "HELD", "ok": 1}}}}
    assert "HELD" not in await serve(inside, "itglue_get_flexible_asset_full")
    outside = {"data": {"id": "1", "type": "flexible-assets", "attributes": {name.lower().replace(" ", "-"): "HELD", "ok": 1}}}
    assert "HELD" not in await serve(outside, "itglue_get_flexible_asset_full")


async def test_default_value_of_a_secret_named_field_definition_is_hidden():
    answer = {"data": [{"id": "5", "type": "flexible-asset-fields", "attributes": {"name": "Recovery code", "kind": "Text", "default-value": "HELD"}},
                       {"id": "6", "type": "flexible-asset-fields", "attributes": {"name": "Site", "kind": "Text", "default-value": "shown"}}]}
    text = await serve(answer, "itglue_get_flexible_asset_types_by_flexible_asset_type_i_3022d9")
    assert "HELD" not in text and "shown" in text


async def test_hyphenated_pair_names_hide_the_value():
    answer = {"data": {"id": "1", "type": "contacts", "attributes": {"custom-fields": [
        {"field-name": "Wifi Password", "value": "HELD", "display": "HELD"}, {"field-name": "Floor", "value": "3"}]}}}
    text = await serve(answer, "itglue_get_contacts_by_id")
    assert "HELD" not in text and '"value":"3"' in text


async def test_a_file_body_is_not_echoed_by_writes_deletes_or_reads():
    body = {"data": {"id": "1", "type": "attachments", "attributes": {"file-name": "a.txt", "content": "QUJD" * 400}}}
    for name in ("itglue_post_by_resource_type_by_resource_id_attachments", "itglue_delete_by_resource_type_by_resource_id_attachments"):
        text = await serve(body, name)
        assert "QUJD" not in text and "does not return file bodies" in text
    text = await serve(body, "itglue_get_by_resource_type_by_resource_id_attachments_by_id")
    assert "QUJD" not in text and "a.txt" in text


async def test_secret_tools_have_the_lead_and_no_contradicting_note():
    mcp = make(lambda r: httpx.Response(200, json={}))
    for t in mcp._tool_manager.list_tools():
        if t.name in generated.SECRET_TOOLS:
            assert t.description.startswith(generated.SECRET_LEAD) and "secrets are withheld" not in t.description
        elif BY[t.name]["cls"] == "restricted_read":
            assert "secrets are withheld" in t.description


def test_password_write_tools_say_notes_may_be_echoed():
    mcp = make(lambda r: httpx.Response(200, json={}))
    d = {t.name: t.description for t in mcp._tool_manager.list_tools()}
    for n in ("itglue_post_passwords", "itglue_patch_passwords_by_id", "itglue_post_organizations_by_organization_id_passwords"):
        assert "notes" in d[n] and "echo" in d[n]


def test_there_are_bulk_tools_and_all_name_ids_or_filters():
    assert len(BULK) >= 30


@pytest.mark.parametrize("op", BULK, ids=lambda o: o["name"])
async def test_a_bulk_call_without_ids_or_filter_is_refused_locally(op):
    calls = []
    a = args_for(op, body={"data": [{"type": "x", "attributes": {"name": "n"}}]})
    if any(p["py"].startswith("filter_") and p["req"] for p in op["params"]):
        pytest.skip("a required filter is a selector")
    text = await run(make(lambda r: calls.append(r) or httpx.Response(200, json={"data": {"id": "1"}})), op["name"], a)
    err = json.loads(text)["error"]
    assert err["code"] == "invalid_argument" and not calls and "nothing was sent" in err["message"].lower()


@pytest.mark.parametrize("op", BULK, ids=lambda o: o["name"])
async def test_a_bulk_call_with_ids_goes_out(op):
    calls = []
    a = args_for(op, body={"data": [{"type": "x", "attributes": {"id": 3, "accessor_id": 3}}]})
    text = await run(make(lambda r: calls.append(r) or httpx.Response(200, json={"data": {"id": "1"}})), op["name"], a)
    assert len(calls) == 1 and "error" not in json.loads(text), text


async def test_a_bulk_call_with_only_a_filter_goes_out():
    op = BY["itglue_delete_contacts"]
    calls = []
    a = args_for(op, filter_organization_id=3, body={"data": [{"type": "contacts", "attributes": {}}]})
    await run(make(lambda r: calls.append(r) or httpx.Response(200, json={"data": {"id": "1"}})), op["name"], a)
    assert len(calls) == 1


def test_undo_names_the_delete_by_id_where_one_exists():
    d = {o["name"]: generated_notes.describe(o) for o in OPS if o["method"] == "POST" and o["cls"] == "write"}
    assert "itglue_delete_contacts_by_id" in d["itglue_post_contacts"]
    assert "itglue_delete_passwords_by_id" in d["itglue_post_passwords"]
    assert "itglue_delete_flexible_assets_by_id" in d["itglue_post_flexible_assets"]
    assert "bulk delete" in d["itglue_post_documents"]


def test_upload_tools_spell_out_the_body_keys():
    mcp = make(lambda r: httpx.Response(200, json={}))
    tools = {t.name: t for t in mcp._tool_manager.list_tools()}
    a = tools["itglue_post_by_resource_type_by_resource_id_attachments"]
    assert "file_name" in a.description and "content" in a.description
    assert "file_name" in a.parameters["properties"]["body"]["description"]
    i = tools["itglue_post_document_images"]
    body = i.parameters["properties"]["body"]["description"]
    for key in ("image", "content", "file-name", "target", "gallery", "document"):
        assert key in body
    assert "target" in i.description and "file-name" in i.description


async def test_a_non_json_4xx_body_gives_a_short_snippet_of_its_text():
    op = BY["itglue_patch_contacts_by_id"]
    html = "<html><body><h1>Request Entity Too Large</h1>" + "x" * 500 + "</body></html>"
    err = json.loads(await run(make(lambda r: httpx.Response(413, text=html)), op["name"], args_for(op)))["error"]
    assert "Request Entity Too Large" in err["message"] and "<h1>" not in err["message"] and len(err["message"]) < 300
