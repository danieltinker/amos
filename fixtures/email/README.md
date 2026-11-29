# Synthetic email samples

Saved messages (`.eml`) for tests and demos of email intake (`docs/EMAIL_INTAKE.md`). Everything is
invented: every sender uses the reserved `example.invalid` domain, and the PDFs are the synthetic
fixtures from `fixtures/` (unchanged, hash-pinned in `fixtures/manifest.json`).

| File | What it shows | Expected result |
| --- | --- | --- |
| `single-pdf.eml` | One PDF (`106.pdf`) from the demo client's own address | 1 document |
| `several-with-unsupported.eml` | Two PDFs and a Word file | 2 documents; `notes.docx` skipped as `word_document` (a problem for staff) |
| `forwarded.eml` | A forward that carries the original message as an attachment (`message/rfc822`) | 1 document from inside the original |
| `photo-and-logo.eml` | HTML body with an inline phone photo and a small signature logo | 1 document (the photo); the logo skipped as `inline_image` (not a problem) |
| `hebrew-names.eml` | Hebrew subject, Hebrew sender name, Hebrew file name (RFC 2047 / RFC 2231) | 1 document named `חשבונית מס 2025.pdf` |
| `no-attachments.eml` | Text only | No document; the message is a `non_document` problem |

Rebuild them with:

```
.venv/bin/python fixtures/email/build.py
```

The output is deterministic (fixed boundaries, dates and Message-IDs); `tests/test_email_parse.py`
checks that a rebuild is byte-identical to the checked-in files. In the office UI, upload one of these
files under "add documents" → saved email, or `POST /api/intake/email-file`.
