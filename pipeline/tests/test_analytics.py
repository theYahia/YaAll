"""Offline analytics contracts; fixtures contain deliberately private extra fields."""
import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from yaall.http import APIError, AuthError, Client, network_permit
from yaall.sources import metrika, webmaster


@pytest.fixture(autouse=True)
def explicit_consent(monkeypatch):
    for adapter in (metrika, webmaster):
        original = adapter.pull_month
        def permitted(*args, _original=original, **kwargs):
            return _original(*args, permit=network_permit(True), allow_incomplete=True, **kwargs)
        monkeypatch.setattr(adapter, "pull_month", permitted)


def site_config():
    sections = [SimpleNamespace(name=name, match="prefix", pattern="/" + name) for name in ("news", "shop")]
    sections.append(SimpleNamespace(name="other", match="default", pattern=""))
    def classify(path):
        return "news" if path.startswith("/news/") else "shop" if path.startswith("/shop/") else "other"
    return SimpleNamespace(sections=sections, timezone="Europe/Moscow", classify=classify,
                           webmaster_host="https://example.test:443")


def fake_client(monkeypatch, responses):
    calls = []
    remaining = iter(responses)

    def get(self, url, token, params=None, *, permit):
        calls.append((url, token, params))
        response = next(remaining)
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(Client, "get", get)
    return Client(), calls


def report(value):
    return {"totals": [value], "sampled": False, "data": [], "counter_id": "private-counter"}


def paths(*values):
    return {"totals": [sum(values)], "sampled": False, "total_rows": len(values),
            "data": [{"dimensions": [{"name": path}], "metrics": [value]}
                     for path, value in zip(("/news/a", "/shop/b", "/about"), values)]}


def wm_responses(*, summary=None, history=None, queries=None, hosts=None):
    return [
        {"user_id": 918273645},
        {"hosts": hosts if hosts is not None else [
            {"host_id": "unrelated-id", "ascii_host_url": "https://example.test.evil.test/"},
            {"host_id": "private-host-id", "ascii_host_url": "https://example.test:443", "verified": True},
        ]},
        summary if summary is not None else {"sqi": 10, "excluded_pages_count": 2, "searchable_pages_count": 3},
        history if history is not None else {"history": [{"date": "2024-02-29T00:00:00,000+0300", "value": 3}]},
        queries if queries is not None else {
            "date_from": "2024-02-01", "date_to": "2024-02-29", "count": 1,
            "queries": [{"query_id": "private-query-id", "query_text": "private search phrase",
                         "indicators": {"TOTAL_SHOWS": 8, "TOTAL_CLICKS": 2}}],
        },
    ]


@pytest.mark.parametrize("month,last", [("2024-02", "29"), ("2026-02", "28"), ("2026-12", "31")])
def test_metrika_calendar_pv_sections_and_privacy(monkeypatch, month, last):
    client, calls = fake_client(monkeypatch, [report(10), paths(3, 2, 5)])
    snap = metrika.pull_month(client, "secret-token", "EXAMPLE.TEST.", month, counter_id=12345, config=site_config())
    assert snap["status"] == ("partial" if month == "2026-12" else "ok")
    assert snap["pageviews"] == 10
    assert snap["sections"] == {"news": 3, "shop": 2, "other": 5}
    assert snap["timezone"] == "Europe/Moscow"
    for _, _, params in calls:
        assert params["date1"] == month + "-01"
        assert params["date2"] == month + "-" + last
        assert params["metrics"] == "ym:pv:pageviews"
        assert params["timezone"] == "+03:00"
        assert "ym:s:" not in str(params)
        assert "ym:pv:URLDomain=='example.test'" in params["filters"]
    encoded = json.dumps(snap)
    assert all(value not in encoded for value in ("12345", "secret-token", "private-counter", "https://"))


@pytest.mark.parametrize("payload,status", [
    ({"totals": [], "data": []}, "empty"), ({}, "error"),
    ({"totals": [[1]]}, "error"), ({"totals": [True]}, "error"),
    ({"totals": [-1]}, "error"), ({"totals": [1.2]}, "error"),
    ({"totals": [float("nan")]}, "error"), ({"totals": [float("inf")]}, "error"),
    ({"totals": [100], "sampled": True}, "partial"),
])
def test_metrika_unknown_is_not_zero(monkeypatch, payload, status):
    client, _ = fake_client(monkeypatch, [payload] * 4)
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id="123")
    assert snap["status"] == status
    assert snap["pageviews"] is None


def test_metrika_zero_and_mismatched_sections(monkeypatch):
    client, _ = fake_client(monkeypatch, [report(0), paths(0, 0, 0)])
    assert metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)["pageviews"] == 0
    client, _ = fake_client(monkeypatch, [report(10), paths(2, 3, 4)])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["status"] == "partial"
    assert snap["sections_reconciled"] is False


def test_sampled_section_invalidates_canonical_pv(monkeypatch):
    client, _ = fake_client(monkeypatch, [report(10), {"totals": [3], "sampled": True}, report(2), report(5)])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["status"] == "partial"
    assert snap["pageviews"] is None


@pytest.mark.parametrize("service", ["metrika", "webmaster"])
def test_auth_failure_stops_immediately(monkeypatch, service):
    client, calls = fake_client(monkeypatch, [AuthError("safe auth error", http_status=403)])
    with pytest.raises(AuthError):
        if service == "metrika":
            metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
        else:
            webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert len(calls) == 1


def test_webmaster_exact_host_period_normalization_and_privacy(monkeypatch):
    client, calls = fake_client(monkeypatch, wm_responses())
    snap = webmaster.pull_month(client, "secret-token", "example.test", "2024-02")
    assert snap["status"] == "ok"
    assert snap["summary"] == {"sqi": 10, "excluded_pages_count": 2, "searchable_pages_count": 3}
    assert snap["summary_scope"] == "current"
    assert snap['indexability'] == 'not_available'
    assert snap["indexing"] == [{"date": "2024-02-29", "value": 3}]
    assert snap["queries"] == [{"query_sha256": sha256(b"private search phrase").hexdigest(), "shows": 8, "clicks": 2}]
    assert "private-host-id" in calls[2][0]
    for _, _, params in calls[3:]:
        assert params["date_from"] == "2024-02-01T00:00:00+03:00"
        assert params["date_to"] == "2024-02-29T23:59:59+03:00"
    encoded = json.dumps(snap)
    for value in ("918273645", "private-host-id", "unrelated-id", "evil.test", "private-query-id", "private search phrase", "secret-token"):
        assert value not in encoded


@pytest.mark.parametrize("hosts,status", [
    ([], "empty"),
    ([{"host_id": "x", "ascii_host_url": "https://example.test.evil.test/"}], "empty"),
    ([{"host_id": "x", "ascii_host_url": "https://www.example.test/"}], "empty"),
    ([{"host_id": "x", "ascii_host_url": "https://evil.test/example.test"}], "empty"),
    ([{"host_id": "x", "ascii_host_url": "http://example.test/", "verified": True}], "empty"),
    ([{"host_id": "x", "ascii_host_url": "https://example.test:443", "verified": False}], "error"),
    ([{"host_id": "x", "ascii_host_url": "https://example.test:443", "verified": True},
      {"host_id": "y", "ascii_host_url": "https://example.test:443", "verified": True}], "error"),
])
def test_webmaster_refuses_nonexact_or_ambiguous_hosts(monkeypatch, hosts, status):
    client, calls = fake_client(monkeypatch, wm_responses(hosts=hosts)[:2])
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == status
    assert len(calls) == 2


def test_webmaster_malformed_empty_and_error_responses(monkeypatch):
    client, _ = fake_client(monkeypatch, wm_responses(summary={}, history={"history": []}, queries={
        "queries": [], "count": 0, "date_from": "2024-02-01", "date_to": "2024-02-29"}))
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "error"
    assert all(value is None for value in snap["summary"].values())
    client, _ = fake_client(monkeypatch, wm_responses(history={"history": [None, {"date": "2024-03-01", "value": 2}]}))
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "partial"
    assert snap["indexing"] == []
    client, _ = fake_client(monkeypatch, [APIError("SECRET REMOTE BODY", http_status=500)])
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "error"
    assert "SECRET" not in json.dumps(snap)


def test_webmaster_clipped_query_period_is_partial(monkeypatch):
    responses = wm_responses()
    responses[-1]["date_from"] = "2024-02-10"
    client, _ = fake_client(monkeypatch, responses)
    assert webmaster.pull_month(client, "token", "example.test", "2024-02")["status"] == "partial"


def test_webmaster_auth_failure_after_summary_stops_queries(monkeypatch):
    responses = wm_responses()[:3] + [AuthError(http_status=403)]
    client, calls = fake_client(monkeypatch, responses)
    with pytest.raises(AuthError):
        webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert len(calls) == 4


def test_metrika_sample_share_invalidates_canonical_pv(monkeypatch):
    client, _ = fake_client(monkeypatch, [{"totals": [10], "sample_share": 0.5}] * 4)
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["pageviews"] is None
    assert snap["status"] == "partial"


def test_webmaster_missing_query_metric_is_partial(monkeypatch):
    responses = wm_responses()
    del responses[-1]["queries"][0]["indicators"]["TOTAL_CLICKS"]
    client, _ = fake_client(monkeypatch, responses)
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "partial"
    assert snap["queries"][0]["clicks"] is None


def test_webmaster_query_pagination(monkeypatch):
    responses = wm_responses()
    first_page = responses[-1]
    first_page["count"] = 501
    first_page["queries"] = [{"query_text": f"phrase {n}", "indicators": {"TOTAL_SHOWS": n, "TOTAL_CLICKS": 0}}
                             for n in range(500)]
    responses.append({"date_from": "2024-02-01", "date_to": "2024-02-29", "count": 501,
                      "queries": [{"query_text": "last phrase", "indicators": {"TOTAL_SHOWS": 1, "TOTAL_CLICKS": 0}}]})
    client, calls = fake_client(monkeypatch, responses)
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "ok"
    assert len(snap["queries"]) == 501
    assert [call[2]["offset"] for call in calls[4:]] == [0, 500]


@pytest.mark.parametrize("payload", [{}, {"user_id": None}, {"user_id": True}])
def test_webmaster_malformed_user_stops(monkeypatch, payload):
    client, calls = fake_client(monkeypatch, [payload])
    assert webmaster.pull_month(client, "token", "example.test", "2024-02")["status"] == "error"
    assert len(calls) == 1


def test_metrika_api_failure_is_safe_partial(monkeypatch):
    client, _ = fake_client(monkeypatch, [report(10), APIError("PRIVATE BODY", 500), report(2), report(5)])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["status"] == "partial"
    assert all(value is None for value in snap["sections"].values())
    assert "PRIVATE" not in json.dumps(snap)


def test_webmaster_current_summary_alone_does_not_certify_month(monkeypatch):
    client, _ = fake_client(monkeypatch, wm_responses(history={"history": []}, queries={
        "queries": [], "count": 0, "date_from": "2024-02-01", "date_to": "2024-02-29"}))
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["status"] == "partial"
    assert snap["summary_scope"] == "current"
    assert snap["rows"] == []


def test_webmaster_moscow_date_conversion(monkeypatch):
    client, _ = fake_client(monkeypatch, wm_responses(history={"history": [
        {"date": "2024-02-28T21:30:00Z", "value": 9}]}))
    snap = webmaster.pull_month(client, "token", "example.test", "2024-02")
    assert snap["indexing"] == [{"date": "2024-02-29", "value": 9}]


def test_metrika_path_pagination_and_allowlisted_sampling(monkeypatch):
    first = paths(3, 2)
    first.update(total_rows=3, sample_share=1, sample_size=20, sample_space=20, private="secret")
    second = {"total_rows": 3, "sampled": False, "data": [{"dimensions": [{"name": "/other"}], "metrics": [5]}]}
    client, calls = fake_client(monkeypatch, [report(10), first, second])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1, config=site_config(), page_size=2)
    assert snap["status"] == "ok"
    assert snap["pageviews_canonical"] == 10
    assert snap["sections"] == {"news": 3, "shop": 2, "other": 5}
    assert [params["offset"] for _, _, params in calls[1:]] == [1, 3]
    assert all(params["dimensions"] == "ym:pv:URLPath" for _, _, params in calls[1:])
    assert "secret" not in json.dumps(snap)


def test_metrika_sampled_estimate_is_not_canonical(monkeypatch):
    client, _ = fake_client(monkeypatch, [{"totals": [20], "sampled": True, "sample_share": 0.5, "data_lag": 12}])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["pageviews_canonical"] is None
    assert snap["pageviews_estimate"] == 20
    assert snap["sampled"] is True
    assert snap["sampling"][0]["data_lag"] == 12


def test_metrika_rounded_total_rows_not_complete(monkeypatch):
    payload = paths(1, 2, 3)
    payload["total_rows_rounded"] = True
    client, _ = fake_client(monkeypatch, [report(6), payload])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["status"] == "partial"
    assert snap["pageviews_canonical"] is None


def test_boolean_sample_share_cannot_certify_unsampled(monkeypatch):
    client, _ = fake_client(monkeypatch, [{"totals": [10], "sampled": False, "sample_share": True}])
    snap = metrika.pull_month(client, "token", "example.test", "2024-02", counter_id=1)
    assert snap["status"] == "partial"
    assert snap["pageviews_canonical"] is None
