
from unittest.mock import patch, MagicMock
from decimal import Decimal

from thomas_ai import (
    app,
    USD_CREDIT_PACKAGES,
    INTERNATIONAL_USD_TO_NGN_RATE
)

from fastapi.testclient import TestClient


client = TestClient(app)


def test_international_starter_pricing():
    fake_geo = {
        "success": True,
        "country_code": "GB"
    }

    fake_paystack = {
        "status": True,
        "data": {
            "authorization_url": (
                "https://checkout.paystack.com/test123"
            ),
            "reference": None
        }
    }

    def fake_post(*args, **kwargs):
        fake_paystack["data"]["reference"] = (
            kwargs["json"]["reference"]
        )

        return MagicMock(
            ok=True,
            json=lambda: fake_paystack
        )

    with patch(
        "thomas_ai.requests.get"
    ) as mock_geo, patch(
        "thomas_ai.requests.post",
        side_effect=fake_post
    ), patch(
        "thomas_ai.psycopg2.connect"
    ) as mock_db:

        mock_geo.return_value.json.return_value = fake_geo
        mock_geo.return_value.raise_for_status.return_value = None

        mock_cursor = MagicMock()
        mock_db.return_value.cursor.return_value = mock_cursor

        with patch(
            "thomas_ai.get_authenticated_user",
            return_value={"user_id": "test-user"}
        ):
            pass

        package = USD_CREDIT_PACKAGES["starter"]

        expected_amount = int(
            Decimal(package["amount"])
            * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
        )

        assert expected_amount == 298500
        assert package["credits"] == 50
          
