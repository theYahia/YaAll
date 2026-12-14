# V1 Offline Acceptance

Date: 2026-12-13. This is offline verification, not live API acceptance.
Evidence labels: [F] observed fact; [I] implementation/policy; [H] hypothesis;
[?] unknown or not verified. No permission to run live recipes is implied.

## Starting State

[F] HEAD `5afca94c6d9613515fc7deb7deee4b93ffbc82c1`, branch main.
`git status --short`: modified `.github/workflows/ci.yml`, `.gitignore`,
`README.md`, `ИСТОЧНИКИ.md`; untracked `pipeline/`. These pre-existing changes
were preserved. No staging, branch, commit, stash, push or PR was performed.
Tracked initial diff: 4 files, 248 insertions, 134 deletions.

[F] Verified backup of 35 files:
`C:/Users/romim/AppData/Local/Temp/kilo/yaall-backup-20261213T142220Z/manifest-sha256.json`.
The first backup attempt failed on a shell/.NET compatibility issue before source
edits; the successful new destination above was independently byte-hash verified.

[F] Existing Python 3.12.10 and installed pytest/MCP/YaGEO extras were usable.
`YAALL_DATA_DIR` was unset. No dependencies were installed and no real data root
was created. Tests isolate their data under pytest temporary directories.
Counter `108771128` was found in the read-only night-runbook snapshot; it is a
historical mapping, not freshly verified service ownership.

## Commands And Results

Interpreter used without installation:
`C:/Users/romim/AppData/Local/Temp/kilo/yaall-acceptance-20261213/Scripts/python.exe`.
From `pipeline/`, final command:

```powershell
& 'C:\Users\romim\AppData\Local\Temp\kilo\yaall-acceptance-20261213\Scripts\python.exe' -B -m pytest -q -rs -p no:cacheprovider --basetemp=C:/Users/romim/AppData/Local/Temp/kilo/yaall-v1-documented-final
```

```text
........................................................................ [ 29%]
........................................................................ [ 59%]
........................................................................ [ 88%]
...........................                                              [100%]
243 passed in 9.45s
```

From `skills/yageo/`, same interpreter:
`-B -m pytest tests/ -q -rs -p no:cacheprovider --basetemp=C:/Users/romim/AppData/Local/Temp/kilo/yaall-v1-yageo`.

```text
.............................................................            [100%]
============================== warnings summary ===============================
tests/test_heuristics_smoke.py::test_lemmatize_ttr_opt_in_lowers_or_equals_ttr
  C:\Users\romim\AppData\Local\Temp\kilo\yaall-acceptance-20261213\Lib\site-packages\pymorphy2\analyzer.py:114: DeprecationWarning: pkg_resources is deprecated as an API. See https://setuptools.pypa.io/en/latest/pkg_resources.html
    import pkg_resources

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
61 passed, 1 warning in 3.93s
```

Original baseline: `123 passed in 2.58s`. New storage tests first failed at
collection because the requested API did not exist; source/report regressions
were also run red before fixes. Intermediate full runs exposed integration
failures, subsequently corrected. The last contract correction changed a
currency-mismatch test from partial to error, as the requested contract requires.
No existing test was removed. `git diff --check` passed.

## Changed Files

All paths in this list are relative to the workspace root unless prefixed otherwise.
Pre-existing tracked CI/ignore/source-note changes were preserved, not replaced.

- Workspace: `README.md`, `ЖУРНАЛ.md`, `планы/Единый-аналитический-процесс.md`.
- GOSMAX: `проекты/gosmax/README.md`, `проекты/gosmax/yaall.site.toml`.
- YaALL: `README.md` (v1 navigation/recipes and legacy boundary).
- Pipeline core: `yaall/{cli,config,env,http,mcp_server,migration,runlog,snapshot}.py`.
- Pipeline sources: `yaall/sources/{__init__,rsya,metrika,webmaster,wsc_archive,alice_visibility}.py`.
- Pipeline checks/reports: `yaall/checks/lint.py`, `yaall/reports/{rpm,ledger_proposal,month,experiment}.py`.
- Pipeline tests updated: `conftest.py`, `test_{core,cli,rsya,analytics,checks_reports}.py`.
- Pipeline tests added: `test_{storage,operations,network,reports,alice,e2e}_v1.py`.
- Pipeline docs: `docs/{v1-plan,contracts,sources,runbook,acceptance}.md`.
- Pipeline examples: `examples/sites/gosmax.site.toml`, `examples/economics.toml`.

The pipeline-relative entries are under `инструменты/YaALL/pipeline/`.
Existing ignored caches were not removed; they were excluded from the code backup
manifest and are not implementation files. No synchronized snapshot was edited.

## Implementation Matrix

| User section | State | Evidence / boundary |
| --- | --- | --- |
| 6.1 snapshots | Partial | Immutable v1, SHA sidecars/index, error separation, locks, selection, compatibility/migration, operation logs and exits implemented. CLI migration dry-run logs invocation; it is not literally write-free. |
| 6.2 network | Done offline | Factory-issued permit at transport/adapters, HTTPS/API allowlist, no proxies/redirects, bounded bodies, retries; no live certification. |
| 6.3 config | Done | TOML/JSON, ordered first-match sections, implicit other, GOSMAX config, reconciliation. Only Moscow timezone supported. |
| 6.4 RSYA | Done offline | Daily paging, exact site/month, currency metadata, Decimal, unverified VAT warning/partial. Actual field/VAT semantics remain unknown. |
| 6.5 Metrika | Partial | Canonical PV, full URLPath paging, sampling metadata, estimates, reconciliation. Optional metrika_rsya_pages not implemented; its 400 link-unavailable scenario is consequently not implemented/tested. |
| 6.6 Webmaster | Partial | Exact verified host, current summary retained, explicit history, hashed top-limited queries. No undocumented URL-sample endpoint added; section indexing/indexability unavailable. |
| 6.7 Alice | Done framework | Empty registry; safe unsupported diagnostics, encoding/delimiter/size checks; synthetic registered schema only in tests. Real import blocked pending sample. |
| 6.8 lint | Done offline | HTTPS443/config allowlist, all-address public DNS validation, pinned IP and TLS/SNI/Host, response bounds, separate execution/findings, fail-on. System synchronous DNS has no portable hard deadline. |
| 6.9 reports | Done offline | Strict Decimal/calendar RPM, monthly Markdown/JSON with evidence, exact-template immutable experiment card; independent PV/revenue preserved when counterpart unavailable. |
| 6.10 ledger | Done offline | Explicit read-only copy, confirmed external schema/command, proposed/duplicate/blocked, no execution or ledger writes. Real duplicate not rechecked. |
| 6.11 economics | Done fallback | Manual TOML only; unknown hours/costs/revenue remain null. External time JSON schema unconfirmed; no writes. |
| 6.12 MCP | Done offline | Existing five tools, same adapters/permit, snapshots and operational logs disclosed. No remote writes. |
| 6.13 archive gate | Done | Archive-only, readonly SQLite/query_only preserved, NO-DATA exit3 and runlog, no new demand collection. |
| 6.14 legacy TS | Done | Marked legacy/frozen, never started or moved. Existing CI files preserved. |

## Offline Acceptance Matrix

| User test | State | Coverage |
| --- | --- | --- |
| 7.1 end-to-end | Done | Real adapters/Client parser with synthetic opener and genuine permit; unverified VAT blocks RPM, separate explicitly synthetic verified observation exercises success; month/actual template/ledger proposed+duplicate. |
| 7.2 calculations | Done | Decimal rounding, ambient precision, sampling, mismatched/rolling/incomplete periods. |
| 7.3 unknowns | Done | Null propagation and independent source metrics. |
| 7.4 failure retention | Done | Error artifacts, prior success retained including failed SHA publication. |
| 7.5 lock | Done | Exclusive concurrent attempt denied, owner lock retained, CLI exit2. |
| 7.6 immutable/hash | Done | Exact bytes/hash, repeat target refused. |
| 7.7 migration | Partial | Function dry-run no writes, apply copy-only, source hash unchanged and idempotency tested; CLI intentionally logs dry-run. |
| 7.8 API failures | Partial | 401/403/429/5xx/timeout/bad JSON/pagination/currency/host verification tested. Optional page-income 400 case absent with omitted adapter. |
| 7.9 Alice | Done offline | Empty/BOM/cp1251/header/separator/binary/oversize failures, no row leakage; synthetic format success. |
| 7.10 consent | Done | CLI/MCP/default/direct adapter/transport deny before mocked transport; sockets and DNS blocked by fixtures. |
| 7.11 SSRF | Done offline | URL/port/userinfo/allowlist, private/mapped/CGNAT/linklocal/mixed DNS, redirects rejected, pinned TLS tested; no live DNS/GET. |
| 7.12 secrets | Done synthetic | Explicit fake env/file markers, error/success flows, artifacts/stdout/stderr/log scans. No real credential inspection. |
| 7.13 exits | Done | 0/2/3, findings versus fail-on, malformed args/help auditing. |
| 7.14 sections | Done | Config-driven first-match partition and mismatch warning/delta. |
| 7.15 data-dir | Done | D:/OneDrive/UNC denied, conservative junction/symlink denial before descendants. |

## Remaining Gates

[?] No real API, site page, ledger/time, user database or secret file was accessed.
Historical revenue/PV are not v1 measurements. No current tariff, legal compliance,
production indexing or live API parity claim is made. USDC treasury checks were not
performed because they require unavailable authorization/network outside scope.

Owner-authorized recipes are in runbook.md. Creating
`C:/Users/romim/yaall-data`, provisioning its private `.env.local`, each live API
stage, lint GETs and any Git mutation remain separate approval gates. No dependency
installation is required for the verified existing environment. Real Alice needs
an anonymized sample and approved format; Webmaster needs a new least-privilege
token; ledger needs an explicit read-only C: copy supplied by its owner.

Recommended next step: authorize documentation-only verification of the official
RSYA revenue field, currency and VAT semantics, before any authenticated pull.
