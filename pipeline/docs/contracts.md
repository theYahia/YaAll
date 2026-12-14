# V1 Data Contracts

Status: 2026-12-13, offline implementation; live acceptance pending. This document
describes local contracts, not authorization to access an account or publish data.
Official references and unresolved API semantics are in [sources.md](sources.md).
Operational recipes are in [runbook.md](runbook.md).

## Ownership

YaAll reads sources, preserves evidence and proposes reports. `wsc`/`semcore` own
demand collection and semantic cores. Humans own editorial decisions and release.
The external sxsi-site ledger and time records remain authoritative; YaAll does not
write them. Frozen TypeScript servers are not used; some expose management writes.
Read-only refers to remote account actions, not to local artifact creation.

## Snapshot Envelope

Persisted v1 JSON contains `schema_version: 1`, `service`, `site`, `period`,
`captured_at`, `source_revision`, `status`, `cost`, `data` and `warnings`.
`period` is `{from: YYYY-MM-DD, to: YYYY-MM-DD, tz: Europe/Moscow}`.
Payload metrics belong under `data`, not as conflicting top-level fields.
`captured_at` is a UTC capture/adaptation timestamp, not a month-end measurement.
`source_revision` records adapter, package version, code revision/dirty state,
API-contract reference and, where applicable, input hash/format. Unknown provenance
and price stay unknown (`null` in JSON), not invented values or zero cost.

Statuses are `ok`, `partial`, `no-data`, `error`. `ok` means the adapter's current
checks passed, not independent certification of the service or business result.
Error snapshots are evidence of failure, not zero-valued successful observations.

The writable root defaults to `C:\Users\romim\yaall-data`, selected explicitly by
`YAALL_DATA_DIR` when overridden. It must be local, outside OneDrive and not on D:.
Credentials, local outputs and raw responses do not belong in the repository.

```text
snapshots/<service>/<site>/<YYYY-MM>/<captured-UTC>-<sha8>.json
snapshots/<service>/<site>/<YYYY-MM>/<captured-UTC>-<sha8>.json.sha256
errors/<service>/<site>/<YYYY-MM>/<captured-UTC>-<sha8>.json
errors/<service>/<site>/<YYYY-MM>/<captured-UTC>-<sha8>.json.sha256
index/<service>/<site>/<YYYY-MM>/<captured-UTC>-<sha8>.json
```

SHA-256 covers original stored bytes, not reserialized JSON. Each index entry
contains path, hash, status and capture time. Existing artifacts are not replaced.
Selection prefers the latest `ok`, then latest `partial`; partial selection warns.
An explicit `--snapshot PATH` pins the input; `report rpm` and `report month` accept
it repeatedly. Do not pass conflicting snapshots for one service: the last wins.
Period locks contain PID, host and time; inspect before manually removing a stale
lock. Locks are not silently broken. V1 reads require an integrity sidecar.
Corrupt or incompletely published candidates are skipped with an explicit
`invalid_snapshot_skipped` warning when earlier valid evidence remains available.
Local input/output paths containing symlinks or junctions are rejected before
following descendants; this deliberately conservative v1 policy includes safe links.

## Legacy

The old layout `snapshots/<site>/<YYYY-MM>/<service>.json` remains readable without
rewriting the source. Legacy `ok` becomes `partial`, with
`legacy_provenance_unverified`; adaptation time does not establish original capture
time or completeness. Original input SHA-256 is retained in provenance.

`migrate --source PATH` defaults to dry-run. The migration function creates no
directories or transformed artifacts without `--apply`. Apply copies into v1,
never deletes/replaces the legacy input, checks that input bytes did not change,
and recognizes earlier copies by original input hash.

**CLI logging exception:** the CLI records the migration operation even in dry-run.
Thus "dry-run has no writes" means no snapshot/output transformation, not literally
no filesystem writes. Recording can create runlog and lock directories even when
no runlog exists. This is the explicit narrow exception needed by the all-operations
logging requirement; do not describe the CLI invocation as completely write-free.

## Site Configuration

`--config PATH` accepts local TOML or JSON, never credentials. Fields are `site`,
`metrika_counter_id`, `webmaster_host`, `timezone`, `lint_allowed_hosts` and ordered
`sections` with `name`, `match` (`prefix` or `regex`) and `pattern`.
First matching rule wins; unmatched paths are `other`. Only `Europe/Moscow` is
supported in v1. Configuration records intended identity, not live access proof.
See [Gosmax example](../examples/sites/gosmax.site.toml).

## Metrics

- RSYA: accrued RUB revenue, not payout. `partner_wo_nds` and VAT accounting are
  unverified integration candidates. The adapter preserves usable evidence as
  partial with `vat_basis_verified: false`; RPM is blocked until accepted live
  semantics are implemented. There is no CLI bypass or "accept VAT" flag.
- Metrika: `ym:pv:pageviews`; canonical pageviews require explicit unsampled data
  and reconciliation of paginated URLPath sections against an independent total.
  Sections describe traffic only. Never allocate whole-site revenue by PV share.
- RPM: accrued RUB revenue / canonical pageviews * 1000, rounded to two decimals.
  Both sources must be v1 `ok`, same site, exact calendar month and MSK timezone;
  VAT basis must be verified, section reconciliation true, sampling false and PV
  positive. Missing/partial/error or zero-denominator inputs do not yield an RPM.
- Webmaster: indexing history is dated evidence, not additive daily traffic.
  Popular-query observations are top-limited, not total site demand. A current
  summary is not a historical month-end snapshot. Official dashboard indicators
  have not been fetched or live-compared here.
- `metrika_rsya_pages` is an optional reserved service identifier only; its adapter
  and CLI pull are NOT implemented. Page/section revenue attribution is unavailable.
- Alice visibility is optional local export evidence, not visits or revenue.
  The production format registry is empty. No official column schema is assumed;
  all current imports are unsupported until a real format is reviewed/registered.

Open/future calendar months require explicit `--allow-incomplete` for pull and
remain partial. The flag does not certify a closed month or bypass metric checks.

## Reports And Economics

`report rpm` prints a result; monthly and experiment commands additionally
create immutable reports and their SHA-256 sidecars under `reports/`.
Experiment cards are Markdown only with a SHA-256 sidecar; monthly reports have
both Markdown and JSON. Lint uses `run_status: completed|aborted|error` independently
of findings; incomplete sitemap traversal is `status: partial`. `--fail-on error`
changes the exit code to 2 for error-severity findings, without calling execution
itself a failure.
Monthly/experiment artifacts retain input provenance and uncertainty reasons;
monthly metrics include definitions and periods. RPM JSON reports metric checks.
Inspect per-metric values and economics even if a report status is `ok`: that status
alone does not prove hours/costs are complete or a profitable intervention occurred.

Monthly economics are manual TOML inputs at `inputs/<site>/<YYYY-MM>.toml`.
`owner_hours` must be positive; `direct_costs` must be an explicitly known list of
RUB amounts. Omission means unknown. TOML has no `null`; omit unknown fields.
`direct_costs = []` is only a confirmed absence of direct costs, never an unknown
cost placeholder. See [economics example](../examples/economics.toml).
Net/hour is `(accrued revenue - direct costs) / actual owner hours`; without these
inputs it is not computed. No external time JSON schema has been confirmed.

Experiments accept the exact existing experiment-card template, non-overlapping
`YYYY-MM` or `YYYY-MM..YYYY-MM` baseline/measurement windows, and optional
`--pages-from` candidate reference (not measured page attribution). Results are
whole-site observations, not causal proof. Owner approval fields stay human-owned.

## Ledger Proposals

Confirmed external JSONL fields: `id`, `ts`, `kind`, `project`, `category`, `source`,
`amountRub`, `note`. Command contract: `npm run ledger:add --` followed by explicit
`--id`, `--ts`, `--kind`, `--project`, `--category`, `--source`, `--amount`, `--note`
arguments. YaAll emits an argument array; it never executes the command.
Accrual ID is `rsya-<project>-<YYYY-MM>`; timestamp is MSK month-end expressed in UTC.
Duplicate IDs return `duplicate` with no new entry/command. Missing, unreadable or
malformed ledger blocks the proposal. Payout is not a second accrual. Proposals are
local artifacts only; actual ledger changes require separate owner authorization.

## Niche-To-Site Projects

Status: 2026-12-13, offline implementation (plan `1797174591657-unified-site-pipeline-dogs`).
Stage order: `lessons → idea → demand → serp → economics → plan → (legal ∥ scaffold) →
content → prelaunch → launch → measure → (monetize_m2 ∥ upsell_m3 ∥ improve) → harvest`.

```text
projects/<id>/yaall.project.toml              current manifest (schema yaall.project.v1)
projects/<id>/manifests/<stamp>-<sha8>.toml   every manifest version, immutable
projects/<id>/stages/<stage>/<stamp>-<sha8>.(json|md) + .sha256
projects/<id>/journal.jsonl                   append-only; each line carries prev_sha256
projects/<id>/rounds/round-N.(md|json)        improve output, immutable
```

- `project advance` without evidence, with malformed evidence or with unmet
  dependencies exits 2. Evidence with no measured basis (`NO-DATA`) exits 3.
- Owner-gated stages (idea, serp, economics, plan, legal, content, launch, M2, M3,
  improve, harvest) stay `awaiting_approval` until `project approve --note`.
- `NO-GO` at demand or economics, or an approved improve round with
  `decision = stop`, stops the project; that is a valid outcome. Only `harvest`
  stays open after a stop.
- Demand never proves absence from incomplete data: a non-GO verdict with any
  cluster lacking frequency, or a semcore status other than `ok`, is `NO-DATA`.
- Economics is `NO-DATA` while costs (owner hours, hour value, direct costs) are
  unknown, even if the owner wrote `decision = "GO"`. `NO-GO` requires a model
  for every channel in `planned_channels` (default m1, m2, m3).
- Plan evidence must have `status = ok` and no error findings; topics on
  excluded clusters are errors in `plan build` and in validation.
- Editing the manifest or evidence outside YaALL is detected (hash mismatch).
- The manifest reads the v1 `site.toml` format (`--from-site`). Counter `108771128`
  belongs to Gosmax and is refused for any other project.
- Demand reads `semcore` output (`clusters.csv`, `page_map.csv`, `manifest.json`);
  no second collector. `health_gate`, risk-zone stems and navigational clusters are
  excluded. Seasonality is `null` until measured.
- Economics ranges are decimal strings `{min, base, max}`; unknown inputs give
  `null` per channel. M2 is modelled but starts only after the owner audience gate.
- Prelaunch gate is deterministic only (no YaGEO/EPOS score, no LLM). Browser QA
  that did not run is `skipped`, the report is `partial` and the stage stays open.
  An owner-recorded `yaall.browser-qa.v1` run bound to `dist_sha256` closes it.
  Every published article must match its owner approval record (SHA-256).
- Blank affiliate clicks/conversions and blank sale refunds are unknown (`null`,
  `partial`), never zero. Owner hours come from the `time` snapshot, falling back
  to `inputs/<site>/<month>.toml`; if both exist and disagree, hours are `null`.
- New snapshot services: `affiliate` (CSV `date,network,offer,clicks,conversions,
  commission_rub,status`), `sales` (CSV `date,order_id,product,amount_rub,refund_rub,
  receipt_id`) and `time` (`time.jsonl`, schema unconfirmed → always `partial`).
  The channel report splits M1/M2/M3; inactive channels are excluded, missing
  active ones make the total `null`.
- Lessons (`yaall/lessons/lessons.toml`) each cite evidence and bind to a
  registered deterministic check or `manual`.
- Vendors (`инструменты/YaALL/vendor.toml`): class A auto-activates only after
  a green compatibility test (for gstack it includes every automatic gstack-ru
  role); the first install must match `license_expected`; later license/major
  changes block; versions are full git ids inside the vendor root; class B is manual;
  class C produces a drift report only; class D is frozen. Remote fetch needs
  `--allow-network`. `gstack-ru/` is own code with dated, source-cited checklists.

## Operations

All CLI/MCP operations, including refusals, must be logged at the permitted root.
`runlog.jsonl` records UTC time, operation/service/site/period, status, exit code,
network state (`allowed`, `denied`, `not_used`), request count, HTTP statuses, row
count, artifact path/hash, cost and safe error code. No argv, tokens, headers or raw
remote bodies. Unknown price stays unknown. If the root is forbidden/unwritable,
report runlog unavailable; never fall back to a different directory.

Exit codes: `0` successful/proposed/duplicate; `2` error/refused/blocked;
`3` partial/no-data. CLI JSON and individual reasons remain authoritative detail.
Network flags default off and are consent guards, not grants of owner permission.
HTTP 401/403 stops; no account, verification, recrawl, publication or billing writes.
