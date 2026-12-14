import copy
import json

import pytest

from yaall.http import AuthError, network_permit
from yaall.sources.rsya import pull_month as source_pull_month


def pull_month(*args, **kwargs):
    return source_pull_month(*args, permit=network_permit(True), **kwargs)


def page(amount, *, last=True, day="2026-11-01"):
    # Synthetic documented structure, not a captured live response.
    return {"data": {"currency": "RUB", "periods": [["2026-11-01", "2026-11-30"]], "is_last_page": last,
                     "points": [{"dimensions": {"domain": "example.invalid", "date": [day]},
                                 "measures": [{"partner_wo_nds": amount}]}]}}


class Client:
    def __init__(self, pages):
        self.pages = iter(pages)
        self.calls = []

    def get(self, url, token, params, *, permit):
        self.calls.append(params)
        return copy.deepcopy(next(self.pages))


def test_paginated_month_without_result_wrapper():
    client = Client([page("1000", last=False), page("663.47", day="2026-11-02")])
    result = pull_month(client, "token", "example.invalid", "2026-11")
    assert result["status"] == "partial"
    assert result["vat_basis"] == "excl_vat"
    assert result["vat_basis_verified"] is False
    assert any(warning["code"] == "vat_semantics_unverified" for warning in result["warnings"])
    assert result["revenue_rub"] == "1663.47"
    assert result["cost"] is None
    assert [json.loads(call["limits"])["offset"] for call in client.calls] == [0, 1]
    assert client.calls[0]["period"] == ["2026-11-01", "2026-11-30"]
    assert client.calls[0]["timezone"] == "Europe/Moscow"


def test_documented_scalar_result():
    payload = page(0)
    payload["result"] = "ok"
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["status"] == "partial"
    assert result["revenue_rub"] == "0"


@pytest.mark.parametrize("payload", [{}, {"result": {"data": {}}}, {"result": "error"},
    {"data": {"points": [], "is_last_page": True}}, page(None), page("NaN")])
def test_unknown_structure_is_error_not_zero(payload):
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["status"] == "error"
    assert result["revenue_rub"] is None


def test_empty_is_not_zero():
    payload = page(0)
    payload["data"]["points"] = []
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["status"] == "no-data"
    assert result["revenue_rub"] is None


def test_partial_and_repeated_page_never_double_count():
    result = pull_month(Client([page(20, last=False), page(20)]), "token", "example.invalid", "2026-11")
    assert result["status"] == "partial"
    assert result["revenue_rub"] is None
    assert len(result["rows"]) == 1


def test_unrelated_domain_not_saved():
    payload = page(20)
    payload["data"]["points"][0]["dimensions"]["domain"] = "private.invalid"
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["status"] == "error"
    assert "private.invalid" not in json.dumps(result)


def test_auth_stops():
    class Denied:
        def get(self, *args, **kwargs):
            raise AuthError(http_status=403)
    with pytest.raises(AuthError):
        pull_month(Denied(), "token", "example.invalid", "2026-11")


def test_later_currency_failure_is_error_not_partial():
    first = page('1.00', last=False)
    second = page('2.00', day='2026-11-02')
    second['data']['currency'] = 'USD'
    second['data']['currencies'] = [{'code': 'USD', 'id': '1'}]
    result = pull_month(Client([first, second]), 'FAKE-TOKEN-DO-NOT-USE-SYNTHETIC', 'example.invalid', '2026-11')
    assert result['status'] == 'error'
    assert result['error_code'] == 'currency_mismatch'
    assert result['revenue_rub'] is None


@pytest.mark.parametrize("currency,code", [(None, "currency_unknown"), ("USD", "currency_mismatch")])
def test_currency_must_be_confirmed(currency, code):
    payload = page("1")
    payload["data"]["currency"] = currency
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["status"] == "error"
    assert result["error_code"] == code
    assert result["revenue_rub"] is None


def test_currency_must_be_consistent_on_every_page():
    second = page("2", day="2026-11-02")
    second["data"]["currency"] = "USD"
    result = pull_month(Client([page("1", last=False), second]), "token", "example.invalid", "2026-11")
    assert result["status"] == "error"
    assert result["revenue_rub"] is None
    assert result["error_code"] == "currency_mismatch"


def test_documented_currencies_metadata():
    payload = page("1.234567890123456789")
    del payload["data"]["currency"]
    payload["data"]["currencies"] = [{"code": "RUB", "id": "2"}]
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["revenue_rub"] == "1.234567890123456789"
    assert result["currency"] == "RUB"


def test_mixed_currency_metadata_is_rejected():
    payload = page("1")
    payload["data"]["currencies"] = [{"code": "RUB"}, {"code": "USD"}]
    result = pull_month(Client([payload]), "token", "example.invalid", "2026-11")
    assert result["error_code"] == "currency_mismatch"
    assert result["revenue_rub"] is None
