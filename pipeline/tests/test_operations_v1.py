"""SYNTHETIC command integration and secret-safe operational metadata."""
import hashlib
import json

import pytest

from yaall.cli import main, pull_service
from yaall.http import AuthError


def test_cli_invalid_arguments_are_logged_without_raw_input(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    assert main(['--SYNTHETIC-PRIVATE-ARG']) == 2
    captured = capsys.readouterr()
    assert 'SYNTHETIC-PRIVATE-ARG' not in captured.err
    log = json.loads((tmp_path / 'runlog.jsonl').read_text())
    assert log['exit_code'] == 2
    assert log['period'] is None


def test_incomplete_period_refused_without_transport(tmp_path, monkeypatch):
    class Forbidden:
        def get(self, *args, **kwargs):
            pytest.fail('Incomplete calendar reached transport')
    result = pull_service('rsya', site='example.test', month='2099-11', allow_network=True,
                          output_dir=tmp_path, client=Forbidden())
    assert result['status'] == 'error'
    assert not list((tmp_path / 'snapshots').rglob('*.json'))


def test_fake_secret_never_reaches_artifacts_or_streams(tmp_path, monkeypatch, capsys):
    marker = 'FAKE-TOKEN-DO-NOT-USE-SYNTHETIC-83A9'
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('YANDEX_RSYA_TOKEN', marker)
    (tmp_path / '.env.local').write_text('YANDEX_RSYA_TOKEN=' + marker)
    def fail(*args, **kwargs):
        raise AuthError(marker, http_status=403)
    monkeypatch.setattr('yaall.sources.rsya.pull_month', fail)
    assert main(['pull', 'rsya', '--site', 'example.test', '--month', '2026-11', '--allow-network']) == 2
    captured = capsys.readouterr()
    assert marker not in captured.out + captured.err
    for path in tmp_path.rglob('*'):
        if path.is_file() and path.name != '.env.local':
            assert marker.encode() not in path.read_bytes()


def test_lock_conflict_cli_is_two(tmp_path, monkeypatch, capsys):
    from yaall.snapshot import period_lock
    from yaall.sources import base_snapshot
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    monkeypatch.setenv('YANDEX_RSYA_TOKEN', 'FAKE-TOKEN-DO-NOT-USE-SYNTHETIC-LOCK')
    def response(*args, **kwargs):
        result = base_snapshot('rsya', 'example.test', '2026-11')
        result.update(status='partial', revenue_rub='1.00')
        return result
    monkeypatch.setattr('yaall.sources.rsya.pull_month', response)
    with period_lock(tmp_path, 'rsya', 'example.test', '2026-11'):
        assert main(['pull', 'rsya', '--site', 'example.test', '--month', '2026-11', '--allow-network']) == 2
    assert json.loads(capsys.readouterr().out)['error_code'] == 'lock_conflict'


def test_help_operation_logged(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    assert main(['--help']) == 0
    assert 'Exit codes:' in capsys.readouterr().out
    assert json.loads((tmp_path / 'runlog.jsonl').read_text())['exit_code'] == 0


def test_lint_findings_not_execution_failure_without_flag(tmp_path, monkeypatch, capsys):
    pytest.importorskip('scripts._jsonld_validators')
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path))
    path = tmp_path / 'synthetic.html'
    path.write_text('<script type="application/ld+json">invalid</script>')
    args = ['lint', '--url', 'https://example.test/', '--html', str(path)]
    assert main(args) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['run_status'] == 'completed'
    assert result['summary']['errors'] > 0
    assert all('message' in item and 'location' in item for item in result['findings'])
    assert main([*args, '--fail-on', 'error']) == 2
    capsys.readouterr()
