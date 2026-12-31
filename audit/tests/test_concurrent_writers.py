"""Writers that reach the trail together wait for each other; none is refused.

The database rejects two entries linked to the same predecessor, so a writer
that reads the last entry before the one ahead has committed links to the wrong
one and its whole action fails. These need real connections and real commits,
hence `TransactionTestCase` and one thread per writer.
"""

# ---- External imports ----
import threading
import time

from django.db import connection, transaction
from django.test import TransactionTestCase

# ---- Internal imports ----
from audit.integrity import GENESIS
from audit.models import Action, AuditEntry
from companies.models import CompanyStatus
from test_support.factories import make_admin, make_company, make_user

# ---- Constants ----

WRITERS = 8
WAIT_SECONDS = 10


# ---- Public API ----
class ConcurrentWritersTests(TransactionTestCase):
    def setUp(self):
        self.admin = make_admin()

    def _start(self, actions):
        """Each action on its own thread and connection, and what they raise."""
        errors = []

        def run(action):
            try:
                action()
            except Exception as error:
                errors.append(f"{type(error).__name__}: {error}")
            finally:
                connection.close()

        threads = [threading.Thread(target=run, args=[action]) for action in actions]
        for thread in threads:
            thread.start()
        return threads, errors

    def _wait_until_a_writer_is_blocked(self):
        deadline = time.monotonic() + WAIT_SECONDS
        while time.monotonic() < deadline:
            with connection.cursor() as cursor:
                cursor.execute("SELECT count(*) FROM pg_locks WHERE NOT granted")
                if cursor.fetchone()[0]:
                    return
            time.sleep(0.02)
        self.fail("The second writer never waited for the first.")

    def _record(self, reason):
        return AuditEntry.record(
            actor=self.admin, action=Action.COMPANY_SUBMITTED, target=self.admin, reason=reason
        )

    def _record_second_while_first_is_open(self):
        with transaction.atomic():
            first = self._record("first")
            threads, errors = self._start([lambda: self._record("second")])
            self._wait_until_a_writer_is_blocked()
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        second = AuditEntry.objects.get(reason="second")
        self.assertEqual(second.previous_hash, first.entry_hash)
        self.assertEqual(AuditEntry.verify_chain(), (True, None))
        return first

    def test_a_writer_waits_for_the_one_ahead_and_links_to_it(self):
        earlier = self._record("earlier")

        first = self._record_second_while_first_is_open()

        self.assertEqual(first.previous_hash, earlier.entry_hash)

    def test_the_first_two_entries_of_an_empty_trail_do_not_collide(self):
        first = self._record_second_while_first_is_open()

        self.assertEqual(first.previous_hash, GENESIS)

    def test_decisions_taken_at_the_same_time_are_all_recorded(self):
        companies = [
            make_company(
                make_user(f"weaver{index}@tuchin.co"), registry_code=f"NIT-90000000{index}"
            )
            for index in range(WRITERS)
        ]
        barrier = threading.Barrier(WRITERS)

        def approve(company):
            barrier.wait()
            company.approve(actor=self.admin)

        threads, errors = self._start(
            [lambda company=company: approve(company) for company in companies]
        )
        for thread in threads:
            thread.join()

        self.assertEqual(errors, [])
        for company in companies:
            company.refresh_from_db()
            self.assertEqual(company.status, CompanyStatus.APPROVED)
        self.assertCountEqual(
            AuditEntry.objects.values_list("target_id", flat=True),
            [company.pk for company in companies],
        )
        self.assertEqual(AuditEntry.verify_chain(), (True, None))
