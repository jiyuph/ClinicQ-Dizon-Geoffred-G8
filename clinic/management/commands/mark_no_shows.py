"""
ISS-02: applies the automatic no-show rule (BR-13) on a timer, so bookings
become No-show even when nobody opens a queue page.

    python manage.py mark_no_shows

Schedule it every 5 minutes during clinic hours, for example with Windows
Task Scheduler (see README, "Automatic no-shows"). The queue pages still
apply the rule when they are opened, so the queue is never out of date.
"""

from django.core.management.base import BaseCommand

from clinic import status


class Command(BaseCommand):
    help = "Mark bookings that are 15 minutes past their slot and not checked in as No-show (BR-13)."

    def handle(self, *args, **options):
        marked = status.mark_overdue_no_shows()
        noun = "booking" if marked == 1 else "bookings"
        self.stdout.write(self.style.SUCCESS(f"{marked} {noun} marked as no-show."))
