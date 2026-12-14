"""semcore adapter, demand card, SERP draft and economics on dog-core fixtures."""
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from yaall import economics, niche, serp
from yaall.project.evidence import NoData, validate
from yaall.sources.semcore import read_semcore

FIXTURE = Path(__file__).parent / 'fixtures' / 'semcore-dogs'
RISK = ['медицина', 'дозировки', 'прививки', 'питание при болезнях']


def test_semcore_reads_contract_and_filters_species():
    core = read_semcore(FIXTURE, species='dog')
    assert core['status'] == 'ok' and len(core['clusters']) == 10
    assert all(cluster['species'] == 'dog' for cluster in core['clusters'])
    assert 'pricing_unverified' in core['warnings'] and core['cost'] is None
    assert set(core['provenance']['sha256']) == {'manifest.json', 'clusters.csv', 'page_map.csv'}


def test_semcore_missing_is_no_data_and_bad_columns_error(tmp_path):
    assert read_semcore(tmp_path)['status'] == 'no-data'
    shutil.copytree(FIXTURE, tmp_path / 'core')
    path = tmp_path / 'core' / 'clusters.csv'
    path.write_text(path.read_text(encoding='utf-8').replace('max_frequency', 'max_freq'), encoding='utf-8')
    assert read_semcore(tmp_path / 'core')['status'] == 'error'


def test_semcore_empty_frequency_is_unknown_not_zero(tmp_path):
    shutil.copytree(FIXTURE, tmp_path / 'core')
    path = tmp_path / 'core' / 'clusters.csv'
    path.write_text(path.read_text(encoding='utf-8').replace(',30359,14820,', ',,,'), encoding='utf-8')
    behaviour = [c for c in read_semcore(tmp_path / 'core')['clusters'] if c['cluster_id'].endswith('behaviour:informational')]
    assert behaviour[0]['max_frequency'] is None
    card = niche.demand_card('dogs', tmp_path / 'core', species='dog', risk_zones=RISK)
    assert card['verdict'] == 'GO', 'measured top clusters already prove demand'


def test_demand_card_excludes_health_and_navigational():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    excluded = {c['cluster_id']: c['excluded'] for c in card['excluded']}
    assert excluded['pets:dog:feeding:informational'] == 'health_gate'
    assert excluded['pets:dog:health:informational'] == 'health_gate'
    assert excluded['pets:dog:equipment:navigational'] == 'navigational'
    assert card['verdict'] == 'GO' and card['combined_top3_max_frequency'] == 1532077 + 39078 + 35606
    assert card['seasonality'] is None and card['seasonality_reason']
    assert validate('demand', niche.card_bytes(card), project_id='dogs')[1] == 'GO'


def test_demand_card_without_core_is_no_data(tmp_path):
    card = niche.demand_card('dogs', tmp_path, species='dog', risk_zones=RISK)
    assert card['verdict'] == 'NO-DATA' and card['combined_top3_max_frequency'] is None
    with pytest.raises(NoData):
        validate('demand', niche.card_bytes(card), project_id='dogs')


def test_custom_risk_zone_stem_blocks_cluster():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=['перевозка'])
    assert any(c['cluster_id'] == 'pets:dog:travel:informational' for c in card['excluded'])


def test_serp_draft_needs_completion(tmp_path):
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    result = serp.write_draft(tmp_path / 'serp.md', card, top=3)
    text = (tmp_path / 'serp.md').read_text(encoding='utf-8')
    assert result['clusters'] == 3 and 'породы собак' in text
    with pytest.raises(ValueError, match='TODO'):
        validate('serp', text.encode('utf-8'), project_id='dogs')
    assert serp.write_draft(tmp_path / 'serp.md', card)['status'] == 'blocked'
    assert validate('serp', text.replace('TODO', 'done').encode(), project_id='dogs')[0] == '.md'


def _inputs():
    rng = lambda a, b, c: {'min': a, 'base': b, 'max': c}
    return {'reach_factor': rng('0.0005', '0.002', '0.005'), 'pages_per_visit': rng('1.1', '1.3', '1.6'),
            'm1': {'click_rate': rng('0.01', '0.02', '0.04'), 'conversion': rng('0.01', '0.02', '0.03'),
                   'commission_rub': rng('100', '200', '400')},
            'm2': {'rpm_rub': rng('30', '67.99', '250')},
            'costs': {'owner_hours_per_month': rng('10', '15', '25'), 'hour_value_rub': rng('0', '0', '0'),
                      'direct_rub_per_month': rng('500', '800', '1200')}}


def test_economics_without_inputs_is_null_not_zero():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    result = economics.model(card, {})
    assert result['decision'] == 'NO-DATA'
    assert all(channel['monthly_rub'] is None and channel['reasons'] for channel in result['channels'].values())
    assert result['visits'] is None and result['monthly_cost_rub'] is None
    with pytest.raises(NoData):
        validate('economics', json.dumps(result).encode(), project_id='dogs')


def test_economics_ranges_and_partial_channels():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    result = economics.model(card, _inputs())
    m1 = result['channels']['m1']['monthly_rub']
    assert Decimal(m1['min']) <= Decimal(m1['base']) <= Decimal(m1['max'])
    assert result['channels']['m3']['monthly_rub'] is None and result['channels']['m3']['reasons']
    assert result['decision'] in {'GO', 'NO-GO'} and result['decided_by'] == 'model'
    assert validate('economics', json.dumps(result).encode(), project_id='dogs')[0] == '.json'


def test_economics_rejects_floats_and_inverted_ranges():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    bad = _inputs()
    bad['reach_factor'] = {'min': 0.1, 'base': 0.2, 'max': 0.3}
    assert economics.model(card, bad)['visits'] is None
    bad = _inputs()
    bad['m2']['rpm_rub'] = {'min': '250', 'base': '67', 'max': '30'}
    result = economics.model(card, bad)
    assert result['channels']['m2']['monthly_rub'] is None and 'invalid range' in result['channels']['m2']['reasons'][0]


def test_cli_niche_card_advances_demand(tmp_path, monkeypatch, capsys):
    from yaall import lessons, project
    from yaall.cli import main
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path / 'data'))
    project.new_project('dogs', niche='собаки', title='Dogs', root=tmp_path / 'data',
                        extra={'species': 'dog', 'risk_zones': RISK})
    lessons.apply('dogs', root=tmp_path / 'data')
    idea = tmp_path / 'idea.md'
    idea.write_text('## Аудитория\n## Запретные зоны\n## Монетизация\n', encoding='utf-8')
    project.advance('dogs', 'idea', idea, root=tmp_path / 'data')
    project.approve('dogs', 'idea', note='go', root=tmp_path / 'data')
    args = ['niche', 'card', 'dogs', '--semcore', str(FIXTURE), '--out', str(tmp_path / 'card.json'), '--advance']
    assert main(args) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['verdict'] == 'GO' and output['advance']['stage_status'] == 'done'
    assert main(args) == 2


def test_economics_owner_decision_overrides_model():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    result = economics.model(card, {**_inputs(), 'decision': 'NO-GO'})
    assert result['decision'] == 'NO-GO' and result['decided_by'] == 'owner'


def test_economics_unknown_costs_are_no_data_even_with_owner_go():
    card = niche.demand_card('dogs', FIXTURE, species='dog', risk_zones=RISK)
    inputs = _inputs()
    del inputs['costs']['hour_value_rub']
    result = economics.model(card, {**inputs, 'decision': 'GO'})
    assert result['decision'] == 'NO-DATA' and result['decided_by'] == 'model'


def test_economics_no_go_needs_every_planned_channel():
    card = dict(project='dogs', clusters=[dict(cluster_id='c', max_frequency=1000)])
    tiny = _inputs()
    tiny['m1']['commission_rub'] = {'min': '1', 'base': '1', 'max': '1'}
    tiny['m2']['rpm_rub'] = {'min': '0', 'base': '0', 'max': '0'}
    assert economics.model(card, tiny)['proposed_decision'] == 'GO'  # m3 planned but unknown
    assert economics.model(card, {**tiny, 'planned_channels': ['m1', 'm2']})['proposed_decision'] == 'NO-GO'


def _core_with(tmp_path, rows):
    """Two-cluster core: travel (measured) and behaviour (frequency given by `rows`)."""
    core = tmp_path / 'core'
    core.mkdir(parents=True)
    shutil.copy(FIXTURE / 'manifest.json', core / 'manifest.json')
    header = 'cluster_id,project_id,species,intent,cluster_method,phrases,sum_broad_frequency,max_frequency,' \
             'target_page,health_gate,top_phrase\n'
    body = ''.join(f'pets:dog:{name}:informational,pets,dog,informational,m,1,{total},{top},/dog-{name}/,False,{name}\n'
                   for name, total, top in rows)
    (core / 'clusters.csv').write_text(header + body, encoding='utf-8')
    (core / 'page_map.csv').write_text('target_page,cluster_id,primary,intent,health_gate\n' + ''.join(
        f'/dog-{name}/,pets:dog:{name}:informational,True,informational,False\n' for name, _, _ in rows),
        encoding='utf-8')
    return core


def test_partial_demand_cannot_prove_red(tmp_path):
    core = _core_with(tmp_path, [('travel', 150, 100), ('behaviour', '', '')])
    card = niche.demand_card('dogs', core, species='dog', risk_zones=[])
    assert card['clusters_without_frequency'] == 1 and card['verdict'] == 'NO-DATA'
    complete = _core_with(tmp_path / 'b', [('travel', 150, 100), ('behaviour', 20, 10)])
    assert niche.demand_card('dogs', complete, species='dog', risk_zones=[])['verdict'] == 'RED/PIVOT'
