from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

User = get_user_model()


@override_settings(SECURE_SSL_REDIRECT=False)
class SmokeUrlTests(TestCase):
    URLS = [
        "/",
        "/register/",
        "/login/",
        "/account/",
        "/topup/card/",
        "/topup/bank/",
        "/topup/history/",
        "/rent/",
        "/rent/history/",
        "/transactions/",
        "/manage/",
    ]

    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user(
            username="smoke_staff",
            password="StrongPassword123!",
            is_staff=True,
        )

    def test_smoke_urls_anonymous(self):
        for path in self.URLS:
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertIn(resp.status_code, (200, 302), f"Unexpected status for {path}")

    def test_smoke_urls_authenticated_staff(self):
        self.client.force_login(self.staff)
        mock_client = MagicMock()
        mock_client.get_prices.return_value = {"usa": {"roblox": {"any": {"count": 5, "cost": 12}}}}
        mock_client.profile.return_value = {"balance": 500.0}

        with (
            patch("rental.services.FiveSimClient", return_value=mock_client),
            patch("providers.fivesim.FiveSimClient", return_value=mock_client),
        ):
            for path in self.URLS:
                with self.subTest(path=path):
                    resp = self.client.get(path)
                    self.assertIn(resp.status_code, (200, 302), f"Unexpected status for {path}")
