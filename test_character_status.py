
import unittest
from unittest.mock import patch, MagicMock
import thomas_ai


class CharacterStatusTests(unittest.TestCase):

    @patch("thomas_ai.record_generation")
    @patch("thomas_ai.cloudinary.uploader.upload")
    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_completed_character_replacement(
        self,
        mock_connect,
        mock_status,
        mock_upload,
        mock_record
    ):

        # Mock the existing database job
        select_cursor = MagicMock()
        select_cursor.fetchone.return_value = (
            "generating",
            "test-reservation-id",
            5,
            None,
            {},
            None
        )

        update_cursor = MagicMock()
        update_cursor.rowcount = 1

        select_connection = MagicMock()
        select_connection.cursor.return_value = select_cursor

        update_connection = MagicMock()
        update_connection.cursor.return_value = update_cursor

        mock_connect.side_effect = [
            select_connection,
            update_connection
        ]

        # Mock Replicate response
        mock_status.return_value = {
            "status": "succeeded",
            "output": "https://example.com/result.mp4",
            "metrics": {"predict_time": 12}
        }

        # Mock Cloudinary upload
        mock_upload.return_value = {
            "secure_url": "https://cloudinary.com/result.mp4",
            "duration": 5
        }

        mock_record.return_value = True

        user = {
            "user_id": "test-user-id"
        }

        result = thomas_ai.character_replacement_status(
            "test-generation-id",
            user
        )

        self.assertEqual(result["status"], "succeeded")

        mock_upload.assert_called_once()

        mock_record.assert_called_once()

        update_args = update_cursor.execute.call_args[0][1]

        self.assertEqual(
            update_args[1],
            "https://cloudinary.com/result.mp4"
        )

        self.assertEqual(update_args[3], 5)

        update_connection.commit.assert_called_once()
    
    @patch("thomas_ai.release_provider_budget")
    @patch("thomas_ai.refund_credits")
    @patch("thomas_ai.psycopg2.connect")
    @patch("thomas_ai.get_character_replacement_status")
    def test_failed_character_replacement(
        self,
        mock_status,
        mock_connect,
        mock_refund,
        mock_release
    ):

        select_cursor = MagicMock()
        select_cursor.fetchone.return_value = (
            "generating",
            "test-reservation-id",
            5,
            None,
            {},
            None
        )

        update_cursor = MagicMock()
        update_cursor.rowcount = 1

        select_connection = MagicMock()
        select_connection.cursor.return_value = select_cursor

        update_connection = MagicMock()
        update_connection.cursor.return_value = update_cursor

        mock_connect.side_effect = [
            select_connection,
            update_connection
        ]

        mock_status.return_value = {
            "status": "failed"
        }

        user = {"user_id": "test-user-id"}

        result = thomas_ai.character_replacement_status(
            "test-generation-id",
            user
        )

        self.assertEqual(result["status"], "failed")

        mock_refund.assert_called_once_with(
            "test-user-id",
            "test-reservation-id",
            "character_replacement"
        )

        mock_release.assert_called_once_with(
            "test-reservation-id"
        )

        update_connection.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
        
