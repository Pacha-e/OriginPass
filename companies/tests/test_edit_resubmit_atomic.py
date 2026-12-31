"""An edit and its resubmission are one act: both land, or neither does.

The view saved the form and then asked for the resubmission, outside any common
transaction. If the application was decided between the two, the new details
stayed written on a company nobody had reviewed with them, and the refused
transition surfaced as a server error.
"""

# ---- External imports ----
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

# ---- Internal imports ----
from companies.forms import CompanyApplicationForm
from companies.models import Company, CompanyStatus
from test_support.factories import make_admin, make_company, make_user

from .payloads import COMMERCIAL_APPLICATION


# ---- Public API ----
class EditResubmitAtomicTests(TestCase):
    def setUp(self):
        self.owner = make_user(email="maker@tuchin.co")
        self.company = make_company(owner=self.owner, status=CompanyStatus.REJECTED)
        self.admin = make_admin()
        self.client.force_login(self.owner)

    def test_an_edit_refused_at_resubmission_leaves_the_stored_details_alone(self):
        original_name = self.company.legal_name
        real_is_valid = CompanyApplicationForm.is_valid

        def is_valid_after_a_decision_elsewhere(form):
            # The owner resubmits from another tab and the admin approves,
            # after this request loaded the row and before it writes.
            other = Company.objects.get(pk=self.company.pk)
            other.resubmit(actor=self.owner)
            other.approve(actor=self.admin)
            return real_is_valid(form)

        with patch.object(CompanyApplicationForm, "is_valid", is_valid_after_a_decision_elsewhere):
            response = self.client.post(
                reverse("companies:application_edit"),
                COMMERCIAL_APPLICATION | {"legal_name": "Nombre que nadie reviso SAS"},
            )

        self.assertEqual(response.status_code, 403)
        self.company.refresh_from_db()
        self.assertEqual(self.company.status, CompanyStatus.APPROVED)
        self.assertEqual(self.company.legal_name, original_name)
