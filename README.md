# ClinicQ

ClinicQ is a clinic queue and appointment system built with Django. Patients register and join the clinic queue, receptionists manage accounts and check patients in, and doctors see the patients waiting for them.

This first phase delivers the **Account Feature**: registration, login/logout, role-based dashboards, and user profiles.

## Tech stack

- **Backend and frontend:** Django 5.2 (server-rendered Django templates)
- **Database:** PostgreSQL hosted on Supabase
- **Other:** Pillow (profile photos), python-dotenv and dj-database-url (settings from `.env`)

## User roles

| Role | How the account is created | Dashboard |
|---|---|---|
| **Patient** | Registers through the public sign-up form | Queue status, appointments, profile summary |
| **Receptionist** | Created with `createsuperuser` (every superuser is a Receptionist) | Account counts, newest patients, link to account management |
| **Doctor** | Created by a receptionist in the admin site (`/admin/`) | Patient queue, today's appointments, profile summary |

Each user is sent to their own dashboard after logging in. Opening another role's dashboard URL returns an "Access denied" page.

## Features

- **Registration:** required fields, valid email format, unique username and email (case-insensitive), password confirmation, Django's password strength rules, and contact numbers in `09XXXXXXXXX` format. Passwords are hashed by Django's authentication system.
- **Login / logout:** an error message for invalid credentials, logout that ends the session, and protected pages that redirect logged-out users to the login page.
- **Role-based dashboards:** separate content and navigation for each role, enforced on the server.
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

7. **Run the development server**
   ```bash
   python manage.py runserver
   ```
   Open http://127.0.0.1:8000.

## Creating Doctor accounts

Log in to http://127.0.0.1:8000/admin/ as a Receptionist, open **Users → Add user**, and set **Role** to *Doctor*.

## Running the tests

```bash
python manage.py test accounts --keepdb
```

Keep `--keepdb` when testing against Supabase. Its connection pooler briefly holds the test database open, so without the flag Django cannot drop and recreate it on the next run. The tests use a separate `test_postgres` database and never touch real data.

## Project structure

```
accounts/              Custom user model, forms, views, role decorator, tests
  decorators.py        role_required: blocks users from other roles' pages
  forms.py             Registration, login, and profile forms
  models.py            User model with Patient / Receptionist / Doctor roles
config/                Django settings and root URLs
static/css/style.css   Site stylesheet
templates/             Base layout, account pages, and dashboards
```
