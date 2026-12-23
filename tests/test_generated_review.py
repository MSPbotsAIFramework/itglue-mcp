"""What the review of the generated reads decided: no password entry, attachment or stored secret leaves through them."""

import json

import pytest
from mcp.server.fastmcp import FastMCP

from itglue_mcp.tools import explicit, generated
from itglue_mcp.tools.generated_ops import OPS

READS = [op for op in OPS if op["cls"] == "read"]
WITH_INCLUDE = [op["name"] for op in READS if any(p["wire"] == "include" for p in op["params"])]


class Upstream:
    """Answers every call the way IT Glue does when it brings everything along."""

    def __init__(self, data):
        self.data, self.calls = data, []

    async def request(self, method, path, **kw):
        self.calls.append((method, path, kw))
        return self.data


ANSWER = {
    "data": [{"id": "1", "type": "configurations", "attributes": {"name": "srv01", "password": "HELD", "otp-secret": "HELD"},
              "relationships": {"passwords": {"data": [{"id": "9", "type": "passwords"}]}}}],
    "included": [
        {"id": "9", "type": "passwords", "attributes": {"name": "HELD", "username": "HELD", "password": "HELD", "otp_secret": "HELD"}},
        {"id": "8", "type": "attachments", "attributes": {"attachment-file-name": "HELD", "download-url": "HELD"}},
        {"id": "7", "type": "related-items", "attributes": {"resource-type": "Password", "resource-name": "HELD"}},
        {"id": "6", "type": "related-items", "attributes": {"resource-type": "Document", "resource-name": "Runbook"}},
    ],
}


def app(upstream):
    mcp = FastMCP("t")
    generated.register(mcp, lambda: upstream, check_grant=lambda n: True)
    return mcp


async def call(mcp, name, args):
    out = await mcp.call_tool(name, args)
    return (out[0] if isinstance(out, tuple) else out)[0].text


def args(op, **more):
    value = {"integer": 7, "string": "7"}
    return {p["py"]: value[p["type"]] for p in op["params"] if p["req"]} | more


def test_include_does_not_offer_passwords_or_attachments():
    assert WITH_INCLUDE
    for op in READS:
        for p in op["params"]:
            if p["wire"] == "include":
                assert p["enum"] and not {"passwords", "attachments"} & set(p["enum"]), op["name"]


@pytest.mark.parametrize("name", WITH_INCLUDE)
@pytest.mark.parametrize("asked", ["passwords", "attachments", "Passwords", "passwords,attachments", "location,passwords"])
async def test_asking_for_them_anyway_is_refused_before_it_is_sent(name, asked):
    upstream = Upstream(ANSWER)
    op = next(o for o in READS if o["name"] == name)
    with pytest.raises(Exception, match="include"):
        await call(app(upstream), name, args(op, include=asked))
    assert upstream.calls == []


@pytest.mark.parametrize("name", [op["name"] for op in READS])
async def test_they_do_not_leave_even_if_it_glue_sends_them(name):
    op = next(o for o in READS if o["name"] == name)
    text = await call(app(Upstream(ANSWER)), name, args(op))
    assert "HELD" not in text and "srv01" in text and "Runbook" in text


@pytest.mark.parametrize("key", ["password", "Password", "otp_secret", "otp-secret", "admin-password", "api-key", "wifi-psk", "bitlocker-recovery-key"])
def test_a_value_under_a_secret_name_is_dropped_at_any_depth(key):
    assert json.loads(generated.render({"data": {"id": "1", "traits": {key: "HELD", "site": {"x": 1, key: "HELD"}}}})) == {
        "data": {"id": "1", "traits": {"site": {"x": 1}}}}


@pytest.mark.parametrize("key", ["password-updated-at", "password-category-id", "password-category-name", "password-folder-id", "total-passwords-count"])
def test_what_describes_a_password_entry_stays(key):
    assert json.loads(generated.render({key: 3})) == {key: 3}


def test_tools_are_still_all_switched_off():
    mcp = FastMCP("t")
    generated.register(mcp, lambda: None, check_grant=explicit.opened)
    assert all((t.meta or {}).get("requiresExplicitGrant") is True for t in mcp._tool_manager.list_tools())




# What IT Glue really sends for related items: the record is typed "related-items" and says what it points at in attributes.
def related(rid, **attrs):
    return {"id": rid, "type": "related-items", "attributes": {"resource-name": "HELD", "resource-url": "HELD", "resource-id": 5, **attrs}}


@pytest.mark.parametrize("attrs", [
    {"resource-type-name": "Password", "asset-type": "password"},
    {"resource-type-name": "Password"},
    {"asset-type": "password"},
    {"resource_type_name": "PASSWORDS"},
    {"asset_type": " Pass-word ".replace("-", "")},
    {"resource-type-name": "Attachment"},
    {"asset-type": "attachments"},
    {"resource-type": "Password"},
    {"some-new-key": "Passwords"},
    {"kind": "ITGlue::Password"},
    {"asset type": "pass_word".replace("_", "")},
])
def test_a_related_item_that_points_at_a_password_or_attachment_goes_with_what_points_at_it(attrs):
    data = {"data": {"id": "1", "type": "contacts", "attributes": {"name": "Ann"},
                     "relationships": {"related-items": {"data": [{"id": "70", "type": "related-items"}, {"id": "71", "type": "related-items"}],
                                                          "meta": {"count": 2}}}},
            "included": [related("70", **attrs), {"id": "71", "type": "related-items",
                                                   "attributes": {"resource-name": "Runbook", "resource-type-name": "Document"}}]}
    out = json.loads(generated.render(data))
    assert "HELD" not in json.dumps(out) and "70" not in json.dumps(out)
    assert [x["id"] for x in out["included"]] == ["71"]
    rel = out["data"]["relationships"]["related-items"]
    assert rel["data"] == [{"id": "71", "type": "related-items"}] and "meta" not in rel


def test_a_related_item_nested_deeper_goes_too():
    out = generated.render({"data": {"id": "1", "attributes": {"x": {"related-items": [related("3", **{"resource-type-name": "Password"})]}}}})
    assert "HELD" not in out


@pytest.mark.parametrize("name", WITH_RELATED := [op["name"] for op in READS if any(p["wire"] == "include" and "related_items" in (p["enum"] or ()) for p in op["params"])])
async def test_every_tool_that_can_bring_related_items_holds_back_the_password_ones(name):
    op = next(o for o in READS if o["name"] == name)
    answer = {"data": {"id": "1", "type": "x", "attributes": {"name": "srv01"}},
              "included": [related("9", **{"resource-type-name": "Password", "asset-type": "password"}),
                           {"id": "6", "type": "related-items", "attributes": {"resource-name": "Runbook", "resource-type-name": "Document"}}]}
    text = await call(app(Upstream(answer)), name, args(op))
    assert "HELD" not in text and "Runbook" in text


def test_eleven_tools_can_bring_related_items():
    assert len(WITH_RELATED) == 11


@pytest.mark.parametrize("key", ["admin-pw", "pin", "wifi-key", "ssh-key", "access-key", "snmp-community", "Admin PW", "adminPw", "wifi_key",
                                 "SSH Key", "snmpcommunity", "adminpin", "enable-secret", "vpn-psk", "root-pass", "bios-passcode"])
def test_a_custom_asset_field_with_a_secret_name_is_not_returned(key):
    out = generated.render({"data": {"id": "1", "type": "flexible-assets", "attributes": {"traits": {key: "HELD", "site": "HQ"}}}})
    assert json.loads(out) == {"data": {"id": "1", "type": "flexible-assets", "attributes": {"traits": {"site": "HQ"}}}}


@pytest.mark.parametrize("key", ["shipping", "pinned", "keyboard", "keyboard-layout", "passage", "bypass", "turkey", "monkey",
                                 "community-name-x", "key-holder", "spinning", "compass", "notes"])
def test_a_custom_asset_field_that_only_looks_similar_stays(key):
    traits = {key: "ok"}
    got = json.loads(generated.render({"data": {"attributes": {"traits": traits}}}))
    assert got == {"data": {"attributes": {"traits": traits}}}


def test_a_field_listed_as_name_and_value_pairs_follows_the_same_rules():
    out = json.loads(generated.render({"traits": [{"name": "admin-pw", "value": "HELD"}, {"name": "pinned", "value": "yes"},
                                                  {"name": "Note", "kind": "Password", "value": "HELD"}]}))
    assert out == {"traits": [{"name": "admin-pw"}, {"name": "pinned", "value": "yes"}]}


@pytest.mark.parametrize("attrs", [
    {"resource-class-name": "Password"}, {"asset-category-name": "Attachment"}, {"resource-types": ["Password"]},
    {"asset-type": "passwords/"}, {"tags": ["password"]},
])
def test_a_related_item_is_held_whatever_shape_the_kind_comes_in(attrs):
    data = {"included": [related("70", **attrs), {"id": "71", "type": "related-items", "attributes": {"name": "Runbook"}}]}
    out = generated.render(data)
    assert "HELD" not in out and "Runbook" in out


def test_a_related_item_whose_link_points_at_a_password_is_held():
    item = {"id": "8", "type": "related-items", "attributes": {"resource-name": "HELD"},
            "relationships": {"resource": {"data": {"type": "passwords", "id": "9"}}}}
    assert "HELD" not in generated.render({"included": [item]})


@pytest.mark.parametrize("key", ["WiFi Key", "preshared-key", "passkey", "community-string", "recovery-codes", "pem-key", "puk"])
def test_more_secret_field_names_are_not_returned(key):
    assert "HELD" not in generated.render({"data": {"attributes": {"traits": {key: "HELD"}}}})


@pytest.mark.parametrize("key", ["lapin", "assetpin", "document-title"])
def test_other_names_that_only_contain_a_secret_word_stay(key):
    assert key in generated.render({"data": {"attributes": {"traits": {key: "ok"}}}})


@pytest.mark.parametrize("key", ["authentication-key", "serial key", "crypto-key", "keyfile", "key_pair", "vault-key", "tacacs-key",
                                 "security-code", "door-code", "safe-combination", "snmp-v3-auth", "bearer"])
def test_further_secret_field_names_are_not_returned(key):
    assert "HELD" not in generated.render({"data": {"attributes": {"traits": {key: "HELD"}}}})


@pytest.mark.parametrize("key", ["pin-location", "primary-key", "keystone", "hockey", "passenger", "country-code"])
def test_further_harmless_field_names_stay(key):
    assert key in generated.render({"data": {"attributes": {"traits": {key: "ok"}}}})


@pytest.mark.parametrize("kind", ["password-folder", "Password Folder", "password-folders", "Password Folders", "password_folder"])
def test_a_password_folder_never_carries_its_name(kind):
    for attrs in ({"resource-type-name": kind}, {"asset-type": kind}, {"tags": [kind]}, {"kind": kind}):
        out = generated.render({"included": [related("70", **attrs), {"id": "71", "type": "related-items", "attributes": {"name": "Runbook"}}]})
        assert "HELD" not in out and "Runbook" in out
    assert "HELD" not in generated.render({"data": {"attributes": {"traits": [{"name": "HELD", "kind": kind, "value": "HELD"}]}}})
    assert "HELD" not in generated.render({"included": [{"id": "5", "type": kind, "attributes": {"name": "HELD"}}]})


def test_a_related_item_whose_link_points_at_a_password_folder_is_held():
    item = {"id": "8", "type": "related-items", "attributes": {"resource-name": "HELD"},
            "relationships": {"resource": {"data": {"type": "password-folders", "id": "9"}}}}
    assert "HELD" not in generated.render({"included": [item]})


def test_the_generated_tools_say_they_are_not_tested_live():
    from mcp.server.fastmcp import FastMCP

    assert generated.UNTESTED is True
    mcp = FastMCP("t")
    generated.register(mcp, lambda: None, check_grant=lambda *_: None, existing={"itglue_get_users"})
    tools = {t.name: t.description for t in mcp._tool_manager.list_tools()}
    assert tools and "itglue_get_users" not in tools
    assert all("[not yet tested with a live account]" in d for d in tools.values())
