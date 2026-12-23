# 2026-12-23 Generated tools: withholding hardening, bulk guard, upload hints

- A list that lost withheld rows (password, attachment, folder kinds) also loses `links` and the page-position keys of `meta`
  (next/prev/current page, total pages, counts, offsets), so `page_size=1` plus `links.last` cannot give the number of rows withheld.
  Password-folder counts (`total-passwords-count` of a folder record) are left as they are on purpose.
- Flexible assets: a trait is hidden when its field definition (in `included` or elsewhere in the answer) has kind Password, or when its
  name looks like a secret (bitlocker, recovery, pin, otp, pass, login code/secret, bearer, authorization, access key, two-factor
  seed, ...); the name rule now also applies outside `traits`. `default-value` of a field definition with a secret-looking name or
  kind Password is hidden. Names are matched with `-` and `_` alike (`field-name`, `old-value`); name/value pairs of custom fields
  outside `traits` follow the same rules. When unsure, the value is withheld (a "pin" of a location is withheld too).
- File bodies (`content`, longer than 600 characters) are replaced by a note in every class (the secret tools too: they return links, never files), so
  write and delete echoes no longer return them.
- Bulk delete / bulk update tools (free-form body, no id in the path): a call with no id in the body and no `filter_*` parameter is
  refused locally (`invalid_argument`, nothing is sent). Descriptions of create tools name the delete-by-id tool where one exists,
  otherwise the bulk delete and that the id goes in the body.
- Upload tools say the body keys: attachments `data.attributes.attachment.{file_name, content (base64)}`; document images
  `image.content`, `image.file-name`, `target {type: gallery|document, id}`.
- Password read tools no longer carry the generic "secrets are withheld" note next to the "Returns a password / secret in plain text."
  lead. Password write tools say the `notes` of the entry may be echoed.
- A non-JSON 4xx answer (gateway or proxy page) gives a text snippet (max 200 characters, tags removed) as the reason.

## Deviations of `generated.py` from the older common template (now part of the template)

`SECRET_TOOLS` (plain-text tools, lead sentence, own answer unstripped), `released(op)` (kinds a tool manages itself), the context
variables `_RELEASED` (kinds not withheld in this call), `_FULL` (long strings not cut), `_SECRET_TRAITS` (Password-kind field names of
the answer), and the optional hooks `reject(op, args)` and `body_desc(op)`. Vendors that define none of them behave as before.
`NEVER_SERVED` stays as an empty hook.
