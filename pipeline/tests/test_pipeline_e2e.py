"""End-to-end offline run of a synthetic project through every stage via the CLI."""
import json
import shutil
import socket
import time
from datetime import date
from pathlib import Path

import pytest

from yaall.cli import main
from yaall.project.store import ProjectStore

FIXTURE = Path(__file__).parent / 'fixtures' / 'semcore-dogs'
RISK = ['медицина', 'дозировки', 'прививки', 'питание при болезнях']


def run(capsys, *argv):
    code = main(list(map(str, argv)))
    out = capsys.readouterr().out
    return code, json.loads(out) if out.strip() else {}


def _md(path, text):
    path.write_text(text, encoding='utf-8')
    return path


def _article(slug, related):
    return ('---\n'
            f'title: "Статья {slug}"\ndescription: "Описание {slug}."\nsection: "shchenok"\nslug: "{slug}"\n'
            'template: "howto"\nstatus: "brief"\nupdated: "2026-12-13"\n'
            'summary:\n  - { k: "Главное", v: "Коротко" }\n'
            'checked: "Сверили с первоисточниками РКФ и FCI, перепроверили даты."\n'
            'sources:\n  - { title: "РКФ", url: "https://rkf.org.ru/" }\n  - { title: "FCI", url: "https://www.fci.be/" }\n'
            'faq:\n  - { q: "Вопрос один?", a: "Ответ." }\n  - { q: "Вопрос два?", a: "Ответ." }\n'
            f'related:\n  - "{related[0]}"\n  - "{related[1]}"\n'
            'affiliate: []\ncta_m3: true\n'
            'urgent: "Если щенок вялый и не ест больше суток — сразу к ветеринару."\n---\n\n' + 'Текст статьи. ' * 30 + '\n')


def _fake_dist(repo):
    dist = repo / 'dist'
    head = ('<html><head><link rel="canonical" href="https://dogs.example.test{r}">'
            '<script type="application/ld+json">{{}}</script></head><body><h1>x</h1>{b}'
            '<div data-cookie-consent hidden></div></body></html>')
    pages = {'/': '', '/about/': '', '/privacy/': '<p data-legal-status="filled">x</p>', '/shchenok/': '',
             '/shchenok/a/': '<article data-template="howto"><aside data-cta="m3"><a data-goal="g" href="/guide/">x</a></aside></article>'}
    for route, body in pages.items():
        path = dist / route.strip('/') / 'index.html'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(head.format(r=route, b=body), encoding='utf-8')
    locs = ''.join(f'<url><loc>https://dogs.example.test{r}</loc></url>' for r in pages)
    (dist / 'sitemap.xml').write_text(f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>')
    (dist / 'robots.txt').write_text('Sitemap: https://dogs.example.test/sitemap.xml\n')


def _offline_pipeline_to_blocked_prelaunch(tmp_path, monkeypatch, capsys):
    data = tmp_path / 'data'
    monkeypatch.setenv('YAALL_DATA_DIR', str(data))
    repo = tmp_path / 'site'
    work = tmp_path / 'work'
    work.mkdir()
    code, out = run(capsys, 'project', 'new', 'dogs', '--niche', 'собаки', '--title', 'Dogs', '--species', 'dog',
                    '--repo-path', repo, *sum((['--risk-zone', z] for z in RISK), []))
    assert code == 0
    store = ProjectStore('dogs', data)
    store.update_manifest({'sections': [dict(name='shchenok', match='prefix', pattern='/shchenok/')]}, actor='owner')
    assert run(capsys, 'lessons', 'apply', 'dogs')[0] == 0
    _md(work / 'idea.md', '## Аудитория\nВладельцы щенков\n## Запретные зоны\nМедицина\n## Монетизация\nM1\n')
    assert run(capsys, 'project', 'advance', 'dogs', 'idea', '--evidence', work / 'idea.md')[0] == 0
    assert run(capsys, 'project', 'approve', 'dogs', 'idea', '--note', 'ok')[0] == 0
    code, out = run(capsys, 'niche', 'card', 'dogs', '--semcore', FIXTURE, '--out', work / 'card.json', '--advance')
    assert code == 0 and out['verdict'] == 'GO'
    assert run(capsys, 'serp', 'draft', 'dogs', '--card', work / 'card.json', '--out', work / 'serp.md', '--top', 2)[0] == 0
    serp = (work / 'serp.md').read_text(encoding='utf-8').replace('TODO', 'разобрано вручную')
    _md(work / 'serp.md', serp)
    assert run(capsys, 'project', 'advance', 'dogs', 'serp', '--evidence', work / 'serp.md')[0] == 0
    assert run(capsys, 'project', 'approve', 'dogs', 'serp', '--note', 'ok')[0] == 0
    code, out = run(capsys, 'economics', 'model', 'dogs', '--card', work / 'card.json', '--out', work / 'e0.json',
                    '--advance')
    assert code == 3 and out['decision'] == 'NO-DATA'
    _md(work / 'econ.toml', 'decision = "GO"\n[reach_factor]\nmin = "0.001"\nbase = "0.002"\nmax = "0.004"\n'
                            '[pages_per_visit]\nmin = "1"\nbase = "1.2"\nmax = "1.5"\n'
                            '[m1.click_rate]\nmin = "0.01"\nbase = "0.02"\nmax = "0.03"\n'
                            '[m1.conversion]\nmin = "0.01"\nbase = "0.02"\nmax = "0.03"\n'
                            '[m1.commission_rub]\nmin = "100"\nbase = "200"\nmax = "300"\n'
                            '[costs.owner_hours_per_month]\nmin = "10"\nbase = "15"\nmax = "20"\n'
                            '[costs.hour_value_rub]\nmin = "0"\nbase = "0"\nmax = "0"\n'
                            '[costs.direct_rub_per_month]\nmin = "300"\nbase = "500"\nmax = "800"\n')
    code, out = run(capsys, 'economics', 'model', 'dogs', '--card', work / 'card.json', '--inputs', work / 'econ.toml',
                    '--out', work / 'e1.json', '--advance')
    assert code == 0 and out['advance']['stage_status'] == 'awaiting_approval'
    assert run(capsys, 'project', 'approve', 'dogs', 'economics', '--note', 'go')[0] == 0
    topics = [dict(slug=f't{i}', section='shchenok', template='howto', intent='informational',
                   demand_cluster='pets:dog:equipment:informational', monetization=['m1'] if i % 2 else ['m3'])
              for i in range(15)]
    _md(work / 'layout.json', json.dumps(dict(sections=[dict(name='shchenok', pattern='/shchenok/', title='Щенок')],
                                              topics=topics)))
    code, out = run(capsys, 'plan', 'build', 'dogs', '--card', work / 'card.json', '--layout', work / 'layout.json',
                    '--out', work / 'plan.json', '--advance')
    assert code == 0, out
    assert run(capsys, 'project', 'approve', 'dogs', 'plan', '--note', 'ok')[0] == 0
    code, out = run(capsys, 'legal', 'check', 'dogs', '--out', work / 'legal0.json', '--advance')
    assert code == 3
    from yaall.legal import REQUIRED
    from datetime import date
    today = date.today().isoformat()
    _md(work / 'legal.toml', '\n'.join(f'[items."{i}"]\nstatus = "done"\nsource = "проверено"\nchecked_at = "{today}"\n'
                                       for i in sorted(REQUIRED)))
    code, out = run(capsys, 'legal', 'check', 'dogs', '--answers', work / 'legal.toml', '--out', work / 'legal.json',
                    '--advance')
    assert code == 0 and store.manifest()['legal']['pdn_policy'] == 'done'
    assert run(capsys, 'project', 'approve', 'dogs', 'legal', '--note', 'ok')[0] == 0
    code, out = run(capsys, 'scaffold', 'create', 'dogs')
    assert code == 0
    code, out = run(capsys, 'scaffold', 'build', 'dogs', '--install', '--out', work / 'sc0.json')
    assert code == 2 and out['error_code'] == 'network_denied'
    code, out = run(capsys, 'scaffold', 'build', 'dogs', '--out', work / 'sc1.json', '--advance')
    assert code == 3 and out['build']['status'] == 'skipped'
    articles = repo / 'src' / 'content' / 'articles' / 'shchenok'
    for slug, related in (('a', ('b', 'c')), ('b', ('a', 'c')), ('c', ('a', 'b'))):
        path = _md(articles / f'{slug}.md', _article(slug, related))
        for step in ('facts', 'draft', 'edited'):
            assert run(capsys, 'content', 'promote', 'dogs', path, '--to', step)[0] == 0
    assert run(capsys, 'content', 'approve', 'dogs', articles / 'a.md', '--note', 'факты проверены')[0] == 0
    code, out = run(capsys, 'content', 'evidence', 'dogs', '--out', work / 'content.json', '--advance')
    assert code == 2 and out['advance']['reason'].startswith('Stage dependencies')
    _fake_dist(repo)
    scaffold_ev = json.dumps(dict(schema='yaall.scaffold.v1', project='dogs', repo_path=str(repo),
                                  build={'status': 'ok', 'note': 'synthetic dist'}))
    assert run(capsys, 'project', 'advance', 'dogs', 'scaffold', '--evidence', _md(work / 'sc.json', scaffold_ev))[0] == 0
    code, out = run(capsys, 'content', 'evidence', 'dogs', '--out', work / 'content2.json', '--advance')
    assert code == 0 and out['approved'] == 1
    assert run(capsys, 'project', 'approve', 'dogs', 'content', '--note', 'wave 1')[0] == 0
    code, out = run(capsys, 'prelaunch', 'run', 'dogs', '--out', work / 'pre.json', '--advance')
    assert code == 3 and out['checks']['browser_qa'] == 'skipped'
    assert store.statuses()['prelaunch'] == 'pending'
    code, out = run(capsys, 'measure', 'report', 'dogs', '--month', '2026-11')
    assert code == 2 and 'launch' in out['reason']
    status = run(capsys, 'project', 'status', 'dogs')[1]
    assert status['next'] == ['prelaunch'] and status['awaiting_approval'] == []
    journal = store.journal()
    assert all(entry['seq'] == index + 1 for index, entry in enumerate(journal))
    log = [json.loads(line) for line in (data / 'runlog.jsonl').read_text().splitlines()]
    assert {'project', 'lessons', 'semcore', 'economics', 'plan', 'legal', 'scaffold', 'content', 'prelaunch'} <= {
        r['service'] for r in log}
    return store, repo, work


def test_full_offline_pipeline(tmp_path, monkeypatch, capsys):
    _offline_pipeline_to_blocked_prelaunch(tmp_path, monkeypatch, capsys)


def test_synthetic_offline_lifecycle_through_approved_harvest(tmp_path, monkeypatch, capsys):
    """Synthetic lifecycle wiring only, not real browser, legal or launch proof."""
    started = time.perf_counter()
    from yaall import lessons
    from yaall.prelaunch import QA_SCENARIOS, QA_SCHEMA, dist_sha256
    from yaall.project.stages import STAGES
    from yaall.snapshot import write_snapshot

    def deny_network(*args, **kwargs):
        pytest.fail('Synthetic offline lifecycle must never access the network')

    monkeypatch.setattr(socket.socket, 'connect', deny_network)
    monkeypatch.setattr(socket.socket, 'connect_ex', deny_network)
    default_registry = lessons.DEFAULT_REGISTRY
    default_bytes = default_registry.read_bytes()
    registry = tmp_path / 'synthetic-lessons.toml'
    shutil.copy(default_registry, registry)
    monkeypatch.setattr(lessons, 'DEFAULT_REGISTRY', registry)
    original_rules, original_digest = lessons.load_registry(registry)

    store, repo, work = _offline_pipeline_to_blocked_prelaunch(tmp_path, monkeypatch, capsys)
    assert store.root == tmp_path / 'data'
    assert Path(store.manifest()['repo_path']) == repo == tmp_path / 'site'
    journal_before = store.journal_path.read_bytes()
    entries_before = store.journal()
    today = date.today().isoformat()
    qa = dict(schema=QA_SCHEMA, checked_at=today, checked_by='SYNTHETIC TEST ONLY - no browser run',
              dist_sha256=dist_sha256(repo / 'dist'),
              scenarios=[dict(id=name, status='ok') for name in QA_SCENARIOS],
              note='SYNTHETIC fixture, not browser QA or legal/launch proof')
    qa_path = _md(work / 'synthetic-qa.json', json.dumps(qa))
    code, out = run(capsys, 'prelaunch', 'run', 'dogs', '--qa-evidence', qa_path,
                    '--out', work / 'synthetic-prelaunch.json', '--advance')
    assert code == 0, out
    assert out['checks']['browser_qa'] == 'ok' and store.statuses()['prelaunch'] == 'done'
    assert store.read_evidence('prelaunch')['dist_sha256'] == qa['dist_sha256']

    store.update_manifest({'site': {'site': 'dogs.example.test', 'metrika_counter_id': '555'}}, actor='owner')
    answers = _md(work / 'synthetic-launch.toml',
                  '# SYNTHETIC TEST ONLY: no domain, hosting, counter, legal review or IndexNow action\n'
                  f'access_checked_at = "{today}"\n[done]\ndomain = true\nhosting = true\nmetrika = true\n'
                  'webmaster = true\nlegal = true\nindexnow = true\n')
    code, out = run(capsys, 'launch', 'checklist', 'dogs', '--answers', answers,
                    '--out', work / 'synthetic-launch.json', '--advance')
    assert code == 0 and out['advance']['stage_status'] == 'awaiting_approval'
    assert run(capsys, 'project', 'approve', 'dogs', 'launch', '--note', 'SYNTHETIC approval, no deploy')[0] == 0

    month = '2026-11'
    affiliate = _md(work / 'synthetic-affiliate.csv',
                    'date,network,offer,clicks,conversions,commission_rub,status\n'
                    '2026-11-03,synthetic,fixture,120,3,1500.00,approved\n'
                    '2026-11-04,synthetic,fixture,40,1,300.00,pending\n')
    code, out = run(capsys, 'measure', 'import-affiliate', 'dogs', '--month', month, '--file', affiliate)
    assert code == 0, out
    assert out['data']['revenue_rub'] == '1500.00' and out['data']['pending_rub'] == '300.00'
    time_path = _md(work / 'synthetic-time.jsonl',
               json.dumps(dict(date='2026-11-03', project='dogs', minutes=600, note='SYNTHETIC')) + '\n')
    code, out = run(capsys, 'measure', 'import-time', 'dogs', '--month', month, '--file', time_path)
    assert code == 3 and out['data']['owner_hours'] == '10.00'
    assert {warning['code'] for warning in out['warnings']} == {'time_schema_unconfirmed'}
    inputs = store.root / 'inputs' / 'dogs.example.test'
    inputs.mkdir(parents=True)
    _md(inputs / f'{month}.toml', '# SYNTHETIC costs\n[[direct_costs]]\namount = "500"\ncurrency = "RUB"\n')
    write_snapshot(store.root, dict(schema_version=1, service='metrika', site='dogs.example.test',
                                   period={'from': '2026-11-01', 'to': '2026-11-30', 'tz': 'Europe/Moscow'},
                                   captured_at='2026-12-01T00:00:00Z', source_revision={'adapter': 'SYNTHETIC'},
                                   cost=None, status='ok', data={'pageviews_canonical': 1000, 'sampled': False,
                                                                'sections_reconciled': True}, warnings=[]))
    code, report = run(capsys, 'measure', 'report', 'dogs', '--month', month, '--advance')
    assert code == 3 and report['status'] == 'partial'
    assert report['advance']['stage_status'] == 'done'
    assert report['channels']['m1']['revenue_rub'] == report['revenue_rub'] == '1500.00'
    assert report['channels']['m2']['status'] == report['channels']['m3']['status'] == 'inactive'
    assert report['direct_costs_rub'] == '500.00' and report['net_rub'] == '1000.00'
    assert report['owner_hours'] == '10.00' and report['owner_hours_source'] == 'time'
    assert report['net_per_owner_hour_rub'] == '100.00' and report['traffic']['pageviews'] == 1000
    assert report['affiliate_funnel'] == {'clicks': 160, 'conversions': 4}
    assert any('time' in reason and 'partial' in reason for reason in report['reasons'])

    lesson = dict(id='do-synthetic-e2e-only', kind='do', title='SYNTHETIC lifecycle fixture', stage='measure',
                  evidence='SYNTHETIC round-1 only; no real browser, legal, launch or revenue proof', check='manual')
    drafts = _md(work / 'synthetic-drafts.json', json.dumps(dict(topics=[], lessons=[lesson])))
    code, out = run(capsys, 'improve', 'round', 'dogs', '--number', 1, '--report', report['artifact_json'],
                    '--decision', 'continue', '--drafts', drafts, '--advance')
    assert code == 0 and out['advance']['stage_status'] == 'awaiting_approval'
    round_path = Path(out['json'])
    round_value = json.loads(round_path.read_text(encoding='utf-8'))
    assert round_value['metrics'] == dict(revenue_rub='1500.00', net_per_owner_hour_rub='100.00', owner_hours='10.00',
                                         pageviews=1000, channels={'m1': '1500.00', 'm2': None, 'm3': None},
                                         report_status='partial')
    assert run(capsys, 'project', 'approve', 'dogs', 'improve', '--note', 'SYNTHETIC round approval')[0] == 0
    code, out = run(capsys, 'harvest', 'propose', 'dogs', '--round', round_path)
    assert code == 0 and out['stage_status'] == 'awaiting_approval'
    before_approval = store.journal_path.read_bytes()
    code, out = run(capsys, 'harvest', 'apply', 'dogs', '--registry', registry)
    assert code == 2 and out['status'] == 'blocked' and 'approve' in out['reason']
    assert store.statuses()['harvest'] == 'awaiting_approval'
    assert store.journal_path.read_bytes() == before_approval
    assert registry.read_bytes() == default_bytes
    assert run(capsys, 'project', 'approve', 'dogs', 'harvest', '--note', 'SYNTHETIC registry copy only')[0] == 0
    code, out = run(capsys, 'harvest', 'apply', 'dogs', '--registry', registry)
    assert code == 0 and out['added'] == [lesson['id']]
    rules, digest = lessons.load_registry(registry)
    assert rules[:-1] == original_rules and rules[-1].__dict__ == lesson and digest != original_digest
    assert default_registry.read_bytes() == default_bytes

    status = run(capsys, 'project', 'status', 'dogs')[1]
    required = {stage.name for stage in STAGES if stage.blocks_improve}
    assert all(status['stages'][name] == 'done' for name in required), status
    assert status['state'] == 'active' and status['awaiting_approval'] == []
    assert set(status['next']) == {'monetize_m2', 'upsell_m3'}
    assert store.journal_path.read_bytes().startswith(journal_before)
    journal = store.journal()  # Also validates every predecessor hash in the chain.
    assert journal[:len(entries_before)] == entries_before and len(journal) > len(entries_before)
    assert all(entry['seq'] == index + 1 for index, entry in enumerate(journal))
    log = [json.loads(line) for line in (store.root / 'runlog.jsonl').read_text().splitlines()]
    assert {'launch', 'affiliate', 'time', 'month', 'improve', 'harvest'} <= {entry['service'] for entry in log}
    assert all(entry['network'] in {'not_used', 'denied'} and entry['requests'] == 0 for entry in log)
    with capsys.disabled():
        print(json.dumps(dict(mode='SYNTHETIC ONLY', elapsed_seconds=round(time.perf_counter() - started, 4),
                              stages=status['stages'], metrics=round_value['metrics'],
                              direct_costs_rub=report['direct_costs_rub'], net_rub=report['net_rub'],
                              affiliate_funnel=report['affiliate_funnel'], journal_entries=len(journal),
                              network_requests=sum(entry['requests'] for entry in log),
                              harvested_lesson=lesson['id']), sort_keys=True))
