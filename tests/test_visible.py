# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
import httpx
import pytest
import respx
from conftest import BASE

pytestmark = pytest.mark.usefixtures("creds")


@respx.mock
@pytest.mark.parametrize(
    ("tool", "resource"),
    [
        ("itglue_get_contact", "contacts"),
        ("itglue_get_organization_contact", "contacts"),
        ("itglue_get_document_folder", "document_folders"),
        ("itglue_get_organization_location", "locations"),
    ],
)
@pytest.mark.parametrize("case", ["ok", "missing", "other_org", "wrong_id", "changed", "oversize", "wrong_type"])
async def test_summary(call, tool, resource, case):
    root = f"{BASE}/organizations/31/relationships/{resource}"
    first = f"{BASE}/contacts" if resource == "contacts" else root
    path = first if tool == "itglue_get_contact" else root
    attrs = {"organization-id": 31, "name": "item", "note": "x" * (21000 if case == "oversize" else 3)}
    row = {"id": "7", "type": resource.replace("_", "-"), "attributes": attrs}
    detail = {**row, "attributes": {**attrs, "extra": "hidden"}}
    if case == "other_org":
        detail["attributes"]["organization-id"] = 45
    if case == "wrong_id":
        detail["id"] = "5"
    if case == "wrong_type":
        detail["type"] = "other"
    if case == "changed":
        detail["attributes"]["name"] = "new"
    page = respx.get(first).mock(return_value=httpx.Response(200, json={"data": [] if case == "missing" else [row]}))
    get = respx.get(path + "/7").mock(return_value=httpx.Response(200, json={"data": detail}))
    out = await call(tool, organization_id="31", id="7", page_number=2, page_size=3)
    params = page.calls[0].request.url.params
    assert params["page[number]"] == "2" and params["page[size]"] == "3"
    if resource == "contacts":
        assert params["filter[organization_id]"] == "31"
    assert get.called == (case not in {"missing", "oversize"})
    if case in ("ok", "changed"):
        expected = {"id": "7", "organization_id": "31"}
        assert out == (expected | {"name": "item"} if case == "ok" else expected)
    else:
        assert out["error"]["code"] == "invalid_argument"
