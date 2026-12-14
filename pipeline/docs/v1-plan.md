# YaAll V1 Implementation Plan

Date: 2026-12-13. Scope: offline C:-only implementation; no network,
installation, Git mutation, publication, ledger/time writes or D: access.

Baseline: HEAD `5afca94c6d9613515fc7deb7deee4b93ffbc82c1`; existing changes in
CI, ignore rules, README and source notes; all of `pipeline/` untracked.
Verified backup: `C:/Users/romim/AppData/Local/Temp/kilo/yaall-backup-20261213T142220Z/manifest-sha256.json`.
Original suite: `123 passed in 2.58s`, Python 3.12.10, existing isolated environment.

1. Storage and configuration: evolve `env.py`, `snapshot.py`, `runlog.py`,
   `sources/__init__.py`; add site configuration and copy-only migration.
   Tests: immutable bytes/hash, failed-pull retention, exclusive lock, legacy
   provenance, incomplete months, protected paths, append-only metadata.
2. Network and sources: evolve `http.py`, three API adapters and `checks/lint.py`.
   Require a permit at both adapter and transport; retain API allowlist/retries;
   use pinned verified public IPs with TLS/SNI for page lint. Add currency/VAT,
   configurable mutually exclusive sections, sampling metadata, verified hosts.
   Tests: consent before transport, retry/error matrix, SSRF matrix and pagination.
3. Local products: evolve `reports/rpm.py` and `ledger_proposal.py`; add monthly
   and experiment reports, manual economics, and an empty Alice format registry.
   Tests: strict calendar Decimal RPM, null propagation, actual template fields,
   immutable report evidence, safe CSV diagnostics, read-only ledger outcomes.
4. Wire commands in `cli.py` and the existing five tools in `mcp_server.py`.
   Log every invocation including refusals; document exit codes 0/2/3.
   Tests: synthetic pull-to-proposal scenario, failure retention, CLI/MCP denial,
   fake-secret artifact/stdout/stderr scan; keep socket blocking enabled.
5. Update contracts, sources and runbook; add GOSMAX configuration and workspace
   process document following local navigation. Preserve the read-only snapshot,
   existing user changes and legacy TS files. Run pipeline and available YaGEO
   suites, review all changes and record exact results and remaining live gates.

Independent read-only critique completed before implementation. Accepted changes:
validate storage before network, serialize immutable publication under an exclusive
path lock, hash original bytes using sidecars, mark legacy provenance uncertain,
log nullable-period refusal events, and verify consent before DNS/injected transport.
The source adapters retain only a transient legacy representation; persistence and
public command results use the v1 envelope. No owner
approval is required for the scoped local edits. Unconfirmed fields, tariffs,
API responses and historical numbers must remain explicitly unverified.
