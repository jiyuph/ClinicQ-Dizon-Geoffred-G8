# ClinicQ

ClinicQ is a clinic appointment and queue system built with Django. Small clinics often run on a paper logbook and verbal calls, so patients wait for hours without knowing their turn. ClinicQ puts walk-ins and booked patients into one ordered daily queue for each doctor, so everyone can see who is next.

| Increment | Delivers |
|---|---|
| Project Development 1 | **Account Feature**: registration, login/logout, role-based dashboards, user profiles |
| Project Development 2 | **Core feature: Queue Management**: the daily queue (F4) and visit status updates (F5) |

## Tech stack

- **Backend and frontend:** Django 5.2 (server-rendered Django templates)
- **Database:** PostgreSQL hosted on Supabase
- **Other:** Pillow (profile photos), python-dotenv and dj-database-url (settings from `.env`)

## User roles

| Role | How the account is created | What they do in the queue |
|---|---|---|
| **Patient** | Registers through the public sign-up form | Sees their queue number, status and people ahead; views their own visit history; cancels their own booking up to 2 hours ahead |
| **Receptionist** | Created with `createsuperuser` (every superuser is a Receptionist) | Adds walk-ins, checks booked patients in, marks no-shows, cancels bookings, sees every doctor's queue |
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
   This creates two doctors (`dr.santos`, `dr.reyes`) with Monday–Saturday 8 AM–5 PM schedules, a patient account (`patient.juan`), a walk-in patient without an account, and a booking for today. All demo accounts use the password `ClinicQ-Test-2026`.

8. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000.

## Setting up doctors

Log in to http://127.0.0.1:8000/admin/ as a Receptionist:
1. **Users → Add user**: create the account with **Role** set to *Doctor*.
2. **Doctors → Add doctor**: link that user and fill in specialization and PRC license number. Add the weekly schedule in the same form.

## Running the tests

```bash
python manage.py test accounts clinic --keepdb
```

Keep `--keepdb` when testing against Supabase. Its connection pooler briefly holds the test database open, so without the flag Django cannot drop and recreate it on the next run. The tests use a separate `test_postgres` database and never touch real data.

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
  forms.py             Walk-in form
  views.py, urls.py    Queue pages and actions for each role
  management/commands/seed_clinic.py   Demo data
  tests.py, test_status.py             Queue and status tests
config/                Django settings and root URLs
static/css/style.css   Site stylesheet
templates/             Base layout, account pages, dashboards, queue pages
```
