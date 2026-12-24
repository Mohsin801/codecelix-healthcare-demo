"""Our two assistants at Vapi. Only start-demo and the command below use the private key.

    uv run python -m app.voice.vapi        # what the calls have cost so far. Makes no call.

They are found by their exact names. No other assistant of the account, such as the sample "Riley",
is ever changed.
"""

import json
import sys

import httpx

from app.agents.replies import voice_text
from app.api.vapi import BASE_PATH
from app.config import ROOT, settings
from app.models import Language
from app.voice.speech import GOODBYE

NAMES = {
    Language.ENGLISH: "CodeCelix Clinic Voice EN",
    Language.ARABIC: "CodeCelix Clinic Voice AR",
}
MAX_SECONDS = 4 * 60  # about $0.30
SILENCE_SECONDS = 20
# Written when both assistants have the address of today, deleted by stop-demo. Without it the
# website offers no calls.
VOICE_FILE = ROOT / ".demo" / "voice.json"


class VapiProblem(Exception):
    """Something to show to the user. Never holds a key."""


def assistant(language: Language, public_url: str) -> dict:
    """The whole assistant. Everything is sent each time, so nothing old can stay behind."""
    return {
        "name": NAMES[language],
        "firstMessage": voice_text("greeting", language),
        "firstMessageMode": "assistant-speaks-first",
        "model": {
            "provider": "custom-llm",
            "url": public_url + BASE_PATH,
            "model": "clinic",
            "timeoutSeconds": 20,
        },
        # The key that opens our public path. Vapi sends it as "Authorization: Bearer".
        "credentials": [
            {
                "provider": "custom-llm",
                "apiKey": settings.vapi_webhook_secret.get_secret_value(),
                "name": "clinic-webhook",
            }
        ],
        "metadata": {"language": language.value},
        # Both assistants hear both languages, so that an emergency is found in either.
        "transcriber": {
            "provider": "soniox",
            "model": "stt-rt-v6",
            "languages": ["en", "ar"],
            "languageHintsStrict": True,
        },
        "voice": {"provider": "vapi", "voiceId": "Clara", "version": 2, "language": "auto"},
        "maxDurationSeconds": MAX_SECONDS,
        "silenceTimeoutSeconds": SILENCE_SECONDS,
        "endCallPhrases": [phrase.rstrip(".") for phrase in GOODBYE.values()],
        "stopSpeakingPlan": {"numWords": 2},  # an "okay" does not cut an answer off
        "clientMessages": ["transcript", "status-update", "speech-update"],
        "serverMessages": [],  # they would need a second public path
        # Nothing of a call is kept at Vapi.
        "artifactPlan": {
            "recordingEnabled": False,
            "videoRecordingEnabled": False,
            "pcapEnabled": False,
            "loggingEnabled": False,
            "transcriptPlan": {"enabled": False},
        },
    }


class Vapi:
    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        key = settings.vapi_private_key.get_secret_value()
        self.client = httpx.Client(
            base_url=settings.vapi_api_url,
            headers={"Authorization": f"Bearer {key}"},
            timeout=20,
            transport=transport,
        )

    def _ask(self, method: str, path: str, **more):
        try:
            answer = self.client.request(method, path, **more)
        except httpx.HTTPError as error:
            raise VapiProblem("Vapi cannot be reached") from error
        if answer.status_code in (401, 403):
            raise VapiProblem("Vapi refused VAPI_PRIVATE_KEY. Check it in .env")
        if not answer.is_success:
            # The settings that are wrong, without the values that were sent.
            raise VapiProblem(f"Vapi answered {answer.status_code}: {_reason(answer)}")
        return answer.json()

    def update_assistants(self, public_url: str) -> dict[str, str]:
        """Give our two assistants today's address, and make them the first time."""
        existing = self._ask("GET", "/assistant", params={"limit": 1000})
        ids = {}
        for language, name in NAMES.items():
            config = assistant(language, public_url)
            found = [a for a in existing if a.get("name") == name]
            if found:
                ids[language.value] = min(found, key=lambda a: a.get("createdAt", ""))["id"]
                self._ask("PATCH", f"/assistant/{ids[language.value]}", json=config)
            else:
                ids[language.value] = self._ask("POST", "/assistant", json=config)["id"]
            self._check(ids[language.value], config)
        return ids

    def _check(self, assistant_id: str, config: dict) -> None:
        """Read it back, because Vapi's docs do not say how an update treats inner settings."""
        saved = self._ask("GET", f"/assistant/{assistant_id}")
        readable = [key for key in config if key != "credentials"]
        different = [key for key in readable if not _holds(saved.get(key), config[key])]
        if different:
            raise VapiProblem(f"Vapi did not save these settings: {', '.join(different)}")

    def calls(self) -> list[dict]:
        return self._ask("GET", "/call", params={"limit": 100})


def _holds(saved, sent) -> bool:
    """Vapi may add settings of its own, but every one of ours must be there."""
    if isinstance(sent, dict):
        return isinstance(saved, dict) and all(_holds(saved.get(k), sent[k]) for k in sent)
    if sent in ([], False) and saved is None:
        return sent == []
    return saved == sent or str(saved) == str(sent)


def _reason(answer: httpx.Response) -> str:
    try:
        message = answer.json().get("message", "")
    except (ValueError, AttributeError):
        return "no reason given"
    text = "; ".join(map(str, message)) if isinstance(message, list) else str(message)
    secret = settings.vapi_webhook_secret.get_secret_value()
    return (text.replace(secret, "***") if secret else text)[:300]


def connect(public_url: str, transport: httpx.BaseTransport | None = None) -> None:
    """Make calls possible at this address. Until everything is checked, the button stays off."""
    VOICE_FILE.unlink(missing_ok=True)
    ids = Vapi(transport).update_assistants(public_url)
    VOICE_FILE.write_text(json.dumps({"address": public_url, "assistants": ids}))


def show_costs() -> None:
    total = 0.0
    for call in Vapi().calls():
        cost = call.get("cost") or 0
        total += cost
        print(f"{call.get('createdAt', '')[:19]}  ${cost:.4f}  {call.get('endedReason') or '-'}")
    print(f"All calls together: ${total:.4f}")


if __name__ == "__main__":
    try:
        show_costs()
    except VapiProblem as problem:
        sys.exit(str(problem))
