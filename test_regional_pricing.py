
import unittest
from decimal import Decimal

from thomas_ai import (
    USD_CREDIT_PACKAGES,
    INTERNATIONAL_USD_TO_NGN_RATE
)


class TestRegionalPricing(unittest.TestCase):

    def test_international_starter_price(self):
        package = USD_CREDIT_PACKAGES["starter"]

        amount = int(
            Decimal(package["amount"])
            * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
        )

        self.assertEqual(amount, 298500)
        self.assertEqual(package["credits"], 50)

    def test_international_basic_price(self):
        package = USD_CREDIT_PACKAGES["basic"]

        amount = int(
            Decimal(package["amount"])
            * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
        )

        self.assertEqual(amount, 598500)
        self.assertEqual(package["credits"], 150)

    def test_international_standard_price(self):
        package = USD_CREDIT_PACKAGES["standard"]

        amount = int(
            Decimal(package["amount"])
            * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
        )

        self.assertEqual(amount, 1498500)
        self.assertEqual(package["credits"], 450)

    def test_international_growth_price(self):
        package = USD_CREDIT_PACKAGES["growth"]

        amount = int(
            Decimal(package["amount"])
            * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
        )

        self.assertEqual(amount, 3748500)
        self.assertEqual(package["credits"], 1200)


if __name__ == "__main__":
    unittest.main()
    
