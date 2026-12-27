"""What a person wrote in an email: no quoted history, signature or HTML."""
import re
from email.message import EmailMessage
from html.parser import HTMLParser

NO_TEXT = "(No text)"
ATTACHED = "[An attachment was sent. It was not opened.]"
_BLOCKS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "table"}
_VOID = {"br", "img", "hr", "meta", "link", "input", "col", "wbr", "area", "base", "source"}
# Everything from these lines on is earlier mail or a signature.
_CUT = [re.compile(p, re.I) for p in (
    r"-{2,}\s?(original message|forwarded message|reply above).*",
    r"_{8,}", r"--\s?", r"sent from (my|outlook|mail|yahoo).*", r"get outlook for .*",
    r"begin forwarded message:?",
    # "On Sun, 27 Dec 2026 at 4:10 pm, Admissions <...> wrote:", in some other languages too
    r"on\b.{5,300}\bwrote:", r".{5,300}\b(ने|नी) लिखा:?", r".{5,300}यांनी लिहिले:?",
    r".{0,300}<[^<>\s]+@[^<>\s]+>.{0,60}:",
    r"\*?from:\*? .{3,300}\*?(sent|date|to|subject):.*")]


class _Html(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skipping = [], []

    def handle_starttag(self, tag, attrs):
        if tag in _VOID:
            if tag == "br" and not self.skipping:
                self.out.append("\n")
            return
        marks = " ".join(value or "" for name, value in attrs if name in ("class", "id")).lower()
        if self.skipping or tag in ("script", "style", "head", "title", "blockquote") or re.search(
                r"gmail_quote|gmail_signature|yahoo_quoted|moz-cite|divrplyfwdmsg|appendonsend", marks):
            self.skipping.append(tag)
        elif tag in _BLOCKS:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.skipping:  # close it, and anything left open inside it
            while self.skipping.pop() != tag:
                pass
        elif tag in _BLOCKS and not self.skipping:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skipping:
            self.out.append(re.sub(r"\s+", " ", data))


def from_html(html: str) -> str:
    parser = _Html()
    parser.feed(html[:500_000])
    parser.close()
    return "".join(parser.out)


def newest(text: str, footer: str = "") -> str:
    """Only what was written this time. `footer` is a line that we add to every email."""
    lines = [line.replace("\xa0", " ").strip() for line in text[:200_000].splitlines()]
    kept = []
    for i, line in enumerate(lines):
        # A long "On ... wrote:" is often broken over two or three lines.
        joined = [line, *(" ".join(lines[i:i + n]) for n in (2, 3))]
        starts = line.lower().startswith(("on ", "from:", "*from:")) or "<" in line
        if any(p.fullmatch(j) for p in _CUT for j in (joined if starts else joined[:1])):
            break
        if footer and footer in line:
            break
        if not line.startswith(">"):
            kept.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def read(message: EmailMessage, footer: str = "") -> str:
    """The text to show, still to be scrubbed."""
    part = message.get_body(preferencelist=("plain", "html"))
    text = ""
    if part is not None:
        try:
            content = part.get_content()
        except (LookupError, UnicodeError):  # a character set we do not know
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        text = newest(from_html(content) if part.get_content_type() == "text/html" else content,
                      footer)
    subject = " ".join(str(message.get("Subject", "")).split())[:200]
    if subject and not re.match(r"(re|fwd?|aw|sv)\s*:", subject, re.I):
        text = f"{subject}\n{text}".strip()
    if has_attachment(message):
        text = f"{text}\n{ATTACHED}".strip()
    return text or NO_TEXT


def has_attachment(message: EmailMessage) -> bool:
    for part in message.walk():
        if part.is_multipart():
            continue
        shown_inside = part.get("Content-ID") and part.get_content_maintype() == "image"
        if part.get_content_disposition() == "attachment" or (part.get_filename() and not shown_inside):
            return True
    return False


def kind_of(message: EmailMessage) -> str:
    """person | automatic | bulk | bounce | delay"""
    sender = str(message.get("From", "")).lower()
    auto = str(message.get("Auto-Submitted", "no")).strip().lower()
    if message.get_content_type() == "multipart/report" or re.search(
            r"\b(mailer-daemon|postmaster)@", sender):
        report = "\n".join(str(p) for p in message.walk()
                           if p.get_content_type() == "message/delivery-status")
        return "delay" if re.search(r"^action:\s*(delayed|relayed|delivered)", report, re.I | re.M) \
            else "bounce"
    if message.get("List-Id") or message.get("List-Unsubscribe") or re.search(
            r"\b(no-?reply|do-?not-?reply|notifications?)\b[\w.+-]*@", sender) \
            or str(message.get("Precedence", "")).lower() in ("bulk", "list", "junk"):
        return "bulk"
    if not auto.startswith("no") or message.get("X-Autoreply") or message.get("X-Autorespond") \
            or str(message.get("Precedence", "")).lower() == "auto_reply":
        return "automatic"
    return "person"


def ids_in(text: str) -> list[str]:
    return re.findall(r"<[^<>\s]{3,250}>", text or "")
