# V1 Runbook

Status: 2026-12-13. Recipes below are documentation, NOT network, credential,
publication, spending, installation or deployment authorization. Live acceptance
remains pending; offline results are in [acceptance.md](acceptance.md). Do not access D:, secrets or
snapshots in the synchronized Gosmax documentation tree as writable sources.

## Local Entry Point

Run from `инструменты/YaALL/pipeline`. The prepared environment already exists;
no install is needed. In the examples, `$Python`, `$Config` and `$Template` are
PowerShell variables, and uppercase placeholder paths must be replaced with
explicitly authorized local C: inputs. Do not run placeholder recipes blindly.

```powershell
$Python = 'C:\Users\romim\AppData\Local\Temp\kilo\yaall-acceptance-20261213\Scripts\python.exe'
$Config = '..\..\..\проекты\gosmax\yaall.site.toml'
$Template = '..\..\..\проекты\gosmax\_снимок\templates\experiment-card.md'
& $Python -B -m yaall.cli --help
```

`$Config` records counter `108771128` from the historical night-runbook mapping
(lines 192-200), not a newly verified live counter/site association. Rules are
ordered blog `/blog/`, then catalog `/catalog/`, then implicit `other`.
Webmaster host is exactly `https://gosmax.ru:443`; lint allowlist is `gosmax.ru`.
Review source identity and access separately during owner-approved acceptance.

The default data root is `C:\Users\romim\yaall-data`; an approved
`YAALL_DATA_DIR` override must remain outside OneDrive and off D:. All operations
write sanitized run metadata there, including refusal and migration dry-run.
If the root is invalid or unwritable, stop and report runlog unavailable, never
silently use another folder. See [contracts](contracts.md) for the logging exception.

## Offline Evidence

Archive gate reads existing `wsc` evidence, not a new collection:

```powershell
& $Python -B -m yaall.cli gate --archive C:/AUTHORIZED/archive --project gosmax --seed 'MAX'
& $Python -B -m yaall.cli lint --url https://gosmax.ru/blog/EXAMPLE/ --html C:/AUTHORIZED/page.html --robots C:/AUTHORIZED/robots.txt --sitemap C:/AUTHORIZED/sitemap.xml
```

Optional `gate --db PATH` opens the existing archive SQLite read-only. Missing
demand is `NO-DATA`, not zero. Gate thresholds and lint findings are heuristics,
not publishing approval or predictions of Alice inclusion. Offline HTML may be
stale; manual review of five approved Gosmax pages is still required.

## Approval-Gated Pulls

Each live stage requires a separate explicit owner decision. No live command was
executed for this documentation update. Credentials must already be provisioned
through the existing explicit loader, never pasted into arguments or reports.

```powershell
& $Python -B -m yaall.cli pull rsya --site gosmax.ru --month 2026-11 --config $Config --allow-network
& $Python -B -m yaall.cli pull metrika --site gosmax.ru --month 2026-11 --config $Config --allow-network
& $Python -B -m yaall.cli pull webmaster --site gosmax.ru --month 2026-11 --config $Config --allow-network
& $Python -B -m yaall.cli lint --url https://gosmax.ru/blog/EXAMPLE/ --config $Config --allow-network
```

For an explicitly approved incomplete-month investigation, append
`--allow-incomplete` to `pull`; the result remains partial. Do not use it to certify
a monthly result. An HTTP 401/403 is a stop, not permission to broaden scopes or
replace shared OAuth settings. Network consent defaults off. Page GETs need
their own approval and host allowlist; no redirects/private destinations workaround.

Acceptance order: verify RSYA revenue ID, response currency, date/pagination and
VAT/accrual semantics; compare Metrika month/site/PV, sampling and section totals;
then verify Webmaster access and dated coverage. Record source revision, hashes,
time, period and comparison outcome without IDs/credentials/raw account bodies.
The current RSYA adapter deliberately returns partial for unverified VAT and
blocks RPM. There is no bypass flag; do not hand-edit an artifact to manufacture
`ok`. Historical reference numbers are not live acceptance targets proven here.

## Reports

Repeated `--snapshot` selects explicit hashed v1 artifacts. Use one per service.
`--rsya PATH` and `--metrika PATH` are also supported for RPM/month reports.

```powershell
& $Python -B -m yaall.cli report rpm --site gosmax.ru --month 2026-11 --snapshot C:/AUTHORIZED/rsya.json --snapshot C:/AUTHORIZED/metrika.json
& $Python -B -m yaall.cli report month --site gosmax.ru --month 2026-11 --snapshot C:/AUTHORIZED/rsya.json --snapshot C:/AUTHORIZED/metrika.json --snapshot C:/AUTHORIZED/webmaster.json
& $Python -B -m yaall.cli report experiment --site gosmax.ru --card-template $Template --experiment gosmax-pilot --baseline 2026-10 --measure 2026-11
```

Without explicit snapshot paths, RPM/month select available local evidence.
For reproducibility, pin the required monthly sources explicitly. Each supplied v1
JSON must retain its adjacent `.json.sha256`. Missing sources stay unknown.
Month creates Markdown, JSON and sidecars under `reports/<site>/<YYYY-MM>/`;
experiment artifacts also stay under the approved data root's `reports/` tree.
RPM prints JSON plus a runlog entry. Experiment ranges accept
`--baseline 2026-08..2026-10 --measure 2026-11..2027-01`, require no overlap and
do not prove causation. Optional `--pages-from PATH` is a candidate reference only.

Prepare real monthly hours and known costs using [economics.toml](../examples/economics.toml)
at `<YAALL_DATA_DIR>/inputs/gosmax.ru/2026-11.toml`. Omit unknown fields; TOML has
no `null`. Never turn missing hours or uncertain pricing into zero. Report status
is not proof of complete economics. No external time-record JSON schema is assumed.

## Imports And Migration

```powershell
& $Python -B -m yaall.cli import alice-visibility --site gosmax.ru --period 2026-11 --file C:/AUTHORIZED/visibility.csv --format APPROVED_FORMAT_ID
& $Python -B -m yaall.cli migrate --source C:/AUTHORIZED/legacy-snapshots
# Only after reviewing the plan and approving local output writes:
& $Python -B -m yaall.cli migrate --source C:/AUTHORIZED/legacy-snapshots --apply
```

Alice's production registry is currently empty: there is NO usable approved format
ID. The import recipe therefore describes syntax, not a working official schema.
Unsupported files fail closed; do not infer columns or call diagnostics official
visibility measurements. Migration dry-run does not transform/write snapshots,
but the CLI logs its invocation. Apply only copies and preserves original inputs.
Legacy reads stay partial with provenance uncertainty and cannot certify RPM.

## Niche-To-Site Projects

Each command prints JSON and logs to `runlog.jsonl`. `--advance` attaches the
produced evidence to the stage; owner stages then need `project approve`.

```powershell
& $Python -B -m yaall.cli project new dogs --niche '...' --title '...' --species dog --repo-path C:/.../проекты/dogs/site --risk-zone 'медицина'
& $Python -B -m yaall.cli project update dogs --from-toml C:/.../manifest-update.toml
& $Python -B -m yaall.cli lessons apply dogs
& $Python -B -m yaall.cli project advance dogs idea --evidence brief.md
& $Python -B -m yaall.cli project approve dogs idea --note 'ok'
& $Python -B -m yaall.cli niche card dogs --semcore C:/Users/romim/wordstat-ecosystem/research/semcore/pets --out card.json --advance
& $Python -B -m yaall.cli serp draft dogs --card card.json --out serp.md        # fill TODO, then advance serp
& $Python -B -m yaall.cli economics model dogs --card card.json --inputs econ.toml --out econ.json --advance
& $Python -B -m yaall.cli plan build dogs --card card.json --layout layout.json --out plan.json --advance
& $Python -B -m yaall.cli legal check dogs --answers legal.toml --out legal.json --advance
& $Python -B -m yaall.cli scaffold create dogs --overrides site-overrides.json
& $Python -B -m yaall.cli scaffold build dogs [--install --allow-network] --out build.json --advance
& $Python -B -m yaall.cli content promote dogs ARTICLE.md --to facts|draft|edited
& $Python -B -m yaall.cli content approve dogs ARTICLE.md --note 'факты проверены'
& $Python -B -m yaall.cli content evidence dogs --out content.json --advance
& $Python -B -m yaall.cli prelaunch run dogs --out prelaunch.json [--qa-evidence qa.json] --advance
& $Python -B -m yaall.cli launch checklist dogs --answers launch.toml --out launch.json --advance
& $Python -B -m yaall.cli measure import-affiliate|import-sales|import-time dogs --month 2027-01 --file FILE
& $Python -B -m yaall.cli measure report dogs --month 2027-01 --advance
& $Python -B -m yaall.cli monetize audience-gate dogs --month 2027-06
& $Python -B -m yaall.cli improve round dogs --number 1 --report REPORT.json --decision continue --drafts drafts.json --advance
& $Python -B -m yaall.cli harvest propose dogs --round round-1.json        # records harvest evidence
& $Python -B -m yaall.cli project approve dogs harvest --note 'ok'
& $Python -B -m yaall.cli harvest apply dogs                               # lessons from approved evidence only
& $Python -B -m yaall.cli vendor list|check|drift|gstack-ru [--stage legal]
& $Python -B -m yaall.cli vendor update gstack --allow-network               # owner permission required
```

Browser QA: until an automatic gstack runner exists, the owner runs the five
`qa-ru` scenarios on the built `dist` and records `qa.json`:
`{"schema": "yaall.browser-qa.v1", "dist_sha256": "<from prelaunch report>",
"checked_by": "...", "checked_at": "YYYY-MM-DD", "scenarios": [{"id":
"mobile_viewport", "status": "ok"}, ...]}` with ids `mobile_viewport,
cookie_before_metrika, goals_on_clicks, ad_marking_visible,
no_risk_urls_in_sitemap`. Any rebuild changes `dist_sha256` and invalidates it.

Not automated by design: domain, counter, Webmaster, CPA/ORD registration, RSYA
submission, payment provider, RKN notice, IndexNow, deploy, commits, the
Windows scheduled task for vendor sync and installing gstack into skills.

## Ledger And Review

```powershell
& $Python -B -m yaall.cli ledger propose --site gosmax.ru --month 2026-11 --project gosmax --ledger C:/AUTHORIZED/ledger-copy.jsonl --rsya C:/AUTHORIZED/rsya.json --metrika C:/AUTHORIZED/metrika.json
```

Review proposal ID, month-end timestamp, accrual basis and duplicates. The output
contains an external `npm run ledger:add -- ...` argument array only; YaAll does
not execute it or write the external ledger. An unreadable ledger blocks action.
The known November ID `rsya-gosmax-2026-11` is historical baseline evidence, not a
fresh ledger read. Do not record a payout as a second income for the same accrual.

Before a human decision, inspect per-source status, exact period, source revision,
hashes, sampling, reconciliation, unknown costs/hours and report limitations.
Exit `0` means success/proposed/duplicate, `2` error/refused/blocked, `3` partial/no-data.
Keep pending gates explicit. Frozen TS servers and optional unimplemented
`metrika_rsya_pages` are not fallback paths. Current suite counts and final audit
are recorded by the coordinator after integration, not inferred from old runs.
