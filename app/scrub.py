"""Remove phone numbers and emails from free text.

It leans towards removing too much: any run of 8 or more digits goes, however
it is spaced or punctuated, so a full numeric date goes too.
"""
import re
import unicodedata

MAX_TEXT = 2000
_DIGIT = (r"(?:\d|\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine"
          r"|double|triple)\b)")
# 8+ digits (or digit words) with up to 5 non-letters between neighbours.
_PHONE = re.compile(rf"[+(]*{_DIGIT}(?:[\W_]{{0,5}}{_DIGIT}){{7,}}", re.IGNORECASE)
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


def scrub(text: str | None, limit: int = MAX_TEXT) -> str:
    text = unicodedata.normalize("NFKC", (text or "")[:limit * 2]).translate(_INVISIBLE)
    found = [(m.start(), m.end(), "[phone removed]") for m in _PHONE.finditer(text)]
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
