import json
import re
import subprocess
import sys
import time

import httpx
import pytest
from pydantic import SecretStr

from app import demo
from app.config import settings


@pytest.fixture
def domain(monkeypatch):
    monkeypatch.setattr(settings, "ngrok_domain", "made-up.ngrok-free.dev")

    def answers(**answer):
        monkeypatch.setattr(httpx, "get", lambda *_, **__: httpx.Response(**answer))

    return answers


def test_a_free_domain_can_be_used(domain):
    domain(status_code=404, headers={"ngrok-error-code": "ERR_NGROK_3200"})
    demo._check_domain_is_free("https://made-up.ngrok-free.dev")


def test_a_domain_of_another_running_project_is_left_alone(domain):
    domain(status_code=200)
    with pytest.raises(demo.DemoError, match="already in use"):
        demo._check_domain_is_free("https://made-up.ngrok-free.dev")


def test_a_program_that_is_not_ours_is_never_stopped(tmp_path, monkeypatch):
    """After a restart of Windows, a saved process id can belong to something else."""
    monkeypatch.setattr(demo, "RUN_FOLDER", tmp_path)
    calls = []

    def run(*command, **_):
        calls.append(command[0])
        return type("Done", (), {"stdout": "C:\\other\\program.exe", "returncode": 0})

    monkeypatch.setattr(demo, "run", run)
    (tmp_path / "server.json").write_text('{"pid": 4242}')
    assert demo.stop_program("server") is False
    assert "taskkill" not in calls


def test_cloudflare_lets_only_the_exact_webhook_through():
    rules = demo.cloudflare_rules("made-up-words.trycloudflare.com").splitlines()
    path = next(line.split(": ")[1] for line in rules if "path:" in line)
    assert re.search(path, "/webhooks/whatsapp")
    assert re.search(path, "/webhooks/vapi/chat/completions")
    for private in (
        *demo.PRIVATE_PATHS,
        "/x/webhooks/whatsapp",
        "/webhooks/vapi/chat/completionsx",
    ):
        assert not re.search(path, private)
    assert rules[-1].strip() == "- service: http_status:403"  # everything else


@pytest.mark.parametrize("answer", [{"status_code": 429}, {"status_code": 200, "text": "busy"}])
def test_cloudflare_without_an_address_is_a_clear_error(monkeypatch, answer):
    request = httpx.Request("POST", "https://made-up.example")
    monkeypatch.setattr(httpx, "post", lambda *_, **__: httpx.Response(**answer, request=request))
    with pytest.raises(demo.DemoError, match="no address"):
        demo._new_cloudflare_tunnel()


@pytest.fixture
def started(monkeypatch, tmp_path, capsys):
    """Runs "start" without starting anything. Returns what it printed and what was copied."""
    monkeypatch.setattr(demo, "RUN_FOLDER", tmp_path)
    monkeypatch.setattr(demo, "ADDRESS_FILE", tmp_path / "public-address.txt")
    monkeypatch.setattr(settings, "whatsapp_verify_token", SecretStr("made-up-verify-token"))
    for name in ("_start_containers", "_start_server", "_start_n8n", "stop_program"):
        monkeypatch.setattr(demo, name, lambda *_: None)
    monkeypatch.setattr(demo, "VOICE_FILE", tmp_path / "voice.json")
    monkeypatch.setattr(demo, "_start_n8n", lambda: "Reminders: on")
    monkeypatch.setattr(demo, "check_token", lambda: "WhatsApp token: works")
    monkeypatch.setattr(demo.MetaAddress, "__init__", lambda self: None)
    monkeypatch.setattr(demo.MetaAddress, "set", lambda *_: None)
    monkeypatch.setattr(demo.MetaAddress, "remove", lambda *_: None)
    monkeypatch.setattr(demo.webbrowser, "open", lambda page: demo.say(f"opened {page}"))
    monkeypatch.setattr(demo, "_start_cloudflare", lambda: "https://made-up.trycloudflare.com")
    monkeypatch.setattr(demo, "_start_tunnel", lambda: "https://made-up.ngrok-free.dev")
    copied = []

    def clip(command, input, **_):
        copied.append((command, input))
        return type("Done", (), {"returncode": 0})

    monkeypatch.setattr(demo.subprocess, "run", clip)

    def start(**options):
        demo.start(**options)
        return capsys.readouterr().out, copied

    return start


def test_one_click_ends_with_ready_and_opens_both_pages(started):
    printed, copied = started()
    assert "opened http://127.0.0.1:8010\n" in printed
    assert "opened http://127.0.0.1:8010/staff\n" in printed
    assert "\nREADY" in printed and "NOT READY" not in printed
    assert "CALLBACK URL" not in printed and copied == []  # nothing to do by hand
    assert "Vapi keys are not in .env" in printed
    log = (demo.RUN_FOLDER / "start.log").read_text(encoding="utf-8")
    assert "\nREADY" in log


def refuse(*_):
    raise demo.MetaProblem("the WhatsApp token has expired")


def test_voice_that_fails_is_named(started, monkeypatch):
    monkeypatch.setattr(settings, "vapi_private_key", SecretStr("made-up-private-key"))

    def refused(_):
        raise demo.VapiProblem("Vapi refused VAPI_PRIVATE_KEY")

    monkeypatch.setattr(demo, "connect", refused)
    printed, _ = started()
    assert "NOT READY. This does not work: voice calls." in printed
    assert "made-up-private-key" not in printed


def test_without_a_public_address_the_website_still_opens(started, monkeypatch):
    def broken(*_):
        raise demo.DemoError("no internet")

    monkeypatch.setattr(demo, "_start_cloudflare", broken)
    monkeypatch.setattr(demo, "_start_tunnel", broken)
    printed, _ = started()
    assert "opened http://127.0.0.1:8010\n" in printed and "NOT READY" in printed


def test_when_meta_refuses_the_manual_steps_are_printed(started, monkeypatch):
    monkeypatch.setattr(demo.MetaAddress, "set", refuse)
    printed, copied = started()
    assert "NOT READY. This does not work: WhatsApp." in printed and "has expired" in printed
    assert demo.ADDRESS_FILE.read_text() == "https://made-up.trycloudflare.com"
    assert "\n  https://made-up.trycloudflare.com/webhooks/whatsapp\n" in printed
    assert copied == [(["clip"], "made-up-verify-token")]
    assert "made-up-verify-token" not in printed


def test_ngrok_is_the_backup(started, monkeypatch):
    monkeypatch.setattr(demo.MetaAddress, "set", refuse)
    assert "made-up.ngrok-free.dev/webhooks/whatsapp" in started(use_ngrok=True)[0]

    def busy():
        raise demo.DemoError("Cloudflare gave no address")

    monkeypatch.setattr(demo, "_start_cloudflare", busy)
    printed, _ = started()
    assert "made-up.ngrok-free.dev/webhooks/whatsapp" in printed and "backup" in printed


def test_without_a_clipboard_it_says_where_the_token_is(started, monkeypatch):
    def missing(*_, **__):
        raise FileNotFoundError

    monkeypatch.setattr(demo.subprocess, "run", missing)
    monkeypatch.setattr(demo.MetaAddress, "set", refuse)
    printed, _ = started()
    assert "from .env" in printed and "made-up-verify-token" not in printed


def fake_run(monkeypatch, returncode: int = 0) -> list[tuple]:
    calls = []

    def run(*command, **_):
        calls.append(command)
        return type("Done", (), {"stdout": "", "stderr": "n8n broke", "returncode": returncode})

    monkeypatch.setattr(demo, "run", run)
    return calls


def test_the_demo_goes_on_without_n8n(monkeypatch):
    monkeypatch.setattr(settings, "reminder_secret", SecretStr("made-up-secret"))
    fake_run(monkeypatch, returncode=1)
    line = demo._start_n8n()
    assert "OFF" in line and "n8n broke" in line and "made-up-secret" not in line
    fake_run(monkeypatch)
    assert demo._start_n8n().startswith("Reminders: on, 24 and 2 hours before")
    monkeypatch.setattr(settings, "demo_mode", True)
    assert "1 and 2 minutes after booking" in demo._start_n8n()
    monkeypatch.setattr(settings, "reminder_secret", SecretStr(""))
    calls = fake_run(monkeypatch)
    assert "Set REMINDER_SECRET" in demo._start_n8n() and calls == []


def test_stop_closes_the_public_address_first_and_only_our_containers(monkeypatch, tmp_path):
    monkeypatch.setattr(demo, "ADDRESS_FILE", tmp_path / "public-address.txt")
    demo.ADDRESS_FILE.write_text("https://made-up.trycloudflare.com")
    monkeypatch.setattr(demo, "VOICE_FILE", tmp_path / "voice.json")
    demo.VOICE_FILE.write_text("{}")
    calls = fake_run(monkeypatch)
    order = []
    monkeypatch.setattr(demo, "stop_program", lambda name: order.append((name, len(calls))))
    demo.stop()
    assert order == [("cloudflare", 0), ("tunnel", 0), ("server", 1)]  # n8n just before the server
    assert "n8n" in calls[0]
    assert not demo.VOICE_FILE.exists()
    assert not demo.ADDRESS_FILE.exists()  # closed on purpose, so the dashboard does not warn
    # "docker compose" in this folder only knows this project. No plain docker command is used.
    assert all(command[:3] == ("docker", "compose", "stop") for command in calls)


def is_running(pid: int) -> bool:
    found = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True)
    return str(pid).encode() in found.stdout


@pytest.mark.skipif(sys.platform != "win32", reason="the demo laptop has Windows")
def test_a_started_program_survives_the_end_of_the_terminal(tmp_path):
    """Everything below the terminal is ended by force, while start-demo is still working."""
    code = (
        "import sys, time; from pathlib import Path; from app import demo;"
        "demo.RUN_FOLDER = Path(sys.argv[1]);"
        "demo.launch('probe', ['ping', '-n', '60', '127.0.0.1']); time.sleep(60)"
    )
    pid_file = tmp_path / "probe.json"
    terminal = subprocess.Popen(
        ["cmd", "/c", sys.executable, "-c", code, str(tmp_path)],
        cwd=demo.BACKEND,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    for _ in range(120):
        if pid_file.exists() and pid_file.read_text():
            break
        time.sleep(0.25)
    pid = json.loads(pid_file.read_text())["pid"]
    try:
        assert is_running(pid)
        subprocess.run(["taskkill", "/PID", str(terminal.pid), "/T", "/F"], capture_output=True)
        terminal.wait(10)
        time.sleep(1)
        assert is_running(pid)
    finally:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)


def test_a_missing_program_is_a_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(demo, "RUN_FOLDER", tmp_path)
    with pytest.raises(demo.DemoError, match="could not be started"):
        demo.launch("cloudflare", ["made-up-program-that-is-missing"])


@pytest.fixture
def docker(monkeypatch, tmp_path):
    """`answers` are the results of "docker info", one after the other."""
    program = tmp_path / "Docker Desktop.exe"
    program.touch()
    monkeypatch.setattr(demo, "DOCKER_DESKTOP", program)
    monkeypatch.setattr(demo.time, "sleep", lambda _: None)
    opened = []
    monkeypatch.setattr(demo.os, "startfile", opened.append, raising=False)

    def prepare(answers: list[bool], window_open: bool):
        def run(*command, **_):
            if command[0] == "tasklist":
                found = "Docker Desktop.exe  4242 Console" if window_open else "INFO: No tasks"
                return type("Done", (), {"stdout": found, "returncode": 0})
            assert command == ("docker", "info")  # no command that changes Docker
            return type("Done", (), {"stdout": "", "returncode": 0 if answers.pop(0) else 1})

        monkeypatch.setattr(demo, "run", run)
        return opened

    return prepare


def test_a_running_docker_is_left_alone(docker):
    opened = docker([True], window_open=True)
    demo._open_docker()
    assert opened == []


def test_a_docker_that_is_still_starting_is_not_opened_again(docker):
    opened = docker([False, False, True], window_open=True)
    demo._open_docker()
    assert opened == []


def test_a_closed_docker_is_opened_once(docker):
    opened = docker([False, False, True], window_open=False)
    demo._open_docker()
    assert opened == [demo.DOCKER_DESKTOP]


def test_docker_that_never_gets_ready_is_a_clear_error(docker, monkeypatch):
    monkeypatch.setattr(demo, "DOCKER_MINUTES", 0)
    docker([False], window_open=True)
    with pytest.raises(demo.DemoError, match="not ready"):
        demo._open_docker()


@pytest.mark.parametrize("is_running", [True, False])
def test_free_times_are_refreshed_at_every_start(monkeypatch, tmp_path, is_running):
    page = tmp_path / "frontend" / "dist" / "index.html"
    page.parent.mkdir(parents=True)
    page.touch()
    monkeypatch.setattr(demo, "ROOT", tmp_path)
    monkeypatch.setattr(demo, "running", lambda _: 1 if is_running else None)
    monkeypatch.setattr(demo, "_port_in_use", lambda _: False)
    monkeypatch.setattr(demo, "_wait_for_server", lambda: None)
    launched = []
    monkeypatch.setattr(demo, "launch", lambda name, _: launched.append(name))
    calls = fake_run(monkeypatch)
    demo._start_server()
    assert "app.seed" in [command[2] for command in calls]
    assert launched == ([] if is_running else ["server"])
