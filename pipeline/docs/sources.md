# Official API Sources and Stage 0 Decisions

Checked: **2026-12-13**. Scope: stage 0 of the YaAll integration-layer plan.
Only public official documentation and the official Yandex Cloud MCP catalog
were fetched. No authenticated API, live statistics, account discovery, page
lint, credential operation, or production filesystem operation was performed.
API URLs below describe contracts; listing them does not mean they were called.

V1 local implementation contracts: [contracts.md](contracts.md). Command recipes:
[runbook.md](runbook.md). This update read local source only, made no network
requests and does not refresh the earlier documentation-verification date.

## V1 Implementation Boundaries

- New persisted evidence uses the v1 envelope, immutable captured/hash filenames,
  exact-byte SHA-256 sidecars and index entries. Legacy reads do not certify
  original capture/completeness and remain partial when previously `ok`.
- RSYA currently requests daily rows within an exact calendar month, then sums
  accrued amounts. The monthly `date|month` recipe described below is a documented
  alternative, not the adapter's present grouping. Metric ID, response currency
  shape, date encoding and VAT still require an authorized real fixture. The
  adapter deliberately marks unverified VAT partial and RPM rejects it; no flag
  bypasses this acceptance requirement.
- Metrika uses independently requested monthly PV and paginated URLPath sections.
  Sampling and reconciliation must be checked. Ordered site configuration is a
  local classification policy, not a verified live counter/site mapping.
- Webmaster resolves user and exact verified host, reads in-search history and
  popular queries, and hashes query text in output. Current summary evidence, when
  available, must be labelled `summary_scope: current`, never historical; unavailable
  indexability stays unavailable. Official aggregate query metrics are not fetched.
  The endpoint table below is a documentation inventory, not a list of all calls.
- `metrika_rsya_pages` is optional and NOT implemented. No page/section revenue or
  official Alice dashboard metrics have been fetched. The Alice local importer
  has an empty production format registry; no official export schema is claimed.
- Frozen TS servers are not pilot dependencies. Availability of an official
  Metrika/Webmaster/Direct product MCP remains unestablished. The local Python
  stdio MCP exists provisionally and delegates to the same adapters; its presence
  is not official certification or evidence of live CLI/MCP parity.

## Evidence Levels

- **Documentation verified** means the linked official page describes the contract.
- **Project policy** means a deliberate integration choice, not an API guarantee.
- **Live fixture unverified** means no authorized, sanitized account response was
  obtained or validated in this research. Documentation examples are synthetic
  contract examples, not live fixtures or proof of historical business results.

## RSYA Statistics2

Official discovery and contracts, checked on the date above:

- [Partner support index](https://yandex.ru/support/partner/ru/llms.txt).
- [Statistics API index](https://yandex.ru/dev/partner-statistics/doc/ru/llms.txt).
- [Resource invocation and response formats](https://yandex.ru/dev/partner-statistics/doc/ru/concepts/method-call.md).
- [OAuth access](https://yandex.ru/dev/partner-statistics/doc/ru/concepts/access.md).
- [Report method](https://yandex.ru/dev/partner-statistics/doc/ru/reference/statistics-get2.md).
- [Report construction, grouping and filter grammar](https://yandex.ru/dev/partner-statistics/doc/ru/reference/report.md).
- [Statistics tree and field discovery](https://yandex.ru/dev/partner-statistics/doc/ru/reference/statistics-tree2.md).

### Request Contract

Use `GET https://partner.yandex.ru/api/statistics2/get.json` and
`Authorization: OAuth <token>`. JSON must be selected explicitly by `.json`
or an appropriate `Accept` header; the generic resource contract defaults to XML.
`lang=ru` or `lang=en` is required.

| Parameter | Documentation-verified meaning |
|---|---|
| `period` | An explicit interval uses the parameter twice: `period=2026-11-01&period=2026-11-30`. Relative periods also exist; avoid them for reproducible snapshots. |
| `field` | Metric identifier from the statistics tree's `fields`. Repeat the parameter for multiple metrics, rather than joining them with commas. |
| `dimension_field` | Grouping identifier and selector, such as `date\|day`; `date` supports `day`, `week`, `month`, and `year` in the documented tree. For the monthly recipe use `date\|month`. |
| `entity_field` | Entity grouping such as `domain` or `page_id`; repeat it for multiple entity groupings. Domain is not a metric or the time dimension. |
| `filter` | JSON-encoded filter expression, for example `["domain","=","example.test"]`. This is not Metrika's filter string grammar. |
| `limits` | JSON-encoded pagination object, documented example `{"limit":50,"offset":0}`. Offset starts at zero in the example. |
| `order_by` | JSON array such as `[{"field":"date","dir":"asc"}]`; directions `asc` and `desc`. |
| `stat_type` | `main` for the main statistics report, also the documented default. |
| `currency` | `RUB`, `USD`, or `EUR`; default `RUB`. |
| `timezone` | Named zone, default `Europe/Moscow` (UTC+03:00). Explicit Moscow is the monthly pilot policy. |
| `vat` | Include or exclude VAT. The correct accounting treatment must be agreed and recorded; this research does not establish it from an account fixture. |

Filter conjunction is exactly
`["AND",[["domain","=","example.test"],["page_id","=","123"]]]`.
`OR` has the same nested expression-list layout. `IN` takes an array as its
third element, for example `["page_id","IN",["123","124"]]`.
Supported operators depend on field type in `entity_filter_fields`.

**Pagination boundary:** `limits` is not separate `limit` and `offset` query
parameters. Continue until `data.is_last_page` is true. The reviewed report,
tree and construction pages do not state a numeric maximum or default page
size. The example value 50 is not evidence of a maximum. Any client page-size
or page-count safety cap is project policy, not a verified service limit.

**Revenue identifier boundary:** the static contract delegates available metric
IDs to `GET /api/statistics2/tree.json`, under `data.tree[].fields`, and entity
and filter availability to `entity_fields` and `entity_filter_fields`.
The reviewed examples verify `shows`, `hits`, and `hits_render`, but do not
establish `partner_wo_nds` as the correct current account revenue metric.
Treat that identifier as an unverified integration candidate until an authorized
sanitized tree/report fixture verifies its ID, meaning, currency and VAT treatment.
No tree endpoint was called during stage 0.

### Response Contract and the Result Ambiguity

The official method page explicitly shows this shape. The metric and values
here are illustrative documentation-derived structure, not a live fixture:

```json
{
  "data": {
    "currencies": [{"code": "RUB", "id": "2"}],
    "dimensions": {
      "date": {"index": 1, "title": "Date", "type": "date"}
    },
    "measures": {
      "shows": {"index": 3, "title": "Shows", "type": "number", "unit": "count"}
    },
    "periods": [["2026-11-01", "2026-11-30"]],
    "points": [
      {"dimensions": {"date": ["2026-11-01"]}, "measures": [{"shows": 1}]}
    ],
    "is_last_page": true,
    "total_rows": 1,
    "totals": {"2": [{"shows": 1}]},
    "report_title": "Illustrative report"
  },
  "result": "ok"
}
```

- Report content is under top-level `data`, never under `result.data`.
- `result` is a sibling scalar status (`ok` or `error`), not an object wrapper.
- `points` is an array; each point has a `dimensions` object and a `measures`
  **array of metric objects**, not a metric object or a currency-keyed object.
- The official daily example represents `dimensions.date` as an array of date
  strings and an entity such as `page_level` as a scalar string. The precise
  monthly date-array contents need a live fixture; do not invent a monthly encoding.
- `totals` is keyed by currency ID and contains arrays of metric objects. The
  example maps ID `2` to `RUB`; use the returned currency metadata rather than
  interpreting all numeric keys or all measures as rubles.
- `total_rows` appears in the full example even though the short skeleton omits it.
  `is_last_page` is the documented pagination completion flag.
- The plan's phrase "no result wrapper" is correct only as a nesting warning.
  A claim that the live response omits the `result` field is **not verified** by
  these docs, which explicitly include it. Supporting an absent status scalar
  must not weaken validation of `data`, points, measures or pagination metadata.
- A synthetic test using this schema validates parsing, not current live schema
  parity. Unknown response shapes, missing revenue, errors and incomplete pages
  must never silently become zero revenue.

## Metrika Monthly Pageviews

Official contracts, checked on the date above:

- [API index](https://yandex.ru/dev/metrika/ru/llms.txt).
- [Reporting table endpoint](https://yandex.ru/dev/metrika/ru/stat/openapi/data_1.md).
- [Hit-level basic metrics](https://yandex.ru/dev/metrika/ru/stat/metrics/hits/basic.md).
- [URL dimensions and matching operators](https://yandex.ru/dev/metrika/ru/stat/attributes/hits/pageview/url.md).
- [Sampling](https://yandex.ru/dev/metrika/ru/stat/sampling.md).
- [Authorization and scopes](https://yandex.ru/dev/metrika/ru/intro/authorization.md).

Use `GET https://api-metrika.yandex.net/stat/v1/data` with OAuth authorization,
an explicitly authorized counter in `ids`, and `metrics=ym:pv:pageviews`.
The metric is documented as the integer number of pageviews during the report
period. Do not substitute visits or a visit-level pageview metric for this recipe.

For a November 2026 report, the project recipe is `date1=2026-11-01` and
`date2=2026-11-30`, the first and last calendar dates, not a rolling 30-day window.
Set `timezone=+03:00`; the plus must be URL-encoded as `%2B`. Unlike RSYA,
Metrika documents an **offset**, not `Europe/Moscow`, for this parameter.
If omitted, timezone defaults to the counter's timezone, not necessarily Moscow.
This parameter controls both the reporting period and time-related dimensions.

Request `accuracy=full` (also documented as `1`). Default accuracy is `medium`.
Validate and retain `sampled`, `sample_share`, `sample_size`, `sample_space`, and
`data_lag`; requesting full accuracy is not a substitute for checking the response.
A sampled result is not certified exact monthly PV.

The response is a top-level object with `query`, `data`, `total_rows`, `totals`,
sampling fields, and optional other metadata. `data` is an array of rows, each
with `dimensions` (an array of objects with `name` and possibly `id`) and
`metrics` (an array of numbers in requested metric order). `totals` is also a
numeric array, not a keyed metric object. There is no `result` wrapper.
The metric's semantic integer type still needs validation against generic JSON
number fields; missing, non-finite, negative or fractional PV must not become zero.

Pagination differs from RSYA: `limit` is a separate query parameter, default
100 and maximum 100000; `offset` is one-based, default 1. Metric and dimension
limits are 20 and 10 respectively. `total_rows_rounded` indicates a rounded row
count; do not assume an exact completeness bound when it is true.

For section reports, URL dimensions such as `ym:pv:URLPath` and
`ym:pv:URLPathLevel2` are documented. `URLPath` excludes query and fragment;
`URLPathLevel2` includes the protocol/domain and first path segment in the
official example. Domain filtering can use exact `ym:pv:URLDomain` matching.
The project must define non-overlapping section rules and not infer revenue
shares from section PV. `metrika:read` is the documented reporting scope;
write scopes and management changes are not required by this recipe.

## Webmaster V4 Read Flow

Official contracts, checked on the date above:

- [API index](https://yandex.ru/dev/webmaster/doc/ru/llms.txt).
- [Version guidance](https://yandex.ru/dev/webmaster/doc/ru/concepts/versions.md).
- [Current user](https://yandex.ru/dev/webmaster/doc/ru/reference/user.md).
- [User hosts](https://yandex.ru/dev/webmaster/doc/ru/reference/hosts.md).
- [Current site summary](https://yandex.ru/dev/webmaster/doc/ru/reference/host-id-summary.md).
- [Indexing history by HTTP status](https://yandex.ru/dev/webmaster/doc/ru/reference/hosts-indexing-history.md).
- [In-search page history](https://yandex.ru/dev/webmaster/doc/ru/reference/hosts-indexing-insearch-history.md).
- [Popular search queries](https://yandex.ru/dev/webmaster/doc/ru/reference/host-search-queries-popular.md).
- [Aggregate query history](https://yandex.ru/dev/webmaster/doc/ru/reference/host-search-queries-history-all.md).
- [Authorization](https://yandex.ru/dev/webmaster/doc/ru/tasks/how-to-get-oauth.md).

The documentation introduction currently labels the collection version 4.1,
while these specific documented resource paths remain `/v4/`. Do not rewrite
all paths to `/v4.1/` from the collection version label.

All following requests are GETs to `https://api.webmaster.yandex.net`:

| Path | Documentation-verified response and boundaries |
|---|---|
| `/v4/user` | `{"user_id":1}`. Discover the token owner's numeric ID; do not hard-code a different user's ID. |
| `/v4/user/{user-id}/hosts` | `{"hosts":[{"host_id":"...","ascii_host_url":"...","verified":true,...}]}`; may include `unicode_host_url` and `main_mirror`. Resolve the exact authorized site, not a hostname substring. |
| `/v4/user/{user-id}/hosts/{host-id}/summary` | Top-level `sqi` (int32), `excluded_pages_count` and `searchable_pages_count` (int64), `site_problems` grouped by severity in the example. No period parameters; this is a current snapshot, not a historical month-end summary. |
| `/v4/user/{user-id}/hosts/{host-id}/indexing/history` | `date_from` and `date_to` datetime parameters; `{"indicators":{"HTTP_2XX":[{"date":"...","value":1}]}}`. Other status categories are `HTTP_3XX`, `HTTP_4XX`, `HTTP_5XX`, `OTHER`. Default period is the current day. |
| `/v4/user/{user-id}/hosts/{host-id}/search-urls/in-search/history` | Explicit `date_from` and `date_to`; `{"history":[{"date":"...","value":1}]}`. Value is int64 pages in search; date is the search update time. Default period is the current day. |
| `/v4/user/{user-id}/hosts/{host-id}/search-queries/all/history` | Explicit `date_from`, `date_to`; repeated `query_indicator` can select `TOTAL_SHOWS`, `TOTAL_CLICKS`, `AVG_SHOW_POSITION`, `AVG_CLICK_POSITION`. Response `{"indicators":{"TOTAL_SHOWS":[{"date":"...","value":100.0}]}}`. Defaults to the last week if dates are omitted. |
| `/v4/user/{user-id}/hosts/{host-id}/search-queries/popular` | Required `order_by=TOTAL_SHOWS` or `TOTAL_CLICKS`; supports `query_indicator`, `device_type_indicator`, explicit dates, `offset` (minimum/default 0) and `limit` (1-500, default 500). |

Popular-query response shape:

```json
{
  "queries": [
    {"query_id": "example", "query_text": "example", "indicators": {"TOTAL_SHOWS": 1.0}}
  ],
  "date_from": "2026-11-01",
  "date_to": "2026-11-30",
  "count": 1
}
```

The `count` table specifies int32 although the documentation example quotes it
as a string. Treat this as a documented inconsistency requiring a real fixture,
not proof that either representation is the only live one.
The popular-query introduction describes a top-3000 last-week collection, while
the parameter table supports explicit dates. Returned `date_from` may be later
and `date_to` earlier than requested when data is unavailable. Paginating that
collection does not establish complete monthly demand. Validate the returned
period and mark narrowed or capped coverage partial. Indicators can be absent
when undefined; absence is not zero.

These JSON responses have no `result` wrapper. Preserve timestamp offsets;
do not label an undated current summary a November snapshot or sum a stock of
indexed pages over daily dates. Discover and encode `host_id` as a path segment
instead of constructing it from an assumed protocol/port. Unknown host, missing
verification/data, and authorization failures are distinct from an empty report.
The generic OAuth guide includes both host-info and verification permissions;
it is not permission to request verification writes or broaden the read-only
pilot's scope. A new valid token and authorized live acceptance remain owner gates.

## Official MCP Availability

Evidence checked on 2026-12-13:

- [Official Metrika documentation index](https://yandex.ru/dev/metrika/ru/llms.txt).
- [Official Webmaster documentation index](https://yandex.ru/dev/webmaster/doc/ru/llms.txt).
- [Official Direct documentation index](https://yandex.ru/dev/direct/doc/ru/llms.txt).
- [Official Yandex Cloud MCP catalog](https://github.com/yandex-cloud/mcp#available-mcp-servers).

| Product | Official MCP existence | Official read-only MCP verified | Decision |
|---|---|---|---|
| Metrika | Unknown | No | No official product MCP was established in the checked sources. Do not select a guessed endpoint or certify a third-party server. |
| Webmaster | Unknown | No | Same bounded conclusion; API availability does not establish MCP availability. |
| Direct | Unknown | No | Same bounded conclusion. Advertising writes and spend remain outside this pilot regardless. |

The official Cloud catalog lists Cloud infrastructure, documentation/search,
serverless and data-platform servers; it did not establish a Metrika, Webmaster
or Direct product MCP in the reviewed listing. This is a Cloud catalog, not a
proven exhaustive catalog of every Yandex product. An unlisted product or missing
index entry is **not proof of nonexistence**. A documentation-search MCP is also
not a product's statistics/account MCP.

Stage 0 therefore does not trigger the plan's "reuse confirmed official read-only
MCP" branch. Keep direct API adapters as the data path. A project-owned read-only
MCP was a later conditional integration choice at stage 0; the provisional local
Python layer is now implemented offline, not enabled by this document or live
accepted. Revisit the decision if an authoritative product MCP
announcement or contract is found; verify tools, permissions and data parity first.

## Live Acceptance Still Pending

- Sanitized RSYA tree and report fixtures, correct revenue metric, VAT treatment,
  monthly date encoding, pagination and optional scalar-status behavior.
- Metrika counter/site mapping, response sampling and authorized monthly PV parity.
- Webmaster token/user/host resolution and human comparison of returned indicators;
  current summary and historical values must remain separately labelled.
- The plan's historical revenue, PV and RPM targets have not been reproduced by
  this documentation-only research and must not be claimed as stage 0 results.

No commits, live API requests, page lint, or writes to `D:` are authorized by this
source note. Offline synthetic fixtures must be labelled as such until replaced
or supplemented by separately approved sanitized live fixtures.
