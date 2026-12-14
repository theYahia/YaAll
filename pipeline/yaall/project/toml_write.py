"""Minimal TOML emitter for manifests: the stdlib reads TOML but cannot write it."""
from __future__ import annotations

import json
import re

_BARE_KEY = re.compile(r'[A-Za-z0-9_-]+')


def _key(name: str) -> str:
    return name if _BARE_KEY.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _scalar(value: object) -> str:
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str):
        # JSON string escapes are a valid subset of TOML basic strings.
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list) and all(not isinstance(item, (dict, list)) for item in value):
        return '[' + ', '.join(_scalar(item) for item in value) + ']'
    if isinstance(value, dict) and all(not isinstance(item, (dict, list)) for item in value.values()):
        return '{ ' + ', '.join(f'{_key(k)} = {_scalar(v)}' for k, v in value.items()) + ' }' if value else '{}'
    if value is None:
        raise ValueError('TOML has no null; omit unknown values')
    raise ValueError(f'Unsupported TOML value: {type(value).__name__}')


def _is_table_array(value: object) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, dict) for item in value)


def _emit(table: dict, prefix: tuple[str, ...], lines: list[str]) -> None:
    nested = []
    for name, value in table.items():
        if value is None:
            continue
        if isinstance(value, dict) and value:
            nested.append((name, value))
        elif _is_table_array(value):
            nested.append((name, value))
        else:
            lines.append(f'{_key(name)} = {_scalar(value)}')
    for name, value in nested:
        path = '.'.join(_key(part) for part in (*prefix, name))
        if isinstance(value, dict):
            lines.extend(['', f'[{path}]'])
            _emit(value, (*prefix, name), lines)
        else:
            for item in value:
                lines.extend(['', f'[[{path}]]'])
                _emit(item, (*prefix, name), lines)


def dumps(data: dict) -> str:
    lines: list[str] = []
    _emit(data, (), lines)
    return '\n'.join(lines).lstrip('\n') + '\n'
