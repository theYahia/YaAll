"""The offline suite must fail rather than silently contact a service."""
import socket
import os

import pytest


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def denied(*args, **kwargs):
        raise AssertionError("Network access is forbidden in offline tests")
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    monkeypatch.setattr(socket, 'getaddrinfo', denied)


@pytest.fixture(autouse=True)
def isolate_data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('YAALL_DATA_DIR', str(tmp_path / 'synthetic-data'))
    for name in ('YANDEX_RSYA_TOKEN', 'YANDEX_METRIKA_TOKEN', 'YANDEX_WEBMASTER_TOKEN'):
        monkeypatch.delenv(name, raising=False)
