from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class AccountsAndMiddlewareTests(TestCase):
    def setUp(self):
        cache.clear()
        self.password = "StrongPass123!"
        self.user = User.objects.create_user(
            username="alice_01",
            password=self.password,
            email="alice@example.com",
        )

    def test_register_creates_user_and_logs_in(self):
        resp = self.client.post(
            reverse("accounts:register"),
            {
                "username": "new_user99",
                "email": "new@example.com",
                "password": "ValidPassword123!",
                "password_confirm": "ValidPassword123!",
            },
        )
        self.assertRedirects(resp, reverse("core:home"))
        created = User.objects.get(username="new_user99")
        self.assertEqual(created.email, "new@example.com")
        self.assertEqual(int(self.client.session.get("_auth_user_id")), created.pk)

    def test_login_success_and_invalid_password(self):
        bad_resp = self.client.post(
            reverse("accounts:login"),
            {"username": "alice_01", "password": "WrongPassword!"},
        )
        self.assertEqual(bad_resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

        ok_resp = self.client.post(
            reverse("accounts:login"),
            {"username": "alice_01", "password": self.password},
        )
        self.assertRedirects(ok_resp, reverse("core:home"))
        self.assertEqual(int(self.client.session.get("_auth_user_id")), self.user.pk)

    def test_change_password_clears_must_change_password(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        self.client.force_login(self.user)

        new_pw = "NewStrongPass456!"
        resp = self.client.post(
            reverse("accounts:account"),
            {
                "old_password": self.password,
                "new_password1": new_pw,
                "new_password2": new_pw,
            },
        )
        self.assertRedirects(resp, reverse("accounts:account"))
        self.user.refresh_from_db()
        self.assertFalse(self.user.must_change_password)
        self.assertTrue(self.user.check_password(new_pw))

    def test_locked_user_middleware_logs_out_and_redirects_to_login(self):
        self.client.force_login(self.user)
        self.user.is_locked = True
        self.user.locked_reason = "Vi phạm quy định"
        self.user.save(update_fields=["is_locked", "locked_reason"])

        resp = self.client.get(reverse("core:home"))
        self.assertRedirects(resp, reverse("accounts:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_must_change_password_middleware_forces_account_page(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        self.client.force_login(self.user)

        # Blocked from home / topup
        resp = self.client.get(reverse("core:home"))
        self.assertRedirects(resp, reverse("accounts:account"))

        # Allowed on account page itself
        acc_resp = self.client.get(reverse("accounts:account"))
        self.assertEqual(acc_resp.status_code, 200)

        # Allowed on healthz
        hz_resp = self.client.get(reverse("core:healthz"))
        self.assertEqual(hz_resp.status_code, 200)

        # Allowed to logout
        out_resp = self.client.get(reverse("accounts:logout"))
        self.assertRedirects(out_resp, reverse("accounts:login"))
