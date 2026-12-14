"""SYNTHETIC storage contracts; all writes remain in pytest temporary storage."""
import hashlib
import json

import pytest

from yaall.env import validate_data_dir
from yaall.snapshot import atomic_write_json, period_lock, read_snapshot, select_snapshot, write_snapshot
from yaall.sources import base_snapshot
from yaall.migration import migrate
from yaall.config import load_site_config


def test_immutable_write_and_hash(tmp_path):
    path = tmp_path / 'synthetic.json'
    digest = atomic_write_json(path, {'amount': '1.00'})
    original = path.read_bytes()
    assert digest == hashlib.sha256(original).hexdigest()
    with pytest.raises(FileExistsError):
        atomic_write_json(path, {'amount': '2.00'})
    assert path.read_bytes() == original


def test_lock_conflict_preserves_owner_lock(tmp_path):
    with period_lock(tmp_path, 'rsya', 'example.test', '2026-11'):
        with pytest.raises(FileExistsError, match='lock'):
            with period_lock(tmp_path, 'rsya', 'example.test', '2026-11'):
                pytest.fail('Concurrent writer entered')
        assert len(list(tmp_path.rglob('*.lock'))) == 1
    assert not list(tmp_path.rglob('*.lock'))


def test_failed_snapshot_never_hides_success(tmp_path):
    good = base_snapshot('rsya', 'example.test', '2026-11')
    good.update(status='ok', revenue_rub='1.00')
    path, digest = write_snapshot(tmp_path, good)
    failed = base_snapshot('rsya', 'example.test', '2026-11')
    failed.update(status='error', error_code='auth_error')
    error_path, _ = write_snapshot(tmp_path, failed)
    selected, selected_path = select_snapshot(tmp_path, 'rsya', 'example.test', '2026-11')
    assert selected_path == path
    assert selected['data']['revenue_rub'] == '1.00'
    assert 'errors' in error_path.parts
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    path.write_bytes(b'{}')
    with pytest.raises(ValueError, match='integrity'):
        read_snapshot(path)


@pytest.mark.parametrize('path', ['D:/unsafe', 'd:\\unsafe', 'C:/Users/owner/OneDrive/data', '//server/share'])
def test_protected_data_dir_rejected(path):
    with pytest.raises(ValueError):
        validate_data_dir(path)


def test_legacy_read_is_readonly_and_uncertain(tmp_path):
    path = tmp_path / 'synthetic_legacy.json'
    path.write_text(json.dumps(dict(service='rsya', site='example.test', month='2026-11',
                                   timezone='Europe/Moscow', status='ok', revenue_rub='2.00')))
    before = path.read_bytes()
    result = read_snapshot(path)
    assert result['schema_version'] == 1
    assert result['status'] == 'partial'
    assert result['source_revision']['input_sha256'] == hashlib.sha256(before).hexdigest()
    assert path.read_bytes() == before


def test_migration_dry_run_and_copy_only(tmp_path):
    source = tmp_path / 'source' / 'synthetic_legacy.json'
    source.parent.mkdir()
    source.write_text(json.dumps(dict(service='rsya', site='example.test', month='2026-11', status='ok', revenue_rub='2.00')))
    before = source.read_bytes()
    root = tmp_path / 'destination'
    preview = migrate(root, source=source)
    assert preview['files'][0]['action'] == 'would_copy'
    assert not root.exists()
    applied = migrate(root, source=source, apply=True)
    assert applied['files'][0]['action'] == 'copied'
    assert source.read_bytes() == before
    repeated = migrate(root, source=source, apply=True)
    assert repeated['files'][0]['action'] == 'already_copied'
    assert len(list((root / 'snapshots').rglob('*.json'))) == 1


def test_config_order_first_match_and_other(tmp_path):
    path = tmp_path / 'synthetic.toml'
    path.write_text('site="example.test"\n[[sections]]\nname="blog"\nmatch="prefix"\npattern="/blog/"\n[[sections]]\nname="nested"\nmatch="regex"\npattern="^/blog/special"\n')
    config = load_site_config(path)
    assert config.classify('/blog/special') == 'blog'
    assert config.classify('/catalog/item') == 'other'


def test_nested_reparse_rejected_before_descendant_access(tmp_path, monkeypatch):
    from pathlib import Path
    from yaall.env import safe_local_path
    target = tmp_path / 'nested'
    original = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == target or original(self))
    with pytest.raises(ValueError, match='Symlink'):
        safe_local_path(target / 'unreadable' / 'artifact.json')


def test_env_file_reparse_rejected(tmp_path, monkeypatch):
    from pathlib import Path
    from yaall.env import load_env_local
    target = tmp_path / '.env.local'
    original = Path.is_symlink
    monkeypatch.setattr(Path, 'is_symlink', lambda self: self == target or original(self))
    with pytest.raises(ValueError, match='Symlink'):
        load_env_local(tmp_path)


def test_incomplete_publication_does_not_hide_previous_success(tmp_path, monkeypatch):
    from yaall import snapshot
    first = base_snapshot('rsya', 'example.test', '2026-11')
    first.update(status='ok', revenue_rub='1.00')
    original, _ = write_snapshot(tmp_path, first)
    second = base_snapshot('rsya', 'example.test', '2026-11')
    second.update(status='ok', revenue_rub='2.00')
    real_write = snapshot.atomic_write_bytes
    def fail_sidecar(path, raw):
        if path.name.endswith('.sha256'):
            raise OSError('SYNTHETIC failed sidecar')
        return real_write(path, raw)
    monkeypatch.setattr(snapshot, 'atomic_write_bytes', fail_sidecar)
    with pytest.raises(OSError):
        write_snapshot(tmp_path, second)
    selected, path = select_snapshot(tmp_path, 'rsya', 'example.test', '2026-11')
    assert path == original
    assert selected['data']['revenue_rub'] == '1.00'
    assert any(item['code'] == 'invalid_snapshot_skipped' for item in selected['warnings'])
