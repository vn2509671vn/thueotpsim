from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from manage_panel.models import AuditLog
from rental.models import PhoneRental
from topup.models import CardTopup
from wallet.models import Transaction
from wallet.services import apply as wallet_apply

User = get_user_model()


@override_settings(
    SECURE_SSL_REDIRECT=False,
    TICK_TOKEN="secret-tick-token-123",
)
class ManageAndCoreTests(TestCase):
    def setUp(self):
        cache.clear()
        self.staff = User.objects.create_user(
            username="admin_staff",
            password="StaffPassword123!",
            is_staff=True,
        )
        self.normal_user = User.objects.create_user(
            username="regular_user",
            password="UserPassword123!",
            is_staff=False,
        )

    def test_healthz_returns_200(self):
        resp = self.client.get(reverse("core:healthz"))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.content.decode("utf-8"), "OK")

    def test_internal_tick_auth(self):
        url = reverse("core:internal_tick")
        # Missing token
        resp_missing = self.client.post(url)
        self.assertEqual(resp_missing.status_code, 403)

        # Wrong token
        resp_wrong = self.client.post(url, HTTP_X_TICK_TOKEN="wrong-token")
        self.assertEqual(resp_wrong.status_code, 403)

        # Valid token
        with (
            patch("topup.services.sync_pending_cards", return_value={"checked": 0}) as mock_cards,
            patch("rental.services.sync_pending_rentals", return_value={"expired_refunded": 0}) as mock_rentals,
        ):
            resp_ok = self.client.post(url, HTTP_X_TICK_TOKEN="secret-tick-token-123")

        self.assertEqual(resp_ok.status_code, 200)
        data = resp_ok.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["results"]["cards"], {"checked": 0})
        self.assertEqual(data["results"]["rentals"], {"expired_refunded": 0})
        mock_cards.assert_called_once()
        mock_rentals.assert_called_once()

    def test_manage_blocks_non_staff(self):
        manage_url = reverse("manage_panel:dashboard")
        # Anonymous
        anon_resp = self.client.get(manage_url)
        self.assertEqual(anon_resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), anon_resp.url)

        # Authenticated non-staff
        self.client.force_login(self.normal_user)
        user_resp = self.client.get(manage_url)
        self.assertEqual(user_resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), user_resp.url)

    def test_staff_lock_and_unlock_user(self):
        self.client.force_login(self.staff)
        url = reverse("manage_panel:user_lock_toggle", args=[self.normal_user.pk])

        # Lock
        resp_lock = self.client.post(url, {"locked_reason": "Spam"})
        self.assertRedirects(resp_lock, reverse("manage_panel:user_detail", args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertTrue(self.normal_user.is_locked)
        self.assertEqual(self.normal_user.locked_reason, "Spam")
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.LOCK_USER,
            ).exists()
        )

        # Unlock
        resp_unlock = self.client.post(url, {})
        self.assertRedirects(resp_unlock, reverse("manage_panel:user_detail", args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertFalse(self.normal_user.is_locked)
        self.assertEqual(self.normal_user.locked_reason, "")
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.UNLOCK_USER,
            ).exists()
        )

    def test_staff_adjust_balance_creates_transaction_and_audit_log(self):
        self.client.force_login(self.staff)
        url = reverse("manage_panel:user_adjust_balance", args=[self.normal_user.pk])

        resp = self.client.post(
            url,
            {
                "amount": "50000",
                "is_bank_topup": "on",
                "note": "CK Discord 50k",
            },
        )
        self.assertRedirects(resp, reverse("manage_panel:user_detail", args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertEqual(self.normal_user.balance, 50000)
        tx = Transaction.objects.get(user=self.normal_user)
        self.assertEqual(tx.type, Transaction.Type.TOPUP_MANUAL)
        self.assertEqual(tx.amount, 50000)
        self.assertEqual(tx.created_by, self.staff)
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.ADJUST_BALANCE,
            ).exists()
        )

    def test_staff_reset_password_sets_must_change_password(self):
        self.client.force_login(self.staff)
        old_hash = self.normal_user.password
        url = reverse("manage_panel:user_reset_password", args=[self.normal_user.pk])

        resp = self.client.post(url)
        self.assertRedirects(resp, reverse("manage_panel:user_detail", args=[self.normal_user.pk]))
        self.normal_user.refresh_from_db()
        self.assertTrue(self.normal_user.must_change_password)
        self.assertNotEqual(self.normal_user.password, old_hash)
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.RESET_PASSWORD,
            ).exists()
        )

    def test_staff_transactions_csv_export(self):
        wallet_apply(self.normal_user, 25000, Transaction.Type.TOPUP_MANUAL, note="CSV test")
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("manage_panel:transactions"), {"export": "csv"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("text/csv", resp["Content-Type"])
        body = resp.content.decode("utf-8-sig")
        self.assertIn("regular_user", body)
        self.assertIn("25000", body)
        self.assertIn("CSV test", body)

    def test_staff_manual_card_credit(self):
        card = CardTopup.objects.create(
            user=self.normal_user,
            telco="VIETTEL",
            declared_amount=50000,
            serial="100020003000",
            encrypted_code="enc",
            masked_code="****9999",
            status=CardTopup.Status.PENDING,
        )
        self.client.force_login(self.staff)
        resp = self.client.post(
            reverse("manage_panel:card_manual_credit", args=[card.pk]),
            {"amount": "50000"},
        )
        self.assertRedirects(resp, reverse("manage_panel:cards"))
        card.refresh_from_db()
        self.normal_user.refresh_from_db()
        self.assertEqual(card.status, CardTopup.Status.SUCCESS)
        self.assertEqual(card.credited_amount, 50000)
        self.assertEqual(self.normal_user.balance, 50000)
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.MANUAL_CARD_CREDIT,
            ).exists()
        )

    def test_staff_cards_list_displays_unmasked_code(self):
        from topup.models import encrypt_card_code

        pin_code = "88997766554433"
        CardTopup.objects.create(
            user=self.normal_user,
            telco="VIETTEL",
            declared_amount=50000,
            serial="SERI123456789",
            encrypted_code=encrypt_card_code(pin_code),
            masked_code="****4433",
            status=CardTopup.Status.PENDING,
        )
        self.client.force_login(self.staff)
        resp = self.client.get(reverse("manage_panel:cards"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, pin_code)
        self.assertContains(resp, "SERI123456789")
        self.assertContains(resp, "Ghi chú")
        self.assertContains(resp, "Trạng thái")

    def test_staff_cancel_rental(self):
        wallet_apply(self.normal_user, 50000, Transaction.Type.TOPUP_MANUAL, note="Seed")
        wallet_apply(self.normal_user, -30000, Transaction.Type.RENT_PHONE, note="Rent")
        rental = PhoneRental.objects.create(
            user=self.normal_user,
            provider_order_id=123456,
            phone="+12025550123",
            price_charged=30000,
            status=PhoneRental.Status.PENDING,
        )
        self.client.force_login(self.staff)
        with patch("providers.fivesim.FiveSimClient") as mock_cls:
            resp = self.client.post(reverse("manage_panel:rental_cancel", args=[rental.pk]))
            mock_cls.return_value.cancel.assert_called_once_with(123456)

        self.assertRedirects(resp, reverse("manage_panel:rentals"))
        rental.refresh_from_db()
        self.normal_user.refresh_from_db()
        self.assertEqual(rental.status, PhoneRental.Status.CANCELED)
        self.assertEqual(self.normal_user.balance, 50000)
        self.assertTrue(
            AuditLog.objects.filter(
                admin=self.staff,
                target_user=self.normal_user,
                action=AuditLog.Action.CANCEL_RENTAL,
            ).exists()
        )
