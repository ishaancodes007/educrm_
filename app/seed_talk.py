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
    ("whatsapp", "This is his father. Can we pay in three instalments?",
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
