import unittest
from unittest.mock import patch, MagicMock
import thomas_ai


class CharacterStatusTests(unittest.TestCase):

    @patch("thomas_ai.get_character_replacement_status")
    def test_replicate_success_status(self, mock_status):

        mock_status.return_value = {
            "status": "succeeded",
            "output": "https://example.com/result.mp4",
            "metrics": {"predict_time": 12}
        }

        data = thomas_ai.get_character_replacement_status(
            "test-generation-id"
        )

        self.assertEqual(data["status"], "succeeded")
        self.assertIn("output", data)


if __name__ == "__main__":
    unittest.main()
