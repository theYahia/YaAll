"""Strict parser for the article frontmatter subset used by templates/site-astro.

Supported: `key: scalar`, `key: [flow, list]`, `key: { flow: map }`, and block lists
(`- scalar` or `- { flow: map }`). Anything else is rejected rather than guessed, so
the Python gate and Astro never disagree silently.
"""
from __future__ import annotations

import json
import re

_KEY = re.compile(r'^([a-z_][a-z0-9_]*):(?:\s+(.*))?$')


class _Flow:
    def __init__(self, text: str) -> None:
        self.text = text
        self.pos = 0

    def ws(self) -> None:
        while self.pos < len(self.text) and self.text[self.pos] in ' \t':
            self.pos += 1

    def value(self, stop: str = '') -> object:
        self.ws()
        char = self.text[self.pos:self.pos + 1]
        if char == '"':
            decoder = json.JSONDecoder()
            value, end = decoder.raw_decode(self.text, self.pos)
            self.pos = end
            return value
        if char == '{':
            return self.mapping()
        if char == '[':
            return self.sequence()
        start = self.pos
        while self.pos < len(self.text) and self.text[self.pos] not in stop:
            self.pos += 1
        return _scalar(self.text[start:self.pos].strip())

    def expect(self, char: str) -> None:
        self.ws()
        if self.text[self.pos:self.pos + 1] != char:
            raise ValueError(f'Expected {char!r} in frontmatter')
        self.pos += 1

    def mapping(self) -> dict:
        self.expect('{')
        result = {}
        self.ws()
        if self.text[self.pos:self.pos + 1] == '}':
            self.pos += 1
            return result
        while True:
            self.ws()
            match = re.match(r'[a-z_][a-z0-9_]*', self.text[self.pos:])
            if not match:
                raise ValueError('Invalid flow mapping key')
            self.pos += match.end()
            self.expect(':')
            result[match.group(0)] = self.value(',}')
            self.ws()
            if self.text[self.pos:self.pos + 1] == ',':
                self.pos += 1
                continue
            self.expect('}')
            return result

    def sequence(self) -> list:
        self.expect('[')
        result = []
        self.ws()
        if self.text[self.pos:self.pos + 1] == ']':
            self.pos += 1
            return result
        while True:
            result.append(self.value(',]'))
            self.ws()
            if self.text[self.pos:self.pos + 1] == ',':
                self.pos += 1
                continue
            self.expect(']')
            return result


# Plain scalars YAML would turn into something other than a string (bool/null/float/date/special).
_YAML_SPECIAL = re.compile(
    r'(?i:null|~|true|false|yes|no|on|off|y|n|\.nan|[-+]?\.inf)|'
    r'[-+]?(\d[\d_]*)?\.\d+([eE][-+]?\d+)?|[-+]?\d+[eE][-+]?\d+|0[xob][0-9a-fA-F_]+|'
    r'\d{4}-\d{2}-\d{2}([Tt ].*)?')


def _scalar(text: str) -> object:
    if text in {'null', ''}:
        return None
    if text in {'true', 'false'}:
        return text == 'true'
    if re.fullmatch(r'-?\d+', text):
        return int(text)
    if text.startswith(("'", '"')):
        raise ValueError('Use double-quoted JSON-style strings')
    if _YAML_SPECIAL.fullmatch(text) or text[:1] in '&*!|>%@`#' or ': ' in text or text.endswith(':'):
        # Astro's YAML would read these differently from this parser; require quotes instead of guessing.
        raise ValueError(f'Ambiguous plain scalar {text[:20]!r}: quote it or use lowercase null/true/false')
    return text


def _parse_value(text: str) -> object:
    flow = _Flow(text)
    value = flow.value()
    flow.ws()
    if flow.pos != len(text):
        raise ValueError('Trailing characters in frontmatter value')
    return value


def split(markdown: str) -> tuple[dict, str]:
    text = markdown.replace('\r\n', '\n').lstrip('\ufeff')
    if not text.startswith('---\n'):
        raise ValueError('Article has no frontmatter')
    end = text.find('\n---\n', 4)
    if end < 0:
        raise ValueError('Unterminated frontmatter')
    data: dict = {}
    current: str | None = None
    for line in text[4:end].split('\n'):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        if line.startswith('  - ') or line.startswith('- '):
            if current is None or not isinstance(data.get(current), list):
                raise ValueError('List item without a list key')
            data[current].append(_parse_value(line.split('- ', 1)[1].strip()))
            continue
        match = _KEY.match(line)
        if not match:
            raise ValueError(f'Unsupported frontmatter line: {line[:40]}')
        key, raw = match.group(1), match.group(2)
        if key in data:
            raise ValueError(f'Duplicate frontmatter key: {key}')
        current = key
        data[key] = [] if raw is None else _parse_value(raw.strip())
    return data, text[end + 5:]
