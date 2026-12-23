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


