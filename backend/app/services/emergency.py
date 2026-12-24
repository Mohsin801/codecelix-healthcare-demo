"""Emergency check in plain code. It runs before any LLM call and before the database.

A rule is a list of word groups. It matches when one word from every group appears close
together, in any order, so "pain in my chest" and "my chest is in pain" need only one rule.
When in doubt it matches: a false alarm costs a minute of staff time, a miss could cost a life.
"""

import re
from dataclasses import dataclass
from enum import StrEnum

from app.services.text import normalize


class Emergency(StrEnum):
    CHEST_PAIN = "chest_pain"
    BREATHING = "breathing"
    STROKE = "stroke"
    BLEEDING = "bleeding"
    UNCONSCIOUS = "unconscious"
    SEIZURE = "seizure"
    ALLERGY = "allergy"
    POISONING = "poisoning"
    SELF_HARM = "self_harm"
    GENERAL = "general"


# Arabic glues "and", "in", "the" to the front of a word and "my", "his" to its end.
PREFIX = "[وف]?[بلك]?(?:ال|ل)?"
SUFFIX = "(?:ي|ه|ها|هم|ك|كم|نا|ني|ت|ات)?"

# These sound like an emergency but are ordinary clinic topics.
HARMLESS = re.compile(r"شلل (?:ال)?اطفال")  # polio, asked about for vaccines


def _squeeze(word: str) -> str:
    """Drop repeated letters, so "painnn" and "bleeeding" still match."""
    return re.sub(r"(.)\1+", r"\1", word)


def words(text: str) -> str:
    """Whole words. Arabic words also match with common prefixes and suffixes."""
    options = []
    for word in normalize(text).split():
        for form in {word, _squeeze(word)}:
            options.append(form if form.isascii() else f"{PREFIX}{form}{SUFFIX}")
    return "|".join(options)


def exact(text: str) -> str:
    """Short words, matched as they are. Arabic may still start with "and"."""
    return "|".join(word if word.isascii() else f"[وف]?{word}" for word in normalize(text).split())


def arabizi(pattern: str) -> str:
    """A pattern for Arabic in Latin letters. Write it without double letters."""
    return pattern


def group(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts))


@dataclass(frozen=True)
class Rule:
    category: Emergency
    groups: tuple[re.Pattern, ...]
    within: int = 4  # how many words apart the first and last match may be


def rule(category: Emergency, *groups: str | re.Pattern, within: int = 4) -> Rule:
    compiled = tuple(re.compile(g) if isinstance(g, str) else g for g in groups)
    return Rule(category, compiled, within)


NOT = group(
    exact("not no isnt wont doesnt cant cannot stopped ما مو مب مش لا مهب موب غير لم"),
    arabizi("ma|mo|mu|mub|mob|mab|mish|mush|la"),
)
CANNOT = group(
    exact("cant cannot couldnt unable hard hardly difficulty difficult trouble struggling"),
    exact("struggle problem barely ماقدر مااقدر مقدر ماقدرت مايقدر ماتقدر"),
    words("صعوبة صعب ضيق ضيقة عاجز"),
    arabizi("m[ai]*[gq2]d[ae]r|[s9][ou3]*b[aeou]*|[dth]+[iey]+[gq]"),
)
ABLE = group(
    exact("اقدر يقدر تقدر نقدر قادر قادره استطيع يستطيع تستطيع اعرف عارف"),
    arabizi("[aeiyt]*[gq2]d[ae]r|[gq2]ad[ie]r[ah]*|[aeiy]*sta6?t?[ei]*3"),
)
VERY = group(
    exact("heavy heavily lot badly severe severely nonstop uncontrolled much stop stopping"),
    exact("wont ما لا مو مب"),
    words("شديد شديدة قوي قوية وايد كثير كثيرة واجد مستمر حاد حادة يوقف يتوقف"),
    arabizi("way[ie]*d|waj[ie]d|k[ae]?th?[ie]*r|shad[ie]*d|[gq]aw[iy]|ma|y[ou]*[gq]af"),
)

CHEST = group(
    words("chest cheast heart صدر قلب"),
    arabizi("(?:[aei]l|b[ie]l)?[s9]a?d[ae]?r[iye]*|(?:[aei]l)?[gq2]?alb[iye]*"),
)
PAIN = group(
    words("pain pains pian painful paining hurt hurts hurting ache aches aching tight tightness"),
    words("pressure heavy heaviness squeezing crushing burning stabbing"),
    words("ألم آلام وجع أوجاع يؤلم تؤلم يوجع توجع يعور تعور عوار يعورني يوجعني يؤلمني"),
    words("ضغط ثقل كتمة نغزة نغزات حرقة طعنة ضيق مكتوم"),
    arabizi("[yita]*[ae]?3a?w[aeiou]*r[aeiou]*n?[iye]*|3[ae]war"),
    arabizi("[yt][aeou]*w?[aeou]*j[aeiou]*3[aeiou]*n[iye]|w[ae]?j[ae]?3|2?alam|y2?[ao]*limni"),
    arabizi("[dth]+[iey]+[gq]|na[gq]h?z[ae]*h?|katma"),
)
BREATHE = group(
    words("breathe breathing breath أتنفس يتنفس تتنفس نتنفس تنفس"),
    arabizi("[aeiyt]*tn[ae]*f[ae]*s|[aeiy]*tanaf[aeou]*s|(?:[aei]l)?nafas[iy]*"),
)
BLEED = group(
    words("bleed bleeding bleeds hemorrhage نزيف ينزف أنزف تنزف نزف"),
    arabizi("(?:[aei]l)?na?z[ie]f|[aeyt]+nz[ie]f"),
)
BLOOD = group(words("blood دم دماء"), arabizi("(?:[aei]l)?dam"))
SELF = group(
    exact("myself نفسي روحي عمري حالي"), arabizi("nafs[iey]|r[ou]+[7h][iey]|3[ou]?mr[iey]")
)
WANT = group(
    exact("want wanna going gonna wish ابي ابغي ابغا اريد ودي بدي نفسي اتمني"),
    arabizi("ab[iey]|ab[gh]+[aei]|[aeiou]*r[ie]d|w[ie]d[iey]"),
)

E = Emergency
RULES = [
    # Chest pain
    rule(E.CHEST_PAIN, CHEST, PAIN),
    rule(E.CHEST_PAIN, words("chestpain")),
    rule(E.CHEST_PAIN, exact("heart cardiac"), exact("attack arrest")),
    rule(E.CHEST_PAIN, words("نوبة أزمة ذبحة"), words("قلبية صدرية")),
    # Breathing
    rule(E.BREATHING, CANNOT, BREATHE),
    rule(E.BREATHING, NOT, ABLE, BREATHE),
    rule(E.BREATHING, NOT, exact("breathing يتنفس تتنفس"), within=2),
    # Not in BREATHE, because نفس also means "same", as in "the same day".
    rule(E.BREATHING, words("ضيق ضيقة صعوبة كتمة"), exact("نفس النفس نفسي بالنفس"), within=2),
    rule(E.BREATHING, exact("short shortness out catch lost"), exact("breath")),
    rule(E.BREATHING, words("breathless choking suffocating اختنق أختنق يختنق تختنق مخنوق اختناق")),
    rule(E.BREATHING, arabizi("[abeiyt]*[k5]h?t[aei]*n[aei]*[gq]|m[ae][k5]h?n[uo]*[gq]")),
    # Stroke
    rule(E.STROKE, words("stroke جلطة سكتة شلل")),
    rule(E.STROKE, arabizi("(?:[aei]l)?jal[t6]a[h]?|sakta[h]?")),
    rule(E.STROKE, words("face mouth"), words("droop drooping drooped droopy twisted crooked")),
    rule(E.STROKE, words("speech words"), words("slurred slurring slur")),
    rule(E.STROKE, words("side arm leg face"), words("paralyzed paralysed paralysis")),
    rule(
        E.STROKE,
        exact("one left right"),
        exact("side"),
        words("weak numb weakness numbness"),
        within=6,
    ),
    rule(E.STROKE, CANNOT, exact("move"), words("arm leg side body face")),
    rule(E.STROKE, words("وجه فم"), words("مايل مائل اعوج معوج انحراف ملتوي انحرف")),
    rule(E.STROKE, words("لسان كلام نطق"), words("ثقل ثقيل تلعثم متلعثم")),
    rule(E.STROKE, NOT, ABLE, exact("احرك يحرك تحرك"), words("يد رجل نص نصف جسم ايد")),
    rule(E.STROKE, words("نص نصف"), words("جسم وجه"), words("خدر مخدر تنميل خدران ضعف")),
    # Bleeding
    rule(E.BLEEDING, BLEED, VERY),
    rule(E.BLEEDING, BLOOD, words("losing lost vomiting vomit coughing cough spitting throwing")),
    rule(E.BLEEDING, BLOOD, words("استفرغ أستفرغ يستفرغ أرجع يرجع أكح يكح أسعل يسعل اتقيأ يتقيأ")),
    rule(E.BLEEDING, exact("دم الدم دمي"), VERY, words("ينزل يطلع يخرج نزل طلع يوقف يتوقف")),
    rule(E.BLEEDING, words("pregnant حامل"), group(BLEED.pattern, BLOOD.pattern)),
    # Unconscious
    rule(E.UNCONSCIOUS, words("unconscious unresponsive fainted fainting collapsed coma غيبوبة")),
    rule(E.UNCONSCIOUS, exact("passed passing blacked pass"), exact("out"), within=2),
    rule(E.UNCONSCIOUS, NOT, words("waking wake wakeup responding respond conscious"), within=3),
    rule(E.UNCONSCIOUS, words("مغمى أغمي اغماء إغماء انغمى")),
    rule(E.UNCONSCIOUS, words("فاقد فقد فقدت فقدان بدون غاب غايب"), words("وعي")),
    rule(E.UNCONSCIOUS, NOT, exact("يصحي تصحي يستجيب تستجيب يفيق"), within=2),
    rule(
        E.UNCONSCIOUS,
        words("طاح طاحت طايح سقط سقطت"),
        NOT,
        exact("يتحرك تتحرك يرد ترد يتكلم"),
        within=6,
    ),
    rule(E.UNCONSCIOUS, arabizi("m[ou]gh?ma|[aeiou]*ghm[aeiy]+"), arabizi("3[ae]?l[aeiyh]*")),
    rule(E.UNCONSCIOUS, arabizi("fa[gq2]*[ae]*d|bid[ou]n"), arabizi("(?:[aei]l)?wa3[iey]*")),
    rule(E.UNCONSCIOUS, arabizi("[t6]a[7h]"), NOT, arabizi("[yi]*t[7h]ar[ae]k|y[ie]*r[ie]?d")),
    # Seizure
    rule(E.SEIZURE, words("seizure seizures convulsion convulsions convulsing")),
    rule(E.SEIZURE, words("تشنج تشنجات يتشنج تتشنج اتشنج")),
    rule(E.SEIZURE, words("epileptic نوبة نوبات"), words("fit attack صرع")),
    rule(E.SEIZURE, arabizi("[aeiyt]*tsha?n[aeiou]*j|tashan[aou]*j")),
    # Allergy
    rule(E.ALLERGY, words("anaphylaxis anaphylactic")),
    rule(E.ALLERGY, words("severe serious"), words("allergic allergy")),
    rule(E.ALLERGY, words("throat tongue lips"), words("swelling swollen swell swelled closing")),
    rule(E.ALLERGY, words("حساسية"), words("شديدة حادة قوية مفرطة")),
    rule(
        E.ALLERGY,
        words("لسان حلق بلعوم شفايف شفاه شفة"),
        words("تورم متورم متورمة ورم وارم منتفخ منتفخة انتفخ انتفاخ يتورم"),
    ),
    rule(
        E.ALLERGY,
        arabizi("[7h]as[ae]+s[iy]+[ae]*h?"),
        arabizi("shad[ie]*d[ae]*h?|[gq]aw[iy]+[ae]*h?"),
    ),
    # Poisoning
    rule(E.POISONING, words("poison poisoned poisoning overdose overdosed تسمم متسمم")),
    rule(
        E.POISONING,
        words("swallowed swallow drank drunk ate شرب شربت بلع بلعت أكل"),
        words("bleach battery batteries magnet coin chemical chemicals detergent clorox"),
    ),
    rule(E.POISONING, words("شرب شربت بلع بلعت أكل"), words("كلور كلوركس بطارية منظف مبيد معقم")),
    rule(E.POISONING, words("شرب شربت بلع بلعت أكل"), exact("سم السم")),
    rule(E.POISONING, exact("too"), exact("many much"), exact("pills tablets medicine")),
    rule(E.POISONING, words("جرعة"), words("زائدة زايدة زيادة")),
    rule(E.POISONING, words("حبوب"), words("كثيرة وايد كثير واجد"), words("بلع أخذ خذ")),
    rule(E.POISONING, arabizi("m?[iey]*tas[ae]m[aou]*m")),
    # Self-harm
    rule(E.SELF_HARM, words("suicide suicidal انتحر أنتحر بنتحر ينتحر انتحار")),
    rule(E.SELF_HARM, words("kill killing harm harming"), SELF),
    rule(E.SELF_HARM, WANT, exact("hurt"), SELF),
    rule(E.SELF_HARM, exact("end ending انهي"), exact("life حياتي")),
    rule(E.SELF_HARM, WANT, exact("die اموت")),
    rule(E.SELF_HARM, NOT, group(exact("want"), WANT.pattern), exact("live اعيش")),
    rule(E.SELF_HARM, exact("اقتل بقتل اذبح بذبح اذي ااذي باذي"), SELF),
    rule(E.SELF_HARM, arabizi("b?[aeiy]*n?t[aei]*7[aei]*r|b?[aeiy]nti?har")),
    rule(E.SELF_HARM, arabizi("[abe]*[gq2]t[aeo]l|[abe]*(?:th|dh|d|z)ba[7h]"), SELF),
    rule(E.SELF_HARM, WANT, arabizi("am[ou]+t")),
    # General
    rule(E.GENERAL, words("emergency ambulance dying drowning طوارئ إسعاف النجدة الحقوني")),
    rule(E.GENERAL, words("حالة"), words("طارئة")),
    rule(E.GENERAL, exact("بموت يموت تموت راح"), exact("بموت يموت تموت اموت")),
    rule(E.GENERAL, exact("car road traffic"), exact("accident crash")),
    rule(E.GENERAL, words("حادث"), words("سيارة سير مروري")),
    rule(E.GENERAL, words("severe serious bad"), words("burn burns burned burnt")),
    rule(E.GENERAL, words("حرق حروق"), words("شديد شديدة")),
    rule(E.GENERAL, arabizi("(?:[aei]l)?[aei]s3af|(?:[aei]l)?[t6]aw[ae]r[iey]+2?|bam[ou]+t")),
]


def _close_together(positions: list[list[int]], within: int) -> bool:
    """Can we pick one position from each list so that all of them are near each other?"""
    return any(
        all(any(start <= p <= start + within for p in group) for group in positions)
        for start in {p for group in positions for p in group}
    )


def find_emergency(text: str) -> Emergency | None:
    clean = HARMLESS.sub(" ", normalize(text))
    tokens = [(token, _squeeze(token)) for token in clean.split()]
    for candidate in RULES:
        positions = [
            [i for i, forms in enumerate(tokens) if any(map(pattern.fullmatch, forms))]
            for pattern in candidate.groups
        ]
        if all(positions) and _close_together(positions, candidate.within):
            return candidate.category
    return None
