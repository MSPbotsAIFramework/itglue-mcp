# Organization summaries

Four read-only tools use the documented detail operations for contacts, organization
contacts, locations and document folders. All require organization and record IDs as
decimal text. They verify the original list page and only return unchanged summary
fields. Reduce the page size if the list exceeds the output limit. The folder tool
never requests document content. The contact tools omit email addresses and phones.
