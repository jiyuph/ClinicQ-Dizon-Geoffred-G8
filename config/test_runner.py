"""
ISS-04: makes a plain `python manage.py test` work on Supabase.

Supabase's connection pooler keeps the test database open for a moment
after a run, so Django cannot drop it and the next run fails. This runner
always keeps the test database between runs (the same as passing
--keepdb). Each test still runs inside a transaction that is rolled back,
so no test data is left behind, and new migrations are applied to the
kept database at the start of every run.
"""

from django.test.runner import DiscoverRunner


class KeepDatabaseTestRunner(DiscoverRunner):
    def __init__(self, *args, **kwargs):
        kwargs["keepdb"] = True
        super().__init__(*args, **kwargs)
