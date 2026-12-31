"""A creation and its entry in the trail are one act: both land, or neither does.

Registering a product and submitting a company application saved the object
and then recorded it, outside any common transaction. When the record could
not be written (two writers reaching the trail together is enough), the object
stayed stored with no entry saying where it came from.
"""

# ---- External imports ----
from unittest.mock import patch

from django.db import IntegrityError
from django.test import TestCase
from django.urls import reverse

# ---- Internal imports ----
from accounts.models import Role
from companies.models import Company
from companies.tests.payloads import ARTISAN_APPLICATION
from products.models import Product
from test_support.factories import make_approved_company, make_user

# ---- Constants ----
VALID_PRODUCT = {
    "name": "Sombrero vueltiao 21 vueltas",
    "description": "Hand woven over three weeks.",
    "category": "Headwear",
    "origin": "Tuchin, Cordoba",
}
TRAIL_REFUSED = IntegrityError("another writer linked to the same entry")


# ---- Public API ----
class CreationRecordedOrNotAtAllTests(TestCase):
    def setUp(self):
        # The failure is the point; the test reads what was left behind.
        self.client.raise_request_exception = False

    def test_a_product_whose_record_fails_is_not_left_stored(self):
        company = make_approved_company(email="weaver@tuchin.co")
        self.client.force_login(company.owner)

        with patch("products.views.AuditEntry.record", side_effect=TRAIL_REFUSED):
            response = self.client.post(reverse("products:product_create"), VALID_PRODUCT)

        self.assertEqual(response.status_code, 500)
        self.assertFalse(Product.objects.exists())

    def test_an_application_whose_record_fails_is_not_left_stored(self):
        owner = make_user(email="maker@tuchin.co")
        self.client.force_login(owner)

        with patch("companies.views.AuditEntry.record", side_effect=TRAIL_REFUSED):
            response = self.client.post(
                reverse("companies:application_create"), ARTISAN_APPLICATION
            )

        self.assertEqual(response.status_code, 500)
        self.assertFalse(Company.objects.exists())
        owner.refresh_from_db()
        self.assertNotEqual(owner.role, Role.COMPANY)
