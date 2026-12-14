"""Scaffold, article gate, plan and prelaunch on synthetic static builds (no npm in pytest)."""
import json
import os
from pathlib import Path

import pytest

from yaall import content, plan, prelaunch, scaffold
from yaall.content import frontmatter
from yaall.content.cadence import check_cadence
from yaall.content.gate import gate_text
from yaall.lessons import CHECKS, load_registry, resolve_check
from yaall.project import manifest as manifest_mod
from yaall.project.evidence import validate
from yaall.prelaunch import site_checks

RISK = ['медицина', 'дозировки', 'прививки', 'питание при болезнях']
CONFIG = dict(url='https://dogs.example.test', risk_zones=RISK, services=[], rsya={'enabled': False},
              disclaimer='Не ветеринарная консультация.')
HEAD = ('<!doctype html><html><head><link rel="canonical" href="https://dogs.example.test{route}">'
        '<script type="application/ld+json">{{"@type":"WebPage"}}</script>{extra_head}</head><body>')
COOKIE = ('<div data-cookie-consent hidden></div>'
          '<script>var x="https://mc.yandex.ru/metrika/tag.js";</script>')
AD = ('<aside class="ad" data-ad="affiliate" data-erid="ERID1"><p>Реклама. ООО Зоо. erid: ERID1</p>'
      '<a href="https://partner.example.test/" rel="sponsored nofollow" data-goal="affiliate-x">x</a></aside>')


def _page(route, body, extra_head=''):
    return HEAD.format(route=route, extra_head=extra_head) + body + COOKIE + '</body></html>'


def _dist(tmp_path, *, article_body=None, sitemap_extra='', privacy_status='filled', extra_head=''):
    dist = tmp_path / 'dist'
    article = article_body if article_body is not None else (
        '<article data-template="howto"><h1>Как выбрать поводок</h1>'
        '<div data-slot="rsya" data-enabled="false" hidden></div>' + AD +
        '<aside data-cta="m3"><a href="/guide/" data-goal="cta-m3-x">CTA</a></aside></article>')
    pages = {'': '<h1>Собаки</h1>', 'about': '<h1>О проекте</h1>',
             'privacy': f'<h1>ПДн</h1><p data-legal-status="{privacy_status}">x</p>',
             'shchenok': '<h1>Щенок</h1>', 'shchenok/povodok': article}
    for route, body in pages.items():
        path = dist / route / 'index.html'
        path.parent.mkdir(parents=True, exist_ok=True)
        url = '/' + (route + '/' if route else '')
        path.write_text(_page(url, body, extra_head), encoding='utf-8')
    locs = ''.join(f'<url><loc>https://dogs.example.test/{r + "/" if r else ""}</loc></url>' for r in pages)
    (dist / 'sitemap.xml').write_text(
        f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}{sitemap_extra}</urlset>',
        encoding='utf-8')
    (dist / 'robots.txt').write_text('User-agent: *\nSitemap: https://dogs.example.test/sitemap.xml\n', encoding='utf-8')
    config = tmp_path / 'site.config.json'
    config.write_text(json.dumps(CONFIG), encoding='utf-8')
    return dist, config


def _codes(report, name):
    return [f['code'] for check in report['checks'] if check['name'] == name for f in check['findings']]


def test_clean_build_is_partial_only_because_qa_skipped(tmp_path):
    dist, config = _dist(tmp_path)
    report = prelaunch.run(dist, config, project_id='dogs')
    failing = {c['name']: c['findings'] for c in report['checks'] if c['status'] not in {'ok', 'skipped'}}
    assert failing == {}
    assert report['status'] == 'partial'
    assert next(c for c in report['checks'] if c['name'] == 'browser_qa')['status'] == 'skipped'
    with pytest.raises(ValueError, match='skipped'):
        validate('prelaunch', json.dumps(report).encode(), project_id='dogs')


def test_qa_runner_ok_makes_report_ok(tmp_path):
    dist, config = _dist(tmp_path)
    report = prelaunch.run(dist, config, project_id='dogs',
                           browser_runner=lambda d: {'status': 'ok', 'scenarios': 5})
    assert report['status'] == 'ok'
    assert validate('prelaunch', json.dumps(report).encode(), project_id='dogs')[0] == '.json'


def _qa(tmp_path, dist, **change):
    data = dict(schema='yaall.browser-qa.v1', dist_sha256=prelaunch.dist_sha256(dist), checked_by='owner',
                checked_at='2026-12-13', scenarios=[{'id': s, 'status': 'ok'} for s in prelaunch.QA_SCENARIOS])
    data.update(change)
    path = tmp_path / 'qa.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    return path


def test_manual_qa_evidence_closes_and_is_bound_to_build(tmp_path):
    dist, config = _dist(tmp_path)
    assert prelaunch.run(dist, config, project_id='dogs', qa_evidence=_qa(tmp_path, dist))['status'] == 'ok'
    failed = _qa(tmp_path, dist, scenarios=[{'id': 'mobile_viewport', 'status': 'failed'}])
    assert prelaunch.run(dist, config, project_id='dogs', qa_evidence=failed)['status'] == 'error'
    evidence = _qa(tmp_path, dist)
    (dist / 'about' / 'index.html').write_text('changed', encoding='utf-8')
    report = prelaunch.run(dist, config, project_id='dogs', qa_evidence=evidence)
    qa = next(c for c in report['checks'] if c['name'] == 'browser_qa')
    assert qa['status'] == 'error' and 'different build' in qa['detail']['reason']


@pytest.mark.parametrize('extra', [
    [{'id': 'mobile_viewport', 'status': 'failed'}, {'id': 'mobile_viewport', 'status': 'ok'}],
    ['not a scenario'],
    [{'id': ['mobile_viewport'], 'status': 'ok'}],
])
def test_manual_qa_rejects_duplicate_or_malformed_scenarios(tmp_path, extra):
    dist, _ = _dist(tmp_path)
    scenarios = [{'id': name, 'status': 'ok'} for name in prelaunch.QA_SCENARIOS]
    evidence = _qa(tmp_path, dist, scenarios=scenarios + extra)
    result = prelaunch.browser_qa(dist, evidence=evidence)
    assert result['status'] == 'error'
    assert 'invalid QA evidence' in result['reason']


@pytest.mark.parametrize('scenarios', [None, {}, 'ok'])
def test_manual_qa_rejects_non_list_scenarios(tmp_path, scenarios):
    dist, _ = _dist(tmp_path)
    result = prelaunch.browser_qa(dist, evidence=_qa(tmp_path, dist, scenarios=scenarios))
    assert result['status'] == 'error'
    assert 'invalid QA evidence' in result['reason']


def test_missing_erid_and_goal_detected(tmp_path):
    body = ('<article data-template="howto"><h1>x</h1><aside data-ad="affiliate" data-erid="">'
            '<p>Реклама</p><a href="https://p.example.test/" rel="sponsored">x</a></aside></article>')
    dist, config = _dist(tmp_path, article_body=body)
    report = prelaunch.run(dist, config, project_id='dogs')
    assert report['status'] == 'error'
    assert 'erid_missing' in _codes(report, 'ad_marking')
    assert 'affiliate_without_goal' in _codes(report, 'data_goal')


def test_missing_cookie_and_privacy_draft_detected(tmp_path):
    dist, config = _dist(tmp_path, privacy_status='draft')
    page = dist / 'about' / 'index.html'
    page.write_text(page.read_text(encoding='utf-8').replace('data-cookie-consent', 'data-x'), encoding='utf-8')
    report = prelaunch.run(dist, config, project_id='dogs')
    assert 'cookie_banner_missing' in _codes(report, 'cookie_consent')
    assert 'privacy_operator_missing' in _codes(report, 'legal_pages')


def test_foreign_scripts_and_eager_metrika_detected(tmp_path):
    head = ('<link rel="stylesheet" href="https://fonts.googleapis.com/css?family=X">'
            '<script src="https://mc.yandex.ru/metrika/tag.js"></script>')
    dist, config = _dist(tmp_path, extra_head=head)
    report = prelaunch.run(dist, config, project_id='dogs')
    assert any(code.startswith('unregistered_host:fonts.googleapis.com') for code in _codes(report, 'external_scripts'))
    assert 'metrika_loaded_before_consent' in _codes(report, 'cookie_consent')


def test_risk_zone_url_and_nested_index_in_sitemap(tmp_path):
    dist, config = _dist(tmp_path, sitemap_extra='<url><loc>https://dogs.example.test/ukhod/bolezni-sobak/</loc></url>')
    report = prelaunch.run(dist, config, project_id='dogs')
    assert 'risk_zone_url_in_sitemap' in _codes(report, 'risk_zones')
    (dist / 'sitemap.xml').write_text('<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>')
    assert 'nested_sitemap_index' in _codes(prelaunch.run(dist, config, project_id='dogs'), 'sitemap')


def test_rsya_enabled_before_gate_detected(tmp_path):
    body = '<article data-template="howto"><h1>x</h1><div data-slot="rsya" data-enabled="true"></div></article>'
    dist, config = _dist(tmp_path, article_body=body)
    assert 'rsya_enabled_before_gate' in _codes(prelaunch.run(dist, config, project_id='dogs'), 'manual_ad_slot')


def test_template_build_output_passes_if_present():
    dist = Path(__file__).resolve().parents[2] / 'templates' / 'site-astro' / 'dist'
    if not dist.is_dir():
        if os.environ.get('YAALL_REQUIRE_TEMPLATE_DIST') == '1':
            pytest.fail('templates/site-astro/dist missing although CI requires a template build')
        pytest.skip('template not built (npm run build in templates/site-astro)')
    config = dict(url='https://site.example.test', risk_zones=[], services=[], rsya={'enabled': False})
    site = site_checks.Site(dist, config)
    for name in ('data_goal', 'ad_marking', 'cookie_consent', 'sitemap', 'manual_ad_slot', 'static_output', 'seo'):
        assert site_checks.CHECKS[name](site) == [], name
    assert 'privacy_operator_missing' in [f['code'] for f in site_checks.check_legal_pages(site)]


# --- articles ---------------------------------------------------------------

def article(**change):
    fields = dict(
        title='"Как выбрать поводок для щенка"', description='"Длина, материал и застёжка."', section='"shchenok"',
        slug='"povodok-dlya-shchenka"', template='"howto"', status='"draft"', updated='"2026-12-13"',
        checked='"Сверили с правилами РКФ и инструкциями производителей, замерили два поводка."',
        cta_m3='true', urgent='"Если щенок вялый, не ест больше суток или его рвёт — сразу к ветеринару."')
    lists = dict(
        summary=['{ k: "Длина", v: "2–3 м" }'],
        sources=['{ title: "РКФ", url: "https://rkf.org.ru/" }', '{ title: "FCI", url: "https://www.fci.be/" }'],
        faq=['{ q: "Какая длина?", a: "2–3 метра." }', '{ q: "Рулетка?", a: "Не для щенка." }'],
        related=['"oshejnik"', '"pervaya-progulka"'],
        affiliate=['{ id: "zoo", href: "https://partner.example.test/", label: "Поводки", advertiser: "ООО Зоо", erid: "ERID1" }'])
    fields.update({k: v for k, v in change.items() if k not in lists})
    lists.update({k: v for k, v in change.items() if k in lists})
    head = [f'{k}: {v}' for k, v in fields.items() if v is not None]
    for key, items in lists.items():
        head.append(f'{key}:' if items else f'{key}: []')
        head.extend(f'  - {item}' for item in items)
    return '---\n' + '\n'.join(head) + '\n---\n\n' + 'Текст статьи о поводке. ' * 20 + '\n'


def test_frontmatter_parser_strict():
    data, body = frontmatter.split(article())
    assert data['sources'][1]['url'] == 'https://www.fci.be/' and data['cta_m3'] is True
    with pytest.raises(ValueError):
        frontmatter.split("---\ntitle: 'single'\n---\n")
    with pytest.raises(ValueError):
        frontmatter.split('---\ntitle: "a"\ntitle: "b"\n---\n')
    for literal in ('Null', 'TRUE', 'yes', '~', '1.5', '2026-12-13', '.inf'):
        with pytest.raises(ValueError, match='Ambiguous'):
            frontmatter.split(f'---\ntitle: {literal}\n---\n')
    assert frontmatter.split('---\nupdated: "2026-12-13"\nflag: false\nnothing: null\n---\n')[0] == dict(
        updated='2026-12-13', flag=False, nothing=None)


def test_clean_article_passes_gate():
    assert gate_text(article(), risk_zones=RISK, disclaimer_required=True)[1] == []


@pytest.mark.parametrize('change,code', [
    ({'sources': ['{ title: "РКФ", url: "https://rkf.org.ru/" }']}, 'sources_insufficient'),
    ({'sources': []}, 'sources_insufficient'),
    ({'faq': []}, 'faq_insufficient'),
    ({'related': ['"oshejnik"']}, 'internal_links_insufficient'),
    ({'urgent': 'null'}, 'urgent_vet_block_missing'),
    ({'checked': 'null'}, 'how_we_checked_missing'),
    ({'summary': []}, 'summary_table_missing'),
    ({'affiliate': ['{ id: "z", href: "https://p.example.test/", label: "x", advertiser: "ООО", erid: null }']},
     'affiliate_erid_missing'),
])
def test_article_gate_rules(change, code):
    findings = [f['code'] for f in gate_text(article(**change), risk_zones=RISK, disclaimer_required=True)[1]]
    assert code in findings


def test_medical_topic_blocked():
    text = article(slug='"privivki-shchenkam"', title='"Прививки щенкам: график"')
    codes = [f['code'] for f in gate_text(text, risk_zones=RISK, disclaimer_required=True)[1]]
    assert any(code.startswith('risk_zone_topic') for code in codes)


def test_article_cannot_be_approved_without_sources_or_owner(tmp_path):
    repo = tmp_path / 'site'
    path = repo / 'src' / 'content' / 'articles' / 'shchenok' / 'a.md'
    path.parent.mkdir(parents=True)
    path.write_text(article(sources=['{ title: "РКФ", url: "https://rkf.org.ru/" }']), encoding='utf-8')
    kwargs = dict(risk_zones=RISK, disclaimer_required=True)
    assert content.promote(repo, path, 'edited', **kwargs)['status'] == 'blocked'
    assert content.promote(repo, path, 'approved', **kwargs)['status'] == 'blocked'
    path.write_text(article(), encoding='utf-8')
    assert content.promote(repo, path, 'edited', **kwargs)['status'] == 'ok'
    assert content.approve(repo, path, note='', **kwargs)['status'] == 'blocked'
    assert content.approve(repo, path, note='проверил факты', **kwargs)['status'] == 'ok'
    ev = content.evidence('dogs', repo, path.parent.parent, **kwargs)
    assert ev['approved'] == 1
    path.write_text(path.read_text(encoding='utf-8') + 'правка после одобрения\n', encoding='utf-8')
    ev = content.evidence('dogs', repo, path.parent.parent, **kwargs)
    assert ev['approved'] == 0 and ev['articles'][0]['status'] == 'blocked'


def test_hand_set_approved_status_is_not_owner_approval(tmp_path):
    repo = tmp_path / 'site'
    path = repo / 'articles' / 'a.md'
    path.parent.mkdir(parents=True)
    path.write_text(article(status='"approved"'), encoding='utf-8')
    ev = content.evidence('dogs', repo, path.parent, risk_zones=RISK, disclaimer_required=True)
    assert ev['approved'] == 0
    with pytest.raises(ValueError, match='No approved'):
        validate('content', json.dumps(ev).encode(), project_id='dogs')


def test_prelaunch_keeps_warnings_and_requires_owner_record(tmp_path):
    dist, config = _dist(tmp_path)
    repo = tmp_path / 'site'
    articles = repo / 'articles'
    articles.mkdir(parents=True)
    path = articles / 'a.md'
    path.write_text(article(status='"edited"'), encoding='utf-8')
    kwargs = dict(risk_zones=RISK, disclaimer_required=True)
    assert content.approve(repo, path, note='ok', **kwargs)['status'] == 'ok'
    report = prelaunch.run(dist, config, articles_dir=articles, repo=repo, project_id='dogs')
    gate = next(c for c in report['checks'] if c['name'] == 'article_gate')
    assert gate['status'] == 'ok'
    assert {f['severity'] for f in gate['findings']} == {'warning'}  # related slugs not in this tiny set
    path.write_text(path.read_text(encoding='utf-8') + 'edit after approval\n', encoding='utf-8')
    report = prelaunch.run(dist, config, articles_dir=articles, repo=repo, project_id='dogs')
    assert 'approved_without_owner_record' in _codes(report, 'article_gate')


def test_scaffold_rejects_unsafe_section_slug(tmp_path):
    manifest = manifest_mod.validate_manifest(dict(
        schema=manifest_mod.SCHEMA, id='dogs', niche='собаки', title='Dogs',
        sections=[dict(name='x', match='prefix', pattern='/D:\\outside/')]))
    with pytest.raises(ValueError, match='slug'):
        scaffold.scaffold(manifest, tmp_path / 'site')
    assert not (tmp_path / 'site').exists()
    ok = manifest_mod.validate_manifest(dict(schema=manifest_mod.SCHEMA, id='dogs', niche='n', title='t'))
    with pytest.raises(ValueError, match='slug'):
        scaffold.site_config(ok, {'sections': [{'slug': '../..', 'title': 'x', 'description': ''}]})


def test_cadence_limits():
    assert check_cadence(['2026-12-01'] * 20)[0]['code'].startswith('batch_20')
    assert check_cadence(['2026-01-01', '2026-03-15'])[0]['severity'] == 'warning'
    assert check_cadence(['2026-12-01', '2026-12-04']) == []


# --- plan and scaffold ---------------------------------------------------------

def test_plan_blocks_risk_zone_and_maps_monetization():
    card = dict(project='dogs', clusters=[dict(cluster_id='c1', max_frequency=100, intent='informational')],
                excluded=[dict(cluster_id='c-health', excluded='health_gate')])
    layout = dict(sections=[dict(name='shchenok', pattern='/shchenok/', title='Щенок')], topics=[
        dict(slug='povodok', section='shchenok', template='howto', intent='informational', demand_cluster='c1',
             monetization=['m1', 'm3']),
        dict(slug='privivki', section='shchenok', template='howto', intent='informational',
             demand_cluster='c-health', monetization=[])])
    result = plan.build('dogs', card, layout)
    assert result['monetization_map']['m1'] == ['povodok']
    with pytest.raises(ValueError, match='risk-zone'):
        validate('plan', plan.plan_bytes(result), project_id='dogs')
    assert result['status'] == 'error'
    layout['topics'].append(dict(slug='kartochka', section='shchenok', template='breed', intent='informational',
                                 demand_cluster=None, monetization=[]))
    assert any(f['code'].startswith('topics_without_demand') for f in plan.build('dogs', card, layout)['findings'])


def test_plan_with_blocking_findings_cannot_advance():
    card = dict(project='dogs', clusters=[dict(cluster_id='c1', max_frequency=100, intent='informational')], excluded=[])
    layout = dict(sections=[dict(name='shchenok', pattern='/shchenok/', title='Щенок')], topics=[
        dict(slug='povodok', section='nowhere', template='howto', intent='informational', demand_cluster='c1',
             monetization=['m1'])])
    result = plan.build('dogs', card, layout)
    assert result['status'] == 'error'
    with pytest.raises(ValueError, match='blocking'):
        validate('plan', plan.plan_bytes(result), project_id='dogs')


def test_plan_rejects_foreign_demand_card():
    with pytest.raises(ValueError, match='another project'):
        plan.build('dogs', {'project': 'cats', 'clusters': []}, {'sections': [], 'topics': []})


def test_scaffold_renders_config_and_refuses_rsya(tmp_path):
    manifest = manifest_mod.validate_manifest(dict(
        schema=manifest_mod.SCHEMA, id='dogs', niche='собаки', title='Dogs', risk_zones=RISK,
        sections=[dict(name='shchenok', match='prefix', pattern='/shchenok/')]))
    result = scaffold.scaffold(manifest, tmp_path / 'site')
    config = json.loads((tmp_path / 'site' / 'site.config.json').read_text(encoding='utf-8'))
    assert result['status'] == 'ok' and config['metrika']['counter_id'] is None
    assert config['url'] == 'https://dogs.example.test' and config['rsya']['enabled'] is False
    assert (tmp_path / 'site' / 'src' / 'content' / 'articles' / 'shchenok').is_dir()
    assert not (tmp_path / 'site' / 'node_modules').exists()
    assert scaffold.scaffold(manifest, tmp_path / 'site')['status'] == 'blocked'
    with pytest.raises(ValueError, match='RSYA'):
        scaffold.site_config(manifest, {'rsya': {'enabled': True, 'block_id': 'R-1'}})


def test_scaffold_build_without_deps_is_skipped(tmp_path):
    (tmp_path / 'site').mkdir()
    assert scaffold.build(tmp_path / 'site', install=False)['status'] == 'skipped'
    ev = json.loads(scaffold.evidence('dogs', tmp_path, {'status': 'skipped'}, {}))
    with pytest.raises(ValueError, match='skipped'):
        validate('scaffold', json.dumps(ev).encode(), project_id='dogs')


# --- lessons bound to gates ---------------------------------------------------

def test_every_automated_lesson_resolves_to_a_gate_function():
    rules, _ = load_registry()
    for rule in rules:
        if rule.check != 'manual':
            assert callable(resolve_check(rule.check)), rule.id
    assert set(CHECKS) >= {rule.check for rule in rules if rule.check != 'manual'}
