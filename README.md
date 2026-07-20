# CloudBusPass — Premium Bus Booking Platform

A Flask + SQLite web app implementing a full, RedBus/AbhiBus-style booking
journey in an emerald-green + white premium design:

```
Dashboard -> Search Trips -> Seat Selection -> Passenger Details -> Payment -> QR Ticket
```

## 🔐 Pushing this to GitHub safely

This repo is already set up so your **database password never leaves your
computer**:

- `.env` (your real `DATABASE_URL` / `SECRET_KEY`) is listed in `.gitignore`
  — Git will refuse to track it, so it can't accidentally get pushed.
- Only `.env.example` (placeholder values, no real secrets) is meant to be committed.
- `bus_pass.db` (local SQLite data) and `venv/`/`__pycache__/` are also ignored.

**Before your first push, double-check nothing sensitive is staged:**
```bash
git init
git status          # confirm .env is NOT listed here
```
If `git status` ever shows `.env` as a file to be committed, **stop** — run
`git rm --cached .env` first.

**Then push normally:**
```bash
git add .
git commit -m "Initial commit: CloudBusPass"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

**On any server/host (Render, Railway, Heroku, etc.):** set `DATABASE_URL`
and `SECRET_KEY` as environment variables in that platform's dashboard —
never put real secrets in a file that gets committed.

> ⚠️ **Important:** the Neon database password you shared with me earlier in
> this chat has already been typed into a chat log. Even though it's kept
> out of GitHub, it's good practice to **rotate it** — in the Neon dashboard,
> go to your project → **Settings → Reset password** (or create a new role),
> then update your local `.env` with the new connection string. This costs
> you nothing and takes 30 seconds.

## ☁️ Connect a FREE cloud database (shared logins + booking history for everyone)

By default this app stores everything in a local `bus_pass.db` file — fine for
trying it out, but every user only exists on your machine, and the data is
lost if you redeploy. To make **logins and booking history shared and
permanent for every user, from any device**, connect a free cloud Postgres
database. This app already supports it — **no code changes needed**, just
one environment variable.

### Step 1 — Create a free Postgres database on Neon (no credit card needed)
1. Go to **https://neon.tech** and sign up (free tier: ~0.5 GB storage, more than enough here).
2. Create a new project (any name, e.g. `cloudbuspass`).
3. On the project dashboard, copy the **connection string**. It looks like:
   ```
   postgresql://neondb_owner:AbCdEf123@ep-cool-name-12345.us-east-2.aws.neon.tech/neondb?sslmode=require
   ```
   *(Supabase → Project Settings → Database → Connection string, or Railway's
   Postgres plugin → "Connect" tab, work the same way if you'd rather use
   those instead of Neon.)*

### Step 2 — Point the app at it
Create a file named `.env` inside the `bus_pass_system` folder (same folder as `app.py`):
```
DATABASE_URL=postgresql://neondb_owner:AbCdEf123@ep-cool-name-12345.us-east-2.aws.neon.tech/neondb?sslmode=require
SECRET_KEY=some-long-random-string
```

### Step 3 — Install and run
```bash
pip install -r requirements.txt
python app.py
```
On startup the app detects `DATABASE_URL`, automatically creates the
`users` / `routes` / `bookings` tables in your cloud Postgres database, and
every registration/login/booking from then on is stored there — shared
across every user and every device, permanently.

### Deploying to the cloud (Render/Railway/Heroku)
Add the same `DATABASE_URL` and `SECRET_KEY` as **environment variables** in
your hosting platform's dashboard (don't commit `.env` to git). The app uses
Postgres in production exactly the same way it does locally.

> If `DATABASE_URL` is not set, the app quietly falls back to local SQLite —
> so it still works instantly for local testing without any cloud account.
> ✅ This dual-mode setup (SQLite ⇄ Postgres) has been tested against a real
> local Postgres instance, not just SQLite — full register/login/search/seat
> selection/payment/ticket/cancel/admin flow verified on both.

## ⚠️ What's real vs. simulated in this demo

| Feature | Status |
|---|---|
| Booking logic, seat locking, pricing, database | ✅ Fully real & working |
| OTP registration | ⚠️ Simulated — OTP is shown on-screen instead of texted (no SMS gateway API key). Hook to plug in Twilio/MSG91 is marked in `app.py` (`register()` / `api_send_otp()`). |
| Payment (UPI / Card / NetBanking / QR) | ⚠️ Simulated — instantly "successful", no real money moves. Wallet payment does deduct from a real `wallet_balance` column in the demo DB. Hook to plug in Razorpay/Stripe is marked in `payment()`. |
| Live Bus Tracking | ⚠️ Simulated — deterministic mock GPS data (speed/ETA/stops), no real map or telematics device. Hook to plug in Google Maps + a real GPS feed is marked in `track_bus()`. |
| Everything else (dashboard stats, city search, filters, profile, admin panel, dark mode) | ✅ Fully working |

## Design

- **Colors:** Emerald Green `#0F766E` + White only, per spec.
- Glassmorphism auth cards, soft shadows, 16–24px rounded corners, Poppins/Inter fonts.
- Sticky glass navbar with notifications dropdown, hamburger sidebar, footer with quick links/support/social/newsletter.
- Fully responsive (tested down to 320px).

## Feature tour

- **Dashboard:** welcome card, animated stat cards (trips/bookings/buses/wallet), today's trips, upcoming bookings, popular routes, quick actions, recent activity.
- **City search:** 256 Indian cities across every state/UT, searchable autocomplete (`/api/cities`).
- **Trips:** filterable/sortable bus cards — operator, AC/Non-AC, Seater/Sleeper, timings, duration, rating, live seats left, amenities, discount badge.
- **Seat selection:** realistic 2+2 seater or 1+1 dual-deck sleeper layout, driver cabin, entry door, ladies-reserved seats, live price total, max-seats cap.
- **Booking flow:** progress stepper across Search → Seats → Passengers → Payment → Ticket.
- **Payment:** UPI/Card/NetBanking/Wallet/QR tabs, coupon codes (`SAVE10`, `FIRST50`), GST + platform fee breakdown.
- **My Bookings / Ticket:** grouped by PNR, QR code, print/download, cancel, track bus link.
- **Live Tracking:** progress bar, speed, ETA, stop-by-stop route, driver details, emergency contact.
- **Profile:** avatar, edit details, saved passengers, wallet balance, reward points, dark mode toggle.
- **Admin Panel:** add/delete routes (with type, rating, amenities, discount), view all bookings.

## Running Procedure

```bash
cd bus_pass_system
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```
Open **http://127.0.0.1:5000**

- **New passenger:** Register → enter phone → OTP is shown on-screen (demo mode) → verify → login.
- **Demo admin:** `admin@buspass.com` / `admin123`
- Every new account starts with a demo wallet balance of ₹500 (admin: ₹2500).

## Going to production

1. **SMS:** replace the `# --- SMS GATEWAY HOOK ---` block in `app.py` with a real Twilio/MSG91/Fast2SMS call.
2. **Payments:** replace the simulated success in `payment()` with a real Razorpay/Stripe/PayU order + webhook confirmation before writing the booking to the DB.
3. **Live tracking:** replace `track_bus()`'s mock data with a call to your fleet's GPS/telematics API, and swap `.map-placeholder` in `track.html` for an embedded Google Maps / Mapbox view.
4. **Database:** already supports cloud Postgres out of the box — see the "Connect a FREE cloud database" section above. For very large scale, consider connection pooling (e.g. PgBouncer, or Neon's built-in pooler).
5. **Deploy:** `Procfile` is set up for Gunicorn (`gunicorn -w 4 -b 0.0.0.0:$PORT app:app`) — works on Render/Heroku/Railway. For AWS: put behind an ALB + Auto Scaling Group with health checks on `/health`.
