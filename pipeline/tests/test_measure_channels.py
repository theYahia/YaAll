"""Affiliate, sales and time snapshots; per-channel monthly report with partial, never zero."""
import json
from pathlib import Path

import pytest

from yaall.measure import sources
from yaall.measure.report import build_channel_report, check_null_not_zero, report_channels
from yaall.project import manifest as manifest_mod
from yaall.snapshot import read_snapshot, write_snapshot

SITE, MONTH = 'dogs.example.test', '2026-11'


def _manifest(m1='active', m2='off', m3='off'):
    return manifest_mod.validate_manifest(dict(
        schema=manifest_mod.SCHEMA, id='dogs', niche='собаки', title='Dogs',
        monetization={'m1': {'status': m1}, 'm2': {'status': m2}, 'm3': {'status': m3}}))


def _affiliate(tmp_path, rows):
    path = tmp_path / 'affiliate.csv'
    path.write_text(','.join(sources.AFFILIATE_COLUMNS) + '\n' + '\n'.join(rows) + '\n', encoding='utf-8')
    return path


def _time(tmp_path, lines):
    path = tmp_path / 'time.jsonl'
    path.write_text('\n'.join(json.dumps(line) for line in lines) + '\n', encoding='utf-8')
    return path


def test_affiliate_import_separates_pending_and_unknown(tmp_path):
    path = _affiliate(tmp_path, ['2026-11-03,admitad,leash,120,3,450.00,approved',
                                 '2026-11-20,admitad,bed,40,1,300,pending',
                                 '2026-12-01,admitad,leash,10,0,0,approved'])
    snap = sources.import_affiliate(path, site=SITE, month=MONTH)
    assert snap['status'] == 'ok' and snap['data']['revenue_rub'] == '450.00'
    assert snap['data']['pending_rub'] == '300' and snap['data']['clicks'] == 160
    assert len(snap['data']['rows']) == 2
    unknown = sources.import_affiliate(_affiliate(tmp_path, ['2026-11-03,admitad,leash,1,0,,approved']),
                                       site=SITE, month=MONTH)
    assert unknown['status'] == 'partial' and unknown['data']['revenue_rub'] is None


def test_affiliate_empty_month_is_no_data(tmp_path):
    snap = sources.import_affiliate(_affiliate(tmp_path, ['2026-10-03,admitad,x,1,0,1,approved']), site=SITE, month=MONTH)
    assert snap['status'] == 'no-data' and snap['data']['revenue_rub'] is None and snap['data']['clicks'] is None


def test_wrong_columns_rejected(tmp_path):
    path = tmp_path / 'x.csv'
    path.write_text('date,amount\n2026-11-01,1\n', encoding='utf-8')
    with pytest.raises(ValueError, match='Columns'):
        sources.import_affiliate(path, site=SITE, month=MONTH)


def test_sales_net_of_refunds_and_receipts(tmp_path):
    path = tmp_path / 'sales.csv'
    path.write_text(','.join(sources.SALES_COLUMNS) + '\n2026-11-02,o1,pdf,490,0,r1\n2026-11-05,o2,pdf,490,490,\n',
                    encoding='utf-8')
    snap = sources.import_sales(path, site=SITE, month=MONTH)
    assert snap['data']['revenue_rub'] == '490' and snap['status'] == 'partial'
    assert snap['warnings'][0]['code'] == 'receipt_missing'


def test_time_counts_only_project_rows(tmp_path):
    path = _time(tmp_path, [{'date': '2026-11-02', 'project': 'dogs', 'minutes': 90},
                            {'date': '2026-11-03', 'project': 'gosmax', 'minutes': 300},
                            {'date': '2026-11-04', 'project': 'dogs', 'hours': 1.5},
                            {'date': '2026-11-05', 'project': 'dogs', 'minutes': True}])
    snap = sources.import_time(path, site=SITE, month=MONTH, project='dogs')
    assert snap['data']['owner_hours'] == '3.00' and snap['status'] == 'partial'
    assert {w['code'] for w in snap['warnings']} == {'time_schema_unconfirmed', 'rows_skipped'}
    empty = sources.import_time(_time(tmp_path, [{'date': '2026-11-02', 'project': 'x', 'minutes': 5}]),
                                site=SITE, month=MONTH, project='dogs')
    assert empty['status'] == 'no-data' and empty['data']['owner_hours'] is None


def test_new_sources_are_immutable_snapshots(tmp_path):
    snap = sources.import_affiliate(_affiliate(tmp_path, ['2026-11-03,admitad,leash,1,1,10,approved']), site=SITE, month=MONTH)
    path, digest = write_snapshot(tmp_path / 'data', snap)
    assert read_snapshot(path)['service'] == 'affiliate'
    assert path.with_suffix('.json.sha256').read_text().strip() == digest


def test_channel_report_without_data_is_partial_not_zero(tmp_path):
    report = build_channel_report(tmp_path, site=SITE, month=MONTH, manifest=_manifest())
    assert report['status'] == 'partial'
    assert report['channels']['m1'] == dict(status='missing', revenue_rub=None, reason='no snapshot for the month')
    assert report['channels']['m2']['status'] == 'inactive'
    assert report['revenue_rub'] is None and report['net_per_owner_hour_rub'] is None
    assert any('time' in reason for reason in report['reasons'])
    assert report['findings'] == []


def test_channel_report_complete(tmp_path):
    root = tmp_path / 'data'
    write_snapshot(root, sources.import_affiliate(
        _affiliate(tmp_path, ['2026-11-03,admitad,leash,120,3,1500.00,approved']), site=SITE, month=MONTH))
    write_snapshot(root, sources.import_time(
        _time(tmp_path, [{'date': '2026-11-02', 'project': 'dogs', 'minutes': 600}]), site=SITE, month=MONTH,
        project='dogs'))
    inputs = root / 'inputs' / SITE
    inputs.mkdir(parents=True)
    (inputs / f'{MONTH}.toml').write_text('owner_hours = "10"\n[[direct_costs]]\namount = "500"\ncurrency = "RUB"\n',
                                          encoding='utf-8')
    report = build_channel_report(root, site=SITE, month=MONTH, manifest=_manifest())
    assert report['channels']['m1']['revenue_rub'] == '1500.00'
    assert report['revenue_rub'] == '1500.00' and report['net_rub'] == '1000.00'
    assert report['owner_hours'] == '10.00' and report['net_per_owner_hour_rub'] == '100.00'
    assert report['status'] == 'partial'  # time schema unconfirmed keeps the time source partial
    assert report['affiliate_funnel'] == {'clicks': 120, 'conversions': 3}


def test_channel_report_m2_active_without_rsya_blocks_total(tmp_path):
    root = tmp_path / 'data'
    write_snapshot(root, sources.import_affiliate(
        _affiliate(tmp_path, ['2026-11-03,admitad,leash,1,1,100,approved']), site=SITE, month=MONTH))
    report = build_channel_report(root, site=SITE, month=MONTH, manifest=_manifest(m2='active'))
    assert report['channels']['m2']['status'] == 'partial' and report['revenue_rub'] is None


def test_affiliate_blank_funnel_is_unknown(tmp_path):
    snap = sources.import_affiliate(_affiliate(tmp_path, ['2026-11-03,admitad,leash,,,450.00,approved',
                                                          '2026-11-04,admitad,leash,10,1,50,approved']),
                                    site=SITE, month=MONTH)
    assert snap['status'] == 'partial' and snap['data']['clicks'] is None and snap['data']['conversions'] is None
    assert snap['data']['revenue_rub'] == '500.00'


def test_sales_blank_refund_is_unknown(tmp_path):
    path = tmp_path / 'sales.csv'
    path.write_text(','.join(sources.SALES_COLUMNS) + '\n2026-11-02,o1,pdf,1000,,r1\n', encoding='utf-8')
    snap = sources.import_sales(path, site=SITE, month=MONTH)
    assert snap['status'] == 'partial' and snap['data']['revenue_rub'] is None
    assert snap['data']['gross_rub'] == '1000'
    path.write_text(','.join(sources.SALES_COLUMNS) + '\n2026-11-02,o1,pdf,1000,0,r1\n', encoding='utf-8')
    assert sources.import_sales(path, site=SITE, month=MONTH)['data']['revenue_rub'] == '1000'


def test_owner_hours_sources_must_agree(tmp_path):
    root = tmp_path / 'data'
    write_snapshot(root, sources.import_affiliate(
        _affiliate(tmp_path, ['2026-11-03,admitad,leash,1,1,1500,approved']), site=SITE, month=MONTH))
    write_snapshot(root, sources.import_time(
        _time(tmp_path, [{'date': '2026-11-02', 'project': 'dogs', 'minutes': 600}]), site=SITE, month=MONTH,
        project='dogs'))
    inputs = root / 'inputs' / SITE
    inputs.mkdir(parents=True)
    (inputs / f'{MONTH}.toml').write_text('owner_hours = "25"\n[[direct_costs]]\namount = "500"\ncurrency = "RUB"\n',
                                          encoding='utf-8')
    report = build_channel_report(root, site=SITE, month=MONTH, manifest=_manifest())
    assert report['owner_hours'] is None and report['net_per_owner_hour_rub'] is None
    assert any('disagree' in reason for reason in report['reasons'])


def test_manual_hours_used_only_as_fallback(tmp_path):
    root = tmp_path / 'data'
    write_snapshot(root, sources.import_affiliate(
        _affiliate(tmp_path, ['2026-11-03,admitad,leash,1,1,1500,approved']), site=SITE, month=MONTH))
    inputs = root / 'inputs' / SITE
    inputs.mkdir(parents=True)
    (inputs / f'{MONTH}.toml').write_text('owner_hours = "10"\n[[direct_costs]]\namount = "500"\ncurrency = "RUB"\n',
                                          encoding='utf-8')
    report = build_channel_report(root, site=SITE, month=MONTH, manifest=_manifest())
    assert report['owner_hours_source'] == 'inputs' and report['net_per_owner_hour_rub'] == '100.00'
    assert report['status'] == 'partial'


def test_null_not_zero_guard():
    bad = {'channels': {'m1': {'status': 'no-data', 'revenue_rub': '0.00'}}}
    assert check_null_not_zero(bad)[0]['code'] == 'zero_for_unknown:m1'


def test_report_channels_writes_hashed_artifacts(tmp_path):
    result = report_channels(tmp_path, site=SITE, month=MONTH, manifest=_manifest())
    for key in ('artifact_md', 'artifact_json'):
        path = Path(result[key])
        assert path.is_file() and path.with_suffix(path.suffix + '.sha256').is_file()
    assert 'no data' in Path(result['artifact_md']).read_text(encoding='utf-8')
