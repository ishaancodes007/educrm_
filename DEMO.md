# Demo: three minutes

"Watch me try to take a student's number out of this office."

## Before recording

1. Load fresh data, because the hourly limits and the story depend on it. Stop the app
   (Ctrl+C), then run the two commands under "For the demo" in `README.md`, then
   `.venv\Scripts\python -m app.start`.
2. Window A, normal: sign in at https://localhost:8443 as `counsellor1`.
3. Window B, a second browser profile or another browser on the same laptop: sign in as
   `manager`. It asks for the same certificate.
4. Window C, private: leave empty. Window D: https://localhost:8444, the public site.
5. A PowerShell window in the project folder. Hide any window showing the password.

## Script

| Time | Do | Say |
|---|---|---|
| 0:00 | Window C: open https://localhost:8443, press **Cancel** on the certificate. | "I am at home. No office computer, no student records. It gives a reference number, and the manager will see this attempt." |
| 0:20 | Window A: point at Rohit's phone and email. Right-click, **View page source**, search for `00000`. | "In the office I see two digits. The full number is not in the page either. It never left the server." |
| 0:45 | Point down the timeline: web form, call, WhatsApp. Window D, chat: phone `00000 00001`, message `Is there a scholarship? Call me on 98765 43210`, tick, **Send message**. Back to A. | "Three channels, one timeline. Now he writes from the website, and it arrives while I watch. The number he typed is gone." |
| 1:15 | Window A: press **C**, then **3**, then **Enter**. | "Call, outcome, next student. Three keys, and the stage and the next date are set." |
| 1:35 | Window A: **Demo tool: simulator**, student ID `7`, message `please don't contact me again`, send. Open student 7. | "She asks us to stop in ordinary words. Every channel closes, for everyone." |
| 1:55 | Window B: **Students**, then **Next** until it refuses, on page 9. | "Now I am the manager, copying the list. After eight pages it refuses, and records it." |
| 2:20 | Window B: **Security**. Show the refused list and the blocked computer. | "Here is that refusal, and my attempt from home, with the same reference number." |
| 2:35 | PowerShell: `.venv\Scripts\python -m app.verify_audit` | "Every entry is chained to the one before. Change one and this fails." |
| 2:50 | Window A: the student page. | "Calls and messages are simulated here, and labelled. I can still photograph this screen, so my name and the time are on it." |

Use your own voice and practise once with a timer. The limits reset after an hour, or
with fresh data.
