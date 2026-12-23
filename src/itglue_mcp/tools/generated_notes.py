"""IT Glue specifics of the generated tools: wording, which tools return secrets on purpose, which kinds each tool manages.

Read by generated.py through its _hook(); kept apart from generated_ops.py so the operation table can be regenerated.
"""
from .generated_ops import OPS

# Tools that return a password / secret in plain text on purpose. generated.py puts the sentence "Returns a password / secret in
# plain text." first, leaves their own answer untouched and keeps every other tool stripping the same fields.
_PW = (" Pass show_password=true to get the password and the one-time-password secret; without it IT Glue sends the entry details only."
       " [secrets: passwords and one-time-password secrets of the entries returned, and of any password entry brought along]")
_FILE = (" Files are not downloaded by this tool: it returns the file records and their download links, and a link gives access to the"
         " file, which can hold secrets. [secrets: download links of attached files]")
_EXPORT = (" An export is a downloadable archive of the account's records and, when it was created with include_passwords,"
           " of its passwords in plain text; this tool returns the record with the link to that archive (the file is not downloaded)."
           " [secrets: download link of an export that can contain passwords]")
SECRET_TOOLS = {
    "itglue_get_passwords": "List password entries, with their passwords." + _PW,
    "itglue_get_passwords_by_id": "Read one password entry, with its password." + _PW,
    "itglue_get_organizations_by_organization_id_passwords": "List the password entries of one organization, with their passwords." + _PW,
    "itglue_get_organizations_by_organization_id_passwords_by_id": "Read one password entry of an organization, with its password." + _PW,
    "itglue_get_by_resource_type_by_resource_id_attachments": "List the files attached to a record." + _FILE,
    "itglue_get_by_resource_type_by_resource_id_attachments_by_id": "Read one file attached to a record." + _FILE,
    "itglue_get_exports": "List the account's exports." + _EXPORT,
    "itglue_get_exports_by_id": "Read one export." + _EXPORT,
}

# JSON:API kinds (see DROP_TYPES) a tool manages itself, so its own answer may carry them (still without secret fields).
_KINDS = {"passwords": "password", "attachments": "attachment", "password_folders": "passwordfolder"}
FILE_BODY_KEYS = ("content",)
# A download link is a bearer link to the file: only the attachment and export reads (SECRET_TOOLS) return it.
DROP_FIELDS = ("download-url", "download_url")
# Every POST must answer with the record it created; an answer without it leaves the outcome unknown.
ACK_ID = tuple(o["name"] for o in OPS if o["method"] == "POST" and o["cls"] in ("write", "high_risk"))
ACK_KEY = "data"
# A change answered with an empty body (other than 204) is not taken as done.
WRITE_KWARGS = {"strict_write": True}


def _noun(path: str) -> str:
    segs = [s for s in path.split("/") if s and not s.startswith("{") and s != "relationships"]
    return (segs[-1] if segs else "record").replace("_", " ")


def _last(path: str) -> str:
    return next((s for s in reversed(path.split("/")) if s and not s.startswith("{") and s != "relationships"), "")


def released(op) -> tuple:
    """Kinds the tool manages itself: a password tool may return password entries, and so on."""
    kind = _KINDS.get(_last(op["path"]))
    return (kind,) if kind else ()


def _is_bulk(op) -> bool:
    """A DELETE / PATCH with a free-form JSON body that picks the records itself (ids in the body, or filters)."""
    return (op["method"] in ("DELETE", "PATCH") and op["cls"] in ("write", "high_risk") and bool(op["body"])
            and op["body"]["kind"] == "json" and not op["path"].rstrip("/").endswith("{id}"))


def _delete_twin(op):
    last = _last(op["path"])
    twins = [o for o in OPS if o["method"] == "DELETE" and o["cls"] in ("write", "high_risk") and _last(o["path"]) == last]
    by_id = sorted((o for o in twins if o["path"].rstrip("/").endswith("{id}")), key=lambda o: len(o["path"]))
    return (by_id or twins or [None])[0]


def _ids_in(o) -> bool:
    if isinstance(o, dict):
        return any((str(k).lower() in ("id", "accessor_id", "accessor-id") and v not in (None, "", [], {})) or _ids_in(v) for k, v in o.items())
    if isinstance(o, list):
        return any(_ids_in(v) for v in o)
    return False


def reject(op, args) -> str | None:
    """Refuse a bulk delete / bulk update that names no record and no filter: it would act on everything the account lets it reach."""
    if not _is_bulk(op):
        return None
    if any(p["py"].startswith("filter_") and args.get(p["py"]) is not None for p in op["params"]):
        return None
    if _ids_in(args.get("body")):
        return None
    return ("Refused, nothing was sent: this bulk call names no record. Put the ids of the records in the body "
            "(data[].attributes.id) or give at least one filter_* parameter.")


def _undo(op) -> str:
    twin = _delete_twin(op)
    if twin is not None:
        if _is_bulk(twin):
            return (f"A created record can be removed again with {twin['name']} (a bulk delete: put the id of the record in the body); "
                    "IT Glue has no delete by id for it.")
        return f"A created record can be removed again with {twin['name']}."
    return "IT Glue offers no delete for it through the API, so removing a created record is done in the IT Glue app."


_SPECIAL = {
    "/documents/{id}/publish": "Publishes the draft of one document: the draft becomes the live version that everyone sees. The earlier live version is replaced and cannot be restored through this tool.",
    "/organizations/{organization_id}/relationships/documents/{id}/publish": "Publishes the draft of one document of an organization: the draft becomes the live version that everyone sees. The earlier live version is replaced and cannot be restored through this tool.",
    "/contacts/{id}/copy": "Creates a copy of one contact as a new contact; the original is not changed. The copy can be removed with itglue_delete_contacts_by_id.",
    "/exports": "Starts an export of one organization or of the whole account; the archive is built later and is read with itglue_get_exports_by_id. With include_passwords the archive contains passwords in plain text, and zip_password is the only protection of the file. An export cannot be cancelled once started, only deleted with itglue_delete_exports_by_id.",
    "/document_images": "Uploads an image (base64 in image.content with image.file-name, and target {type: gallery|document, id}; no binary transfer) to a document or gallery as a new image record. It can be removed with itglue_delete_document_images_by_id.",
    "/{resource_type}/{resource_id}/relationships/attachments": "Uploads one or more files (body keys file_name and content, base64; no binary transfer) and attaches them to a record. It can be undone by removing the attachment with itglue_delete_by_resource_type_by_resource_id_attachments (a bulk delete: put the attachment id in the body).",
}


_PW_NOTES = (" The answer of IT Glue is shown without the password and one-time-password secret, but it can echo the notes of the entry,"
             " so do not put a secret into notes.")
_BODY = {
    "/{resource_type}/{resource_id}/relationships/attachments": (
        'JSON body {"data": {"type": "attachments", "attributes": {"attachment": {"file_name": "<name with extension>", '
        '"content": "<base64 of the file>"}}}}. The name shown on the record is file_name; content is the whole file, base64 encoded. '
        "Several files can be sent as a list in data."),
    "/document_images": (
        'JSON body {"data": {"type": "document-images", "attributes": {"target": {"type": "gallery" | "document", "id": <integer>}, '
        '"image": {"content": "<base64 of the image>", "file-name": "<name with extension>"}}}}. target says where the image goes: '
        "a gallery, or inline in a document, and id is that gallery or document."),
}


def body_desc(op) -> str | None:
    if op["method"] == "POST" and op["path"] in _BODY:
        return _BODY[op["path"]]
    if _is_bulk(op):
        return ((op["body"]["desc"] or "JSON body") + ". Must name the records: ids in the body, or at least one filter_* parameter; "
                "a call with neither is refused and nothing is sent.")
    return None


def describe(op) -> str:
    text = _describe(op)
    if op["method"] in ("POST", "PATCH") and _last(op["path"]) == "passwords":
        text += _PW_NOTES
    return text


def _describe(op) -> str:
    path, method = op["path"], op["method"]
    noun = _noun(path)
    if method == "POST" and path in _SPECIAL:
        return _SPECIAL[path]
    if method == "PATCH" and path in _SPECIAL:
        return _SPECIAL[path]
    if "resource_accesses" in path:
        what = {"POST": "Grants", "PATCH": "Changes", "DELETE": "Removes"}[method]
        return (f"{what} who can open a record (user or group access to one record). This changes what other people can see; "
                + ("previous access settings are not kept, so undoing means sending them again."
                   if method != "DELETE" else "a removed access entry cannot be restored through this tool, only granted again."))
    if "related_items" in path:
        if method == "POST":
            return "Adds links between a record and other records (related items); nothing else on the records changes. A link can be removed with itglue_delete_by_resource_type_by_resource_id_related_items."
        if method == "DELETE":
            return "Removes links between a record and other records (related items) listed in the body; the linked records themselves stay. A removed link cannot be restored except by adding it again."
        return "Updates one related-item link (its notes); only the attributes sent change and the previous values are not kept."
    if method == "POST":
        return f"Creates new {noun} in IT Glue (adds data, changes no existing record). {_undo(op)}"
    if method == "PATCH":
        if "{id}" in path.rsplit("/", 1)[-1] or path.rstrip("/").endswith("{id}"):
            return (f"Updates one existing record of {noun}: only the attributes sent change, and the previous values are not kept, "
                    "so undoing it means sending the old values again.")
        return (f"Bulk update of {noun}: changes every record listed in the body (or matched by its filters) with the attributes sent; "
                "previous values are not kept, so undoing it means sending the old values again.")
    if method == "DELETE":
        if path.rstrip("/").endswith("{id}"):
            return f"Permanently deletes one record of {noun}. This cannot be undone through this tool or the IT Glue API."
        return (f"Bulk delete: permanently deletes every record of {noun} listed in the body or matched by the filters. "
                "This cannot be undone through this tool or the IT Glue API.")
    return op["summary"]


# What a restricted read returns (the wording of the class note says "may return personal, account or security-related details").
EFFECTS = {
    "itglue_get_logs": "Returns the account's activity log of the last 30 days: who (user names, emails, IP addresses) did what to which record, with the names of the records. Password values are never in it. [sensitive: personal data and user activity]",
}
