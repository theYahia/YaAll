# YaAll

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A read-only integration layer for Yandex data, alongside frozen MCP sources,
skills and upstream reference snapshots. Offline implementation is not live API
certification. Package availability and parity with npm remain unverified.

## Pilot Scope

YaAll owns data adapters, deterministic checks, snapshots and report proposals.
`wordstat-ecosystem` (`wsc` and `semcore`) remains the only demand collector/core
builder. Humans own content and publication; sxsi-site owns money/time records.
YaAll never writes to that ledger or changes Yandex accounts. Existing `mcp/*`
TypeScript servers are frozen, not repaired or used by this pilot.
The optional Python MCP exposes the same adapters, not a second implementation.

## Component Status

Status date: **2026-12-13**. Offline tests do not validate credentials, live API
response formats, npm releases or business outcomes. Deferred means outside the
pilot, not broken. Local source inspection is not a live test.

| Component | Verification status | Pilot decision / remaining acceptance |
|---|---|---|
| `pipeline/` | Offline implementation, 2026-12-13; commands below | Live source certification and five-page manual lint acceptance pending |
| `skills/wordstat-sweep/scripts/wordstat_gate.py` | Offline threshold selftest PASS, 2026-12-13 | Standalone threshold reference only; pilot uses archive-only `yaall gate` |
| `skills/wordstat-sweep/scripts/collect_semantics.py` | Offline tests only: 7 tests PASS, 2026-12-13 | Excluded as a second collector; use `wsc` + `semcore` |
| `skills/yageo` | Offline tests only: 61 tests PASS, 2026-12-13 | JSON-LD/crawler lint candidate; manual validation on 5 Gosmax pages pending |
| `skills/yageo-audit` | Not verified | Excluded as a gate; site-specific paths and heuristic scores |
| `skills/mcp-skills-yandex` | Deferred, not verified | Scenario text only, not certified workflows |
| `mcp/yandex-metrika-mcp` | Frozen, not live verified | Not used; includes management writes |
| `mcp/yandex-webmaster-mcp` | Frozen, not live verified | Not used; Python adapter requires valid credentials and acceptance |
| `mcp/yandex-search-mcp` | Deferred, not verified | Wordstat wrapper; bypasses `wsc` quota accounting, not an approved collector |
| `mcp/yandex-direct-mcp` | Deferred, not verified | Advertising writes and spending are outside the pilot |
| `mcp/yandex-tracker-mcp` | Deferred, not verified | Outside the pilot |
| `mcp/yandex-360-mcp` | Deferred, not verified | Outside the pilot |
| `mcp/yandex-maps-mcp` | Deferred, not verified | Outside the pilot |
| `mcp/appmetrica-mcp` | Deferred, not verified | Outside the pilot |
| `mcp/yandexgpt-mcp` | Deferred, not verified | Outside the pilot |
| `mcp/yandex-speechkit-mcp` | Deferred, not verified | Outside the pilot |
| `upstream/yandex-search-mcp-server` | Deferred, not verified | Official web-search snapshot, not Wordstat; potentially paid |
| `upstream/yandex-cloud-mcp` | Deferred, not verified | Official Cloud documentation snapshot; outside the pilot |

## Reproduce Offline Checks

Run these from the repository root. No API keys are needed. The gate selftest exits
before loading `.env.local` or making requests; it tests thresholds, not HTTP/cache safety.

```powershell
python -B skills/wordstat-sweep/scripts/wordstat_gate.py --selftest
python -B -m unittest discover -s skills/wordstat-sweep/scripts -p test_collect_semantics.py
```

Expected results from 2026-12-13: `[selftest] OK` (thresholds 5000/2000),
`Ran 7 tests` / `OK`. The mocked 403 test prints `STOP: Wordstat 403`; this is
expected fixture output, not a live API failure.

YaGEO requires Python >=3.12 and its declared test extras. From `skills/yageo`,
install into an isolated environment, then run the existing full suite:

```powershell
python -m pip install -e ".[dev,mcp,pdf]"
python -B -m pytest tests/ -q -p no:cacheprovider
```

Observed: **61 passed, 1 warning** (`pymorphy2` uses deprecated `pkg_resources`),
Python 3.12.10 on Windows. The initial system-Python attempt failed at collection
with 11 missing-dependency errors and 1 skip; installing the declared extras in an
isolated environment resolved collection without source changes. Dependency
installation may download packages; the test suite uses local fixtures/mocks.

## Pipeline Layer

V1 is an offline-implemented Python >=3.12 evidence layer; final integrated tests
and live acceptance remain pending. Existing TypeScript MCP servers are legacy,
not used by this pilot; some include management writes. Read-only remote access
does not mean no local writes: CLI/MCP operations create artifacts and runlogs.

- [V1 contracts](pipeline/docs/contracts.md): envelope, immutable storage, legacy
  uncertainty, metrics, manual economics and external ledger proposals.
- [Runbook](pipeline/docs/runbook.md): exact CLI syntax with the existing prepared
  interpreter, offline recipes and separately approval-gated live stages.
- [Source evidence](pipeline/docs/sources.md): documented contracts versus unverified
  live semantics. Official product MCP availability remains unknown, not absent.
- [Site example](pipeline/examples/sites/gosmax.site.toml) and
  [manual monthly economics](pipeline/examples/economics.toml).

Default data root: `C:\Users\romim\yaall-data`, outside OneDrive and off D:.
V1 snapshots are immutable `snapshots/<service>/<site>/<month>/<captured>-<sha8>.json`
with `.json.sha256` and index entries; errors use `errors/`. Legacy monthly files
remain read-only inputs and adapt as partial. All operations, including refusals
and migration dry-run, log sanitized metadata at the permitted root only.

RSYA VAT/revenue semantics are unverified and currently block RPM; no bypass flag
exists. `metrika_rsya_pages` is optional and not implemented. Alice's production
format registry is empty, not an established export schema. Missing data, hours
and uncertain costs remain unknown. Income is accrual, not payout; whole-site
revenue is never allocated by PV share. No live request or ledger write is implied.

Credentials remain `YANDEX_RSYA_TOKEN`, `YANDEX_METRIKA_TOKEN`,
`YANDEX_WEBMASTER_TOKEN` through the process environment or explicit local
`<YAALL_DATA_DIR>/.env.local` (`pull --env` selects a file). No upward discovery,
token arguments or secret values in reports. Network defaults off and always
requires separate owner approval. The optional Python MCP remains stdio-only.

## End-to-End Scenario: Not Yet Accepted

The intended scenario is Wordstat gate -> human review -> Metrika read -> report.
**No end-to-end run date or verified live output is available.** Do not treat the
offline results above or a direct-API snapshot as MCP acceptance.

1. Obtain Wordstat data through the single `wsc` quota owner or an explicitly reviewed
   cache adapter. The current standalone gate can fall through to paid HTTP calls;
   it has no cache-only flag and is not connected to `wsc` accounting. Do not run
   `--gate` / `--gate-file` in the pilot until that boundary is implemented and approved.
2. Review top phrases, intent, overlap and seasonality manually. GO >=5000,
   MAYBE-PILOT 2000-4999 and RED/PIVOT <2000 are prefilter heuristics, not a go/no-go
   business decision. Broad phrases inflate demand; partial responses are not full demand.
3. If interactive MCP is needed, use the Python layer, not the frozen TS servers.
   Compare three authorized tool results with CLI snapshots for the same inputs.
   Offline delegation tests do not replace live source acceptance. Do not print
   account IDs, tokens, headers or unrelated domains in the acceptance log.
4. Record run date, source revision, period, completeness and PASS/FAIL for each
   comparison. Missing/error responses must not become zeros. Monthly RPM uses
   calendar-month `ym:pv:pageviews`; do not allocate site revenue to sections by PV share.

Live Wordstat acceptance remains a separately approved run of at most 6 calls,
through shared quota accounting. The local campaign deadline has expired and
pricing is unverified; this README does not authorize resuming collection.

## Source Delivery and Ownership

Use reviewed repository source, not an unverified `npx @theyahia/*` release.
For a component owned here, this source is authoritative for the pilot; published
packages may differ. See [source provenance](ИСТОЧНИКИ.md) for snapshot revisions.
Direct, Metrika and YaGEO are maintained here. Seven server sources remain live
elsewhere: Webmaster, Tracker, 360, Maps, AppMetrica, YandexGPT and SpeechKit.
Changes to those must be coordinated in both locations or not made here.
The Wordstat MCP snapshot originates in WWmcp; do not assume all sources are archived.

No MCP server has passed live acceptance in this run. Do not launch frozen TS
servers as a pilot workaround. Do not embed secrets in client JSON or enable
HTTP/remote MCP transport as part of this pilot.

## Credentials and Safety

The Python layer implements read-only tools; least-privilege credentials remain
necessary. Frozen TS Metrika exposes management writes and Logs API export;
a tool named "export" is not automatically read-only.

| Service | Variables / minimum access for the pilot |
|---|---|
| Metrika | `YANDEX_METRIKA_TOKEN`; `metrika:read`, only authorized counters |
| Webmaster | `YANDEX_WEBMASTER_TOKEN`; `webmaster:hostinfo` read access; current token validity not rechecked |
| RSYA statistics (`pipeline/`) | `YANDEX_RSYA_TOKEN`; statistics-only access to the required site |
| Wordstat skill | `YANDEX_SEARCH_API_KEY` + `YANDEX_FOLDER_ID`; dedicated Cloud service account, endpoint-specific minimum role |
| Official search snapshot | `SEARCH_API_KEY` + `FOLDER_ID`, without `YANDEX_`; remote snapshot documents `ApiKey` / `FolderId` headers, not enabled here |
| Other MCP servers / Cloud | Product-specific credentials; not provisioned or verified for this pilot |

Load pipeline secrets through its explicit environment/file loader described above.
The standalone gate has its own `load_env` that searches upward
from the working directory and script; MCP servers must not be assumed to load env
files automatically. Keep `.env.local` untracked and out of shared/synced folders.
Never log credentials, authorization headers, account IDs or other owners' domains.
Previously disclosed secrets are not known to be rotated; do not start background
tasks using them without the owner's decision.

Role instructions differ between snapshots: the skill names `search-api.executor`,
the official search snapshot names `search-api.editor` / `yc.search-api.execute`,
and Cloud search documentation names `search-api.webSearch.user`. These are not
interchangeable verified requirements. Check the actual endpoint's current docs;
on 403, stop and check billing as well as credentials/roles, rather than broadening access.

## Known Limitations

- `collect_semantics.py` includes MAX/Gosmax mappings. It is a reference, not the
  production semantic collector. `yageo-audit/SKILL.md` includes `D:/Yahia/...` paths
  and site-specific assumptions.
- EPOS scores, recommended schemas, content-length and RU social-profile checks are
  heuristics. They do not predict Alice/AI Search inclusion or justify a publishing gate.
  Only manually confirmed technical lint findings are candidates for reuse.
- Root [.github/workflows/ci.yml](.github/workflows/ci.yml) defines pipeline tests,
  existing MCP build/test, YaGEO tests and gate selftest. Nested workflows are inert snapshots:
  GitHub Actions does not execute workflows from nested `.github` directories.
  A workflow definition is not evidence of a successful current CI run.
- Official Metrika/Webmaster/Direct MCP availability is not established here.
  `upstream/*` contains snapshots, not a complete current official service catalog.
- Production repositories on `D:` are under a filesystem emergency pause. No writes,
  builds or production integration there until disk diagnostics permit them.
- Publication, IndexNow, account/OAuth changes, spending and paid API calls require
  explicit owner approval. No automatic publication or revenue import is enabled here.

## Upstream and Licenses

Do not edit `upstream/*`. Canonical sources remain at
[yandex-cloud/mcp](https://github.com/yandex-cloud/mcp) and
[yandex/yandex-search-mcp-server](https://github.com/yandex/yandex-search-mcp-server).
Snapshot provenance and update rules are in [ИСТОЧНИКИ.md](ИСТОЧНИКИ.md).

The collection's own `mcp/` and `skills/` code is MIT; see [LICENSE](LICENSE).
Yandex snapshots are Apache 2.0 with their own license files and [NOTICE](NOTICE).
