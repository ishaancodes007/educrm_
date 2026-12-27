# Demo: three minutes

"Watch me try to take a student's number out of this office."

## Before recording

1. Load fresh data, because the hourly limits and the story depend on it. Stop the app
   (Ctrl+C), then run the two commands under "For the demo" in `docs/SETUP.md`.
2. Real email: the mailbox and Rohit's test address are kept when fresh data is loaded, so
   only send one test message. AI: `python -m app.ai_setup` must say "Saved". Then `python -m app.start`.
3. Window A, normal: sign in at https://localhost:8443 as `counsellor1`. Press **Sum up**
   once and wait: the first answer after a start is the slowest.
4. Window B, another browser on the same laptop: sign in as `manager`.
5. Window C, private: leave empty. Your phone: the mailbox that plays the student.
6. A PowerShell window in the project folder. Hide any window showing the password.

## Script

| Time | Do | Say |
|---|---|---|
| 0:00 | Window C: open https://localhost:8443, press **Cancel** on the certificate. | "I am at home. No office computer, no student records. The manager will see this attempt." |
| 0:12 | Window A: point at Rohit's phone and email. **View page source**, search for `00000`. | "In the office I see two digits. The full number is not in the page either. It never left the server." |
| 0:28 | Rohit, **Email**: type `Shall we talk about the hostel?`, **Send email**. On the phone, reply `Yes. Is the hostel in the fee? My number is 98765 43210`. | "This is a real email. He answers from his phone, and I never see his address." |
| 0:45 | Point at **Needs attention** on the left, at one reason. | "While we wait: it tells me who needs me and why. This one has waited 33 hours for a reply. Plain rules, no score." |
| 1:00 | The reply appears by itself. | "There he is. The number he typed is gone before I see it." |
| 1:10 | **Draft a reply**. Read it, change a word. | "This AI runs on this laptop, so his words stay here. The fee comes from our course sheet. If it invents a fee or a discount, the draft is thrown away. I read it, and I send it." |
| 1:35 | Window B: **Students**, then **Next** until it refuses, on page 9. | "Now I am dishonest, copying the list. After eight pages it refuses." |
| 1:52 | Window A: point at the faint text and the **Page code**. Window B: **Security**, type the code, **Trace photo**. | "So I photograph the screen. Nobody can stop that. But the code gives this person, this computer, this minute." |
| 2:15 | PowerShell: `.venv\Scripts\python -m app.break_in` | "Do not take my word for it. Thirteen attacks against a copy of the real system. Numbers taken: none of 300. It is in the repo, so run it yourself." |
| 2:40 | Window B: **Overview**, **Work out the monthly cost**. | "₹2,574 a seat each month with GST and the AI server, ₹1,804 without. Calls are the largest part." |
| 2:52 | Window A: the student page. | "Calls, WhatsApp, SMS and video are simulated here, and labelled. The rest is real." |

**If real email is not set up:** at 0:28 open https://localhost:8444 instead. Under
"Already asked us something?" write from `00000 00001`, and say "he writes from our website".
**If the AI is slow or missing:** it says so on the page. Skip to 1:35.

Another one if there is time: in **Demo tool: simulator**, send
`please don't contact me again` from student ID `7`, then open student 7. Every channel is closed.

Practise once with a timer. Mail is read every 20 seconds, so do not wait in silence. The
limits reset after an hour, or with fresh data.
