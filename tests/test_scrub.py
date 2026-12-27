"""Phone numbers and emails are removed from free text."""
import time

import pytest

from app.scrub import scrub


@pytest.mark.parametrize("text", [
    "9876543210", "98765 43210", "+91-98765-43210", "(+91) 98765.43210", "9 8 7 6 5 4 3 2 1 0",
    "9-8-7-6-5-4-3-2-1-0", "98765 / 43210", "98765...43210", "9876\n543210", "9_8_7_6_5_4_3_2_1_0",
    "९८७६५४३२१०", "９８７６５４３２１０", "98\u200b765\u200b43210", "022 2345 6789",
    "nine eight seven six five four three two one zero", "wa.me/919876543210",
])
def test_phone_numbers_go(text):
    assert scrub(f"call {text} now").replace("wa.me/", "") == "call [phone removed] now"


@pytest.mark.parametrize("text", [
    "priya@example.com", "priya.s+x@mail.example.co.in", "priya @ example . com",
    "priya (at) example (dot) com", "priya[at]example[dot]com", "priya at example dot com",
    "priya at example.com", "priya@okbank", "priya@\u200bexample.com",
])
def test_emails_go(text):
    out = scrub(f"write: {text} please")
    assert out == "write: [email removed] please"


def test_no_half_is_left_when_number_and_email_overlap():
    for text in ("98765 43210@example.com", "ravi9876543210@example.com"):
        out = scrub(text)
        assert not any(c.isdigit() for c in out)
        assert "ravi" not in out and "example" not in out


@pytest.mark.parametrize("text", [
    "The fee is 1,50,000 rupees for 2026.", "Meet at 10:30 on 26 Dec", "I scored 92.5% in class 12",
    "Look at the college. Come soon.", "One or two questions", "", "मुझे फीस बताइए",
])
def test_ordinary_text_is_kept(text):
    assert scrub(text) == text


@pytest.mark.parametrize("text", [
    "My marks are 92, 88, 95, 90", "Fees 45,000 / 52,000", "26/12/2026",  # the review's examples
    "Between 01/12/2026 - 05/12/2026", "On 26-12-2026, 10:30", "2026-12-26 / 2026-12-31",
    "Rs 1,25,750 / 85,250", "1,50,000 + 12,500.00", "Rank 12 34 567 89",
])
def test_dates_amounts_and_short_numbers_are_kept(text):
    assert scrub(text) == text


@pytest.mark.parametrize("text", [
    "98,765 43,210", "98,76,543 210", "9,876,543,210", "9,87,65,43,210", "987,654,3210",  # not amounts
    "98/76/543210", "99/99/2026 12", "26122026", "98765 26/12/2026 43210",  # not only dates
    "45,000 / 98765 43210", "98.76.54.32.10",
    "92, 88, 95, 90, 85",  # five two-digit marks look like a mobile number
    "triple nine eight seven six five four three two",
])
def test_disguised_numbers_go(text):
    assert scrub(f"see {text} ok") == "see [phone removed] ok"


def test_hostile_text_is_handled_quickly():
    start = time.monotonic()
    for text in ("a" * 4000, "1 " * 2000, "a.at " * 800, "one" * 1300, "(" * 4000, "a @ " * 1000):
        scrub(text)
    assert time.monotonic() - start < 2
