"""Vendor updater on local git fixtures: green switches, red keeps, license blocks, rollback."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from yaall.vendor import gstack_ru, registry, run
from yaall.vendor.updater import Updater

pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git required for vendor fixtures')
REPO_ROOT = Path(__file__).resolve().parents[2]


def _git(cwd, *argv):
    subprocess.run(['git', '-c', 'user.email=t@example.test', '-c', 'user.name=t', *argv], cwd=cwd,
                   check=True, capture_output=True)


def _repo(tmp_path, files):
    repo = tmp_path / 'upstream'
    repo.mkdir()
    _git(repo, 'init', '-q', '-b', 'main')
    _commit(repo, files)
    return repo


def _commit(repo, files):
    for name, content in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
    _git(repo, 'add', '-A')
    _git(repo, 'commit', '-q', '-m', 'c')


def _vendor(url, files=('LICENSE', 'role/SKILL.md'), vclass='A'):
    return registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(
        name='tool', **{'class': vclass}, url=str(url), ref='main', license_expected='MIT',
        version_file='package.json', compat_test={'kind': 'files', 'files': list(files)})]})[0]


BASE = {'LICENSE': 'MIT License\nPermission is hereby granted, free of charge', 'role/SKILL.md': 'x',
        'package.json': '{"version": "1.0.0"}'}


def test_green_candidate_activates_then_up_to_date(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    first = updater.update(_vendor(repo))
    assert first['outcome'] == 'activated'
    assert updater.active()['tool']['sha'] == first['sha']
    assert updater.update(_vendor(repo))['outcome'] == 'up_to_date'
    assert (tmp_path / 'vendor-root' / 'vendor-sync.log').read_text().count('\n') == 2


def test_red_candidate_keeps_previous(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    first = updater.update(_vendor(repo))
    _commit(repo, {'other.txt': 'y'})
    (repo / 'role' / 'SKILL.md').unlink()
    _git(repo, 'commit', '-qam', 'remove role')
    result = updater.update(_vendor(repo))
    assert result['outcome'] == 'kept_previous' and result['status'] == 'error'
    assert updater.active()['tool']['sha'] == first['sha']


def test_license_or_major_change_blocks(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    first = updater.update(_vendor(repo))
    _commit(repo, {'LICENSE': 'Proprietary'})
    result = updater.update(_vendor(repo))
    assert result['status'] == 'blocked' and result['reasons'] == ['license_changed']
    _commit(repo, {'LICENSE': BASE['LICENSE'], 'package.json': '{"version": "2.0.0"}'})
    assert updater.update(_vendor(repo))['reasons'] == ['major_version_changed']
    assert updater.active()['tool']['sha'] == first['sha']


def test_rollback_pin_and_retention(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    first = updater.update(_vendor(repo))['sha']
    _commit(repo, {'a.txt': '1'})
    second = updater.update(_vendor(repo))['sha']
    _commit(repo, {'b.txt': '2'})
    third = updater.update(_vendor(repo))['sha']
    versions = {path.name for path in (tmp_path / 'vendor-root' / 'tool').iterdir() if not path.name.startswith('.')}
    assert versions == {second, third} and first not in versions
    tool = _vendor(repo)
    assert updater.rollback(tool)['sha'] == second
    assert updater.pin(tool, second)['pinned'] == second
    _commit(repo, {'c.txt': '3'})
    assert updater.update(tool)['outcome'] == 'skipped_pinned'
    assert updater.pin(tool, 'f' * 40)['status'] == 'blocked'


def test_pin_rejects_paths_outside_vendor_root(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    tool = _vendor(repo)
    updater.update(tool)
    outside = tmp_path / 'outside'
    outside.mkdir()
    for sha in (str(outside), '..\\..\\outside', 'D:\\x', '../outside'):
        assert updater.pin(tool, sha)['status'] == 'blocked'
    with pytest.raises(ValueError):
        updater.version_dir('tool', str(outside))


def test_rollback_and_pin_keep_metadata_consistent(tmp_path):
    repo = _repo(tmp_path, BASE)
    updater = Updater(tmp_path / 'vendor-root')
    tool = _vendor(repo)
    first = updater.update(tool)['sha']
    _commit(repo, {'package.json': '{"version": "1.5.0"}'})
    second = updater.update(tool)['sha']
    assert updater.active()['tool']['version'] == '1.5.0'
    updater.pin(tool, second)
    rolled = updater.rollback(tool)
    state = updater.active()['tool']
    assert rolled['sha'] == first and state['version'] == '1.0.0'
    assert state['pinned'] == first, 'pin follows the active version, never another sha'
    updater.pin(tool, second)
    assert updater.active()['tool']['version'] == '1.5.0'


def test_first_install_requires_expected_license(tmp_path):
    repo = _repo(tmp_path, {**BASE, 'LICENSE': 'All rights reserved'})
    updater = Updater(tmp_path / 'vendor-root')
    result = updater.update(_vendor(repo))
    assert result['status'] == 'blocked' and result['reasons'] == ['license_not_expected']
    assert updater.active() == {}


def test_gstack_compat_requires_gstack_ru_roles(tmp_path):
    roles = {f'{role}/SKILL.md': 'x' for role in ('office-hours', 'autoplan', 'review', 'qa')}
    repo = _repo(tmp_path, {**BASE, **roles})
    gstack = registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(
        name='gstack', **{'class': 'A'}, url=str(repo), ref='main', license_expected='MIT',
        compat_test={'kind': 'files', 'files': ['LICENSE']})]})[0]
    result = Updater(tmp_path / 'vendor-root').update(gstack)
    assert result['status'] == 'error' and 'retro/SKILL.md' in result['compat']['missing']


def test_network_and_classes_guarded(tmp_path):
    remote = registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(
        name='gstack', **{'class': 'A'}, url='https://github.com/garrytan/gstack', ref='main',
        compat_test={'kind': 'files', 'files': ['LICENSE']})]})[0]
    assert Updater(tmp_path).update(remote)['error_code'] == 'network_denied'
    with pytest.raises(ValueError):
        registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(
            name='x', **{'class': 'A'}, url='https://evil.example/x', compat_test={'kind': 'files', 'files': ['a']})]})
    with pytest.raises(ValueError, match='Class C'):
        registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(name='ported', **{'class': 'C'}, url='')]})


def test_class_c_drift_never_merges(tmp_path):
    source = tmp_path / 'source.py'
    source.write_text('v1', encoding='utf-8')
    import hashlib
    vendors = registry.parse({'schema': 'yaall.vendor.v1', 'vendor': [dict(
        name='ported', **{'class': 'C'}, url='local', ported=[dict(
            source=str(source), target='yaall/x.py', sha256=hashlib.sha256(b'v1').hexdigest())])]})
    updater = Updater(tmp_path / 'vendor-root')
    assert updater.drift(vendors)['rows'][0]['state'] == 'unchanged'
    source.write_text('v2', encoding='utf-8')
    result = updater.drift(vendors)
    assert result['rows'][0]['state'] == 'changed' and Path(result['artifact_path']).is_file()
    assert updater.update(vendors[0])['outcome'] == 'manual_only'


def test_repository_vendor_registry_is_valid(tmp_path):
    vendors = registry.load(REPO_ROOT / 'vendor.toml')
    assert {vendor.name for vendor in vendors} >= {'gstack', 'yandex-cloud-mcp', 'yandex-search-mcp'}
    assert run('list', registry=REPO_ROOT / 'vendor.toml', root=tmp_path / 'vendor')['status'] == 'ok'
    assert not (tmp_path / 'vendor').exists()


def test_gstack_ru_schema_and_compat(tmp_path):
    raw = gstack_ru.load()
    assert any(role['gstack'] == 'ship' and not role['auto'] for role in raw['role'])
    legal = gstack_ru.checklist('legal')
    assert legal and all(item['source'] for item in legal)
    assert any(not item['verified'] for item in legal)
    assert gstack_ru.compat(None)['status'] == 'skipped'
    fake = tmp_path / 'gstack'
    for role in ('office-hours', 'autoplan', 'review', 'qa'):
        (fake / role).mkdir(parents=True)
        (fake / role / 'SKILL.md').write_text('x')
    result = gstack_ru.compat(fake)
    assert result['status'] == 'failed' and result['missing_roles'] == ['retro']
    (fake / 'retro').mkdir()
    (fake / 'retro' / 'SKILL.md').write_text('x')
    assert gstack_ru.compat(fake)['status'] == 'ok'


def test_cli_vendor_update_logs_network_denied(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('YAALL_VENDOR_DIR', str(tmp_path / 'vendor'))
    from yaall.cli import main
    assert main(['vendor', 'update', 'gstack', '--registry', str(REPO_ROOT / 'vendor.toml')]) == 2
    output = json.loads(capsys.readouterr().out)
    assert output['results'][0]['error_code'] == 'network_denied'
    record = json.loads((tmp_path / 'runlog.jsonl').read_text().splitlines()[-1])
    assert record['service'] == 'vendor' and record['network'] == 'denied'
