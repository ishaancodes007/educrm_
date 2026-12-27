"""Page codes, unusual viewing, days students asked for, and the break-in test."""
import re
from datetime import date

import pytest

from app import break_in, promise, trace

from .test_channels import contact, simulate

SUNDAY = date(2026, 12, 27)


def code_on(page):
    return re.search(r"<dt>Page code</dt><dd>([^<]+)</dd>", page).group(1)


def trace_page(client, code):
    return client.post("/devices/trace", data={"code": code})


def test_a_photo_leads_back_to_the_viewer(login, db):
    code = code_on(login("counsellor2").get("/leads/2").text)
    for typed in (code, code.lower().replace("-", " ")):
        page = trace_page(login("manager"), typed).text
        assert "<strong>Rohan Deshpande</strong> on test-laptop" in page
        assert 'href="/leads/2"' in page and "Signed in as counsellor2" in page
    assert db.events("leak.traced")[-1].lead_id == 2


def test_lists_are_traceable_too(login):
    client = login("lead1")
    for page in (client.get("/leads").text, client.get("/pipeline").text,
                 client.post("/find", data={"name": "an"}).text):
        code = re.search(r"[2-9A-Z]{3,}-[2-9A-Z]{4}(?=</text>)", page).group(0)
        assert "a list of " in trace_page(login("manager"), code).text


def test_made_up_codes_are_refused(login, app):
    client = login("manager")
    good = trace.code("test-audit-key", 1)
    wrong = good[:-1] + ("2" if good[-1] != "2" else "3")
    # Event 1 is a login, not a page view, so even its true code shows nothing.
    for typed in ("", "-", "hello", wrong, good, trace.code("other-key", 1), "9" * 40, "ZZZ-ZZZZ"):
        assert trace_page(client, typed).status_code == 404


def test_codes_are_unique():
    codes = {trace.code("k", n) for n in range(1, 40_000, 7)}
    assert len(codes) == len(range(1, 40_000, 7))


def test_only_the_manager_traces(login, db):
    client = login("counsellor1")
    code = code_on(client.get("/leads/1").text)
    assert trace_page(client, code).status_code == trace_page(login("lead1"), code).status_code == 403
    assert db.events("leak.traced") == []


# ---- unusual viewing ----

def open_many(client, count, owner=1):
    for n in range(count):
        assert client.get(f"/leads/{owner + 6 * n}").status_code == 200


def test_looking_without_working_stands_out(login, later):
    open_many(login("counsellor1"), 14)
    manager = login("manager")
    assert "Opened 14 students and worked on none of them." in manager.get("/devices").text
    assert "1 person" in manager.get("/home").text
    later(hours=25)
    assert "Nobody stands out." in login("manager").get("/devices").text


def test_ordinary_work_does_not(login):
    client = login("counsellor1")
    open_many(client, 14)
    for n in range(4):
        contact(client, 1 + 6 * n, "call")
    open_many(login("counsellor2"), 8, owner=2)
    assert "Nobody stands out." in login("manager").get("/devices").text


def test_hitting_the_limit_stands_out(login):
    client = login("counsellor1")
    open_many(client, 30)
    assert client.get("/leads/181").status_code == 429
    assert "Hit the hourly limit once." in login("manager").get("/devices").text


# ---- the day a student asked for ----

@pytest.mark.parametrize("text,expected", [
    ("Can you call me on Saturday?", date(2027, 1, 2)),
    ("I am free on Sunday", date(2027, 1, 3)),
    ("please ring tomorrow after 4", date(2026, 12, 28)),
    ("call day after tomorrow", date(2026, 12, 29)),
    ("I will visit on 5 January with my father", date(2027, 1, 5)),
    ("I can pay on 31/12", date(2026, 12, 31)),
    ("can I come next week", date(2027, 1, 3)),
    ("Don't call me on Saturday", None),
    ("Is the office open on Saturday?", None),
    ("My exam was on Monday", None),
    ("call me on 31/02", None),
    ("I will apply on 5/11/2026", None),
    ("", None),
])
def test_reading_a_day(text, expected):
    assert promise.read(text, SUNDAY) == expected


def test_suggested_day_can_be_planned(login):
    client = login("counsellor1")
    simulate(login("lead1"), "whatsapp", 1, text="Please call me tomorrow, my number is 98765 43210")
    page = client.get("/leads/1").text
    day = re.search(r'name="next_on" value="([\d-]+)"', page).group(1)
    assert "Plan for " in page and "98765" not in page
    stage = re.search(r'name="stage" value="(\w+)"', page).group(1)
    client.post("/leads/1/stage", data={"stage": stage, "next_on": day})
    assert "Plan for " not in client.get("/leads/1").text


# ---- the break-in ----

def test_nothing_gets_out(capsys):
    assert break_in.main() == 0
    printed = capsys.readouterr().out
    assert "taken: 0 of 300" in printed and "FAILED" not in printed
    printed.encode("cp1252")  # an old Windows console can show it


def test_break_in_test_would_notice_a_leak(monkeypatch):
    from app import student_page
    monkeypatch.setattr(student_page, "mask_phone", lambda phone: phone)
    results, taken, _students = break_in.run()
    assert taken > 0 and not all(held for *_rest, held in results)
