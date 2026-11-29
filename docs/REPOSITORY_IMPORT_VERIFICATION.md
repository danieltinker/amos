# Repository import verification — 29 November 2026

Destination: `danieltinker/amos`, an empty public repository at inspection. This change imports the previously delivered isolated implementation and adds a complete fresh-agent handoff. No real customer material or running-state data is included.

## Source integrity and changes

The recovered release ZIP's SHA-256 matched `47fa888f4f2164aa07e497b03af6f8312c1ea0736882b94b550fee5094da430a`. Every original manifest file matched before editing. All application source, tests, fixture bytes, dependency locks and rebuilt frontend bytes remain identical to that baseline.

Changes for GitHub:

- README identifies Amos/Tik, documents cloning, and links the handoff.
- `dist/` is deliberately tracked so the initial Python-only launcher works from a clone.
- The historical release manifest moves to `docs/releases/v0.1.0-original-manifest.json` and is explicitly labeled historical.
- Added `AGENTS.md`, full agent handoff, product requirements, eight Mermaid architecture/state diagrams, runbook, prioritized backlog and this verification record.

## Checks actually run

| Check | Result |
| --- | --- |
| Original archive and file hashes | Passed |
| Pinned Python requirements | Installed/verified in project virtualenv using the available runtime packages |
| `npm ci --no-audit --no-fund` | Passed with environment/install-script notices |
| `npm run typecheck` | Passed |
| `npm run build` | Passed; generated frontend matches the packaged bytes |
| `.venv/bin/python -m pytest -q --junitxml=test-results/api.xml` | **49 passed**, zero failures, 3.14 seconds |
| Architecture diagram syntax | All eight Mermaid diagrams parsed successfully |
| Relative documentation links | All targets resolved |
| Publication contents | Only source, documentation, built UI and synthetic fixtures; runtime/private directories excluded; common credential-pattern scan passed |

Python verification used Linux/Python 3.12 and SQLite. Frontend checks used Node 24.22.3 and npm 11.19.1. The three Python warnings concerned AnyIO/Pytest naming, Starlette's httpx TestClient deprecation, and a pypdf test helper; none failed a test.

The prior desktop browser walkthrough remains historical evidence in `TEST_REPORT.md`; it was not repeated for this documentation/import task. No live Claude, SMS, WhatsApp or Liram account was connected. PostgreSQL/containers, provider accuracy, real devices, security review and financial correctness remain unverified gates.

The handoff records a newly emphasized code-inspection limitation: the current WhatsApp restriction occurs after local fixture extraction. External provider routing must be placed before extraction before enabling Claude. No active data leak was exercised or observed; the baseline still uses only its local fixture lookup.
