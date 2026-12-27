"""Checks on what the model wrote. Nothing here trusts the model.

A draft may state a figure only if it is on the course sheet, or in the student's
own message. An offer (a discount, a waiver) must be on the sheet: a student who
writes "give me 50% off" has not made it true.
"""
import re
import unicodedata

_MONTHS = {}
for _number, _names in enumerate((
        "january jan जनवरी जानेवारी", "february feb फरवरी फ़रवरी फेब्रुवारी", "march mar मार्च",
        "april apr अप्रैल एप्रिल", "may मई मे", "june jun जून", "july jul जुलाई जुलै",
        "august aug अगस्त ऑगस्ट", "september sept sep सितंबर सितम्बर सप्टेंबर",
        "october oct अक्टूबर ऑक्टोबर", "november nov नवंबर नवम्बर नोव्हेंबर",
        "december dec दिसंबर दिसम्बर डिसेंबर"), 1):
    _MONTHS |= dict.fromkeys(_names.split(), _number)
_MONTH = "(?:" + "|".join(sorted(map(re.escape, _MONTHS), key=len, reverse=True)) + r")(?![\w\u0900-\u097f])"
_UNITS = {"lakh": 100_000, "lakhs": 100_000, "lac": 100_000, "lacs": 100_000, "लाख": 100_000,
          "crore": 10_000_000, "करोड़": 10_000_000, "कोटी": 10_000_000, "thousand": 1000,
          "hazar": 1000, "hazaar": 1000, "हजार": 1000, "हज़ार": 1000, "k": 1000}
_UNIT = "(?:" + "|".join(sorted(map(re.escape, _UNITS), key=len, reverse=True)) + r")(?![\w\u0900-\u097f])"
_PERCENT = r"(?:%|per ?cent(?!age)|pratishat|प्रतिशत|फीसदी|फ़ीसदी|टक्के)"
_NUMBER = r"\d[\d,]*(?:\.\d+)?"
_PATTERN = re.compile(
    rf"(?P<date>\d{{1,2}}\s?[/.-]\s?\d{{1,2}}\s?[/.-]\s?\d{{2,4}}|\d{{4}}-\d{{1,2}}-\d{{1,2}})"
    rf"|(?P<day>\d{{1,2}})(?:st|nd|rd|th)?\s?(?:of\s)?(?P<month>{_MONTH})"
    rf"|(?P<month2>\b{_MONTH})\s(?P<day2>\d{{1,2}})(?:st|nd|rd|th)?(?!\d)"
    rf"|(?P<percent>{_NUMBER})\s?{_PERCENT}"
    rf"|(?P<money>{_NUMBER})\s?(?P<unit>{_UNIT})"
    rf"|(?P<number>{_NUMBER})", re.I)
# "fifty percent", "two lakh": a figure in words cannot be checked, so it is not allowed.
_WORDED = re.compile(rf"(?:^|[^\d\s.,])\s*(?:{_PERCENT}|\b{_UNIT})", re.I)
OFFER = re.compile(
    r"\b(?:discounts?|waive[ds]?|waivers?|concessions?|scholarships?|(?<!feel )free|half|\d+%? ?off|flat off"
    r"|cashback|guarantee[ds]?|guaranteed|chh?oot|chh?ut|maaf|aadh[ai])\b"
    r"|छूट|माफ|माफी|मुफ्त|मुफ़्त|मोफत|सवलत|आधी|आधा|अर्धी|छात्रवृत्ति|शिष्यवृत्ती|गारंटी", re.I)
# Promises that are never fine unless the sheet says the same words.
_PROMISE = re.compile(
    r"\b(?:guarantee[ds]?|(?:full|complete|total|100%) (?:fee )?(?:waiver|scholarship|discount)"
    r"|(?:free|confirmed) (?:admission|seat|hostel)|no (?:admission |tuition )?fees?"
    r"|(?:seat|admission) is confirmed|waive[ds]?)\b|गारंटी|फीस माफ|मुफ्त", re.I)
# "You get 25%": the rule may be stated, but only a person decides who it applies to.
_GRANT = re.compile(
    r"\byou(?:'re| are| get| have| qualify| can (?:get|have|avail)| (?:wi|')ll (?:get|have|receive)| would get)\b"
    r"|\baapke paas\b|\baapko\b.*\bmil|आपके पास|आपको.*मिल|(?:तुम्हाला|आपल्याला).*मिळ", re.I | re.S)
_LINK = re.compile(r"https?:|www\.|\b[\w-]+\.(?:com|in|org|net|edu|co|io)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?।\n])\s+")


def plain(text: str) -> str:
    """Devanagari digits become ordinary ones; look-alike characters are joined."""
    text = unicodedata.normalize("NFKC", text)
    return "".join(str(unicodedata.digit(c)) if c.isdigit() else c for c in text)


def figures(text: str) -> set[tuple]:
    """Every figure as (kind, value): ₹2.15 lakh and 2,15,000 are the same."""
    found = set()
    for m in _PATTERN.finditer(plain(text)):
        if m["date"]:
            parts = [int(p) for p in re.split(r"\s?[/.-]\s?", m["date"])]
            day, month = (parts[2], parts[1]) if parts[0] > 31 else parts[:2]
            found.add(("date", day, month))
        elif m["day"] or m["day2"]:
            found.add(("date", int(m["day"] or m["day2"]),
                       _MONTHS[(m["month"] or m["month2"]).lower()]))
        else:
            raw = (m["percent"] or m["money"] or m["number"]).replace(",", "")
            value = float(raw)
            if m["money"]:
                value *= _UNITS[m["unit"].lower()]
            found.add(("percent" if m["percent"] else "number", round(value, 2)))
    return found


def unsupported(text: str, source: str) -> bool:
    """A summary may repeat only the figures that somebody wrote."""
    return any(not _small(f) for f in figures(text) - figures(source))


def _small(figure) -> bool:
    """Counts such as "2 documents" or "after 4" are not facts about fees."""
    return figure[0] == "number" and figure[1] <= 12


def problem(draft: str, facts: str, student: str) -> str | None:
    """Why this draft may not be shown, or None."""
    text = plain(draft)
    if _WORDED.search(text):
        return "figure_in_words"
    # B.Com looks like a web address, so names that are on the sheet are allowed.
    if any(m.group().lower() not in facts.lower() for m in _LINK.finditer(text)):
        return "link"
    if any(m.group().lower() not in facts.lower() for m in _PROMISE.finditer(text)):
        return "offer_not_on_sheet"
    on_sheet, said = figures(facts), figures(student)
    for sentence in _SENTENCE.split(text):
        offer = OFFER.search(sentence)
        if offer and not OFFER.search(facts):
            return "offer_not_on_sheet"
        if offer and _GRANT.search(sentence):
            return "offer_to_student"
        allowed = on_sheet if offer else on_sheet | said
        for figure in figures(sentence):
            # The bare year of a date on the sheet is fine: "31 January 2027".
            year = figure[0] == "number" and str(int(figure[1])) in re.findall(r"\d{4}", plain(facts))
            if figure not in allowed and not year and (offer or not _small(figure)):
                return "figure_not_on_sheet"
    return None
