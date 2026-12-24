"""Nobody sees a patient's chat without a login."""

import pytest
from fastapi.routing import APIRoute
from pydantic import SecretStr, ValidationError

from app.api import staff as staff_api
from app.config import Settings, settings
from app.services.staff_auth import StaffAuth
from tests.staff_helpers import PASSWORDS, StaffBrowser, set_accounts


@pytest.fixture
async def browser(client, monkeypatch):
    set_accounts(monkeypatch)
    return StaffBrowser()


def staff_routes() -> list[tuple[str, str]]:
    routes = [route for route in staff_api.router.routes if isinstance(route, APIRoute)]
    return [(method, route.path) for route in routes for method in route.methods]


def test_the_list_of_staff_routes_is_not_empty():
    assert len(staff_routes()) >= 8


@pytest.mark.parametrize(("method", "path"), staff_routes())
async def test_every_staff_endpoint_needs_a_login(client, method, path):
    url = path.replace("{session_id}", "00000000-0000-0000-0000-000000000000")

    assert (await client.request(method, url)).status_code == 401
    cookie = {"Cookie": f"{staff_api.COOKIE}=made-up"}
    assert (await client.request(method, url, headers=cookie)).status_code == 401


async def test_login_and_logout(browser):
    response = await browser.log_in("Sara")

    assert response.json() == {"name": "Sara"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert (await browser.http.get("/me")).json() == {"name": "Sara"}

    token = browser.http.cookies[staff_api.COOKIE]
    assert (await browser.http.post("/logout")).status_code == 204
    # The old token is dead on the server, not only deleted from the browser.
    old = await browser.http.get("/me", headers={"Cookie": f"{staff_api.COOKIE}={token}"})
    assert old.status_code == 401


async def test_name_may_be_typed_in_any_case(browser):
    assert (await browser.log_in(" sARA ", PASSWORDS["Sara"])).json() == {"name": "Sara"}


@pytest.mark.parametrize(
    ("name", "password"),
    [("Sara", "wrong"), ("Sara", PASSWORDS["Omar"]), ("Nobody", "wrong"), ("Sara", "كلمة")],
)
async def test_wrong_name_or_password(browser, name, password):
    assert (await browser.log_in(name, password)).status_code == 401
    assert (await browser.http.get("/me")).status_code == 401


async def test_empty_password_never_works(browser):
    response = await browser.http.post("/login", json={"name": "Nobody", "password": ""})
    assert response.status_code == 401


async def test_five_wrong_passwords_block_the_name_for_a_minute(browser, redis):
    for _ in range(5):
        assert (await browser.log_in("Sara", "wrong")).status_code == 401

    assert (await browser.log_in("Sara")).status_code == 429  # even with the right password
    assert 0 < await redis.ttl("staff_attempts:Sara") <= 60
    assert (await browser.log_in("Omar")).status_code == 200  # the others can still work


async def test_without_accounts_nobody_can_log_in(browser, monkeypatch):
    await browser.log_in("Sara")
    monkeypatch.setattr(settings, "staff_accounts", SecretStr(""))

    assert (await browser.http.get("/me")).status_code == 401  # the old login ends as well
    assert (await browser.log_in("Sara")).status_code == 401


async def test_redis_stores_no_usable_token(browser, redis):
    await browser.log_in("Sara")

    token = browser.http.cookies[staff_api.COOKIE]
    assert not any(token in key for key in await redis.keys("*"))
    assert await StaffAuth(redis).name_of(token) == "Sara"


@pytest.mark.parametrize("value", ["sara", "sara:", ":secret-word", "sara:a,SARA:b"])
def test_a_mistake_in_env_is_reported_without_the_password(value):
    with pytest.raises(ValidationError) as error:
        Settings(staff_accounts=value)
    assert "name:password" in str(error.value)
    assert "secret-word" not in str(error.value)
