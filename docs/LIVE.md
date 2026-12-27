# Put EduCRM on a public address

This makes the **evaluation copy**: made-up students only, on a free web host, so that judges
can try EduCRM without an office certificate. Your own computer, data, email and AI are not
used. It takes about 15 minutes.

Strangers who open the address are refused, as they would be outside the office. A judge
enters a code, which registers their browser as an office device.

## 1. Choose two secrets

Write both down. Do not put them in GitHub.

| Name | What it is | Rule |
|---|---|---|
| `LIVE_CODE` | Lets a judge's browser in | 10 or more characters |
| `DEMO_PASSWORD` | Signs in to the demo accounts | 12 or more characters, different from the code |

Use new ones, not a password that you use anywhere else.

## 2. Create it on Render

Render changes its pages now and then, so a button may have a slightly different name.

1. Open [dashboard.render.com](https://dashboard.render.com) and sign in with GitHub.
   Render may ask for a card to check that you are a person. The free plan costs nothing.
2. Choose **New**, then **Web Service**.
3. Choose **Public Git Repository**, paste `https://github.com/ishaancodes007/educrm_` and
   choose **Connect**. The repository must be public.
4. Fill in the form:
   - **Name:** for example `educrm`. It becomes part of the address.
   - **Language:** **Docker**. Render finds the `Dockerfile` itself.
   - **Branch:** `main`.
   - **Region:** Singapore is the nearest to India.
   - **Compute** or **Instance type:** **Free**.
5. Under **Environment Variables**, add `LIVE_CODE` and `DEMO_PASSWORD` with your two secrets.
   Add nothing else.
6. If there is a **Health Check Path** (it may be under **Advanced**), enter `/healthz`.
7. Choose **Deploy**. The first time takes a few minutes. It is ready when the log says
   `Uvicorn running`.

The address is at the top of the page, like `https://educrm-xxxx.onrender.com`.

## 3. Test it on your phone

Turn Wi-Fi off, so that you are outside your own network.

1. Open the address. You should be **refused**.
2. Enter the code. You should see the sign-in page.
3. Sign in as `counsellor1` with `DEMO_PASSWORD`, and open Rohit Kulkarni.
4. Open the address with `/ask` at the end, and send an enquiry with the contact `00000 00001`.
   It arrives on Rohit's page within a few seconds.

## 4. Tell the judges

In the submission form, not in the repository:

> Address: https://... (the first page may take a minute or two to open)
> You will be refused first: that is the product working. Enter the evaluation code: ...
> Then sign in as `counsellor1`, `lead1` or `manager`. Password: ...
> Students' website: the same address with `/ask`

## Good to know

- **It sleeps.** After 15 minutes without visitors, the free plan stops it. The next visitor
  waits a minute or two. Open it yourself shortly before judging.
- **Waking up clears everything.** Judges then enter the code again and start with fresh data.
- **Judges share the accounts.** If one is locked out or has used up the hourly limit,
  **Load fresh demo data** at the top of each page fixes it. It signs everyone out.
- **Wrong codes:** 10 an hour for each visitor and 100 in all. If someone uses these up, new
  judges must wait. **Manual Deploy**, then **Restart service** clears it.
- **After changing the code on GitHub:** choose **Manual Deploy**, then **Deploy latest commit**.
- **When judging is over:** **Settings**, then **Delete Web Service**.

## If it does not start

Read the last lines of **Logs** in Render.

| It says | Do this |
|---|---|
| `Set LIVE_CODE ... and DEMO_PASSWORD` | One is missing or too short. Fix it under **Environment**. |
| `... is set. The evaluation copy uses made-up data only` | Remove that setting under **Environment**. |
| Nothing about EduCRM, a build error | **Language** must be **Docker** and the branch `main`. |
