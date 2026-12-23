# 2026-12-23 Generated tools: all four classes served, secret-returning tools, one answer per write

- `generated.py` is now the common template. IT Glue specifics (withholding by value, secret-named custom fields, related items)
  stay in it; wording and per-tool settings are in the new `generated_notes.py`.
- All 212 operations of the IT Glue spec have a tool (`itglue_get_user_metrics` was the one missing; no operation is deprecated).
  Classes served: `read`, `restricted_read`, `write`, `high_risk`. Every generated tool carries `_meta.requiresExplicitGrant: true`
  and is neither listed nor runnable without the header `x-mspbots-explicit-tools: 1`. Tools in use before are unchanged
  (names, parameters, descriptions, answers).
- Changes and deletes have no `confirm` parameter. Their description starts with what changes and whether it can be undone
  (IT Glue deletes cannot be undone through the API); `destructiveHint` is set for DELETE, PATCH and high risk tools.
  Restricted reads name the sensitive content they return. Every description carries `[not yet tested with a live account]`.
- Eight tools return a password / secret in plain text on purpose and say so in their first sentence ("Returns a password / secret
  in plain text."): the four password lists/reads (new optional `show_password`), the two attachment reads (download links) and the
  two export reads (download link of an archive that can hold passwords). Their own answer is not stripped or cut; every other tool,
  including write echoes, `include`d records and related items, still removes password entries, attachments, password folders and
  secret-named fields. Password write tools echo the entry without its secret. Nothing is logged and no error message carries a value.
- Files: uploads (attachments, document images) go as base64 inside the JSON body; downloads return the record with its download
  link only, because the MCP does not carry binary. File content keys are never returned by restricted reads.
- Writes are sent once and redirects are not followed. 429: "Not carried out", retryable. Timeout, disconnect, 3xx, 5xx, 408, and
  an empty or non-JSON success answer (a created record must come back with its data): "may already have been carried out, check
  first", `retryable: false`. Other 4xx: the vendor's reason.
- A cut list says to use `page_size` / `page_number` for the next page.
- Obsolete tests (confirm parameter, `SERVED = ("read",)`) were updated; new tests in `tests/test_generated_all_classes.py`.
