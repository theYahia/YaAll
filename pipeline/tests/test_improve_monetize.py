"""Legal stage evidence, M2 audience gate, M3 readiness, rounds and harvest drafts."""
import json
import shutil
from datetime import date
from pathlib import Path

import pytest

from yaall import improve, launch, legal, monetize
from yaall.lessons import DEFAULT_REGISTRY, load_registry
from yaall.project import manifest as manifest_mod
from yaall.project.evidence import validate
from yaall.snapshot import write_snapshot

TODAY = date(2026, 12, 13)
LEGAL_DONE = '\n'.join(
    f'[items."{item}"]\nstatus = "done"\nsource = "152-ФЗ, проверено владельцем"\nchecked_at = "2026-12-10"\n'
    for item in sorted(legal.REQUIRED))


def test_legal_without_answers_is_open(tmp_path):
    value = legal.evidence('dogs', None, today=TODAY)
    assert value['status'] == 'partial' and any(f['code'].startswith('open:') for f in value['findings'])
    with pytest.raises(ValueError, match='open'):
        validate('legal', legal.evidence_bytes(value), project_id='dogs')


def test_legal_done_requires_source_and_fresh_date(tmp_path):
    answers = tmp_path / 'legal.toml'
    answers.write_text(LEGAL_DONE, encoding='utf-8')
    value = legal.evidence('dogs', answers, today=TODAY)
    assert value['status'] == 'ok', value['findings']
    assert validate('legal', legal.evidence_bytes(value), project_id='dogs')[0] == '.json'
    assert legal.manifest_changes(value)['legal']['pdn_policy'] == 'done'
    stale = legal.evidence('dogs', answers, today=date(2027, 12, 1))
    assert any(f['code'].startswith('check_stale') for f in stale['findings'])
    answers.write_text(LEGAL_DONE.replace('source = "152-ФЗ, проверено владельцем"\n', '', 1), encoding='utf-8')
    assert any(f['code'].startswith('source_missing') for f in legal.evidence('dogs', answers, today=TODAY)['findings'])


def _manifest(**extra):
    return manifest_mod.validate_manifest(dict(schema=manifest_mod.SCHEMA, id='dogs', niche='собаки', title='Dogs',
                                               **extra))


def _metrika(root, month, visits):
    from yaall.sources import month_bounds
    start, end = month_bounds(month)
    data = {'pageviews_canonical': 1000}
    if visits is not None:
        data['search_visits'] = visits
    write_snapshot(root, dict(schema_version=1, service='metrika', site='dogs.example.test',
                              period={'from': start, 'to': end, 'tz': 'Europe/Moscow'},
                              captured_at='2026-12-01T00:00:00Z', source_revision={'adapter': 'SYNTHETIC'},
                              cost=None, status='ok', data=data, warnings=[]))


def test_audience_gate_needs_owner_threshold(tmp_path):
    assert monetize.audience_gate(tmp_path, _manifest(), month='2026-11')['status'] == 'blocked'


def test_audience_gate_measured(tmp_path):
    manifest = _manifest(site={'site': 'dogs.example.test'},
                         audience_gate_threshold={'search_visits_per_month': 1000, 'consecutive_months': 2})
    assert monetize.audience_gate(tmp_path, manifest, month='2026-11')['status'] == 'no-data'
    _metrika(tmp_path, '2026-10', 1500)
    _metrika(tmp_path, '2026-11', None)
    assert monetize.audience_gate(tmp_path, manifest, month='2026-11')['status'] == 'no-data'
    _metrika(tmp_path / 'b', '2026-10', 1500)
    _metrika(tmp_path / 'b', '2026-11', 900)
    result = monetize.audience_gate(tmp_path / 'b', manifest, month='2026-11')
    assert result['status'] == 'ok' and result['passed'] is False


def test_m3_readiness():
    assert monetize.m3_readiness({'affiliate_funnel': {'clicks': None}})['status'] == 'no-data'
    assert monetize.m3_readiness({'affiliate_funnel': {'clicks': 40, 'conversions': 2}})['signal'] is True


def test_launch_checklist_blocks_gosmax_counter_and_stale_tokens(tmp_path):
    answers = tmp_path / 'launch.toml'
    answers.write_text('access_checked_at = "2026-12-01"\n[done]\ndomain = true\nhosting = true\nmetrika = true\n'
                       'webmaster = true\nlegal = true\nindexnow = true\n', encoding='utf-8')
    manifest = _manifest(site={'site': 'dogs.example.test', 'metrika_counter_id': '555'})
    value = launch.checklist(manifest, answers, today=TODAY)
    assert value['status'] == 'ok'
    assert validate('launch', launch.checklist_bytes(value), project_id='dogs')[0] == '.json'
    assert launch.checklist(manifest, answers, today=date(2027, 3, 1))['status'] == 'partial'
    no_site = launch.checklist(_manifest(), answers, today=TODAY)
    assert {item['id'] for item in no_site['checklist'] if not item['done']} == {'domain', 'metrika'}


def _report():
    return dict(project='dogs', month='2026-11', status='partial', revenue_rub=None, net_per_owner_hour_rub=None,
                owner_hours=None, traffic={'pageviews': None},
                channels={'m1': {'revenue_rub': None}, 'm2': {'revenue_rub': None}, 'm3': {'revenue_rub': None}},
                reasons=['m1: no snapshot for the month'])


def test_round_uses_no_data_and_drafts(tmp_path):
    value, markdown = improve.build_round('dogs', 1, _report(), decision='continue',
                                          topics=[{'slug': 'kak-priuchit-k-povodku', 'title': 'Как приучить к поводку'}],
                                          lessons=[{'id': 'do-dogs-test', 'kind': 'do', 'stage': 'content',
                                                    'evidence': 'round-1 dogs'}])
    assert 'Revenue RUB: no data' in markdown and ': 0' not in markdown
    assert value['topics'][0]['status'] == 'brief'
    assert validate('improve', json.dumps(value).encode(), project_id='dogs')[1] is None
    paths = improve.write_round(tmp_path, value, markdown)
    assert Path(paths['md']).is_file()
    with pytest.raises(FileExistsError):
        improve.write_round(tmp_path, value, markdown)
    harvest = improve.harvest_evidence('dogs', value)
    assert validate('harvest', json.dumps(harvest).encode(), project_id='dogs')[0] == '.json'


def test_round_rejects_existing_or_unevidenced_lessons():
    with pytest.raises(ValueError):
        improve.build_round('dogs', 1, _report(), decision='continue', topics=[],
                            lessons=[{'id': 'avoid-llm-gates', 'kind': 'avoid', 'stage': 'content', 'evidence': 'x'}])
    with pytest.raises(ValueError):
        improve.build_round('dogs', 1, _report(), decision='continue', topics=[],
                            lessons=[{'id': 'new', 'kind': 'do', 'stage': 'content', 'evidence': ''}])


def test_stop_decision_is_no_go():
    value, _ = improve.build_round('dogs', 2, _report(), decision='stop', topics=[], lessons=[])
    assert validate('improve', json.dumps(value).encode(), project_id='dogs')[1] == 'NO-GO'


def _project_at_measure(root):
    from yaall.project.store import ProjectStore
    from yaall.project.stages import NAMES
    store = ProjectStore('dogs', root)
    store.create(_manifest())
    # Journal-level shortcut: mark the pre-improve stages done so the test exercises only improve/harvest.
    for name in NAMES[:NAMES.index('measure') + 1]:
        store._append('approved', actor='owner', stage=name, note='fixture')
    return store


def test_approved_stop_round_stops_project_but_keeps_harvest(tmp_path):
    from yaall import project
    store = _project_at_measure(tmp_path)
    value, _ = improve.build_round('dogs', 1, _report(), decision='stop', topics=[],
                                   lessons=[{'id': 'avoid-dogs-x', 'kind': 'avoid', 'stage': 'plan', 'evidence': 'r1'}])
    assert project.advance_bytes('dogs', 'improve', json.dumps(value).encode(), root=tmp_path)['status'] == 'ok'
    assert project.approve('dogs', 'improve', note='stop', root=tmp_path, )['state'] == 'stopped'
    status = project.project_status('dogs', root=tmp_path)
    assert status['next'] == ['harvest']
    harvest = json.dumps(improve.harvest_evidence('dogs', value)).encode()
    assert project.advance_bytes('dogs', 'harvest', harvest, root=tmp_path)['stage_status'] == 'awaiting_approval'
    assert store.project_state() == 'stopped'


def test_harvest_apply_uses_only_approved_evidence(tmp_path, monkeypatch, capsys):
    from yaall import project
    from yaall.cli import main
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path / 'data'))
    _project_at_measure(tmp_path / 'data')
    value, _ = improve.build_round('dogs', 1, _report(), decision='continue', topics=[],
                                   lessons=[{'id': 'do-dogs-approved', 'kind': 'do', 'stage': 'content',
                                             'evidence': 'r1'}])
    project.advance_bytes('dogs', 'improve', json.dumps(value).encode(), root=tmp_path / 'data')
    project.approve('dogs', 'improve', note='ok', root=tmp_path / 'data')
    round_path = tmp_path / 'round.json'
    round_path.write_text(json.dumps(value), encoding='utf-8')
    assert main(['harvest', 'propose', 'dogs', '--round', str(round_path)]) == 0
    capsys.readouterr()
    registry = tmp_path / 'lessons.toml'
    shutil.copy(DEFAULT_REGISTRY, registry)
    assert main(['harvest', 'apply', 'dogs', '--registry', str(registry)]) == 2
    project.approve('dogs', 'harvest', note='ok', root=tmp_path / 'data')
    tampered = dict(value, lessons=[{'id': 'do-injected', 'kind': 'do', 'title': 't', 'evidence': 'e',
                                     'stage': 'content', 'check': 'manual'}])
    round_path.write_text(json.dumps(tampered), encoding='utf-8')
    capsys.readouterr()
    assert main(['harvest', 'apply', 'dogs', '--registry', str(registry)]) == 0
    added = json.loads(capsys.readouterr().out)['added']
    assert added == ['do-dogs-approved']


def test_append_lessons_on_copy(tmp_path):
    copy = tmp_path / 'lessons.toml'
    shutil.copy(DEFAULT_REGISTRY, copy)
    before = len(load_registry(copy)[0])
    improve.append_lessons(copy, [{'id': 'do-dogs-x', 'kind': 'do', 'title': 'T "q"', 'evidence': 'round-1',
                                   'stage': 'content', 'check': 'manual'}])
    assert len(load_registry(copy)[0]) == before + 1
    with pytest.raises(ValueError):
        improve.append_lessons(copy, [{'id': 'do-dogs-x', 'kind': 'do', 'title': 't', 'evidence': 'e',
                                       'stage': 'content', 'check': 'manual'}])
