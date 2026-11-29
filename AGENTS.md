# Start here

This repository is Amos, branded **תיק / Tik** in the Hebrew UI. It is an isolated test implementation for an Israeli accounting and tax advisory office. Read these files before changing code:

1. `docs/AGENT_HANDOFF.md` — context, decisions, current evidence and code map.
2. `docs/PRODUCT_REQUIREMENTS.md` — desired behavior, including features not implemented yet.
3. `docs/ARCHITECTURE.md` — current implementation versus intended deployment.
4. `docs/RUNBOOK.md` and `docs/NEXT_STEPS.md` — reproduce the baseline and pick the next milestone.

## Scope and invariants

- Build and validate independently of the office's systems. Use synthetic data in this public repository.
- No office DB access/copy, office WhatsApp cutover, customer-data transfer, Liram contact/purchase, financial posting, filing or payment is authorized by this repository. Those are later explicit project gates. Routine local implementation and tests may proceed without repeated permission requests.
- The sequence is independent product proof, client acceptance, agreed Liram interface, disconnected vendor-copy verification, then a separately approved limited live pilot.
- Do not remove the `TIK_ENV=test` guard or expose test-login/OTP-outbox endpoints publicly to make a demo easier.
- The runtime extractor is fixture-only. Claude source code is an unconnected adapter. The Liram module is a simulator, not an existing vendor API.
- Before connecting an external extractor, implement the pre-extraction privacy/channel gate described in `docs/NEXT_STEPS.md`. Current sensitivity checks run after the local fixture lookup.
- Model output is untrusted data. It cannot choose permissions, destination accounts, target tax codes, tools or financial actions.
- Preserve originals, case/year/owner/issuer identity, source evidence, corrections, approvals and operation IDs. Receipt, approval, posting, report generation and filing are separate events.
- Never invent accounting codes or imply fixture tests establish tax correctness. Professional rules and target mappings need accountant/vendor validation.
- Use supported Liram bulk interfaces later; no direct writes to undocumented vendor tables. RPA is not the default.

## Implementation and verification

- Keep a modular monolith; avoid premature distributed services. The current application is intentionally small but still needs module separation and production controls.
- Run relevant tests and `npm run typecheck` / `npm run build` for frontend changes. Record exact environment, results and untested paths.
- Source tests live in `tests/`; synthetic fixture hashes are in `fixtures/manifest.json`. Do not change a fixture PDF without deliberately updating its expected hash and evidence.
- The checked-in `dist/` directory supports the quickstart. Rebuild it from source when frontend changes; do not edit it directly.
- `Base.metadata.create_all()` is not a migration system. Introduce migrations before evolving any shared persistent database.
- Do not commit `.data/`, `.venv/`, credentials, actual customer exports, uploads or database backups.
- Keep the documentation's implemented/planned distinction accurate. A failed connector must leave a visible exception and preserve the original.
