"""The cost sheet and the calculator use the same formulas, and the formulas are right."""
import csv
from dataclasses import replace

import pytest

from app import costs


def sheet():
    with open(costs.FILE, encoding="utf-8-sig", newline="") as file:
        return list(csv.reader(file))


def test_the_file_is_what_the_formulas_say():
    assert sheet() == [[str(cell) for cell in row] for row in costs.table()]


def test_the_file_adds_up_when_worked_out_again_from_its_own_numbers():
    rows = sheet()[1:]
    amounts = {row[0]: row[6] for row in rows}
    before = 0
    for row in rows:
        if row[4] not in ("", "unknown"):
            rate = 92.3659 if row[5] == "USD" else 1
            assert float(row[6]) == pytest.approx(float(row[2]) * float(row[4]) * rate, abs=0.01)
            before += float(row[6])
    total = float(amounts["TOTAL PER SEAT PER MONTH, WITH GST"])
    assert total == pytest.approx(before * 1.18, abs=0.02)
    assert total == pytest.approx(float(amounts["SOFTWARE AND HOSTING, WITH GST"])
                                  + float(amounts["CALLS AND MESSAGES, WITH GST"]), abs=0.001)


def test_the_page_opens_with_the_total_of_the_sheet(login):
    total = float({r[0]: r[6] for r in sheet()}["TOTAL PER SEAT PER MONTH, WITH GST"])
    assert f"₹{total:,.0f} for each counsellor" in login("manager").get("/costs").text


def test_the_page_follows_the_numbers_given(login):
    page = login("manager").get("/costs?seats=20&calls=10&minutes=3&ai=0").text
    usage = replace(costs.Usage(), seats=20, calls=10, minutes=3, ai=0)
    assert f"₹{costs.totals(usage)['total']:,.0f} for each counsellor" in page
    assert costs.lines(usage)[0][7] == pytest.approx(10 * 3 * 22 * 0.38)


@pytest.mark.parametrize("bad", ["seats=0", "seats=-1", "calls=abc", "calls=99999999", "minutes=1e9", "ai=2",
                                 "sms=<script>x"])
def test_odd_numbers_are_refused(login, bad):
    response = login("manager").get(f"/costs?{bad}")
    assert response.status_code == 422 and "outside its limits" in response.text
    assert "<script>x" not in response.text


def test_only_the_manager(login, db):
    assert login("counsellor1").get("/costs").status_code == 403
    assert db.events("costs.refused")
