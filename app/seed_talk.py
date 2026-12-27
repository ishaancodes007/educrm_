"""Invented conversations, so the demo reads like a real office. Fees are invented too."""

# (channel, what the student or family wrote or said, our answer)
QUESTIONS = [
    ("whatsapp", "Is the hostel fee included in ₹8.4 lakh? माझे वडील पण विचारत आहेत.",
     "No, hostel is separate: ₹1.1 lakh a year with meals."),
    ("whatsapp", "क्या छात्रवृत्ति के लिए 12वीं के अंक देखे जाते हैं?",
     "Yes. Above 85% you can apply for a 25% fee waiver."),
    ("sms", "Missed your call, I was in class. Free after 4.", "Thank you. I will ring at 4:15."),
    ("email", "Please send the fee structure and the last date to apply.",
     "Tuition is ₹2,15,000 a year. Applications close on 31/01/2027."),
    ("whatsapp", "I am the father. Can we pay in three instalments?",
     "Yes: 40% at admission, then two parts of 30%."),
    ("call", "Asked if the evening batch suits someone with a job.",
     "Evening batch runs 6 to 9 pm, Monday to Friday."),
    ("whatsapp", "I got 78 in maths and 81 in physics. Is that enough?",
     "It is. You also need a valid entrance score."),
    ("email", "Does the course include an internship?", "Yes, eight weeks after the second year."),
    ("sms", "Is there a bus from Hadapsar?", "Yes, route 4 leaves at 7:40 am."),
    ("whatsapp", "मला वसतिगृहाची माहिती हवी आहे.", "वसतिगृहाचे शुल्क वर्षाला ₹1.1 लाख आहे, जेवणासह."),
    ("whatsapp", "My sister studied here. Is there a sibling discount?",
     "There is, 10% of tuition. Bring her ID card copy."),
    ("call", "Comparing us with one other college. Wants placement figures.",
     "Sent last year's placement report."),
    ("whatsapp", "Which documents do I bring on Saturday?",
     "Class 10 and 12 marksheets, one photo and an ID."),
    ("email", "I have a gap year. Am I still eligible?", "Yes, up to two years with a short letter."),
]
FIRST_WORDS = {
    "webform": ["Asked for the brochure and the fee structure.", "Wants to know about hostel rooms.",
                "Looking for a scholarship for 2027.", "Please tell me the cut-off.", ""],
    "webchat": ["Hello, are admissions open for July?", "Is there an entrance test?"],
    "walkin": ["Came with both parents. Took a prospectus.", "Collected a form at the front desk.",
               "Visited the lab and the library."],
    "call": ["Saw the newspaper notice and called.", "A friend in second year told them about us."],
    "whatsapp": ["Hi, I want to know the fees.", "नमस्ते, एडमिशन कब तक खुला है?"],
}
CALL_NOTES = {
    "No answer": [""], "Call back later": ["In class, asked for the evening.", "Father will join the call."],
    "Counselled": ["Interested in finance. Wants the total cost in writing.",
                   "Explained both specialisations.", "Worried about the maths paper."],
    "Will apply": ["Will fill the form this weekend."],
    "Not interested": ["Joined a college closer to home.", "Fee is above the family's budget."],
}
# Special cases, by lead ID: (new name or None, city or None, no email?)
PEOPLE = {
    1: ("Rohit Kulkarni", "Pune", False), 7: ("Fatima Sheikh", "Aurangabad", False),
    13: ("S. Thangaraj", "Madurai", False), 19: ("Harpreet Gill", "Ludhiana", True),
    8: ("Lakshmi Nair", "Kochi", False), 25: ("Venkata Satyanarayana Raghavendra Rao", "Vijayawada", False),
}

_ASKED = (24, "webform", "in", "Wants to know about hostel rooms.", "received")
_TALKED = (21, "call", "out", "Explained both specialisations.", "Counselled")
# Students who need attention: (rule, lead IDs, stage, days at that stage, conversation).
# A line of talk is (days ago, channel, direction, text, status).
STORIES = [
    ("stop", [91, 94], "Contacted", 9, [
        _ASKED, (9, "call", "out", "Father will join the call.", "Call back later"),
        (1, "whatsapp", "in", "Too many messages. I am not interested now", "received")]),
    ("waiting", [97, 98, 100, 101, 105], "Counselled", 8, [
        _ASKED, (8, "call", "out", "Wants the total cost in writing.", "Counselled"),
        (3, "email", "in", "Can I change from BBA to B.Com after the first term?", "received")]),
    ("will_apply", [103, 104, 107], "Counselled", 14, [
        _ASKED, _TALKED, (6, "call", "out", "Will fill the form this weekend.", "Will apply")]),
    ("money", [109, 110, 112], "Contacted", 6, [
        _ASKED, (6, "call", "out", "In class, asked for the evening.", "Call back later"),
        (0.08, "whatsapp", "in", "Hostel ki fees kitni hai? Scholarship milegi kya?", "received")]),
    ("calls", [115, 118], "Contacted", 11, [
        (12, "whatsapp", "in", "Hi, I want to know about the course.", "received"),
        (11, "whatsapp", "out", "Hello, when can I call you?", "delivered"),
        (6, "call", "out", "", "No answer"), (4, "call", "out", "", "No answer"),
        (2, "call", "out", "", "No answer")]),
    ("unpaid", [121, 122, 124, 126], "Applied", 9, [
        _ASKED, _TALKED, (9, "email", "out", "We have your application. The admission fee is next.",
                          "delivered"),
        (7, "whatsapp", "in", "Ok, my father will pay from the bank.", "received"),
        (7, "whatsapp", "out", "Thank you. Write to me when it is done.", "delivered")]),
    ("quiet", [127, 133, 139, 145, 128, 131, 134], "Counselled", 21, [
        _ASKED, _TALKED, (13, "whatsapp", "out", "Did you get a chance to compare the two courses?",
                          "delivered")]),
]

_MARKS = "Class 12 with 50% marks"
# The course sheet: (course, field, text). Invented, like everything here.
SHEET = [(course, field, text) for course, fee, who in [
    ("B.Tech Computer Science", "₹2,15,000 a year, 4 years",
     "Class 12 with maths and physics, 60% marks, and an entrance score"),
    ("B.Com", "₹95,000 a year, 3 years", _MARKS), ("BBA", "₹1,45,000 a year, 3 years", _MARKS),
    ("BA Psychology", "₹85,000 a year, 3 years", _MARKS),
    ("B.Des", "₹2,60,000 a year, 4 years", "Class 12 in any stream, and a portfolio"),
    ("MBA", "₹4,20,000 a year, 2 years (₹8,40,000 in all)",
     "Any degree with 50% marks, and a CAT, MAT or CMAT score"),
    ("MCA", "₹1,60,000 a year, 2 years", "BCA or any degree with maths, 50% marks"),
] for field, text in (("fee", fee), ("eligibility", who), ("last_date", "31 January 2027"))] + [
    ("", "hostel", "₹1,10,000 a year with meals. It is not included in the course fee."),
    ("", "scholarship", "25% of tuition for 85% marks or more in class 12. "
                        "10% of tuition for a brother or sister of a present student."),
    ("", "other", "Fees can be paid in three parts: 40% at admission, then 30% and 30%. "
                  "Documents: class 10 and 12 marksheets, one photo and an ID."),
]
