"""
5sim.net API client for virtual phone number rental.
"""
from typing import Any

import httpx
from django.conf import settings


class ProviderError(Exception):
    """Raised when a 5sim API request fails due to network, HTTP, or payload errors."""


class FiveSimClient:
    BASE_URL = "https://5sim.net/v1"

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.api_key = (
            getattr(settings, "FIVESIM_API_KEY", "") if api_key is None else api_key
        ).strip()
        self.base_url = (base_url or self.BASE_URL).rstrip("/")
        self.timeout = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)

    def _headers(self, authenticated: bool = True) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if authenticated:
            if not self.api_key:
                raise ProviderError("Chưa cấu hình FIVESIM_API_KEY.")
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        authenticated: bool = True,
    ) -> dict[str, Any]:
        url = f"{self.base_url}/{path.lstrip('/')}"
        headers = self._headers(authenticated=authenticated)

        try:
            with httpx.Client(timeout=self.timeout) as client:
                response = client.request(method, url, params=params, headers=headers)
        except httpx.TimeoutException as exc:
            raise ProviderError("Kết nối tới nhà cung cấp 5sim bị quá thời gian.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Lỗi kết nối tới nhà cung cấp 5sim: {exc.__class__.__name__}") from exc

        if response.status_code >= 400:
            detail = self._extract_error_detail(response)
            raise ProviderError(
                f"5sim trả về lỗi HTTP {response.status_code}: {detail}"
                if detail
                else f"5sim trả về lỗi HTTP {response.status_code}."
            )

        try:
            data = response.json()
        except ValueError as exc:
            body_preview = (response.text or "").strip()[:120]
            if body_preview:
                raise ProviderError(f"Phản hồi từ 5sim không hợp lệ: {body_preview}") from exc
            raise ProviderError("Phản hồi JSON từ 5sim không hợp lệ.") from exc

        if not isinstance(data, dict):
            raise ProviderError("Định dạng dữ liệu trả về từ 5sim không đúng.")

        return data

    @staticmethod
    def _extract_error_detail(response: httpx.Response) -> str:
        try:
            payload = response.json()
            if isinstance(payload, dict):
                msg = payload.get("message") or payload.get("error") or payload.get("status")
                if msg:
                    return str(msg)[:200]
        except ValueError:
            pass
        text = (response.text or "").strip()
        return text[:200] if text else ""

    def get_prices(self, country: str | None = None, product: str = "roblox") -> dict[str, Any]:
        """Fetch public price & availability data via /guest/prices."""
        params: dict[str, Any] = {"product": product}
        if country:
            params["country"] = country
        return self._request(
            "GET",
            "/guest/prices",
            params=params,
            authenticated=False,
        )

    def get_product_prices(self, product: str = "roblox") -> dict[str, Any]:
        """Fetch public price & availability data across all countries for a product."""
        return self.get_prices(country=None, product=product)

    def profile(self) -> dict[str, Any]:
        """Fetch authenticated 5sim account profile & balance."""
        return self._request("GET", "/user/profile", authenticated=True)

    def buy(self, country: str, operator: str, product: str) -> dict[str, Any]:
        """Purchase an activation number."""
        return self._request(
            "GET",
            f"/user/buy/activation/{country}/{operator}/{product}",
            authenticated=True,
        )

    def check(self, order_id: int | str) -> dict[str, Any]:
        """Check order status and received SMS messages."""
        return self._request("GET", f"/user/check/{order_id}", authenticated=True)

    def finish(self, order_id: int | str) -> dict[str, Any]:
        """Mark an order as finished."""
        return self._request("GET", f"/user/finish/{order_id}", authenticated=True)

    def cancel(self, order_id: int | str) -> dict[str, Any]:
        """Cancel an order."""
        return self._request("GET", f"/user/cancel/{order_id}", authenticated=True)

    def ban(self, order_id: int | str) -> dict[str, Any]:
        """Ban an order number."""
        return self._request("GET", f"/user/ban/{order_id}", authenticated=True)
