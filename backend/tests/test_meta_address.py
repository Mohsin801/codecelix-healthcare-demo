"""The webhook address at Meta, with a fake Graph API. All ids are made up."""

import httpx
import pytest
from pydantic import SecretStr

from app.config import settings
from app.whatsapp.address import MetaAddress, MetaProblem

URL = "https://made-up.trycloudflare.com"
FULL = f"{URL}/webhooks/whatsapp"


class FakeGraph:
    def __init__(self) -> None:
        self.app_name = "CodeCelix Clinic Demo"
        self.numbers = ["111"]
        self.fields = ["messages", "security"]
        self.listening = ["99"]
        self.saved = ""
        self.keeps = True
        self.verifies = True
        self.verified = 3
        self.changes: list[dict] = []
        self.error: int | None = None

    def request(self, method, url, headers, timeout, params=None, json=None):
        path = url.removeprefix(settings.whatsapp_api_url + "/")
        if self.error:
            return httpx.Response(400, json={"error": {"code": self.error}})
        if method == "POST":
            assert path == "111"  # nothing but our own number is ever changed
            change = json["webhook_configuration"]
            self.changes.append(change)
            if self.keeps:
                self.saved = change["override_callback_uri"]
            self.verified += self.verifies and bool(self.saved)
            return httpx.Response(200, json={"success": True})
        subscription = {"object": "whatsapp_business_account", "active": True}
        answers = {
            "app": {"id": "99", "name": self.app_name},
            "222/phone_numbers": {"data": [{"id": number} for number in self.numbers]},
            "99/subscriptions": {
                "data": [subscription | {"fields": [{"name": f} for f in self.fields]}]
            },
            "222/subscribed_apps": {
                "data": [{"whatsapp_business_api_data": {"id": i}} for i in self.listening]
            },
            "111": {"webhook_configuration": {"phone_number": self.saved, "application": "x"}},
        }
        return httpx.Response(200, json=answers[path])


@pytest.fixture
def graph(monkeypatch):
    fake = FakeGraph()
    monkeypatch.setattr(httpx, "request", fake.request)
    monkeypatch.setattr("app.whatsapp.address.WAIT_FOR_META_SECONDS", 0)
    monkeypatch.setattr("app.whatsapp.address.time.sleep", lambda _: None)
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "111")
    monkeypatch.setattr(settings, "whatsapp_business_account_id", "222")
    monkeypatch.setattr(settings, "whatsapp_access_token", SecretStr("made-up-token"))
    monkeypatch.setattr(settings, "whatsapp_verify_token", SecretStr("made-up-verify"))
    return fake


def set_address(graph) -> None:
    MetaAddress().set(URL, lambda: graph.verified)


def test_only_the_address_of_our_number_is_changed(graph):
    set_address(graph)
    assert graph.changes == [{"override_callback_uri": FULL, "verify_token": "made-up-verify"}]
    MetaAddress().remove()
    assert graph.saved == ""


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"app_name": "Some Other App"}, "does not belong to the app"),
        ({"numbers": ["333"]}, "does not belong to our test account"),
        ({"fields": ["security"]}, "is not subscribed"),
        ({"listening": ["77"]}, "not subscribed to the test account"),
        ({"error": 190}, "has expired"),
        ({"error": 10}, "error 10"),
    ],
)
def test_nothing_is_changed_when_something_is_not_ours_or_not_right(graph, change, message):
    for name, value in change.items():
        setattr(graph, name, value)
    with pytest.raises(MetaProblem, match=message) as problem:
        set_address(graph)
    assert graph.changes == []
    assert "made-up" not in str(problem.value)
    graph.saved = FULL
    with pytest.raises(MetaProblem):
        MetaAddress().remove()
    assert graph.changes == []


def test_an_address_that_meta_did_not_verify_is_a_problem(graph):
    graph.verifies = False
    with pytest.raises(MetaProblem, match="did not verify"):
        set_address(graph)
    graph.keeps = False
    graph.saved = ""
    with pytest.raises(MetaProblem, match="did not keep"):
        set_address(graph)


def test_without_values_in_env_nothing_is_asked(monkeypatch):
    monkeypatch.setattr(settings, "whatsapp_phone_number_id", "")
    with pytest.raises(MetaProblem, match="missing"):
        MetaAddress()
