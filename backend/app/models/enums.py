from enum import StrEnum


class Language(StrEnum):
    ARABIC = "ar"
    ENGLISH = "en"


class Channel(StrEnum):
    WEB = "web"
    WHATSAPP = "whatsapp"
    VOICE = "voice"
