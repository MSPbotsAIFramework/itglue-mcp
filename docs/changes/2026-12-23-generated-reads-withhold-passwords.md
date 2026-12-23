# 2026-12-23 Generated reads bring no password entries or attachments along

- The `include` parameter of the generated reads no longer offers `passwords` and `attachments`. Reading them is not served by the
  generated tools, and `include` was a way around that: it returned the name, user name and URL of password entries.
- The answer is checked as well: records of those kinds, links that name a password entry or an attachment, and values under a name
  like a secret (`password`, `otp_secret`, API keys and so on) are dropped at any depth.
- A write refused with 429 says that it can be sent again. Tools in use before the generated ones are unchanged.
