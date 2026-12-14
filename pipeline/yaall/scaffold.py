"""Copy templates/site-astro into a project repository and render site.config.json from the manifest."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

from .env import safe_local_path

TEMPLATE = Path(__file__).resolve().parents[2] / 'templates' / 'site-astro'
SKIP = {'node_modules', 'dist', '.astro'}
PLACEHOLDER_URL = 'https://{id}.example.test'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')


def _tree_sha(root: Path) -> dict[str, str]:
    return {path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(root.rglob('*'))
            if path.is_file() and not SKIP.intersection(path.relative_to(root).parts)}


def site_config(manifest: dict, overrides: dict | None = None) -> dict:
    site = manifest.get('site', {})
    sections = [dict(slug=item['pattern'].strip('/'), title=item['name'], description='')
                for item in manifest['sections'] if item['match'] == 'prefix']
    config = dict(
        url=f"https://{site['site']}" if site.get('site') else PLACEHOLDER_URL.format(id=manifest['id']),
        brand=manifest['title'], description=manifest['niche'], lang='ru',
        author=dict(name='Автор не указан', about='Заполнить на стадии legal/scaffold.'),
        independence='Независимый информационный сайт. Не связан с официальными организациями и сервисами.',
        disclaimer=None, how_we_check='Каждый факт сверяем с первоисточником и указываем ссылку.',
        sections=sections, metrika=dict(counter_id=site.get('metrika_counter_id')),
        rsya=dict(enabled=False, block_id=None), operator=dict(name=None, email=None),
        services=[], risk_zones=manifest['risk_zones'])
    for key, value in (overrides or {}).items():
        if key not in config:
            raise ValueError(f'Unknown site config field: {key}')
        config[key] = value
    if config['rsya']['enabled'] and manifest['monetization']['m2']['status'] != 'active':
        raise ValueError('RSYA slot stays disabled until monetize_m2 is active')
    for section in config['sections']:
        # Slugs become directory names and URL segments; only one plain segment is allowed.
        if not isinstance(section, dict) or not SLUG.fullmatch(str(section.get('slug', ''))):
            raise ValueError('Section slug must match [a-z0-9]+(-[a-z0-9]+)*')
    return config


def scaffold(manifest: dict, repo: Path, *, overrides: dict | None = None) -> dict:
    repo = safe_local_path(repo)
    config = site_config(manifest, overrides)
    if repo.exists() and any(repo.iterdir()):
        return dict(status='blocked', reason='Repository folder is not empty', repo_path=str(repo))
    shutil.copytree(TEMPLATE, repo, ignore=shutil.ignore_patterns(*SKIP), dirs_exist_ok=True)
    example = repo / 'src' / 'content' / 'articles'
    shutil.rmtree(example)
    for section in config['sections']:
        folder = safe_local_path(example / section['slug'])
        if not folder.is_relative_to(example):
            raise ValueError('Section folder escapes the repository')
        folder.mkdir(parents=True, exist_ok=True)
        (folder / '.gitkeep').write_text('', encoding='utf-8')
    (repo / 'site.config.json').write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return dict(status='ok', repo_path=str(repo), template_sha256=_tree_sha(TEMPLATE), files=len(_tree_sha(repo)))


def build(repo: Path, *, install: bool) -> dict:
    """Run npm (install +) build. Installing needs network consent from the caller."""
    repo = safe_local_path(repo)
    npm = shutil.which('npm.cmd') or shutil.which('npm')
    if npm is None:
        return dict(status='skipped', reason='npm not found')
    steps: list[list[str]] = []
    if install:
        steps.append(['ci' if (repo / 'package-lock.json').exists() else 'install', '--no-audit', '--no-fund'])
    elif not (repo / 'node_modules').is_dir():
        return dict(status='skipped', reason='dependencies not installed; install needs network consent')
    steps.append(['run', 'build'])
    log = []
    for argv in steps:
        result = subprocess.run([npm, *argv], cwd=repo, capture_output=True, text=True, encoding='utf-8',
                                errors='replace', timeout=900, check=False)
        log.append(dict(argv=argv, returncode=result.returncode, tail=result.stdout[-1500:] + result.stderr[-1500:]))
        if result.returncode != 0:
            return dict(status='error', steps=log)
    dist = repo / 'dist'
    pages = sorted(path.relative_to(dist).as_posix() for path in dist.rglob('*.html')) if dist.is_dir() else []
    return dict(status='ok' if pages else 'error', steps=[{k: v for k, v in step.items() if k != 'tail'} for step in log],
                pages=len(pages), dist=str(dist))


def evidence(project_id: str, repo: Path, build_result: dict, template_sha: dict) -> bytes:
    data = dict(schema='yaall.scaffold.v1', project=project_id, repo_path=str(repo), build=build_result,
                template_sha256=template_sha,
                slots=['affiliate-block', 'cta-m3', 'rsya-block(disabled)', 'cookie-consent', '/privacy/', '/about/'])
    return (json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + '\n').encode('utf-8')
