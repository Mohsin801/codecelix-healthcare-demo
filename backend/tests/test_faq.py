from app.models import Language
from app.services.faq import CACHE_SECONDS, DIRECT_ANSWER_SCORE


async def test_known_question_finds_its_faq(faq_search):
    for question in ("What are your opening hours?", "ما هي أوقات الدوام؟", "متى تفتحون"):
        [best, *others] = await faq_search.search(question)

        assert best.faq_id == "opening-hours"
        assert best.score > DIRECT_ANSWER_SCORE
        assert len({match.faq_id for match in [best, *others]}) == 3


async def test_answer_is_in_the_requested_language(faqs):
    hours = next(faq for faq in faqs if faq.id == "opening-hours")

    assert hours.answer(Language.ENGLISH) == hours.answer_en
    assert hours.answer(Language.ARABIC) == hours.answer_ar


async def test_cache_ignores_spelling_and_expires(faq_search, redis):
    assert await faq_search.cached("متى تفتحون؟") is None

    await faq_search.remember("متى تفتحون؟", "opening-hours")

    assert await faq_search.cached("مَتى تفتحون") == "opening-hours"
    [key] = await redis.keys("faq:*")
    assert 0 < await redis.ttl(key) <= CACHE_SECONDS
    assert "تفتحون" not in key  # only a hash is stored


async def test_cache_is_ignored_after_the_file_changes(faq_search):
    await faq_search.remember("when do you open", "opening-hours")
    faq_search.file = faq_search.file.model_copy(update={"version": "new"})

    assert await faq_search.cached("when do you open") is None
