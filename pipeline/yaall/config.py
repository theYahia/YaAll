"""Explicit site-owned configuration, never credentials."""
import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from .env import safe_local_path
from .sources import validate_site


@dataclass(frozen=True)
class SectionRule:
    name: str
    match: str
    pattern: str


@dataclass(frozen=True)
class SiteConfig:
    site: str
    metrika_counter_id: str | None = None
    webmaster_host: str = ''
    timezone: str = 'Europe/Moscow'
    sections: tuple[SectionRule, ...] = ()
    lint_allowed_hosts: tuple[str, ...] = ()

    def classify(self, path: str) -> str:
        for rule in self.sections:
            if (path.startswith(rule.pattern) if rule.match == 'prefix' else re.search(rule.pattern, path)):
                return rule.name
        return 'other'


def default_site_config(site: str) -> SiteConfig:
    site = validate_site(site)
    return SiteConfig(site, webmaster_host=f'https://{site}:443', lint_allowed_hosts=(site,))


def load_site_config(path: Path, *, site: str | None = None) -> SiteConfig:
    path = safe_local_path(path)
    raw = json.loads(path.read_text(encoding='utf-8')) if path.suffix == '.json' else tomllib.loads(path.read_text(encoding='utf-8'))
    return parse_site_config(raw, site=site)


def parse_site_config(raw: dict, *, site: str | None = None) -> SiteConfig:
    """Shared by site.toml files and the `[site]` table of project manifests."""
    hostname = validate_site(raw['site'])
    if site is not None and hostname != validate_site(site):
        raise ValueError('Site configuration hostname mismatch')
    if raw.get('timezone', 'Europe/Moscow') != 'Europe/Moscow':
        raise ValueError('V1 supports Europe/Moscow only')
    rules = []
    names = {'other'}
    for item in raw.get('sections', []):
        name, match, pattern = item['name'], item['match'], item['pattern']
        if not re.fullmatch(r'[a-z][a-z0-9_-]*', name) or name in names or match not in {'prefix', 'regex'} or not isinstance(pattern, str) or not pattern:
            raise ValueError('Invalid or duplicate section rule')
        if match == 'regex':
            re.compile(pattern)
        names.add(name)
        rules.append(SectionRule(name, match, pattern))
    host = raw.get('webmaster_host', f'https://{hostname}:443')
    parsed = urlsplit(host)
    if parsed.scheme != 'https' or parsed.hostname != hostname or parsed.port not in (None, 443) or parsed.username or parsed.password or parsed.path not in ('', '/') or parsed.query or parsed.fragment:
        raise ValueError('Invalid Webmaster host')
    counter = raw.get('metrika_counter_id') or None
    if counter is not None and (isinstance(counter, bool) or not str(counter).isascii() or not str(counter).isdigit()):
        raise ValueError('Invalid counter identifier')
    hosts = tuple(validate_site(value) for value in raw.get('lint_allowed_hosts', [hostname]))
    return SiteConfig(hostname, str(counter) if counter is not None else None, host, 'Europe/Moscow', tuple(rules), hosts)
