"""An email address names one account however its letters are typed."""

# ---- External imports ----
from django.contrib.auth import authenticate
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import TestCase, TransactionTestCase
from django.urls import reverse

# ---- Internal imports ----
from accounts.models import User
from test_support.factories import OWNER_PASSWORD, make_user

# ---- Constants ----
BEFORE_CONSTRAINT = [("accounts", "0004_drop_unused_reset_token")]
AFTER_CONSTRAINT = [("accounts", "0005_unique_email_ignoring_case")]


# ---- Public API ----
class LoginIgnoresCaseTests(TestCase):
    def setUp(self):
        self.user = make_user("Ana.Perez@tuchin.co")

    def test_any_combination_of_case_logs_in_to_the_same_account(self):
        for typed in ("ana.perez@tuchin.co", "ANA.PEREZ@TUCHIN.CO", "Ana.Perez@tuchin.co"):
            with self.subTest(typed=typed):
                self.client.logout()
                self.client.post(
                    reverse("accounts:login"), {"email": typed, "password": OWNER_PASSWORD}
                )
                self.assertEqual(self.client.session.get("_auth_user_id"), str(self.user.pk))

    def test_a_wrong_password_is_still_refused(self):
        self.assertIsNone(authenticate(username="ana.perez@tuchin.co", password="wrong-password"))

    def test_wildcards_in_the_address_match_nothing_else(self):
        self.assertIsNone(authenticate(username="ana_perez@tuchin.co", password=OWNER_PASSWORD))

    def test_the_address_is_kept_as_it_was_written(self):
        self.user.refresh_from_db()

        self.assertEqual(self.user.email, "Ana.Perez@tuchin.co")


class DuplicateIgnoringCaseTests(TestCase):
    def test_the_database_refuses_an_address_that_differs_only_in_case(self):
        make_user("Ana.Perez@tuchin.co")

        with self.assertRaises(IntegrityError), transaction.atomic():
            make_user("ana.perez@tuchin.co")

        self.assertEqual(User.objects.count(), 1)


class MigrationTests(TransactionTestCase):
    """The constraint arrives only where no two accounts already break it."""

    def setUp(self):
        self._migrate(BEFORE_CONSTRAINT)

    def tearDown(self):
        User.objects.all().delete()
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def _migrate(self, target):
        MigrationExecutor(connection).migrate(target)

    def _accounts(self):
        return list(User.objects.order_by("pk").values_list("pk", "email", "password"))

    def test_without_duplicates_it_applies_and_reverses(self):
        make_user("Ana.Perez@tuchin.co")
        make_user("luis@tuchin.co")
        before = self._accounts()

        self._migrate(AFTER_CONSTRAINT)
        self.assertEqual(self._accounts(), before)
        with self.assertRaises(IntegrityError), transaction.atomic():
            make_user("LUIS@tuchin.co")

        self._migrate(BEFORE_CONSTRAINT)
        self.assertEqual(self._accounts(), before)
        make_user("LUIS@tuchin.co")

    def test_with_duplicates_it_stops_names_them_and_touches_nothing(self):
        first = make_user("Ana.Perez@tuchin.co")
        second = make_user("ana.perez@tuchin.co")
        make_user("luis@tuchin.co")
        before = self._accounts()

        with self.assertRaises(RuntimeError) as stopped:
            self._migrate(AFTER_CONSTRAINT)

        self.assertIn(f"#{first.pk}, #{second.pk}", str(stopped.exception))
        # The message ends up in deployment logs, so it carries no addresses.
        self.assertNotIn("@", str(stopped.exception))
        self.assertEqual(self._accounts(), before)
        applied = MigrationExecutor(connection).loader.applied_migrations
        self.assertNotIn(AFTER_CONSTRAINT[0], applied)
