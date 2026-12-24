"""Check the real embedding model. Not part of the normal run: uv run pytest -m model"""

import pytest

from app.services.embeddings import LocalEmbedder
from app.services.faq import DIRECT_ANSWER_SCORE, FaqSearch

pytestmark = pytest.mark.model

QUESTIONS = [
    ("opening-hours", "what are your working hours"),
    ("opening-hours", "are you open now"),
    ("opening-hours", "الساعة كم تفتح العيادة"),
    ("opening-hours", "شنو أوقات الدوام عندكم"),
    ("opening-hours", "تداومون الجمعة؟"),
    ("locations", "where is the clinic"),
    ("locations", "وين مكان العيادة"),
    ("locations", "أين موقعكم"),
    ("specialties", "what departments do you have"),
    ("specialties", "ما التخصصات عندكم"),
    ("insurance", "do you work with insurance companies"),
    ("insurance", "عندي تأمين تقبلونه؟"),
    ("insurance", "هل التأمين مقبول"),
    ("what-to-bring", "what documents should I bring with me"),
    ("what-to-bring", "شنو أجيب وياي"),
    ("arrival-time", "how many minutes before should I come"),
    ("late-arrival", "I will be 20 minutes late"),
    ("late-arrival", "راح أتأخر شوي"),
    ("consultation-fee", "how much is the visit"),
    ("consultation-fee", "كم سعر الكشف"),
    ("consultation-fee", "بكم الاستشارة"),
    ("payment-methods", "do you take credit cards"),
    ("payment-methods", "ممكن أدفع كاش"),
    ("female-doctor", "is there a female dentist"),
    ("female-doctor", "أبي طبيبة حرمة"),
    ("children", "do you treat kids"),
    ("children", "تعالجون أطفال؟"),
    ("medical-advice", "which antibiotic should I take"),
    ("medical-advice", "عطني دواء للصداع"),
    ("cancel-reschedule", "can I change my booking"),
    ("cancel-reschedule", "أبي ألغي موعدي"),
]

# Symptoms, booking requests and small talk. None may be answered as an FAQ without the LLM.
OTHER_MESSAGES = [
    "my tooth hurts a lot",
    "عندي صداع من أسبوع",
    "بنتي حرارتها مرتفعة",
    "my child has a fever",
    "I want to book a dentist",
    "أبي موعد جلدية باجر",
    "ضرسي يعورني",
    "I have a skin rash",
    "أريد حجز موعد مع طبيب أسنان",
    "book me an appointment tomorrow",
    "my baby is coughing",
    "ولدي عنده كحة",
    "عندي حبوب في وجهي",
    "I need a doctor for my back pain",
    "can I see a dermatologist on Sunday",
    "أحتاج دكتور أطفال لولدي مريض",
    "my kid needs a doctor",
    "I want botox",
    "أبي أسوي بوتوكس",
    "بطني يعورني من أمس",
    "thank you",
    "what is the weather today",
    "do you sell medicines",
    "أبي أحجز في دبي",
]


@pytest.fixture(scope="module")
async def real_search(indexed_qdrant):
    search = FaqSearch(indexed_qdrant, LocalEmbedder(), redis=None, collection="faqs_test_real")
    await search.index()
    yield search
    await indexed_qdrant.delete_collection("faqs_test_real")


@pytest.mark.parametrize(("faq_id", "question"), QUESTIONS)
async def test_right_faq_is_a_candidate(real_search, faq_id, question):
    matches = await real_search.search(question)

    assert faq_id in [match.faq_id for match in matches]
    # A direct answer is only given when the first match is the right one.
    assert matches[0].faq_id == faq_id or matches[0].score < DIRECT_ANSWER_SCORE


@pytest.mark.parametrize("message", OTHER_MESSAGES)
async def test_other_messages_never_get_a_direct_answer(real_search, message):
    [best, *_] = await real_search.search(message)

    assert best.score < DIRECT_ANSWER_SCORE
