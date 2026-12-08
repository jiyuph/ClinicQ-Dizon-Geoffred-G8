#!/usr/bin/env bash
# Render runs this on every deploy (Build Command: ./build.sh).
# Render's free tier has no shell, so migrations and the test accounts run here.
set -o errexit  # stop the deploy if any step fails

pip install -r requirements.txt

# Copy CSS and admin files into staticfiles/ for WhiteNoise to serve
python manage.py collectstatic --no-input

# Apply every migration to the hosted Supabase database
python manage.py migrate --no-input

# Test account per role and demo data; resets the test passwords each deploy
python manage.py seed_clinic --reset-passwords
