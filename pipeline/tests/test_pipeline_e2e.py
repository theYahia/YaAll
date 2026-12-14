"""End-to-end offline run of a synthetic project through every stage via the CLI."""
import json
import shutil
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


def test_full_offline_pipeline(tmp_path, monkeypatch, capsys):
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
