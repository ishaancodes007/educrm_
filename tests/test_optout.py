"""Ordinary requests to stop are honoured; unclear ones are flagged."""
import time

import pytest

from app import optout

from .test_channels import contact, simulate


@pytest.mark.parametrize("text", [
    "Please stop", "stop messaging me", "unsubscribe me", "band karo",  # the review's examples
    "STOP", " Stop. ", "stop!!", "Stop now", "stop all", "Opt out", "optout", "remove me",
    "Do not contact me", "don't contact me", "Don’t call me again", "dont msg me", "pls stop calling me",
    "Please stop sending me messages", "stop these calls", "no more messages please",
    "I am not interested. Please stop messaging me", "stop messaging me i am not interested",
    "Please stop, I have joined another college", "Will you stop calling me?", "Leave me alone",
    "I don't want any more calls", "I do not want to be contacted", "remove my number from your list",
    "please unsubscribe me from this list", "stop calling and messaging me",
    "please band karo", "message band kar do", "msg mat karo", "mujhe call mat karna",
    "message mat bhejo", "mujhe message nahi chahiye", "calls band karo bhai",
    "मैसेज बंद करो", "कृपया कॉल मत करो",
])
def test_clear_requests(text):
    assert optout.read(text) == "stop"


@pytest.mark.parametrize("text", [
    "I will stop by tomorrow", "when do applications stop?",  # the review's examples
    "which bus stop is nearest?", "", None, "hello", "The bus will stop at the gate",
    "Admission kab band hoga?", "Is the hostel closed (band) on Sunday", "START",
    "Can you call me tomorrow?", "Please send the fee details", "non stop classes?",
])
def test_ordinary_messages(text):
    assert optout.read(text) is None


@pytest.mark.parametrize("text", [
    "Don't call me, message me instead", "do not call me after 5 pm", "Stop calling me. I am in class",
    "please stop calling me so early", "why did you stop messaging me?", "don't stop messaging me",
    "I am not interested", "abhi call mat karo", "how do I unsubscribe?", "Stop, I have a question",
    "Don't send me messages today",
])
def test_unclear_messages(text):
    assert optout.read(text) == "unsure"


def test_hostile_text_is_quick():
    start = time.monotonic()
    for text in ("stop " * 900, "mujhe " * 800, "a," * 2000, "stop all the " * 300, "remove me " * 400):
        optout.read(text)
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("text", ["Please stop", "band karo"])
def test_a_clear_request_blocks_contact(login, text):
    client = login("counsellor1")
    simulate(client, "whatsapp", 1, text=text)
    assert contact(client, 1, "call").status_code == 409


def test_an_unclear_message_is_flagged_and_a_person_decides(login, db):
    client = login("counsellor1")
    simulate(client, "sms", 1, text="I am not interested")
    assert "may be asking us to stop" in client.get("/leads/1").text
    assert db.events("optout.flagged")[-1].lead_id == 1
    assert contact(client, 1, "call").status_code == 303  # not opted out silently

    assert login("counsellor2").post("/leads/1/keep-contact").status_code == 404
    client.post("/leads/1/keep-contact")
    assert "may be asking us to stop" not in client.get("/leads/1").text
    assert db.events("optout.unflagged")

    simulate(client, "sms", 1, text="I am not interested")
    client.post("/leads/1/optout")
    page = client.get("/leads/1").text
    assert "may be asking us to stop" not in page
    assert contact(client, 1, "call").status_code == 409


def test_ordinary_messages_do_not_flag(login):
    client = login("counsellor1")
    for text in ("I will stop by tomorrow", "when do applications stop?"):
        simulate(client, "sms", 1, text=text)
    assert "may be asking us to stop" not in client.get("/leads/1").text
    assert contact(client, 1, "call").status_code == 303
