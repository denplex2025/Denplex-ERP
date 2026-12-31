"""The machining check's ERP side (Jan 2027): it must never look like a pass, or an error, when it didn't run.
Run: cd backend && python -m pytest tests/test_machining_check.py"""
import httpx
import pytest

from test_module_fixes import api, erp  # noqa: F401  (fixtures: the app on a throwaway database)


@pytest.fixture()
def cad(erp, monkeypatch):  # noqa: F811
    """Stands in for the CAD service: set .answer to a response, or to an exception to raise."""
    class Cad:
        answer, sent, url = None, None, None

    class Client:
        def __init__(self, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False

        async def post(self, url, json=None):
            Cad.url, Cad.sent = url, json
            if isinstance(Cad.answer, Exception):
                raise Cad.answer
            return Cad.answer
    monkeypatch.setattr(erp, "CAD_SERVICE_URL", "http://cad")
    monkeypatch.setattr(erp.httpx, "AsyncClient", Client)
    return Cad


def test_findings_come_through_with_the_machine(api, cad):  # noqa: F811
    m = api("POST", "/machines", name="Test VMC", axes=5, simultaneous_axes=4)
    cad.answer = httpx.Response(200, json={"ok": True, "status": "hard", "findings": [{"rule": "deep_hole"}]})
    r = api("POST", "/machining/check", step_base64="eA==", machine_id=m["id"], material="Nylon", min_tool_mm=4)
    assert (r["status"], r["findings"][0]["rule"], r["machine_name"]) == ("hard", "deep_hole", "Test VMC")
    assert cad.url == "http://cad/machinability"
    assert {k: cad.sent[k] for k in ("axes", "simultaneous_axes", "material", "min_tool_mm")} == {
        "axes": 5, "simultaneous_axes": 4, "material": "Nylon", "min_tool_mm": 4}


def test_works_before_a_machine_is_picked(api, cad):  # noqa: F811
    cad.answer = httpx.Response(200, json={"ok": True, "status": "clear", "findings": []})
    assert api("POST", "/machining/check", step_base64="eA==")["status"] == "clear"
    assert (cad.sent["axes"], cad.sent["min_tool_mm"]) == (3, None)


@pytest.mark.parametrize("answer", [
    httpx.ConnectError("down"), httpx.ReadTimeout("slow"), httpx.Response(404), httpx.Response(500, text="boom"),
    httpx.Response(200, text="not json"), httpx.Response(200, json={"ok": True}), httpx.Response(200, json=[]),
    httpx.Response(200, json={"status": "passed"}),
])
def test_anything_wrong_is_not_checked(api, cad, answer):  # noqa: F811
    cad.answer = answer
    r = api("POST", "/machining/check", step_base64="eA==")
    assert r["status"] == "not_checked" and r["reason"] and r["findings"] == []


def test_not_set_up_is_not_checked(api, erp, monkeypatch):  # noqa: F811
    monkeypatch.setattr(erp, "CAD_SERVICE_URL", "")
    assert api("POST", "/machining/check", step_base64="eA==")["status"] == "not_checked"


def test_quote_does_not_depend_on_the_check(api, erp, cad, monkeypatch):  # noqa: F811
    monkeypatch.setattr(erp, "CAD_SERVICE_URL", "")
    monkeypatch.setattr(erp, "MACHINING_SERVICE_URL", "http://quote")
    m = api("POST", "/machines", name="Test VMC 2", hourly_rate=600)
    cad.answer = httpx.Response(200, json={"ok": True, "cost": 123.0, "warnings": []})
    r = api("POST", "/machining/quote", step_base64="eA==", machine_id=m["id"], material="MS")
    assert r["cost"] == 123.0 and cad.url == "http://quote/quote"
