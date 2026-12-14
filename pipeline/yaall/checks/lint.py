"""Optional deterministic YaGEO checks. No fetching without explicit consent."""
from __future__ import annotations

import importlib
import json
import re
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

from ..http import APIError, fetch_public, require_permit


def _modules() -> tuple:
    try:
        validators = importlib.import_module("scripts._jsonld_validators")
        crawlers = importlib.import_module("scripts._crawler_checks")
        bs4 = importlib.import_module("bs4")
    except ImportError:
        raise ImportError("Install yaall[lint] with the local YaGEO package") from None
    return validators, crawlers, bs4


def _validate_url(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("Expected a public page URL without credentials, query or fragment")
    return f"{parsed.scheme}://{parsed.netloc}"


def lint_html(html: str, *, url: str, robots_text: str | None = None,
              sitemap_xml: str | None = None) -> dict:
    """Check supplied content only. Output codes, not raw content or third-party URLs."""
    _validate_url(url)
    validators, crawlers, bs4 = _modules()
    soup = bs4.BeautifulSoup(html, "lxml")
    issues = []
    schemas = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            value = json.loads(tag.string or "")
            values = value if isinstance(value, list) else value.get("@graph", [value]) if isinstance(value, dict) else None
            if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
                raise ValueError("Invalid JSON-LD")
            schemas.extend(values)
        except (ValueError, TypeError):
            issues.append(dict(check="jsonld", severity="error", code="invalid_jsonld"))
    if not schemas:
        issues.append(dict(check="jsonld", severity="warning", code="missing_jsonld"))
    for schema in schemas:
        kind = validators._schema_type(schema).lower()
        validator = validators._VALIDATORS.get(kind)
        if validator is not None:
            try:
                info = validator(schema)
                for issue in info.issues:
                    issues.append(dict(check="jsonld", severity=issue.severity, code="schema_field", field=issue.field))
            except (ValueError, TypeError, AttributeError):
                issues.append(dict(check="jsonld", severity="error", code="invalid_schema"))
    canonical = soup.find("link", rel=re.compile(r"canonical", re.I))
    href = canonical.get("href") if canonical else None
    canonical_ok = bool(isinstance(href, str) and href and crawlers._normalize_url(urljoin(url, href)) == crawlers._normalize_url(url))
    if not canonical_ok:
        issues.append(dict(check="canonical", severity="warning", code="missing_or_mismatched_canonical"))
    robots = None
    if robots_text is not None:
        path = urlsplit(url).path or "/"
        rules, sitemap_urls = crawlers._parse_robots(robots_text, path)
        robots = {agent: not crawlers._is_path_blocked(path, rules, agent)
                  for agent in ("yandexbot", "yandexadditionalbot")}
        if not all(robots.values()):
            issues.append(dict(check="robots", severity="error", code="crawler_blocked"))
        if not sitemap_urls:
            issues.append(dict(check="robots", severity="warning", code="missing_sitemap_directive"))
    sitemap = None
    if sitemap_xml is not None:
        try:
            tree = ElementTree.fromstring(sitemap_xml)
            if tree.tag.rsplit("}", 1)[-1] != "urlset":
                sitemap = dict(status="partial", target_present=None)
                issues.append(dict(check="sitemap", severity="warning", code="sitemap_index_not_expanded"))
            else:
                locs = [node.text or "" for node in tree.iter() if node.tag.rsplit("}", 1)[-1] == "loc"]
                sitemap = dict(status="ok", target_present=any(crawlers._normalize_url(loc.strip()) == crawlers._normalize_url(url) for loc in locs))
                if not sitemap["target_present"]:
                    issues.append(dict(check="sitemap", severity="warning", code="target_not_in_sitemap"))
        except ElementTree.ParseError:
            sitemap = dict(status="error", target_present=None)
            issues.append(dict(check="sitemap", severity="error", code="invalid_xml"))
    partial = bool(sitemap and sitemap['status'] != 'ok')
    for issue in issues:
        issue['message'] = issue['code'].replace('_', ' ')
        issue['location'] = issue.get('field', issue['check'])
    return dict(service="lint", status="partial" if partial else "ok",
                run_status='completed', findings=issues, issues=issues,
                summary={"errors": sum(issue["severity"] == "error" for issue in issues),
                         "warnings": sum(issue["severity"] == "warning" for issue in issues),
                         'info': sum(issue['severity'] == 'info' for issue in issues)}, canonical_ok=canonical_ok,
                robots=robots, sitemap=sitemap)


def lint_url(url: str, *, permit=None, allowed_hosts=None, allow_network: bool = False) -> dict:
    require_permit(permit)
    base = _validate_url(url)
    if not allowed_hosts:
        raise ValueError('Network lint requires configured allowed hosts')
    _modules()
    try:
        contents = []
        statuses = []
        for target in (url, base + "/robots.txt", base + "/sitemap.xml"):
            contents.append(fetch_public(target, permit, allowed_hosts))
            statuses.append(200)
    except APIError as error:
        statuses.append(error.http_status)
        findings = [dict(check="network", severity="error", code="fetch_failed", message='Public fetch failed', location='network')]
        return dict(service="lint", status="error", run_status="error", issues=findings,
                    findings=findings, summary={"errors": 1, "warnings": 0, 'info': 0},
                    requests=len(statuses), http_statuses=statuses)
    result = lint_html(contents[0], url=url, robots_text=contents[1], sitemap_xml=contents[2])
    return {**result, 'requests': len(statuses), 'http_statuses': statuses}
