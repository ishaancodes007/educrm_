"""What a counsellor's seat costs a month. COSTS.csv and the manager's calculator both
come from here: python -m app.costs writes the file.

A cost is quantity x unit price. Prices were read on CHECKED; usage is our estimate.
"""
import csv
from dataclasses import dataclass, fields

from fastapi import Depends, FastAPI, Request
from sqlalchemy.orm import Session

from .config import ROOT
from .models import User

CHECKED = "2026-12-27"
RUPEES = 92.3659  # per US dollar, RBI reference rate of 18 Dec 2026
GST = 0.18
DAYS, HOURS = 22, 730  # working days and server hours in a month
FILE = ROOT / "COSTS.csv"
PLIVO = "https://www.plivo.com/voice/pricing/in/"
AWS = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{}/current/ap-south-1/index.json"
SEARCH, DIRECT = "vendor page, read through a search result", "vendor price list, read directly"
RESELLER = "reseller's page; Meta's own INR rate card could not be opened"


@dataclass(frozen=True)
class Usage:
    """For one counsellor, except the seats, which share the server."""
    seats: int = 10
    calls: int = 40       # answered calls a day
    minutes: int = 2      # a call
    whatsapp: int = 600   # a month, replies and utility templates
    marketing: int = 100
    sms: int = 100
    emails: int = 200
    video: int = 10       # video calls a month, 15 minutes, 2 people
    ai: int = 1           # 1: the server is large enough for the AI model


LIMITS = {"seats": (1, 500), "calls": (0, 300), "minutes": (0, 60), "whatsapp": (0, 20000),
          "marketing": (0, 20000), "sms": (0, 20000), "emails": (0, 20000), "video": (0, 500), "ai": (0, 1)}
LABELS = {"seats": "Counsellors", "calls": "Answered calls a day", "minutes": "Minutes a call",
          "whatsapp": "WhatsApp replies a month", "marketing": "WhatsApp marketing messages a month",
          "sms": "SMS a month", "emails": "Emails a month", "video": "Video calls a month"}


def lines(u: Usage) -> list[tuple]:
    """(group, item, usage, quantity, unit, price, currency, rupees, source, how it was read)"""
    talk = u.calls * u.minutes * DAYS
    server, size = (0.1129, "16 GB, 4 cores, for the AI model") if u.ai else (0.01612, "2 GB")
    every = f"shared by {u.seats} seats"
    rows = [
        ("talk", "Call, student's leg", f"{u.calls} answered calls a day x {u.minutes} min x {DAYS} days",
         talk, "minute", 0.38, "INR", PLIVO, SEARCH),
        ("talk", "Call, counsellor's browser leg", "same minutes", talk, "minute", 0.25, "INR", PLIVO, SEARCH),
        ("talk", "WhatsApp replies and utility templates",
         f"{u.whatsapp} messages; Meta's free 1000 a month ignored", u.whatsapp, "message", 0.115, "INR",
         "https://myoperator.com/blog/whatsapp-business-api-pricing-india-2026", RESELLER),
        ("talk", "WhatsApp marketing templates", f"{u.marketing} messages", u.marketing, "message", 0.8631,
         "INR", "https://m.aisensy.com/blog/whatsapp-api-new-pricing/", RESELLER),
        ("talk", "SMS", f"{u.sms} messages of one part; pack of 5000", u.sms, "message", 0.25, "INR",
         "https://msg91.com/in/pricing/sms", SEARCH),
        ("talk", "Email", f"{u.emails} emails, thank-you and follow-up messages included", u.emails, "email",
         0.0001, "USD", AWS.format("AmazonSES"), DIRECT),
        ("talk", "Video", f"{u.video} calls x 15 min x 2 people; free minutes ignored", u.video * 30,
         "participant-minute", 0.004, "USD", "https://www.100ms.live/pricing", SEARCH),
        ("run", f"Server, {size}, Mumbai", f"{HOURS} hours {every}", HOURS / u.seats, "hour", server, "USD",
         AWS.format("AmazonLightsail"), DIRECT),
        ("run", "Server backups", f"40 GB of snapshots {every}", 40 / u.seats, "GB-month", 0.05, "USD",
         AWS.format("AmazonLightsail"), DIRECT),
        ("run", "EduCRM, the AI model and open-source parts", "no licence fee", 1, "seat", 0, "INR",
         "requirements.txt", "licences"),
    ]
    return [(*row[:7], round(row[3] * row[5] * (RUPEES if row[6] == "USD" else 1), 2), *row[7:])
            for row in rows]


def totals(u: Usage) -> dict:
    """Rupees per seat per month. Both subtotals have GST in them and add up to the total."""
    before = {g: sum(row[7] for row in lines(u) if row[0] == g) for g in ("run", "talk")}
    run, talk = (round(before[g] * (1 + GST), 2) for g in ("run", "talk"))
    plain = round(before["run"] + before["talk"], 2)
    return {"run": run, "talk": talk, "total": round(run + talk, 2), "before": plain,
            "gst": round(run + talk - plain, 2)}


def table() -> list[list]:
    u = Usage()
    sums, small = totals(u), totals(Usage(ai=0))
    count = f"{u.seats} seats"
    out = [["Item", "Usage per counsellor per month", "Quantity", "Unit", "Unit price", "Currency",
            "INR per seat per month before GST", "Source", "Checked on", "How the price was read"]]
    for group, title in (("run", "SOFTWARE AND HOSTING"), ("talk", "CALLS AND MESSAGES")):
        for _g, item, usage, quantity, unit, price, currency, rupees, source, how in lines(u):
            if _g == group:
                out.append([item, usage, f"{quantity:g}", unit, f"{price:.4f}".rstrip("0").rstrip("."),
                            currency, f"{rupees:.2f}", source, CHECKED, how])
        out.append([f"{title}, WITH GST", count, "", "", "", "", f"{sums[group]:.2f}", "", CHECKED, "calculated"])

    def total(name, note, value):
        out.append([name, note, "", "", "", "", f"{value:.2f}", "", CHECKED, "calculated"])
    total("Total before GST", count, sums["before"])
    total("GST", "18% on everything", sums["gst"])
    total("TOTAL PER SEAT PER MONTH, WITH GST", count, sums["total"])
    total("The same without the AI model", "2 GB server; every other feature works", small["total"])

    def unknown(name, note):
        out.append([name, note, "", "", "unknown", "", "unknown, not in the total", "", "", ""])
    unknown("Phone number rental", "no published price found; ask the provider")
    unknown("SMS sender checks (DLT) per message",
            "a few paise reported, no published price; registration is a one-time Rs 5000 plus GST")
    unknown("Domain name for the public site", "depends on the registrar")
    unknown("Installation, support and office computers", "not priced")

    def assumed(name, note, source="", how=""):
        out.append([f"Assumption: {name}", note, "", "", "", "", "", source, CHECKED if source else "", how])
    assumed("exchange rate", f"Rs {RUPEES} per US dollar, RBI reference rate of 18 Dec 2026",
            "https://www.msei.in/markets/Currency/Historical-Data/RBIReferenceRateArchives.aspx",
            "read through a search result")
    assumed("usage", "our estimate of a busy admissions month, not measured. Calls are most of the "
                     "cost, so test that figure first")
    assumed("unanswered calls", "the 40 calls are answered ones. The provider bills a call from the moment "
                                "it is answered, so ringing is not counted. Whole minutes are billed, "
                                "so 2 minutes means the length after rounding up",
            "https://www.plivo.com/docs/faq/billing-and-invoices/billing-concepts.md", "read through a search result")
    assumed("WhatsApp", "since 1 Oct 2026 Meta also charges for replies inside the 24-hour window",
            "https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing/non-template-messages",
            "read through a search result")
    assumed("AI model", "it runs without a graphics card. We measured 3 to 9 seconds an answer on another "
                        "computer with 4 cores and 15 GB, not on this server. "
                        "In one office it can run on the office computer instead, at no monthly cost")
    return out


def write(path=FILE) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows(table())


def add(app: FastAPI, crm) -> None:
    @app.get("/costs")
    def calculator(request: Request, user: User = Depends(crm.current_user), db: Session = Depends(crm.get_db)):
        if user.role != "manager":
            crm.record(db, "costs.refused", actor_id=user.id, detail="not_permitted")
            db.commit()
            return crm.message(request, 403, "Only the manager opens the cost calculator",
                               "Ask your manager what a seat costs.", user)
        db.commit()
        given, wrong = {}, False
        for field in fields(Usage):
            text, (least, most) = request.query_params.get(field.name, ""), LIMITS[field.name]
            if text.isascii() and text.isdigit() and len(text) < 7 and least <= int(text) <= most:
                given[field.name] = int(text)
            elif text:
                wrong = True
        usage = Usage(**given)
        return crm.page(request, "costs.html", 422 if wrong else 200, user=user, u=usage, labels=LABELS,
                        limits=LIMITS, lines=lines(usage), sums=totals(usage), wrong=wrong)


if __name__ == "__main__":
    write()
    print(f"Wrote {FILE.name}: {totals(Usage())['total']:.2f} rupees per seat per month")
