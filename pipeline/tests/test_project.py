"""Project core: manifest, stage graph, evidence gates and the hash-chained journal."""
import json
from pathlib import Path

import pytest

from yaall import project
from yaall.cli import main
from yaall.project import manifest as manifest_mod
from yaall.project.stages import NAMES, next_stages
from yaall.project.store import ProjectStore

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def _new(root, project_id='dogs', **extra):
    return project.new_project(project_id, niche='собаки', title='Первый год с собакой', root=root, extra=extra)


def _evidence(tmp_path, name, data):
    path = tmp_path / f'{name}.json'
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
    return path


def _lessons(project_id='dogs'):
    return {'schema': 'yaall.lessons-applied.v1', 'project': project_id,
            'rules': [{'id': 'do-sources', 'evidence': 'gosmax 2026'}]}


def test_stage_order_matches_plan():
    assert NAMES == ('lessons', 'idea', 'demand', 'serp', 'economics', 'plan', 'legal', 'scaffold', 'content',
                     'prelaunch', 'launch', 'measure', 'monetize_m2', 'upsell_m3', 'improve', 'harvest')
    done = {name: 'done' for name in NAMES[:6]}
    assert set(next_stages(done)) == {'legal', 'scaffold'}
    after_measure = {name: 'done' for name in NAMES[:12]}
    assert set(next_stages(after_measure)) == {'monetize_m2', 'upsell_m3', 'improve'}


def test_advance_without_evidence_is_exit_two(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    assert main(['project', 'new', 'dogs', '--niche', 'собаки', '--title', 'Dogs']) == 0
    capsys.readouterr()
    assert main(['project', 'advance', 'dogs', 'lessons']) == 2
    assert json.loads(capsys.readouterr().out)['error_code'] == 'evidence_required'
    log = [json.loads(line) for line in (tmp_path / 'runlog.jsonl').read_text().splitlines()]
    assert log[-1]['service'] == 'project' and log[-1]['exit_code'] == 2


def test_malformed_and_foreign_evidence_refused(tmp_path):
    _new(tmp_path)
    bad = _evidence(tmp_path, 'bad', {'schema': 'yaall.lessons-applied.v1', 'project': 'dogs', 'rules': []})
    assert project.advance('dogs', 'lessons', bad, root=tmp_path)['status'] == 'error'
    foreign = _evidence(tmp_path, 'foreign', _lessons('cats'))
    assert project.advance('dogs', 'lessons', foreign, root=tmp_path)['error_code'] == 'evidence_invalid'


def test_dependencies_block_skipping(tmp_path):
    _new(tmp_path)
    idea = tmp_path / 'idea.md'
    idea.write_text('## Аудитория\nx\n## Запретные зоны\nx\n## Монетизация\nx\n', encoding='utf-8')
    result = project.advance('dogs', 'idea', idea, root=tmp_path)
    assert result['status'] == 'blocked' and 'lessons' in result['reason']


def test_owner_gate_requires_approval(tmp_path):
    _new(tmp_path)
    assert project.advance('dogs', 'lessons', _evidence(tmp_path, 'l', _lessons()), root=tmp_path)['stage_status'] == 'done'
    idea = tmp_path / 'idea.md'
    idea.write_text('## Аудитория\nx\n## Запретные зоны\nx\n## Монетизация\nx\n', encoding='utf-8')
    assert project.advance('dogs', 'idea', idea, root=tmp_path)['stage_status'] == 'awaiting_approval'
    card = _evidence(tmp_path, 'd', {'schema': 'yaall.demand-card.v1', 'project': 'dogs', 'verdict': 'GO',
                                      'clusters': [], 'source': {}})
    assert project.advance('dogs', 'demand', card, root=tmp_path)['status'] == 'blocked'
    assert project.approve('dogs', 'idea', note='', root=tmp_path)['status'] == 'blocked'
    assert project.approve('dogs', 'idea', note='ok, without medicine', root=tmp_path)['status'] == 'ok'
    assert project.advance('dogs', 'demand', card, root=tmp_path)['stage_status'] == 'done'
    assert project.approve('dogs', 'demand', note='x', root=tmp_path)['status'] == 'blocked'


def test_demand_no_data_is_exit_three_and_red_stops_project(tmp_path):
    _new(tmp_path)
    project.advance('dogs', 'lessons', _evidence(tmp_path, 'l', _lessons()), root=tmp_path)
    idea = tmp_path / 'idea.md'
    idea.write_text('## Аудитория\n## Запретные зоны\n## Монетизация\n', encoding='utf-8')
    project.advance('dogs', 'idea', idea, root=tmp_path)
    project.approve('dogs', 'idea', note='go', root=tmp_path)
    no_data = _evidence(tmp_path, 'nd', {'schema': 'yaall.demand-card.v1', 'project': 'dogs', 'verdict': 'NO-DATA',
                                          'clusters': [], 'source': {}})
    assert project.advance('dogs', 'demand', no_data, root=tmp_path)['status'] == 'no-data'
    red = _evidence(tmp_path, 'r', {'schema': 'yaall.demand-card.v1', 'project': 'dogs', 'verdict': 'RED/PIVOT',
                                     'clusters': [], 'source': {}})
    result = project.advance('dogs', 'demand', red, root=tmp_path)
    assert result['decision'] == 'NO-GO' and result['state'] == 'stopped'
    status = project.project_status('dogs', root=tmp_path)
    assert status['state'] == 'stopped' and status['next'] == []


def test_journal_is_immutable_and_chained(tmp_path):
    _new(tmp_path)
    store = ProjectStore('dogs', tmp_path)
    project.advance('dogs', 'lessons', _evidence(tmp_path, 'l', _lessons()), root=tmp_path)
    assert [entry['seq'] for entry in store.journal()] == [1, 2]
    evidence = Path(store.evidence_for('lessons')['artifact_path'])
    assert evidence.with_name(evidence.name + '.sha256').exists()
    lines = store.journal_path.read_bytes().splitlines(keepends=True)
    store.journal_path.write_bytes(lines[0].replace(b'"owner"', b'"tool "') + lines[1])
    with pytest.raises(ValueError, match='chain'):
        store.journal()


def test_evidence_tamper_detected(tmp_path):
    _new(tmp_path)
    store = ProjectStore('dogs', tmp_path)
    project.advance('dogs', 'lessons', _evidence(tmp_path, 'l', _lessons()), root=tmp_path)
    path = Path(store.evidence_for('lessons')['artifact_path'])
    path.write_bytes(path.read_bytes() + b' ')
    with pytest.raises(ValueError, match='integrity'):
        store.read_evidence('lessons')


@pytest.mark.parametrize('change', ['tamper', 'reject_dependency'])
def test_owner_approval_rechecks_evidence_and_dependencies(tmp_path, change):
    _new(tmp_path)
    store = ProjectStore('dogs', tmp_path)
    store.record_evidence('lessons', b'{}', suffix='.json', decision=None)
    store.record_evidence('idea', b'{}', suffix='.json', decision=None)
    if change == 'tamper':
        Path(store.evidence_for('idea')['artifact_path']).write_bytes(b'{"changed":true}')
        error, message = ValueError, 'integrity'
    else:
        store.reject('lessons', reason='source changed')
        error, message = PermissionError, 'dependencies'
    before = store.journal_path.read_bytes()
    with pytest.raises(error, match=message):
        store.approve('idea', note='reviewed')
    assert store.journal_path.read_bytes() == before


def test_manifest_edit_outside_journal_detected(tmp_path):
    _new(tmp_path)
    store = ProjectStore('dogs', tmp_path)
    store.manifest_path.write_text(store.manifest_path.read_text(encoding='utf-8') + '\n', encoding='utf-8')
    with pytest.raises(ValueError, match='outside the journal'):
        store.manifest()


def test_two_projects_isolated(tmp_path):
    _new(tmp_path, 'dogs')
    _new(tmp_path, 'cats')
    project.advance('dogs', 'lessons', _evidence(tmp_path, 'l', _lessons()), root=tmp_path)
    assert project.project_status('cats', root=tmp_path)['stages']['lessons'] == 'pending'
    assert project.list_all(root=tmp_path)['projects'] == ['cats', 'dogs']
    cats = tmp_path / 'projects' / 'cats'
    assert all(b'dogs' not in path.read_bytes() for path in cats.rglob('*') if path.is_file() and path.suffix != '.lock')


def test_gosmax_site_toml_is_readable_as_manifest(tmp_path):
    result = project.new_project('gosmax', niche='MAX', title='Gosmax', root=tmp_path,
                                 from_site=EXAMPLES / 'sites' / 'gosmax.site.toml')
    config = manifest_mod.site_config(result['manifest'])
    assert config.site == 'gosmax.ru' and config.metrika_counter_id == '108771128'
    assert config.classify('/blog/x/') == 'blog' and config.classify('/x') == 'other'


def test_gosmax_counter_cannot_be_copied(tmp_path):
    with pytest.raises(ValueError, match='another project'):
        project.new_project('dogs', niche='собаки', title='x', root=tmp_path,
                            from_site=EXAMPLES / 'sites' / 'gosmax.site.toml')


def test_manifest_round_trip_and_new_fields(tmp_path):
    value = manifest_mod.validate_manifest(dict(
        schema=manifest_mod.SCHEMA, id='dogs', niche='собаки', title='T "q"',
        risk_zones=['медицина'], sections=[dict(name='porody', match='prefix', pattern='/porody/')],
        monetization={'m1': {'status': 'planned', 'networks': ['admitad']}, 'm2': {'status': 'off'},
                      'm3': {'status': 'planned', 'products': ['pdf-first-year']}},
        legal={'pdn_policy': 'draft'}, audience_gate_threshold={'search_visits_per_month': 3000, 'consecutive_months': 3}))
    assert manifest_mod.validate_manifest(__import__('tomllib').loads(manifest_mod.dumps(value))) == value
    assert value['legal']['rkn_notice'] == 'unknown'
    with pytest.raises(ValueError):
        manifest_mod.validate_manifest({**value, 'audience_gate_threshold': {'search_visits_per_month': 0,
                                                                              'consecutive_months': 1}})


def test_manifest_rejects_d_drive_repo(tmp_path):
    with pytest.raises(ValueError):
        _new(tmp_path, repo_path='D:\\Yahia\\active\\dogs')


def test_update_manifest_journals_change(tmp_path):
    _new(tmp_path)
    store = ProjectStore('dogs', tmp_path)
    store.update_manifest({'risk_zones': ['медицина']}, actor='tool', stage='plan')
    assert store.manifest()['risk_zones'] == ['медицина']
    assert store.journal()[-1]['event'] == 'manifest_updated'
    with pytest.raises(ValueError):
        store.update_manifest({'id': 'cats'}, actor='tool')
