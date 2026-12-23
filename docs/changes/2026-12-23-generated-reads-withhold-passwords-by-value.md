# 2026-12-23 Related items that point at a password or attachment, and secret-named custom asset fields

- Related items come back typed `related-items` and say what they point at in their attributes (`resource-type-name: "Password"`,
  `asset-type: "password"`). The generated reads now decide by the value, not by a list of keys: any attribute whose value names a
  password or attachment kind (any case, singular or plural, spaces, hyphens, underscores, trailing slash or `Namespace::` prefix); the value may also be in a list, a nested object, or the type of the item's link removes the whole record. Names and
  descriptions are not looked at, so a document called "Password" stays. This covers the 11 reads that can include `related_items`.
- References to a removed record (and the counts beside them in `meta`) are removed from `relationships` as well.
- Custom asset (flexible asset) values come back without their field type, so secret fields are recognised by name inside `traits`:
  `pw`, `pin`, `psk`, `pass`, `secret`, `token`, `snmp community`, door/alarm/security codes, and any `... key` (except primary/foreign/sort/hot/shortcut keys), in any spelling. `shipping`, `pinned`,
  `keyboard` and similar stay. A name/value pair whose kind is Password is removed too. Field definitions are not touched.
- Tools in use before the generated ones are unchanged.
