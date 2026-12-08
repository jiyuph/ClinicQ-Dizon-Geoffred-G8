# ClinicQ

ClinicQ is a clinic appointment and queue system built with Django. Small clinics often run on a paper logbook and verbal calls, so patients wait for hours without knowing their turn. ClinicQ puts walk-ins and booked patients into one ordered daily queue for each doctor, so everyone can see who is next.

- **Live site:** https://YOUR-SERVICE.onrender.com  <!-- replace with your Render URL -->
- **GitHub repository:** https://github.com/jiyuph/ClinicQ-Dizon-Geoffred-G8

> The live site runs on Render's free tier, which sleeps after 15 minutes without visitors. The first page load after that can take up to a minute while it wakes up.

## Test accounts

All test accounts use the test password **`ClinicQ-Test-2026`**. They are created (and their passwords reset) on every deploy by `python manage.py seed_clinic --reset-passwords`.

| Role | Username | Use it to |
|---|---|---|
| Receptionist | `reception` | Open **Daily Queue**, add walk-ins, check in bookings, mark no-shows, cancel; open `/admin/` to add doctors |
| Doctor | `dr.santos` (General Medicine) | Open **My Patients**, call the next patient, finish consultations |
| Doctor | `dr.reyes` (Pediatrics) | Same as above, for the second doctor's queue |
| Patient | `patient.juan` | Open **My Queue** and **My Visits**, cancel a booking |

Both doctors work Monday to Saturday, 8:00 AM to 5:00 PM (Asia/Manila), so walk-ins can be added during those hours. A walk-in patient without an account (Pedro Garcia) is also seeded. To demonstrate the queue: log in as `reception`, add `patient.juan` or Pedro as a walk-in for Dr. Santos, then log in as `dr.santos` and call and finish the patient while `patient.juan` watches **My Queue**.

| Increment | Delivers |
|---|---|
| Project Development 1 | **Account Feature**: registration, login/logout, role-based dashboards, user profiles |
| Project Development 2 | **Core feature: Queue Management**: the daily queue (F4) and visit status updates (F5) |
| Project Development 3 | **Hardening**: PD2 issues fixed, server-side validation, custom error pages, access control, database constraints, 130 automated tests |
| Final | **Deployment**: live on Render with gunicorn, WhiteNoise, Supabase PostgreSQL and Supabase Storage; DEBUG off, secrets in environment variables |

## Tech stack

- **Backend and frontend:** Django 5.2 (server-rendered Django templates)
- **Database:** PostgreSQL hosted on Supabase
- **Hosting:** Render (free web service) running gunicorn; WhiteNoise serves static files
- **File storage:** Supabase Storage (S3-compatible, through django-storages) for profile photos
- **Other:** Pillow (profile photos), python-dotenv and dj-database-url (settings from environment variables / `.env`)

## User roles

| Role | How the account is created | What they do in the queue |
|---|---|---|
| **Patient** | Registers through the public sign-up form | Sees their queue number, status and people ahead; views their own visit history; cancels their own booking up to 2 hours ahead |
| **Receptionist** | Created with `createsuperuser` (every superuser is a Receptionist); the deployed test account is created by `seed_clinic` | Adds walk-ins, checks booked patients in, marks no-shows, cancels bookings, sees every doctor's queue |
| **Doctor** | Created by a receptionist in the admin site (`/admin/`) | Sees only their own queue, calls the next patient, finishes consultations |

Each user is sent to their own dashboard after logging in. Opening another role's pages returns an "Access denied" page.

## Core feature: Queue Management

Every patient seen on a day, booked or walk-in, is an **Appointment** with a queue number per doctor per day. Appointments move through these statuses, and only forward:

```
Booked ──check in──▶ Waiting ──call next──▶ In Consultation ──finish──▶ Done
  │
  ├──cancel──▶ Cancelled
  └──15 min late──▶ No-show
```

Walk-ins start at **Waiting**. Booked appointments (from online booking, which arrives in a later increment) start at **Booked**.

### Flow
1. The **receptionist** opens **Daily Queue** and clicks **Add walk-in**, picking an existing patient or entering a new one. The patient gets the next queue number for that doctor.
2. A booked patient arrives and the receptionist clicks **Check in**, which gives them a queue number.
3. The **patient** opens **My Queue** to see their number and how many people are ahead.
4. The **doctor** opens **My Patients** and clicks **Call next patient**. The next patient moves to *In Consultation*.
5. The doctor clicks **Finish consultation**, and the appointment becomes *Done*.
6. Booked patients who have not checked in 15 minutes after their slot are marked *No-show*.

### Business rules (from the SDD)
| Rule | Description |
|---|---|
| BR-03 | Only the receptionist adds walk-ins and checks patients in |
| BR-06 | One appointment per doctor time slot |
| BR-07 | A patient has at most one active appointment per day |
| BR-09 | Patients can cancel their own booking up to 2 hours before the slot; after that, only the receptionist can |
| BR-10 | Walk-ins are accepted only during the doctor's schedule hours |
| BR-11 | Queue numbers start at 1 per doctor per day, in check-in order |
| BR-12 | Booked patients whose slot time has arrived are called first, then everyone else by queue number |
| BR-13 | A booked patient 15 minutes past their slot is marked No-show |
| BR-14 | 3 no-shows block online booking for 30 days (walk-ins still allowed), and the count resets |
| BR-15 | Status only moves forward; Done, Cancelled and No-show are final |

### Data model
| Model | Relationships |
|---|---|
| `Patient` | One-to-one → `User` (empty for walk-ins without an account) |
| `Doctor` | One-to-one → `User` |
| `DoctorSchedule` | Foreign key → `Doctor` (one per day, Monday to Saturday) |
| `Appointment` | Foreign keys → `Patient`, `Doctor`, and `User` (`booked_by`, who created it) |

## Account features

- **Registration:** required fields, valid email format, unique username and email (case-insensitive), password confirmation, Django's password strength rules, contact numbers in `09XXXXXXXXX` format, and a birth date that is not in the future. Passwords are hashed by Django's authentication system. Registering also creates the patient's Patient record.
- **Login / logout:** an error message for invalid credentials, logout that ends the session, and protected pages that redirect logged-out users to the login page.
- **Role-based dashboards:** separate content, queue summary and navigation for each role, enforced on the server.
- **Profile:** users view and edit their own name, email, contact number, and profile photo. There is no way to view or edit another user's profile.

## Setup

Requires Python 3.10 or newer and a Supabase (or PostgreSQL) database.

1. **Clone the repository**
   ```bash
   git clone https://github.com/jiyuph/ClinicQ-Dizon-Geoffred-G8.git
   cd ClinicQ-Dizon-Geoffred-G8
   ```

2. **Create and activate a virtual environment**
   ```bash
   python3 -m venv venv
   source venv/bin/activate        # macOS / Linux
   venv\Scripts\activate           # Windows
   ```

3. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

4. **Create the `.env` file**

   Copy `.env.example` to `.env` and fill in:
   - `SECRET_KEY`: generate one with
     ```bash
     python -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
     ```
   - `DATABASE_URL`: in Supabase, go to **Project → Connect → Session pooler** and copy the connection string. If the database password contains special characters (`@ # / ? %`), URL-encode them.

   `.env` is listed in `.gitignore` and must never be committed.

5. **Create the database tables**
   ```bash
   python manage.py migrate
   ```

6. **Create the first Receptionist (admin) account**
   ```bash
   python manage.py createsuperuser
   ```

7. **Load demo data (optional)**
   ```bash
   python manage.py seed_clinic
   ```
   This creates a receptionist (`reception`), two doctors (`dr.santos`, `dr.reyes`) with Monday–Saturday 8 AM–5 PM schedules, a patient account (`patient.juan`), a walk-in patient without an account, and a booking for today. All demo accounts use the password `ClinicQ-Test-2026`.

8. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000.

## Deployment (Render + Supabase)

The live site is deployed from the `main` branch to a free Render web service. The database is the same Supabase PostgreSQL project, and profile photos are stored in Supabase Storage because Render's disk is wiped on every deploy.

### What makes it production-ready
| Requirement | How ClinicQ does it |
|---|---|
| `DEBUG = False` | `DEBUG=False` is set on Render; settings default to `False` when it is missing |
| Secrets outside the code | `SECRET_KEY`, `DATABASE_URL` and the storage keys are Render environment variables; locally they come from `.env`, which is git-ignored |
| Allowed hosts / CSRF | `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` are set on Render; the Render domain (`RENDER_EXTERNAL_HOSTNAME`) is also added automatically |
| HTTPS | Render provides the certificate; `SECURE_HTTPS=True` turns on the HTTPS redirect, secure cookies and HSTS |
| Static files | `collectstatic` runs in `build.sh`, and WhiteNoise serves the compressed files under gunicorn |
| Uploaded files | Profile photos go to a public Supabase Storage bucket (`django-storages`, S3 API) |
| Production server | `gunicorn config.wsgi:application`, not `runserver` |
| Migrations | `python manage.py migrate` runs in `build.sh` on every deploy |
| Error pages | With `DEBUG=False`, invalid URLs show `templates/404.html` |

### Steps followed

1. **Supabase database.** Used the existing Supabase project. Copied the **Session pooler** connection string (Project → Connect → Session pooler, port 5432) and added `?sslmode=require` to the end.
2. **Supabase Storage for photos.**
   - Storage → **New bucket** named `profile-photos`, with **Public bucket** turned on.
   - Project Settings → Storage → **S3 Connection**: noted the region, then **New access key** to get an access key ID and secret.
   - The project ref is the part of the project URL after `https://` and before `.supabase.co`.
3. **Production code** (branch `deploy/production-settings`): added gunicorn, WhiteNoise and django-storages to `requirements.txt`; read allowed hosts, CSRF origins and HTTPS settings from environment variables; added `build.sh`, `render.yaml` and `.python-version`; made `seed_clinic` create the test receptionist. Merged into `develop`, then `develop` into `main`.
4. **Render web service.** On https://render.com, signed in with GitHub, then **New → Blueprint** and selected this repository. Render reads `render.yaml`:
   - Branch `main`, region Singapore, free plan
   - Build command: `./build.sh` (installs packages, `collectstatic`, `migrate`, `seed_clinic --reset-passwords`)
   - Start command: `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2`
   - Python version from `.python-version` (3.13)
5. **Environment variables** (entered in Render; never committed):

   | Name | Value |
   |---|---|
   | `SECRET_KEY` | Generated by Render |
   | `DEBUG` | `False` |
   | `SECURE_HTTPS` | `True` |
   | `ALLOWED_HOSTS` | `clinicq-fu9c.onrender.com` |
   | `CSRF_TRUSTED_ORIGINS` | `https://clinicq-fu9c.onrender.com` |
   | `DATABASE_URL` | Supabase session pooler URL with `?sslmode=require` |
   | `SUPABASE_PROJECT_REF` | Supabase project ref |
   | `SUPABASE_STORAGE_BUCKET` | `profile-photos` |
   | `SUPABASE_STORAGE_REGION` | Region shown in the S3 Connection settings (e.g. `ap-southeast-1`) |
   | `SUPABASE_S3_ACCESS_KEY_ID` / `SUPABASE_S3_SECRET_ACCESS_KEY` | The Supabase S3 access key |

6. **Deploy and check.** After the first deploy, set `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` to the real `onrender.com` address and redeployed. Then checked: the site opens over HTTPS, the CSS loads, each test account logs in, a walk-in can be added, called and finished, a profile photo uploads and still shows after a redeploy, and `/clinic/nothing-here/` shows the custom 404 page.

Every push to `main` deploys again automatically, re-running migrations and the seed.

## Setting up doctors

Log in to http://127.0.0.1:8000/admin/ as a Receptionist:
1. **Users → Add user**: create the account with **Role** set to *Doctor*.
2. **Doctors → Add doctor**: link that user and fill in specialization and PRC license number. Add the weekly schedule in the same form.

## Automatic no-shows

Booked patients who have not checked in 15 minutes after their slot become *No-show* (BR-13). The queue pages apply this rule whenever they open, and this command applies it without anyone opening a page:

```bash
python manage.py mark_no_shows
```

To run it every 5 minutes on Windows, create a scheduled task (adjust the folder path):

```bat
schtasks /create /tn "ClinicQ no-shows" /sc minute /mo 5 ^
  /tr "C:\path\to\ClinicQ-Dizon-Geoffred-G8\venv\Scripts\python.exe C:\path\to\ClinicQ-Dizon-Geoffred-G8\manage.py mark_no_shows"
```

On macOS / Linux, use a cron entry: `*/5 * * * * /path/to/venv/bin/python /path/to/manage.py mark_no_shows`.

## Running the tests

With the virtual environment active, run:

```bash
python manage.py test
```

This runs every test in `accounts/` and `clinic/` (130 tests). To run one app or one file:

```bash
python manage.py test clinic                    # queue feature only
python manage.py test clinic.test_hardening     # PD3 hardening tests only
python manage.py test accounts                  # account feature only
```

| File | What it tests |
|---|---|
| `accounts/tests.py` | Registration, login/logout, role dashboards, profile (including photo size limit) |
| `clinic/tests.py` | Daily queue: walk-ins, check-in, queue numbers, call order, role access |
| `clinic/test_status.py` | Visit status: call next, finish, no-show, cancel |
| `clinic/test_hardening.py` | PD3: PD2 issue fixes, validation, error pages, access control, CSRF, double actions, database constraints |

The tests use a separate `test_postgres` database and never touch real data. The project's test runner (`config/test_runner.py`) keeps that database between runs, because Supabase's connection pooler briefly holds it open and Django could not drop and recreate it. Each test still runs in a transaction that is rolled back, so no test data is left behind.

## Error pages and DEBUG

`DEBUG` is set in `.env`. It defaults to `False` if missing. With `DEBUG=False`, Django shows the custom pages in `templates/` (`404.html`, `500.html`, `403.html`, `400.html`, `403_csrf.html`) instead of debug tracebacks.

To preview them locally, set `DEBUG=False` in `.env` and run:

```bash
python manage.py runserver --insecure
```

`--insecure` lets the development server keep serving the CSS while `DEBUG` is off. Then open a page that does not exist, such as http://127.0.0.1:8000/clinic/nothing-here/. Set `DEBUG=True` again when you are done.

## Security and data integrity

- **Login and roles:** every queue page and action uses `role_required` (or `login_required`), which checks the role on the server. Another role gets *Access denied* (403) even if they type the URL.
- **Own records only:** doctors and patients only ever query their own appointments, so changing an ID in the URL returns *Page not found* (404).
- **POST only:** check-in, no-show, cancel, call next and finish refuse GET requests (405) and need a CSRF token. Cancel and No-show ask for confirmation first.
- **Validation:** the walk-in form checks every field on the server: required fields, letters-only names, `09XXXXXXXXX` contact numbers, no future birth dates, no duplicate patients, and only doctors on duty today.
- **Transactions:** a walk-in and its new patient record are saved together or not at all. Every status change locks the appointment row and re-reads it, so double clicks and two staff acting at once cannot move an appointment twice.
- **Database constraints:** besides the unique slot and queue number rules, the database enforces one active appointment per patient per day (BR-07), one patient in consultation per doctor, valid status/type/sex/day values, queue numbers from 1, and `cancelled_at` only on cancelled appointments.
- **Delete rules:** appointments use `PROTECT` for patient, doctor and `booked_by`, so visit history cannot be deleted by accident (deactivate an account instead of deleting it). A walk-in patient's link to a deleted user account is `SET_NULL`; schedules are removed with their doctor (`CASCADE`).

## Project structure

```
accounts/              Custom user model, forms, views, role decorator, tests
  decorators.py        role_required: blocks users from other roles' pages
  forms.py             Registration, login, and profile forms
  models.py            User model with Patient / Receptionist / Doctor roles
clinic/                Core feature: queue management
  models.py            Patient, Doctor, DoctorSchedule, Appointment
  queue.py             Daily queue rules (F4): walk-ins, check-in, queue numbers, call order
  status.py            Visit status rules (F5): call, finish, no-show, cancel
  forms.py             Walk-in form (server-side validation)
  views.py, urls.py    Queue pages and actions for each role
  management/commands/seed_clinic.py     Demo data
  management/commands/mark_no_shows.py   Scheduled no-show rule (BR-13)
  tests.py, test_status.py, test_hardening.py   Queue, status and hardening tests
config/                Django settings, root URLs, test runner
build.sh               Render build: install, collectstatic, migrate, seed test accounts
render.yaml            Render Blueprint: service, start command, environment variable names
.python-version        Python version Render uses
templates/404.html, 500.html, ...   Custom error pages
static/css/style.css   Site stylesheet
templates/             Base layout, account pages, dashboards, queue pages
```
