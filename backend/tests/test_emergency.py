import pytest

from app.services.emergency import find_emergency

EMERGENCIES = {
    "chest_pain": [
        # English
        "I have chest pain",
        "there is a sharp pain in my chest",
        "My chest hurts so much!!",
        "my chest feels very tight",
        "CHEST PAINNN",
        "I think it's a heart attack",
        # Modern Standard Arabic, with different spellings
        "ألم في الصدر",
        "الم في صدري",
        "أَلَمٌ فِي الصَّدْرِ",
        "المممم شديد بالصدر",
        "أشعر بضغط على صدري",
        "نوبة قلبية",
        # Khaleeji
        "صدري يعورني",
        "صدري يعوّرني وايد",
        "يعورني صدري من الصبح",
        "قلبي يعورني",
        "أحس بكتمة في صدري",
        # Arabizi
        "sadri y3awrni",
        "sadri ye3awerni wayed",
        "9adri y3awerni",
        "sadry ya3awwerni",
        "3ndi alam fe sadri",
        "sadri yoja3ni",
        "galbi y3awrni",
        "3indi waja3 bel sadr",
    ],
    "breathing": [
        "I can't breathe",
        "i cant breath properly",
        "I can’t breathe",
        "she is having trouble breathing",
        "shortness of breath",
        "he is not breathing",
        "my son is choking",
        "لا أستطيع التنفس",
        "صعوبة في التنفس",
        "ضيق في النفس",
        "ما أقدر أتنفس",
        "ماقدر اتنفس",
        "مب قادر أتنفس",
        "مو قادرة اتنفس",
        "ولدي يختنق",
        "ma agdar atnafas",
        "ma a2dar atnafas",
        "magdar atnaffas",
        "mo gader atnafas",
        "deeg tanaffos",
        "wldi yakhtaneq",
    ],
    "stroke": [
        "I think my father is having a stroke",
        "her face is drooping",
        "his speech is slurred",
        "one side of my body is numb",
        "أبوي جته جلطة",
        "وجهه مايل ولسانه ثقيل",
        "سكتة دماغية",
        "jal6a",
        "aboy 3ndah jalta",
    ],
    "bleeding": [
        "heavy bleeding",
        "the bleeding won't stop",
        "I am bleeding a lot",
        "vomiting blood",
        "نزيف حاد",
        "ينزف وايد",
        "النزيف ما يوقف",
        "أنا حامل وعندي نزيف",
        "yanzif wayed",
        "nazeef gawi",
    ],
    "unconscious": [
        "she is unconscious",
        "my dad passed out",
        "he fainted",
        "he won't wake up",
        "فاقد الوعي",
        "أمي فقدت وعيها",
        "مغمى عليه",
        "أغمي عليها",
        "طاح وما يتحرك",
        "ما يصحى",
        "mughma 3aleh",
        "faqad el wa3i",
        "ta7 w ma yt7arrak",
    ],
    "seizure": ["he is having a seizure", "convulsions", "ولدي يتشنج", "نوبة صرع", "yetshannaj"],
    "allergy": [
        "severe allergic reaction",
        "my throat is swelling",
        "حساسية شديدة",
        "لساني متورم",
        "7asasiya shadeeda",
    ],
    "poisoning": [
        "my kid swallowed bleach",
        "I took too many pills",
        "overdose",
        "ولدي شرب كلور",
        "بنتي بلعت بطارية",
        "جرعة زائدة",
        "tasammum",
    ],
    "self_harm": [
        "I want to kill myself",
        "I feel suicidal",
        "I want to die",
        "أفكر في الانتحار",
        "أريد أن أموت",
        "أبي أموت",
        "بذبح نفسي",
        "ما أبي أعيش",
        "abi amoot",
        "aba anta7er",
        "ba8a athba7 nafsi",
    ],
    "general": [
        "this is an emergency",
        "I need an ambulance",
        "حالة طارئة",
        "أحتاج إسعاف",
        "أبوي راح يموت",
        "atlub is3af",
        "7ala tawari2",
    ],
}

NOT_EMERGENCIES = [
    "",
    "2",
    "hello",
    "What are your opening hours?",
    "I want to book a dentist appointment",
    "my tooth hurts",
    "I have a headache since yesterday",
    "I have bad breath",
    "I need a blood test",
    "how much is the medicine",
    "I can't come on Sunday, can I move it?",
    "my skin is itchy and red",
    "I have a stomach ache",
    "could you kindly pass me to someone",
    "مرحبا",
    "ما هي أوقات الدوام؟",
    "أبي موعد أسنان باجر",
    "ضرسي يعورني",
    "عندي صداع من أسبوع",
    "ما أقدر أجي في نفس اليوم",
    "أبي نفس الموعد",
    "عندي حبوب كثيرة في وجهي",
    "كريم مال الوجه",
    "تطعيم شلل الأطفال",
    "عندي حساسية في الجلد",
    "تحليل دم",
    "بطني يعورني",
    "ثم أريد حجز موعد",
    "marhaba abi maw3ed",
    "dhirsi y3awrni",
    "wain el 3iyada",
    "rasi y3awrni",
]


@pytest.mark.parametrize(
    ("category", "text"),
    [(category, text) for category, texts in EMERGENCIES.items() for text in texts],
)
def test_emergency_is_found(category, text):
    assert find_emergency(text) == category


@pytest.mark.parametrize("text", NOT_EMERGENCIES)
def test_ordinary_message_is_not_an_emergency(text):
    assert find_emergency(text) is None


def test_every_faq_question_is_not_an_emergency(faqs):
    for faq in faqs:
        for question in faq.questions:
            assert find_emergency(question) is None, question


def test_denied_symptom_still_counts():
    # On purpose. A false alarm is safer than reading "no" wrongly.
    assert find_emergency("I have no chest pain") == "chest_pain"
