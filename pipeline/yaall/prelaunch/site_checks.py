"""Deterministic checks over a built static site (dist/). Each returns findings, never scores.

A finding is {check, severity: error|warning, code, location}. No network, no LLM.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from ..env import safe_local_path
from .html import Element, parse

SITEMAP_LIMIT = 50000
# Hosts the Russian-market stack accepts without a services-register entry (own site excluded).
ALWAYS_ALLOWED = {'mc.yandex.ru', 'yandex.ru', 'an.yandex.ru', 'yastatic.net'}
FOREIGN_TRACKERS = re.compile(r'(googletagmanager|google-analytics|fonts\.googleapis|fonts\.gstatic|'
                              r'cdn\.jsdelivr|unpkg\.com|cdnjs\.cloudflare|facebook\.net|connect\.facebook)', re.I)


def _finding(check: str, severity: str, code: str, location: str) -> dict:
    return dict(check=check, severity=severity, code=code, location=location)


class Site:
    def __init__(self, dist: Path, config: dict) -> None:
        self.dist = safe_local_path(dist)
        self.config = config
        self.host = urlsplit(config['url']).hostname
        self.pages: dict[str, Element] = {}
        for path in sorted(self.dist.rglob('*.html')):
            route = '/' + path.relative_to(self.dist).parent.as_posix().strip('.') + '/'
            self.pages[route.replace('//', '/')] = parse(path.read_text(encoding='utf-8'))
        self._articles = {route: page for route, page in self.pages.items()
                          if page.find_all(lambda e: e.tag == 'article' and 'data-template' in e.attrs)}

    def articles(self) -> dict[str, Element]:
        return self._articles


def _attr(name: str, value: str | None = None):
    return lambda e: name in e.attrs and (value is None or e.attrs[name] == value)


def check_data_goal(site: Site) -> list[dict]:
    findings = []
    for route, page in site.pages.items():
        for link in page.find_all(lambda e: e.tag == 'a' and 'sponsored' in e.attrs.get('rel', '')):
            if not link.attrs.get('data-goal'):
                findings.append(_finding('data_goal', 'error', 'affiliate_without_goal', route))
        for cta in page.find_all(_attr('data-cta', 'm3')):
            if not cta.find_all(lambda e: e.tag == 'a' and e.attrs.get('data-goal')):
                findings.append(_finding('data_goal', 'error', 'cta_without_goal', route))
    return findings


def check_ad_marking(site: Site) -> list[dict]:
    findings = []
    for route, page in site.pages.items():
        for block in page.find_all(_attr('data-ad', 'affiliate')):
            if 'Реклама' not in block.text:
                findings.append(_finding('ad_marking', 'error', 'ad_label_missing', route))
            if not block.attrs.get('data-erid') or 'erid' not in block.text:
                findings.append(_finding('ad_marking', 'error', 'erid_missing', route))
            links = block.find_all(lambda e: e.tag == 'a')
            if any('sponsored' not in link.attrs.get('rel', '') for link in links):
                findings.append(_finding('ad_marking', 'error', 'rel_sponsored_missing', route))
        loose = page.find_all(lambda e: e.tag == 'a' and 'sponsored' in e.attrs.get('rel', ''))
        wrapped = sum(len(b.find_all(lambda e: e.tag == 'a')) for b in page.find_all(_attr('data-ad', 'affiliate')))
        if len(loose) > wrapped:
            findings.append(_finding('ad_marking', 'error', 'sponsored_link_outside_marked_block', route))
    return findings


def check_cookie_consent(site: Site) -> list[dict]:
    findings = []
    for route, page in site.pages.items():
        if not page.find_all(_attr('data-cookie-consent')):
            findings.append(_finding('cookie_consent', 'error', 'cookie_banner_missing', route))
        for script in page.find_all(lambda e: e.tag == 'script' and 'src' in e.attrs):
            if 'mc.yandex.ru' in script.attrs['src']:
                findings.append(_finding('cookie_consent', 'error', 'metrika_loaded_before_consent', route))
    return findings


def check_legal_pages(site: Site) -> list[dict]:
    findings = []
    for route in ('/privacy/', '/about/'):
        if route not in site.pages:
            findings.append(_finding('legal_pages', 'error', 'page_missing', route))
    privacy = site.pages.get('/privacy/')
    if privacy is not None and privacy.find_all(_attr('data-legal-status', 'draft')):
        findings.append(_finding('legal_pages', 'error', 'privacy_operator_missing', '/privacy/'))
    return findings


def _external_hosts(page: Element) -> set[str]:
    hosts = set()
    for element in page.find_all(lambda e: e.tag in {'script', 'link', 'img', 'iframe'}):
        url = element.attrs.get('src') or (element.attrs.get('href') if element.tag == 'link' else None)
        if url and url.startswith(('http://', 'https://', '//')):
            hosts.add(urlsplit(url if not url.startswith('//') else 'https:' + url).hostname or '')
    for script in page.find_all(lambda e: e.tag == 'script' and 'src' not in e.attrs):
        hosts.update(re.findall(r"https?://([a-z0-9.-]+)/", script.text))
    return hosts


def check_external_scripts(site: Site) -> list[dict]:
    registered = {service['domain'] for service in site.config.get('services', [])}
    allowed = ALWAYS_ALLOWED | registered | {site.host}
    findings = []
    for route, page in site.pages.items():
        for host in sorted(_external_hosts(page) - allowed):
            severity = 'error' if FOREIGN_TRACKERS.search(host) or host not in registered else 'warning'
            findings.append(_finding('external_scripts', severity, f'unregistered_host:{host}', route))
    return findings


def _sitemap_locs(site: Site) -> tuple[list[str], list[dict]]:
    path = site.dist / 'sitemap.xml'
    if not path.is_file():
        return [], [_finding('sitemap', 'error', 'sitemap_missing', '/sitemap.xml')]
    try:
        tree = ElementTree.fromstring(path.read_bytes())
    except ElementTree.ParseError:
        return [], [_finding('sitemap', 'error', 'invalid_xml', '/sitemap.xml')]
    if tree.tag.rsplit('}', 1)[-1] != 'urlset':
        return [], [_finding('sitemap', 'error', 'nested_sitemap_index', '/sitemap.xml')]
    locs = [(node.text or '').strip() for node in tree.iter() if node.tag.rsplit('}', 1)[-1] == 'loc']
    return locs, []


def check_sitemap(site: Site) -> list[dict]:
    locs, findings = _sitemap_locs(site)
    if findings:
        return findings
    if len(locs) > SITEMAP_LIMIT:
        findings.append(_finding('sitemap', 'error', 'over_50000_urls', '/sitemap.xml'))
    paths = {urlsplit(loc).path for loc in locs}
    for route in site.articles():
        if route not in paths:
            findings.append(_finding('sitemap', 'warning', 'article_not_in_sitemap', route))
    for loc in locs:
        if urlsplit(loc).hostname != site.host:
            findings.append(_finding('sitemap', 'error', 'foreign_host_in_sitemap', urlsplit(loc).path))
    return findings


def check_risk_zones(site: Site, extra_patterns: list[str] | None = None) -> list[dict]:
    from ..niche import risk_patterns
    patterns = risk_patterns(list(site.config.get('risk_zones', [])))
    patterns += [re.compile(re.escape(item), re.I) for item in (extra_patterns or [])]
    locs, findings = _sitemap_locs(site)
    for loc in locs:
        path = urlsplit(loc).path
        if any(pattern.search(path) for pattern in patterns):
            findings.append(_finding('risk_zones', 'error', 'risk_zone_url_in_sitemap', path))
    return findings


def check_manual_ad_slot(site: Site) -> list[dict]:
    findings = []
    article_routes = set(site.articles())
    for route, page in site.pages.items():
        slots = page.find_all(_attr('data-slot', 'rsya'))
        if len(slots) > 1:
            findings.append(_finding('manual_ad_slot', 'error', 'more_than_one_rsya_slot', route))
        if route not in article_routes and any(slot.attrs.get('data-enabled') == 'true' for slot in slots):
            findings.append(_finding('manual_ad_slot', 'error', 'rsya_outside_article', route))
        if not site.config.get('rsya', {}).get('enabled') and any(
                slot.attrs.get('data-enabled') == 'true' for slot in slots):
            findings.append(_finding('manual_ad_slot', 'error', 'rsya_enabled_before_gate', route))
    return findings


def check_static_output(site: Site) -> list[dict]:
    if not site.pages:
        return [_finding('static_output', 'error', 'no_static_pages', str(site.dist))]
    if (site.dist / '_worker.js').exists() or (site.dist.parent / 'dist' / 'server').is_dir():
        return [_finding('static_output', 'error', 'server_output_present', str(site.dist))]
    return []


def check_seo_basics(site: Site) -> list[dict]:
    findings = []
    for route, page in site.pages.items():
        canonical = page.find_all(lambda e: e.tag == 'link' and e.attrs.get('rel') == 'canonical')
        if not canonical or urlsplit(canonical[0].attrs.get('href', '')).path != route:
            findings.append(_finding('seo', 'error', 'canonical_missing_or_mismatched', route))
        for block in page.find_all(lambda e: e.tag == 'script' and e.attrs.get('type') == 'application/ld+json'):
            try:
                json.loads(block.text)
            except ValueError:
                findings.append(_finding('seo', 'error', 'invalid_jsonld', route))
        if len(page.find_all(lambda e: e.tag == 'h1')) != 1:
            findings.append(_finding('seo', 'error', 'h1_count', route))
    robots = site.dist / 'robots.txt'
    if not robots.is_file() or 'Sitemap:' not in robots.read_text(encoding='utf-8'):
        findings.append(_finding('seo', 'error', 'robots_without_sitemap', '/robots.txt'))
    return findings


CHECKS = {
    'data_goal': check_data_goal, 'ad_marking': check_ad_marking, 'cookie_consent': check_cookie_consent,
    'legal_pages': check_legal_pages, 'external_scripts': check_external_scripts, 'sitemap': check_sitemap,
    'risk_zones': check_risk_zones, 'manual_ad_slot': check_manual_ad_slot, 'static_output': check_static_output,
    'seo': check_seo_basics,
}
