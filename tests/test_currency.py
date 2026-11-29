from decimal import Decimal
from django.template import Context, Template
from django.test import SimpleTestCase

from core.templatetags.currency import vnd, vnd_clean, vnd_signed


class CurrencyFilterTests(SimpleTestCase):
    def test_vnd_filter_direct(self):
        self.assertEqual(vnd(30000), "30.000 đ")
        self.assertEqual(vnd(0), "0 đ")
        self.assertEqual(vnd(None), "0 đ")
        self.assertEqual(vnd(""), "0 đ")
        self.assertEqual(vnd(-15000), "-15.000 đ")
        self.assertEqual(vnd(Decimal("100000")), "100.000 đ")
        self.assertEqual(vnd(2500000), "2.500.000 đ")

    def test_vnd_filter_custom_symbol(self):
        self.assertEqual(vnd(30000, "VNĐ"), "30.000 VNĐ")
        self.assertEqual(vnd(30000, ""), "30.000")

    def test_vnd_signed_filter_direct(self):
        self.assertEqual(vnd_signed(50000), "+50.000 đ")
        self.assertEqual(vnd_signed(-30000), "-30.000 đ")
        self.assertEqual(vnd_signed(0), "0 đ")
        self.assertEqual(vnd_signed(None), "0 đ")

    def test_vnd_clean_filter_direct(self):
        self.assertEqual(vnd_clean(30000), "30.000")
        self.assertEqual(vnd_clean(1500000), "1.500.000")

    def test_vnd_in_template_rendering(self):
        tmpl = Template("{% load currency %}{{ val|vnd }}")
        rendered = tmpl.render(Context({"val": 50000}))
        self.assertEqual(rendered, "50.000 đ")

    def test_vnd_builtin_without_load(self):
        tmpl = Template("{{ val|vnd }}")
        rendered = tmpl.render(Context({"val": 30000}))
        self.assertEqual(rendered, "30.000 đ")

    def test_vnd_signed_in_template(self):
        tmpl = Template("{{ pos|vnd_signed }} / {{ neg|vnd_signed }}")
        rendered = tmpl.render(Context({"pos": 50000, "neg": -30000}))
        self.assertEqual(rendered, "+50.000 đ / -30.000 đ")
