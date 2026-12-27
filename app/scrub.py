"""Remove phone numbers and emails from free text.

It leans towards removing too much. An unbroken run of 8 or more digits goes,
and so do 10 or more however they are spaced, unless they are dates or amounts.
"""
import re
import unicodedata
from datetime import date

MAX_TEXT = 2000
_DIGIT = (r"(?:\d|\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine"
          r"|double|triple)\b)")
# 8+ digits (or digit words) with up to 5 non-letters between neighbours: a
# possible number, which _is_phone() then judges.
_PHONE = re.compile(rf"[+(]*{_DIGIT}(?:[\W_]{{0,5}}{_DIGIT}){{7,}}", re.IGNORECASE)
_COUNT = {"triple": 2}  # "triple nine" is three digits
_DATE = re.compile(r"(?<!\d)(?:(\d{1,2})\s?([/.-])\s?(\d{1,2})\s?\2\s?(\d{4})"
                   r"|(\d{4})-(\d{1,2})-(\d{1,2}))(?!\d)")
# 45,000 or 1,50,000 or 1,500,000, at most 8 digits: ten would be a phone number.
_AMOUNT = re.compile(r"(?<![\d,.])\d{1,3}(?:,\d{2,3}){0,2},\d{3}(?:\.[05]0)?(?![\d]|,\d)")
_DOT = r"\s{0,3}(?:\.|[(\[]\s?dot\s?[)\]]|\bdot\b)\s{0,3}"
_EMAILS = [
    # name@host, including UPI-style handles with no dot
    re.compile(r"[\w.+-]{1,64}@[\w-]{1,64}(?:\.[\w-]{1,64}){0,5}"),
    # name @ host . com, name (at) host (dot) com
    re.compile(rf"[\w.+-]{{1,64}}\s{{0,3}}(?:@|[(\[]\s?at\s?[)\]])\s{{0,3}}[\w-]{{1,64}}"
               rf"(?:{_DOT}[\w-]{{1,64}}){{1,5}}", re.IGNORECASE),
    # name at host dot com, name at host.com
    re.compile(rf"[\w.+-]{{1,64}}\s{{1,3}}at\s{{1,3}}[\w-]{{1,64}}(?:{_DOT}[\w-]{{1,64}}){{0,3}}"
               rf"{_DOT}(?:com|in|org|net|edu|co|io)\b", re.IGNORECASE),
]
# Invisible characters that could split an address without showing.
_INVISIBLE = dict.fromkeys([0x00AD, 0x200B, 0x200E, 0x200F, 0x2060, 0xFEFF])


def _is_date(match: re.Match) -> bool:
    day, _sep, month, year, year2, month2, day2 = match.groups()
    try:
        return 1950 <= date(int(year or year2), int(month or month2), int(day or day2)).year < 2100
    except ValueError:
        return False


def _is_amount(match: re.Match) -> bool:
    # Next to other digits, 98,765 43,210 is a phone number in disguise. Fees are
    # round, so only amounts ending in 00 or 50 are believed there.
    rupees = match.group().partition(".")[0]
    return len(re.sub(r"\D", "", rupees)) <= 8 and rupees[-2:] in ("00", "50")


def _is_phone(found: str) -> bool:
    if re.search(r"\d{8}", found):
        return True
    rest = _DATE.sub(lambda m: " " if _is_date(m) else m.group(), found)
    rest = _AMOUNT.sub(lambda m: " " if _is_amount(m) else m.group(), rest)
    digits = re.findall(_DIGIT, rest, re.IGNORECASE)
    return sum(_COUNT.get(d.lower(), 1) for d in digits) >= 10


def scrub(text: str | None, limit: int = MAX_TEXT) -> str:
    text = unicodedata.normalize("NFKC", (text or "")[:limit * 2]).translate(_INVISIBLE)
    found = [(m.start(), m.end(), "[phone removed]") for m in _PHONE.finditer(text)
             if _is_phone(m.group())]
    for pattern in _EMAILS:
        found += [(m.start(), m.end(), "[email removed]") for m in pattern.finditer(text)]
    # Join overlapping finds, so no half of a number or address survives.
    out, position, spans = [], 0, []
    for start, end, label in sorted(found):
        if spans and start < spans[-1][1]:
            spans[-1][1] = max(spans[-1][1], end)
        else:
            spans.append([start, end, label])
    for start, end, label in spans:
        out += [text[position:start], label]
        position = end
    return ("".join(out) + text[position:]).strip()[:limit]
