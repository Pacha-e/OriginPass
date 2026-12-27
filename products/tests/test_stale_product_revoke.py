"""A revocation must sign the row as it is stored, not as this copy remembers it.

`revoke` read only the status under the lock and signed with the other fields
of the copy in hand. A copy loaded before an edit still carried the old name,
so the row came out revoked with a signature over a name it no longer had, and
the public verifier would report an honest passport as altered.
"""

# ---- External imports ----
from django.test import TestCase

# ---- Internal imports ----
from products.models import Product, ProductStatus
from test_support.factories import make_admin, make_company, make_product, make_user


# ---- Public API ----
class StaleProductRevokeTests(TestCase):
    def setUp(self):
        owner = make_user(email="maker@tuchin.co")
        self.product = make_product(company=make_company(owner=owner, status="APPROVED"))
        self.admin = make_admin()

    def test_a_revocation_from_a_copy_loaded_before_an_edit_keeps_the_signature_valid(self):
        stale = Product.objects.get(pk=self.product.pk)
        fresh = Product.objects.get(pk=self.product.pk)
        fresh.name = "Sombrero vueltiao 21 vueltas, edicion"
        fresh.save_edits(["name"])

        stale.revoke(actor=self.admin, reason="Counterfeit reports")

        stored = Product.objects.get(pk=self.product.pk)
        self.assertEqual(stored.status, ProductStatus.REVOKED)
        self.assertEqual(stored.name, "Sombrero vueltiao 21 vueltas, edicion")
        self.assertTrue(stored.is_intact)
