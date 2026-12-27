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
| 0:15 | Window A: point at Rohit's phone and email. Right-click, **View page source**, search for `00000`. | "In the office I see two digits. The full number is not in the page either. It never left the server." |
| 0:35 | Point down the timeline: web form, call, WhatsApp. Window D, chat: phone `00000 00001`, message `Can you call me on Saturday? My number is 98765 43210`, tick, **Send message**. Back to A. | "Three channels, one timeline. Now he writes from the website, and it arrives while I watch. The number he typed is gone, and it offers to plan the day he asked for." |
| 1:05 | Window A: **Plan for Saturday**. Then press **C**, **3**, **Enter**. | "One click plans it. For a call: three keys save the outcome and open the next student." |
| 1:25 | Window B: **Students**, then **Next** until it refuses, on page 9. | "Now I am a dishonest manager, copying the list. After eight pages it refuses." |
| 1:45 | Window A: point at the faint text, then at **Page code** on the right. | "So I photograph the screen instead. Nobody can stop that. But every page carries a code." |
| 1:55 | Window B: **Security**. Type that page code, **Trace photo**. | "The manager types it in: this person, this computer, this minute." |
| 2:15 | Same page: point at **Unusual viewing** and the refused attempts. | "It also points out who opens a lot and works on little, and here is my attempt from home." |
| 2:30 | PowerShell: `.venv\Scripts\python -m app.break_in` | "Do not take my word for it. This runs eleven thefts against a copy of the real system. Numbers taken: none of 300. It is in the repo, so run it yourself." |
| 2:50 | Window A: the student page. | "Calls and messages are simulated here, and labelled. Masking, limits, tracing and the log are real." |

Another one to show if there is time: in **Demo tool: simulator**, send
`please don't contact me again` from student ID `7`, then open student 7. Every channel is closed.

Use your own voice and practise once with a timer. The limits reset after an hour, or
with fresh data.
