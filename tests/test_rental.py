from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import set_setting
from providers.fivesim import ProviderError
from rental.models import PhoneRental
from rental.services import (
    MAX_PENDING_RENTALS,
    RentalError,
    cancel_rental,
    get_roblox_countries,
    rent_number,
    sync_pending_rentals,
)
from wallet.models import Transaction
from wallet.services import apply as wallet_apply

User = get_user_model()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    FIVESIM_API_KEY="test-5sim-key",
    FIVESIM_COUNTRY="usa",
    FIVESIM_OPERATOR="any",
    FIVESIM_PRODUCT="roblox",
)
class RentalTests(TestCase):
    def setUp(self):
        cache.clear()
        set_setting("rent_price_vnd", "30000")
        set_setting("max_cost_rub", "50")
        set_setting("maintenance_mode", "false")
        self.user_a = User.objects.create_user(username="renter_a", password="StrongPassword123!")
        self.user_b = User.objects.create_user(username="renter_b", password="StrongPassword123!")

    def _mock_prices(self, count=10, cost=15):
        return {"usa": {"roblox": {"any": {"count": count, "cost": cost}}}}

    def test_rent_number_insufficient_balance_does_not_call_fivesim(self):
        wallet_apply(self.user_a, 10000, Transaction.Type.TOPUP_MANUAL, note="Small")
        with patch("rental.services.FiveSimClient") as mock_cls:
            with self.assertRaises(RentalError):
                rent_number(self.user_a)
            mock_cls.return_value.buy.assert_not_called()
            mock_cls.return_value.get_prices.assert_not_called()

        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 10000)
        self.assertEqual(PhoneRental.objects.count(), 0)

    def test_rent_number_success_deducts_and_creates_rental(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        expires_str = (timezone.now() + timedelta(minutes=15)).isoformat()

        mock_client = MagicMock()
        mock_client.get_prices.return_value = self._mock_prices()
        mock_client.buy.return_value = {
            "id": 987654,
            "phone": "+12025550199",
            "price": 15.5,
            "expires": expires_str,
            "status": "PENDING",
        }

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            rental = rent_number(self.user_a)

        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 20000)
        self.assertEqual(rental.provider_order_id, 987654)
        self.assertEqual(rental.phone, "+12025550199")
        self.assertEqual(rental.status, PhoneRental.Status.PENDING)
        self.assertEqual(rental.price_charged, 30000)
        self.assertEqual(
            Transaction.objects.filter(user=self.user_a, type=Transaction.Type.RENT_PHONE).count(),
            1,
        )

    def test_rent_number_provider_error_refunds_immediately(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")

        mock_client = MagicMock()
        mock_client.get_prices.return_value = self._mock_prices()
        mock_client.buy.side_effect = ProviderError("5sim down")

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            with self.assertRaises(RentalError) as ctx:
                rent_number(self.user_a)
            self.assertIn("Không thể thuê số từ nhà cung cấp lúc này", str(ctx.exception))

        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 50000)
        rental = PhoneRental.objects.get(user=self.user_a)
        self.assertEqual(rental.status, PhoneRental.Status.FAILED)
        self.assertEqual(
            Transaction.objects.filter(user=self.user_a, type=Transaction.Type.REFUND).count(),
            1,
        )

    def test_rent_number_provider_error_staff_sees_detail(self):
        staff_user = User.objects.create_user(
            username="staff_user", password="StrongPassword123!", is_staff=True
        )
        wallet_apply(staff_user, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")

        mock_client = MagicMock()
        mock_client.get_prices.return_value = self._mock_prices()
        mock_client.buy.side_effect = ProviderError("5sim: No free phones")

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            with self.assertRaises(RentalError) as ctx:
                rent_number(staff_user)
            self.assertIn("5sim: No free phones", str(ctx.exception))

    def test_max_3_pending_rentals_enforced(self):
        wallet_apply(self.user_a, 200000, Transaction.Type.TOPUP_MANUAL, note="Rich")
        for i in range(MAX_PENDING_RENTALS):
            PhoneRental.objects.create(
                user=self.user_a,
                provider_order_id=100 + i,
                phone=f"+1202555010{i}",
                price_charged=30000,
                status=PhoneRental.Status.PENDING,
            )

        with patch("rental.services.FiveSimClient") as mock_cls:
            with self.assertRaises(RentalError):
                rent_number(self.user_a)
            mock_cls.return_value.buy.assert_not_called()

    def test_api_rental_status_updates_sms(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=555111,
            phone="+12025550155",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {
            "id": 555111,
            "status": "RECEIVED",
            "sms": [{"code": "789123", "text": "Your Roblox code is 789123"}],
        }

        self.client.force_login(self.user_a)
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            resp = self.client.get(reverse("rental:api_status", args=[rental.pk]))

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertEqual(data["status"], PhoneRental.Status.RECEIVED)
        self.assertEqual(data["sms_code"], "789123")
        self.assertEqual(data["display_phone"], "2025550155")
        self.assertEqual(data["phone"], "+12025550155")
        rental.refresh_from_db()
        self.assertEqual(rental.status, PhoneRental.Status.RECEIVED)
        self.assertEqual(rental.sms_code, "789123")

    def test_cancel_before_sms_refunds_once_and_is_idempotent(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        wallet_apply(self.user_a, -30000, Transaction.Type.RENT_PHONE, note="Rent")
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=777222,
            phone="+12025550177",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        mock_client = MagicMock()
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            canceled = cancel_rental(rental.pk, self.user_a)

        self.assertEqual(canceled.status, PhoneRental.Status.CANCELED)
        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 50000)
        self.assertEqual(
            Transaction.objects.filter(user=self.user_a, type=Transaction.Type.REFUND).count(),
            1,
        )

        # Second cancel must fail and NOT refund again
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            with self.assertRaises(RentalError):
                cancel_rental(rental.pk, self.user_a)

        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 50000)
        self.assertEqual(
            Transaction.objects.filter(user=self.user_a, type=Transaction.Type.REFUND).count(),
            1,
        )

    def test_cancel_after_sms_fails(self):
        wallet_apply(self.user_a, 20000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=888333,
            phone="+12025550188",
            price_charged=30000,
            status=PhoneRental.Status.RECEIVED,
            sms_code="123456",
            sms_text="Code 123456",
        )
        with patch("rental.services.FiveSimClient") as mock_cls:
            with self.assertRaises(RentalError):
                cancel_rental(rental.pk, self.user_a)
            mock_cls.return_value.cancel.assert_not_called()

        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 20000)

    def test_sync_pending_rentals_refunds_expired_orders(self):
        wallet_apply(self.user_a, 10000, Transaction.Type.TOPUP_MANUAL, note="Remaining")
        expired_rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=999001,
            phone="+12025550100",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() - timedelta(minutes=1),
        )
        active_rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=999002,
            phone="+12025550101",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        mock_client = MagicMock()
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            result = sync_pending_rentals()

        self.assertEqual(result["expired_refunded"], 1)
        expired_rental.refresh_from_db()
        active_rental.refresh_from_db()
        self.user_a.refresh_from_db()
        self.assertEqual(expired_rental.status, PhoneRental.Status.TIMEOUT)
        self.assertEqual(active_rental.status, PhoneRental.Status.PENDING)
        self.assertEqual(self.user_a.balance, 40000)
        mock_client.cancel.assert_called_once_with(999001)

    def test_idor_user_b_cannot_access_user_a_rental(self):
        rental_a = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=444555,
            phone="+12025550144",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )

        self.client.force_login(self.user_b)
        with patch("rental.services.FiveSimClient"):
            detail_resp = self.client.get(reverse("rental:detail", args=[rental_a.pk]))
            api_resp = self.client.get(reverse("rental:api_status", args=[rental_a.pk]))
            cancel_resp = self.client.post(reverse("rental:cancel", args=[rental_a.pk]))
            finish_resp = self.client.post(reverse("rental:finish", args=[rental_a.pk]))

        self.assertEqual(detail_resp.status_code, 404)
        self.assertEqual(api_resp.status_code, 404)
        self.assertEqual(cancel_resp.status_code, 404)
        self.assertEqual(finish_resp.status_code, 404)

    def test_display_phone_property(self):
        r1 = PhoneRental(phone="+12193421435", country="usa")
        self.assertEqual(r1.display_phone, "2193421435")

        r2 = PhoneRental(phone="12193421435", country="US")
        self.assertEqual(r2.display_phone, "2193421435")

        r3 = PhoneRental(phone="+447911123456", country="uk")
        self.assertEqual(r3.display_phone, "+447911123456")

        r4 = PhoneRental(phone="", country="usa")
        self.assertEqual(r4.display_phone, "")

        r5 = PhoneRental(phone="+447911123456", country="england")
        self.assertEqual(r5.display_phone, "+447911123456")

        r6 = PhoneRental(phone="+14165550123", country="canada")
        self.assertEqual(r6.display_phone, "4165550123")

        r7 = PhoneRental(phone="+12345678901", country="england")
        self.assertEqual(r7.display_phone, "+12345678901")

    def test_country_display_property(self):
        self.assertEqual(PhoneRental(country="usa").country_display, "Mỹ (+1)")
        self.assertEqual(PhoneRental(country="england").country_display, "Anh (+44)")
        self.assertEqual(PhoneRental(country="czech").country_display, "Séc (+420)")
        self.assertEqual(PhoneRental(country="narnia").country_display, "Narnia")

    def test_check_rental_status_recovers_received_without_code(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=666777,
            phone="+12025550166",
            price_charged=30000,
            status=PhoneRental.Status.RECEIVED,
            sms_code="",
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {
            "id": 666777,
            "status": "RECEIVED",
            "sms": [{"code": "654321", "text": "Roblox code: 654321"}],
        }
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            from rental.services import check_rental_status
            updated = check_rental_status(rental.pk, user=self.user_a)

        self.assertEqual(updated.sms_code, "654321")
        self.assertEqual(updated.status, PhoneRental.Status.RECEIVED)

    def test_check_rental_status_does_not_mark_received_if_code_missing(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=666888,
            phone="+12025550188",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {
            "id": 666888,
            "status": "RECEIVED",
            "sms": [],
        }
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            from rental.services import check_rental_status
            updated = check_rental_status(rental.pk, user=self.user_a)

        self.assertEqual(updated.sms_code, "")
        self.assertEqual(updated.status, PhoneRental.Status.PENDING)

    def test_detail_view_renders_display_phone_and_badge(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=555333,
            phone="+12193421435",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {"id": 555333, "status": "PENDING"}
        self.client.force_login(self.user_a)
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            resp = self.client.get(reverse("rental:detail", args=[rental.pk]))

        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "2193421435")
        self.assertContains(resp, "Mã quốc gia Mỹ +1 đã được chọn sẵn trên Roblox")

    def test_detail_view_removes_manual_finish_button_and_shows_success_state(self):
        # 1. PENDING order: has cancel button, no finish button
        pending_rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=555441,
            phone="+12193421441",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {"id": 555441, "status": "PENDING"}
        self.client.force_login(self.user_a)
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            resp = self.client.get(reverse("rental:detail", args=[pending_rental.pk]))

        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Hoàn tất đơn")
        self.assertContains(resp, "Hủy đơn &amp; Nhận hoàn tiền")

        # 2. RECEIVED order with OTP: no finish button, has success badge
        received_rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=555442,
            phone="+12193421442",
            price_charged=30000,
            status=PhoneRental.Status.RECEIVED,
            sms_code="456789",
            sms_text="Your code is 456789",
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            resp = self.client.get(reverse("rental:detail", args=[received_rental.pk]))

        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, "Hoàn tất đơn")
        self.assertContains(resp, "Đã nhận mã - Đơn thành công")
        self.assertContains(resp, "Đơn hoàn tất thành công")
        self.assertContains(resp, "456789")

    def test_check_rental_status_auto_finishes_provider_order_on_otp(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=777999,
            phone="+12193421999",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {
            "id": 777999,
            "status": "RECEIVED",
            "sms": [{"code": "987123", "text": "Code 987123"}],
        }
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            from rental.services import check_rental_status
            updated = check_rental_status(rental.pk, user=self.user_a)

        self.assertEqual(updated.sms_code, "987123")
        self.assertEqual(updated.status, PhoneRental.Status.RECEIVED)
        mock_client.finish.assert_called_once_with(777999)

    def test_get_roblox_countries_parsing_and_sorting(self):
        set_setting("max_cost_rub", "1.0")
        mock_client = MagicMock()
        mock_client.get_prices.return_value = {
            "roblox": {
                "czech": {
                    "virtual58": {"count": 735, "cost": 0.1, "rate": 77.08},
                },
                "usa": {
                    "virtual63": {"count": 2043, "cost": 0.0918, "rate": 96.91},
                },
                "england": {
                    "virtual59": {"count": 49865, "cost": 0.0756, "rate": 90.55},
                    "virtual99": {"count": 0, "cost": 0.05, "rate": 99.0},
                },
                "expensive": {
                    "virtual1": {"count": 100, "cost": 5.0, "rate": 99.9},
                },
            }
        }
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            countries = get_roblox_countries()

        self.assertEqual([c["slug"] for c in countries], ["usa", "england", "czech"])
        self.assertEqual(countries[0]["name"], "Mỹ (+1)")
        self.assertEqual(countries[0]["best_operator"], "virtual63")
        self.assertEqual(countries[1]["name"], "Anh (+44)")
        self.assertEqual(countries[1]["count"], 49865)
        mock_client.get_prices.assert_called_once_with(country=None, product="roblox")

    def test_rent_number_smart_fallback_on_no_free_phones(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        expires_str = (timezone.now() + timedelta(minutes=15)).isoformat()

        mock_client = MagicMock()
        mock_client.get_prices.return_value = {
            "roblox": {
                "usa": {"virtual63": {"count": 10, "cost": 0.09, "rate": 96.0}},
                "england": {"virtual59": {"count": 500, "cost": 0.07, "rate": 90.0}},
            }
        }
        mock_client.buy.side_effect = [
            ProviderError("5sim trả về lỗi HTTP 400: no free phones"),
            {
                "id": 222333,
                "phone": "+447911123456",
                "country": "england",
                "operator": "virtual59",
                "price": 0.07,
                "expires": expires_str,
                "status": "PENDING",
            },
        ]

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            rental = rent_number(self.user_a, mode="smart")

        self.assertEqual(mock_client.buy.call_count, 2)
        self.assertEqual(rental.country, "england")
        self.assertEqual(rental.operator, "virtual59")
        self.assertEqual(rental.phone, "+447911123456")
        self.assertEqual(rental.display_phone, "+447911123456")
        self.assertEqual(rental.price_charged, 30000)
        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 20000)

    def test_rent_number_smart_does_not_retry_on_balance_error(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        mock_client = MagicMock()
        mock_client.get_prices.return_value = {
            "roblox": {
                "usa": {"virtual63": {"count": 10, "cost": 0.09, "rate": 96.0}},
                "england": {"virtual59": {"count": 500, "cost": 0.07, "rate": 90.0}},
            }
        }
        mock_client.buy.side_effect = ProviderError("5sim trả về lỗi HTTP 400: not enough user balance")

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            with self.assertRaises(RentalError):
                rent_number(self.user_a, mode="smart")

        self.assertEqual(mock_client.buy.call_count, 1)
        self.user_a.refresh_from_db()
        self.assertEqual(self.user_a.balance, 50000)

    def test_rent_number_manual_country_success_and_invalid_country(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        expires_str = (timezone.now() + timedelta(minutes=15)).isoformat()

        mock_client = MagicMock()
        mock_client.get_prices.return_value = {
            "roblox": {
                "usa": {"virtual63": {"count": 10, "cost": 0.09, "rate": 96.0}},
                "england": {"virtual59": {"count": 500, "cost": 0.07, "rate": 90.0}},
            }
        }
        mock_client.buy.return_value = {
            "id": 333444,
            "phone": "+447911123456",
            "country": "england",
            "operator": "virtual59",
            "price": 0.07,
            "expires": expires_str,
            "status": "PENDING",
        }

        with patch("rental.services.FiveSimClient", return_value=mock_client):
            with self.assertRaises(RentalError):
                rent_number(self.user_a, mode="manual", country="france")
            mock_client.buy.assert_not_called()

            rental = rent_number(self.user_a, mode="manual", country="england")

        mock_client.buy.assert_called_once_with("england", "virtual59", "roblox")
        self.assertEqual(rental.country, "england")
        self.assertEqual(rental.display_phone, "+447911123456")

    def test_detail_view_non_us_shows_country_hint(self):
        rental = PhoneRental.objects.create(
            user=self.user_a,
            provider_order_id=555777,
            country="england",
            phone="+447911123456",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
            expires_at=timezone.now() + timedelta(minutes=10),
        )
        mock_client = MagicMock()
        mock_client.check.return_value = {"id": 555777, "status": "PENDING"}
        self.client.force_login(self.user_a)
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            resp = self.client.get(reverse("rental:detail", args=[rental.pk]))

        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "+447911123456")
        self.assertContains(resp, "Chọn quốc gia Anh (+44) trên Roblox khi nhập số")

    def test_rent_view_get_and_post_manual_country(self):
        wallet_apply(self.user_a, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        expires_str = (timezone.now() + timedelta(minutes=15)).isoformat()
        mock_client = MagicMock()
        mock_client.get_prices.return_value = {
            "roblox": {
                "england": {"virtual59": {"count": 500, "cost": 0.07, "rate": 90.0}},
            }
        }
        mock_client.buy.return_value = {
            "id": 444555,
            "phone": "+447911123456",
            "country": "england",
            "operator": "virtual59",
            "price": 0.07,
            "expires": expires_str,
            "status": "PENDING",
        }

        self.client.force_login(self.user_a)
        with patch("rental.services.FiveSimClient", return_value=mock_client):
            get_resp = self.client.get(reverse("rental:rent"))
            self.assertEqual(get_resp.status_code, 200)
            self.assertContains(get_resp, "Smart Buy")
            self.assertContains(get_resp, "Anh (+44)")

            post_resp = self.client.post(
                reverse("rental:rent"),
                {"mode": "manual", "country": "england"},
            )
        self.assertEqual(post_resp.status_code, 302)
        rental = PhoneRental.objects.get(user=self.user_a)
        self.assertEqual(rental.country, "england")
