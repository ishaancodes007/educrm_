"""Does a message ask us to stop contacting the student?

read() answers "stop" for a clear request, "unsure" when a person should look,
or None. A clear request is a whole clause that says so ("stop messaging me"),
not just a word: "I will stop by tomorrow" is not one.
"""
import re
import unicodedata

_CONTACT = r"(?:contact|call|message|msg|text|e ?mail|mail|whatsapp|sms|ping|disturb|bother|spam)"
_ING = (r"(?:sending|messaging|msging|texting|calling|contacting|e ?mailing|mailing|whatsapping"
        r"|spamming|pinging|disturbing|bothering)")
_THINGS = r"(?:messages?|msgs?|calls?|texts?|e ?mails?|mails?|sms|whatsapps?|updates|spam)"
_MORE = r"(?: again| anymore| any more| ever| ever again| now| right now| immediately| at once)?"
_LEAD_IN = (r"(?:(?:i (?:want|request|told|asked) you to|can you|could you|will you|would you"
            r"|you (?:should|must)|i said|just) )?")

# "stop" by itself. With more text around it, the rest is checked too.
_BARE = re.compile(r"(?:just )?stop(?: it| this| all| everything| that)?" + _MORE)
_CLEAR = [re.compile(p) for p in (
    rf"{_LEAD_IN}stop {_ING}(?: me| us)?(?: (?:any|more|any more|these|this|such|your|the))*"
    rf"(?: {_THINGS})?(?: to me)?{_MORE}",
    rf"{_LEAD_IN}stop (?:(?:the|these|this|all|your|such) )*{_THINGS}(?: to me)?{_MORE}",
    rf"{_LEAD_IN}(?:dont|never)(?: ever)? {_CONTACT}(?: me| us)?(?: again| anymore| any more| ever)*",
    rf"{_LEAD_IN}(?:dont|never)(?: ever)? send(?: me| us)?(?: (?:any|more|any more|these|such|your))*"
    rf" {_THINGS}(?: again| anymore| any more)?",
    rf"no more {_THINGS}",
    r"(?:(?:i want to|i would like to|i wish to|i wanna|let me|want to) )?"
    r"(?:unsubscribe(?: me)?|opt(?: me)? ?out)(?: (?:from|of) [\w ]{1,40})?",
    r"(?:remove|delete|take) (?:me|my (?:number|name|details|data|contact))(?: off| out)?"
    r"(?: (?:from )?[\w ]{1,40})?",
    r"leave me alone",
    rf"i (?:dont|no longer) want (?:to (?:receive|get) )?(?:(?:any|more|these|your|such|to) )*{_THINGS}"
    r"(?: from you)?(?: anymore| any more)?",
    r"i (?:dont|no longer) want to be (?:contacted|called|messaged|texted)(?: again| anymore)?",
    # Hinglish: "band karo", "message band kar do", "call mat karo", "msg nahi chahiye"
    rf"(?:(?:mujhe|mujhko|hume|ye|yeh|sab|aap|please|{_THINGS}|{_CONTACT}|karna|bhejna) )*"
    r"band+h? ?(?:karo|kro|kardo|krdo|kar do|kr do|kar dijiye|kijiye|kariye|karein|kare|kar)"
    r"(?: na)?",
    rf"(?:(?:mujhe|mujhko|hume|ye|yeh|aap) )*(?:{_THINGS}|{_CONTACT}) mat "
    r"(?:karo|kro|karna|krna|kijiye|kariye|karein|bhejo|bhejna|bhejiye)",
    rf"(?:mat|na) (?:bhejo|bhejna) (?:{_THINGS})",
    rf"(?:(?:mujhe|ye|yeh|aapke|aur|ab|koi) )*{_THINGS} (?:nahi|nahin|nhi) chahiye",
    # Hindi and Marathi script
    r"(?:(?:मुझे|ये|यह|सब|कृपया|मैसेज|मेसेज|कॉल|फोन|संदेश|करना|भेजना) )*"
    r"(?:बंद|बन्द) (?:करो|करें|कीजिए|कर दो|कर दीजिए|करा)",
    r"(?:(?:मुझे|मला|कृपया) )*(?:मैसेज|मेसेज|कॉल|फोन|संदेश) (?:मत|नका) (?:करो|करना|कीजिए|भेजो|करू|पाठवू)",
)]
# Not clear enough to act on, but a person should read it.
_HINTS = re.compile(
    rf"\bstop\b.*\b(?:{_ING}|{_CONTACT}|{_THINGS}|send)\b"
    rf"|\b(?:dont|never|no more)\b(?: \w+){{0,3}} (?:{_CONTACT}|{_THINGS})\b"
    r"|\bunsubscribe|\bopt(?:ed)? ?out\b|\b(?:remove|delete) (?:me|my (?:number|name|details|data))\b"
    r"|\bleave me\b|\bnot interested\b|\bharass|\bspam"
    rf"|\b(?:{_CONTACT}|{_THINGS}) (?:mat|band|nahi|nahin|nhi)\b|\bband+h? ?(?:karo|kro|kar do|kardo)\b"
    r"|(?:बंद|बन्द) (?:कर|की)|(?:मैसेज|मेसेज|कॉल|फोन|संदेश) (?:मत|नका)")
# Elsewhere in the message, these suggest "not now" or "another way", not "never".
_STILL_TALKING = re.compile(
    rf"\?|\b(?:instead|later|after|before|until|till|tomorrow|today|tonight|only|unless|except"
    rf"|question|morning|evening|afternoon|night|class|exam|meeting|abhi|baad|kal|start"
    rf"|{_CONTACT} me|send me|send the|tell me|want to|i need|can you|could you)\b")
_POLITE = re.compile(r"\b(?:please|pls|plz|plzz|kindly|sir|maam|madam|mam|hi|hello|hey|ok|okay"
                     r"|thanks|thank you|bhai|ji|yaar|bro|guys|team|kripya)\b")
_SPLIT = re.compile(r"([.!?,;:\n()]+|\b(?:and|but|because|coz|cuz|since)\b"
                    r"|(?<=\bme) (?=(?:i|im|we|my)\b))")


def _tidy(clause: str) -> str:
    # Letters, digits, spaces and combining marks (Hindi vowel signs).
    kept = "".join(c if c.isalnum() or unicodedata.category(c)[0] == "M" else " " for c in clause)
    return " ".join(_POLITE.sub(" ", " ".join(kept.split())).split())


def read(text: str | None) -> str | None:
    text = unicodedata.normalize("NFKC", (text or "")[:500]).lower()
    text = re.sub(r"\bdo not\b|\bdo n[o']t\b", "dont", re.sub(r"['’`]", "", text))
    parts = _SPLIT.split(text)
    clauses = [(_tidy(part), part + (parts[i + 1] if i + 1 < len(parts) else ""))
               for i, part in enumerate(parts) if i % 2 == 0]
    clauses = [(tidy, raw) for tidy, raw in clauses if tidy]
    for i, (clause, _raw) in enumerate(clauses):
        bare = i == 0 and _BARE.fullmatch(clause)
        if bare or any(p.fullmatch(clause) for p in _CLEAR):
            rest = " ".join(raw for j, (_c, raw) in enumerate(clauses) if j != i)
            return "unsure" if _STILL_TALKING.search(rest) else "stop"
    return "unsure" if _HINTS.search(" ".join(c for c, _raw in clauses)) else None
