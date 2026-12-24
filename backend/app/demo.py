"""Starts and stops everything for a demo, with one click: Docker Desktop, containers, free times,
server, reminders, public address, and that address at Meta and at Vapi.

Used by start-demo.cmd and stop-demo.cmd. It never prints a key or a token.
"""

import json
import os
import socket
import subprocess
import sys
import time
import webbrowser
from contextlib import suppress
from pathlib import Path

import httpx

from app.api import reminders, vapi, voice
from app.api.whatsapp import CHECK_HEADER, PATH, VERIFIED
from app.config import BACKEND, ROOT, settings
from app.serve import PORT, WEBHOOK_PORT
from app.services.tunnel_check import ADDRESS_FILE
from app.voice.vapi import VOICE_FILE, VapiProblem, connect
from app.whatsapp.address import MetaAddress, MetaProblem

RUN_FOLDER = ROOT / ".demo"  # process ids and logs, not in Git
SERVICES = ("postgres", "redis", "qdrant")
PROGRAMS = Path(os.environ.get("PROGRAMFILES", "C:/Program Files"))
DOCKER_DESKTOP = PROGRAMS / "Docker" / "Docker" / "Docker Desktop.exe"
DOCKER_MINUTES = 5
# What each program's command line must contain. A process id can be reused after a restart, so
# this makes sure that only our own programs are ever stopped.
OURS = {
    "server": "app.serve",
    "tunnel": str(WEBHOOK_PORT),
    "cloudflare": "cloudflare.yml",
}
# None of these may be reachable from outside. The last ones try to get around the path rule.
PRIVATE_PATHS = (
    *("/", "/staff", "/staff/", "/health", "/docs", "/openapi.json", "/api/v1/staff/chats"),
    *(reminders.PATH, f"{PATH}/../../api/v1/reminders/run"),
    *("/api/v1/pms/branches", "/webhooks", f"{PATH}/", f"{PATH}/../../staff", f"{PATH}/x"),
    *(f"{PATH}/%2e%2e/%2e%2e/staff", "//staff", "/%73taff", f"{PATH}%2f..%2f..%2fstaff"),
    *(f"{PATH};/staff", PATH.upper()),
    *(voice.CONFIG_PATH, vapi.BASE_PATH, f"{vapi.BASE_PATH}/chat", f"{vapi.PATH}/x"),
    *(f"{vapi.PATH}/", f"{vapi.PATH}/../../../../staff", f"{vapi.PATH}%2f..%2fstaff"),
)


def say(text: str) -> None:
    """Also into a file, because the window of a shortcut is easily closed."""
    print(text, flush=True)
    if RUN_FOLDER.is_dir():
        with (RUN_FOLDER / "start.log").open("a", encoding="utf-8") as log:
            log.write(text + "\n")


class DemoError(Exception):
    """Something the user has to fix. Shown without a traceback."""


def run(
    *command: str, cwd: Path = ROOT, timeout: int = 300, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(
        command, cwd=cwd, capture_output=True, text=True, errors="replace", timeout=timeout, env=env
    )


# Programs in the background


def _pid_file(name: str) -> Path:
    return RUN_FOLDER / f"{name}.json"


def running(name: str) -> int | None:
    """The process id of our server or tunnel, if it is still running."""
    try:
        pid = int(json.loads(_pid_file(name).read_text())["pid"])
    except (OSError, ValueError, KeyError):
        return None
    query = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"
    command_line = run("powershell", "-NoProfile", "-Command", query).stdout
    return pid if OURS[name] in command_line else None


def launch(name: str, command: list[str], extra_env: dict[str, str] | None = None) -> None:
    log_file = RUN_FOLDER / f"{name}.log"
    if log_file.exists():  # one older log helps to explain a problem after a restart
        log_file.replace(log_file.with_suffix(".previous.log"))
    started = run(
        *(sys.executable, "-m", "app.start_alone", str(log_file), *command),
        cwd=BACKEND,
        env={**os.environ, "PYTHONUNBUFFERED": "1", **(extra_env or {})},
    )
    if started.returncode != 0:
        raise DemoError(f"{command[0]} could not be started:\n{started.stderr[-500:]}")
    _pid_file(name).write_text(json.dumps({"pid": int(started.stdout)}))


def stop_program(name: str) -> bool:
    pid = running(name)
    if pid:
        run("taskkill", "/PID", str(pid), "/T", "/F")
    _pid_file(name).unlink(missing_ok=True)
    return pid is not None


def _port_in_use(port: int) -> bool:
    with socket.socket() as connection:
        connection.settimeout(1)
        return connection.connect_ex(("127.0.0.1", port)) == 0


# Checks


def _wait_for_server() -> None:
    for _ in range(90):
        try:
            health = httpx.get(f"http://127.0.0.1:{PORT}/health", timeout=5)
            if health.is_success and _port_in_use(WEBHOOK_PORT):
                return
        except httpx.HTTPError:
            pass
        if not running("server"):
            break
        time.sleep(1)
    raise DemoError(f"The server did not start. See {RUN_FOLDER / 'server.log'}")


def open_to_outside(public_url: str) -> list[str]:
    """Private paths that answer from the internet with anything but a refusal."""
    host = httpx.URL(public_url).host
    found = []
    with httpx.Client(timeout=15) as client:
        for path in PRIVATE_PATHS:
            # raw_path keeps the client from tidying up the odd paths before they are sent.
            url = httpx.URL(public_url).copy_with(raw_path=path.encode())
            request = client.build_request("GET", url, headers={"host": host})
            if client.send(request).status_code not in (400, 403, 404):
                found.append(path)
    return found


def webhook_answers(public_url: str) -> bool:
    """Ask for the webhook like Meta does, first with the right verify token, then a wrong one."""
    right = settings.whatsapp_verify_token.get_secret_value()

    def ask(token: str) -> httpx.Response:
        query = {"hub.mode": "subscribe", "hub.verify_token": token, "hub.challenge": "12345"}
        headers = {CHECK_HEADER: "1"}
        return httpx.get(public_url + PATH, params=query, headers=headers, timeout=15)

    accepted, refused = ask(right), ask("wrong")
    unsigned = httpx.post(public_url + PATH, json={}, timeout=15)
    return (
        (accepted.status_code, accepted.text) == (200, "12345")
        and refused.status_code == 403
        and unsigned.status_code == 403
    )


def voice_path_answers(public_url: str) -> bool:
    """With our secret an empty question is "wrong form". Without it nothing is even read."""

    def ask(secret: str) -> int:
        headers = {"Authorization": f"Bearer {secret}"}
        url = public_url + vapi.PATH
        return httpx.post(url, content=b"{}", headers=headers, timeout=15).status_code

    right = settings.vapi_webhook_secret.get_secret_value()
    return ask("wrong") == 403 and (not right or ask(right) == 400)


def check_public(public_url: str, name: str = "tunnel") -> None:
    for _ in range(20):
        try:
            if webhook_answers(public_url) and voice_path_answers(public_url):
                break
        except httpx.HTTPError:
            pass
        if not running(name):
            raise DemoError(f"The tunnel stopped. See {RUN_FOLDER / f'{name}.log'}")
        time.sleep(1)
    else:
        raise DemoError("The webhook does not answer at the public address.")
    if leaks := open_to_outside(public_url):
        stop_program(name)
        raise DemoError(f"These private pages were public, so the tunnel is closed: {leaks}")


def check_token() -> str:
    """Ask Meta about our test number. Returns one line to show."""
    token = settings.whatsapp_access_token.get_secret_value()
    if not token or not settings.whatsapp_phone_number_id:
        return "WhatsApp token: not set in .env yet"
    try:
        answer = httpx.get(
            f"{settings.whatsapp_api_url}/{settings.whatsapp_phone_number_id}",
            params={"fields": "id"},
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        code = None if answer.is_success else answer.json().get("error", {}).get("code")
    except (httpx.HTTPError, ValueError):
        return "WhatsApp token: could not ask Meta. Check the internet"
    if answer.is_success:
        return "WhatsApp token: works"
    if code == 190:
        return "WhatsApp token: EXPIRED or wrong. Make a new one and put it in .env"
    return f"WhatsApp token: Meta refused it (error {code}). Check the ids and permissions"


# The two commands


def _docker_works() -> bool:
    try:
        return run("docker", "info", timeout=30).returncode == 0
    except subprocess.TimeoutExpired:  # it is still starting
        return False


def _open_docker() -> None:
    """Open Docker Desktop if it is closed. If it is running, it is never opened again, restarted
    or changed, because other projects use it too."""
    if _docker_works():
        return
    if DOCKER_DESKTOP.name in run("tasklist", "/FI", f"IMAGENAME eq {DOCKER_DESKTOP.name}").stdout:
        say("    Docker Desktop is open but not ready. Waiting for it ...")
    elif DOCKER_DESKTOP.is_file():
        say("    Opening Docker Desktop. This can take a few minutes ...")
        os.startfile(DOCKER_DESKTOP)
    else:
        raise DemoError("Docker Desktop is not installed on this computer")
    deadline = time.monotonic() + DOCKER_MINUTES * 60
    while time.monotonic() < deadline:
        time.sleep(5)
        if _docker_works():
            return
    raise DemoError("Docker Desktop is not ready. Look at its window, then start the demo again")


def _start_containers() -> None:
    _open_docker()
    started = run("docker", "compose", "up", "-d", "--wait", *SERVICES)
    if started.returncode != 0:
        raise DemoError(f"The containers did not start:\n{started.stderr[-1500:]}")


def _start_n8n() -> str:
    """The clock of the reminders. Everything else works without it, so a problem only warns."""
    if not settings.reminder_secret.get_secret_value():
        return "Reminders: off. Set REMINDER_SECRET and N8N_OWNER_PASSWORD in .env"
    try:
        # The very first start builds a database, which takes a few minutes.
        started = run("docker", "compose", "up", "-d", "--wait", "n8n", timeout=600)
        problem = started.stderr[-500:] if started.returncode else ""
    except subprocess.TimeoutExpired:
        problem = "It took too long."
    if problem:
        return f"Reminders: OFF, n8n did not start. The rest of the demo works.\n{problem}"
    when = "1 and 2 minutes after booking" if settings.demo_mode else "24 and 2 hours before"
    return f"Reminders: on, {when} (n8n: http://127.0.0.1:5678)"


def _step(*module: str) -> str:
    done = run(sys.executable, "-m", *module, cwd=BACKEND)
    if done.returncode != 0:
        raise DemoError(f"{module[0]} failed:\n{done.stderr[-1500:]}")
    return done.stdout


def _start_server() -> None:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        raise DemoError('The website is not built. Run "npm run build" in the frontend folder')
    if running("server"):
        _step("app.seed")
        _wait_for_server()
        return
    for port in (PORT, WEBHOOK_PORT):
        if _port_in_use(port):
            raise DemoError(f"Port {port} is used by another program. Close it and try again")
    _step("alembic", "upgrade", "head")
    # Free times for the next 14 days. It only adds what is missing and keeps every booking.
    _step("app.seed")
    launch("server", [sys.executable, "-m", "app.serve"])
    _wait_for_server()


def _check_domain_is_free(public_url: str) -> None:
    """The free plan has one domain for all projects, so another one may be using it."""
    try:
        answer = httpx.get(public_url, timeout=15)
    except httpx.HTTPError as error:
        raise DemoError("The public address cannot be reached. Check the internet") from error
    if answer.headers.get("ngrok-error-code") != "ERR_NGROK_3200":  # "the endpoint is offline"
        raise DemoError(
            f"{settings.ngrok_domain} is already in use, maybe by another project. Stop that first"
        )


def _start_tunnel() -> str | None:
    """Open the public address. Without ngrok settings the demo still runs, only locally."""
    token = settings.ngrok_authtoken.get_secret_value()
    if not (token and settings.ngrok_domain and settings.whatsapp_verify_token.get_secret_value()):
        return None
    public_url = f"https://{settings.ngrok_domain}"
    if not running("tunnel"):
        _check_domain_is_free(public_url)
        launch(
            "tunnel",
            [
                *("ngrok", "http", f"127.0.0.1:{WEBHOOK_PORT}", "--url", public_url),
                *("--traffic-policy-file", str(ROOT / "ngrok" / "policy.yml")),
                *("--config", str(ROOT / "ngrok" / "agent.yml")),
            ],
            # Not on the command line, where every program on this computer could read it.
            {"NGROK_AUTHTOKEN": token},
        )
    check_public(public_url)
    return public_url


def start(use_ngrok: bool = False) -> bool:
    """Everything with one click. Returns whether all that is set up in .env works.

    Cloudflare is used, and ngrok if Cloudflare gives no address or if it is asked for.
    """
    RUN_FOLDER.mkdir(exist_ok=True)
    (RUN_FOLDER / "start.log").unlink(missing_ok=True)
    problems = []
    say("1/6 Docker and containers ...")
    _start_containers()
    say("2/6 Free times and server (about 20 seconds) ...")
    _start_server()
    say("3/6 n8n for the reminders (about a minute, the first time a few minutes) ...")
    reminders_line = _start_n8n()
    if reminders_line.startswith("Reminders: OFF"):
        problems.append("the reminders")
    say("4/6 Public address ...")
    public_url = None
    if settings.whatsapp_verify_token.get_secret_value():
        try:
            public_url = _start_tunnel() if use_ngrok else _cloudflare_or_ngrok()
        except DemoError as error:  # the website still works
            ADDRESS_FILE.unlink(missing_ok=True)
            say(f"    {error}")
        if not public_url:
            problems.append("WhatsApp and voice, because there is no public address")
    say("5/6 The address at Meta and Vapi ...")
    whatsapp_line, voice_line = "WhatsApp:  off", "Voice:     off"
    VOICE_FILE.unlink(missing_ok=True)
    if public_url:  # from now on the dashboard warns when it stops
        ADDRESS_FILE.write_text(public_url)
        say(f"    Checked from outside: two paths open, {len(PRIVATE_PATHS)} private paths blocked")
        whatsapp_line, works = _tell_meta(public_url)
        if not works:
            problems.append("WhatsApp")
        voice_line, works = _tell_vapi(public_url)
        if not works:
            problems.append("voice calls")
    say("6/6 Opening the website and the dashboard ...")
    website = f"http://127.0.0.1:{PORT}"
    for page in (website, f"{website}/staff"):
        webbrowser.open(page)
    say("")
    say(f"Website:   {website}")
    say(f"Dashboard: {website}/staff")
    for line in (whatsapp_line, voice_line, reminders_line):
        say(line)
    say("")
    if problems:
        say(f"NOT READY. This does not work: {'; '.join(problems)}. The website chat works.")
    else:
        say("READY. The demo runs until you click Stop Clinic Demo. You can close this window.")
    return not problems


def _times_verified() -> int:
    log = (RUN_FOLDER / "server.log").read_text(encoding="utf-8", errors="replace")
    return log.count(VERIFIED)


def _tell_meta(public_url: str) -> tuple[str, bool]:
    """One line to show, and whether WhatsApp messages reach us."""
    try:
        MetaAddress().set(public_url, _times_verified)
    except MetaProblem as problem:
        say(f"    The address could not be set at Meta: {problem}")
        with suppress(MetaProblem):
            MetaAddress().remove()  # an old address of the number would win over the dashboard
        say(callback_steps(public_url, copied=copy_verify_token()))
        return "WhatsApp:  needs the manual steps above", False
    token = check_token()
    return f'WhatsApp:  Meta has verified the new address, "messages" is subscribed. {token}', (
        token.endswith("works")
    )


def _tell_vapi(public_url: str) -> tuple[str, bool]:
    """Voice is an extra: without keys it is only off."""
    if not settings.vapi_private_key.get_secret_value():
        return "Voice:     off, because the Vapi keys are not in .env", True
    try:
        connect(public_url)
    except VapiProblem as problem:
        return f"Voice:     OFF. {problem}", False
    if not settings.vapi_public_key:
        return "Voice:     off, because VAPI_PUBLIC_KEY is not in .env", True
    return "Voice:     on, both assistants have the new address", True


def _cloudflare_or_ngrok() -> str | None:
    try:
        return _start_cloudflare()
    except DemoError as error:
        stop_program("cloudflare")
        say(f"    {error}\n    Using the backup, ngrok ...")
        return _start_tunnel()


def callback_steps(public_url: str, copied: bool) -> str:
    token = (
        "Verify token:  press Ctrl+V, it is already copied (not shown here)"
        if copied
        else "Verify token:  copy WHATSAPP_VERIFY_TOKEN from .env"
    )
    line = "=" * 78
    return f"""
{line}
CALLBACK URL FOR META. A Cloudflare address is new at every start.

  {public_url}{PATH}

1. developers.facebook.com, app "CodeCelix Clinic Demo" > WhatsApp > Configuration > Edit
2. Callback URL:  the address above
3. {token}
4. Verify and save. "messages" must stay subscribed
5. Send "hello" from the phone to check it
{line}"""


def copy_verify_token() -> bool:
    """Put the token on the clipboard. It goes through stdin, so no other program can list it."""
    token = settings.whatsapp_verify_token.get_secret_value()
    try:
        done = subprocess.run(["clip"], input=token, text=True, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.returncode == 0


def _start_cloudflare() -> str:
    """Open a free Cloudflare address. It needs no account, and it is new at every start."""
    address_file = RUN_FOLDER / "cloudflare-address.txt"
    if not running("cloudflare"):
        tunnel = _new_cloudflare_tunnel()
        config = RUN_FOLDER / "cloudflare.yml"
        config.write_text(cloudflare_rules(tunnel["hostname"]), encoding="utf-8")
        secret = {
            "AccountTag": tunnel["account_tag"],
            "TunnelID": tunnel["id"],
            "TunnelSecret": tunnel["secret"],
        }
        launch(
            "cloudflare",
            ["cloudflared", "tunnel", "--config", str(config), "run", tunnel["id"]],
            # Not on the command line and not in a file.
            {"TUNNEL_CRED_CONTENTS": json.dumps(secret)},
        )
        address_file.write_text(f"https://{tunnel['hostname']}")
    public_url = address_file.read_text()
    check_public(public_url, "cloudflare")
    return public_url


def cloudflare_rules(hostname: str) -> str:
    """Like ngrok/policy.yml: only our two exact paths get through."""
    return f"""no-autoupdate: true
ingress:
  - hostname: {hostname}
    path: ^({PATH}|{vapi.PATH})$
    service: http://127.0.0.1:{WEBHOOK_PORT}
  - service: http_status:403
"""


def _new_cloudflare_tunnel() -> dict:
    """Ask for a free address, as "cloudflared tunnel --url" does.

    We ask ourselves, because cloudflared gave up after 15 seconds each time on the demo laptop.
    """
    try:
        answer = httpx.post("https://api.trycloudflare.com/tunnel", timeout=60)
        answer.raise_for_status()
        return answer.json()["result"]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise DemoError("Cloudflare gave no address. Wait a minute and try again") from error


def stop() -> None:
    ADDRESS_FILE.unlink(missing_ok=True)  # closed on purpose, so no warning
    VOICE_FILE.unlink(missing_ok=True)  # the website offers no calls
    with suppress(MetaProblem):  # so that the address in Meta's dashboard counts again
        MetaAddress().remove()
    # The tunnels first, so nothing is public while the rest closes.
    for name, label in (("cloudflare", "Cloudflare"), ("tunnel", "ngrok")):
        say(f"{label}: {'stopped' if stop_program(name) else 'was not running'}")
    # Before the server, or n8n would note a failed run every 30 seconds.
    run("docker", "compose", "stop", "--timeout", "30", "n8n")
    say(f"Server: {'stopped' if stop_program('server') else 'was not running'}")
    stopped = run("docker", "compose", "stop")
    say(
        f"Containers: {'stopped, the data is kept' if stopped.returncode == 0 else 'not reachable'}"
    )


if __name__ == "__main__":
    try:
        if sys.argv[1] == "stop":
            stop()
        else:
            sys.exit(0 if start(use_ngrok="ngrok" in sys.argv[2:]) else 1)
    except DemoError as error:
        say(f"\nPROBLEM: {error}\n\nNOT READY")
        sys.exit(1)
