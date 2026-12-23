from django.test import SimpleTestCase
from django.urls import reverse

from .tarifario import POR_CODIGO


class PreciosTest(SimpleTestCase):
    def test_oferta(self):
        response = self.client.get(reverse("core:home"), {"cotizar": "TG31"})
        self.assertEqual(len(POR_CODIGO), 35)
        for codigo in POR_CODIGO:
            self.assertContains(response, f"?cotizar={codigo}#contacto")
        initial = response.context["contact_form"].initial
        self.assertIn("Mantención web", initial["message"])
        self.assertIn("$49.900", initial["message"])
