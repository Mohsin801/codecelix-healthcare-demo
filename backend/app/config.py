from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent


def _read_accounts(value: SecretStr) -> dict[str, str]:
    accounts = {}
    for entry in filter(None, map(str.strip, value.get_secret_value().split(","))):
        name, _, password = entry.partition(":")
        name, password = name.strip().title(), password.strip()
        if not name or len(name) > 50 or not password or name in accounts:
            raise ValueError("STAFF_ACCOUNTS must look like name:password,name:password")
        accounts[name] = password
    return accounts


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        extra="ignore",
        hide_input_in_errors=True,  # a typing mistake in .env must not print a password
    )

    postgres_user: str = "codecelix"
    postgres_password: str
    postgres_db: str = "codecelix"
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5433
    redis_url: str = "redis://127.0.0.1:6380/0"
    qdrant_url: str = "http://127.0.0.1:6333"
    gemini_api_key: SecretStr = SecretStr("")  # SecretStr hides the value in logs and errors
    gemini_model: str = ""
    handoff_timeout_minutes: int = 30
    staff_accounts: SecretStr = SecretStr("")  # "sara:password1,omar:password2"

    # WhatsApp test number. Empty values switch WhatsApp off and refuse every webhook.
    whatsapp_access_token: SecretStr = SecretStr("")
    whatsapp_app_secret: SecretStr = SecretStr("")
    whatsapp_verify_token: SecretStr = SecretStr("")
    whatsapp_phone_number_id: str = ""
    whatsapp_business_account_id: str = ""
    whatsapp_api_url: str = "https://graph.facebook.com/v27.0"

    # Reminders. n8n sends the secret with every call; while it is empty, every call is refused.
    reminder_secret: SecretStr = SecretStr("")
    demo_mode: bool = False  # reminders 1 and 2 minutes after booking, not 24 and 2 hours before

    # Voice. Without all three keys the website says that calls are not available.
    vapi_private_key: SecretStr = SecretStr("")  # controls the whole Vapi account
    vapi_public_key: str = ""  # the browser gets this one, so it is not a secret
    vapi_webhook_secret: SecretStr = SecretStr("")  # Vapi sends it with every request to us
    vapi_api_url: str = "https://api.vapi.ai"

    # Only used by the start command (app/demo.py)
    ngrok_authtoken: SecretStr = SecretStr("")
    ngrok_domain: str = ""

    @field_validator("staff_accounts")
    @classmethod
    def accounts_are_complete(cls, value: SecretStr) -> SecretStr:
        _read_accounts(value)
        return value

    @field_validator("ngrok_domain")
    @classmethod
    def only_the_host(cls, value: str) -> str:
        return value.strip().removeprefix("https://").removeprefix("http://").rstrip("/")

    def staff_passwords(self) -> dict[str, str]:
        """Passwords by staff name. Empty when no accounts are set, so nobody can log in."""
        return _read_accounts(self.staff_accounts)

    def database_url(self, database: str | None = None) -> URL:
        return URL.create(
            "postgresql+asyncpg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=database or self.postgres_db,
        )


settings = Settings()
