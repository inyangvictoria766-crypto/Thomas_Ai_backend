
import unittest
from unittest.mock import patch, MagicMock

import thomas_ai
from fastapi import HTTPException


class CharacterStatusTests(unittest.TestCase):

    def make_connection(self, fetch_results=None, rowcount=1):
        connection = MagicMock()
        cursor = MagicMock()

        cursor.__enter__.return_value = cursor
        cursor.fetchone.side_effect = fetch_results or []
        cursor.rowcount = rowcount

        connection.cursor.return_value = cursor

        return connection, cursor

    def pending_job(self):
        return (
            "generating",
            "test-reservation-id",
            None,
            {},
            None,
            "pending",
            None
        )

    @patch("thomas_ai.record_generation")
    @patch("thomas_ai.cloudinary.uploader.upload")
    @patch("thomas_ai.get_cloudinary_video")
    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_completed_character_replacement(
        self,
        mock_connect,
        mock_status,
        mock_get_video,
        mock_upload,
        mock_record
    ):
        select_connection, select_cursor = self.make_connection([
            self.pending_job(),
            ("test-reservation-id",)
        ])

        update_connection, update_cursor = self.make_connection()

        mock_connect.side_effect = [
            select_connection,
            update_connection
        ]

        mock_status.return_value = {
            "status": "succeeded",
            "output": "https://example.com/result.mp4",
            "metrics": {"predict_time": 12}
        }
        
        mock_get_video.side_effect = thomas_ai.cloudinary.exceptions.NotFound(
            "Video not found"
                )

        mock_upload.return_value = {
            "secure_url": "https://cloudinary.com/result.mp4",
            "duration": 5
        }

        mock_record.return_value = True

        user = {"user_id": "test-user-id"}

        result = thomas_ai.character_replacement_status(
            "test-generation-id",
            user
        )

        self.assertEqual(result["status"], "completed")
        self.assertEqual(
            result["video"]["url"],
            "https://cloudinary.com/result.mp4"
        )

        mock_upload.assert_called_once()
        mock_record.assert_called_once()

        update_args = update_cursor.execute.call_args[0][1]

        self.assertEqual(
            update_args[1],
            "https://cloudinary.com/result.mp4"
        )
        self.assertEqual(update_args[3], 5)

        self.assertGreaterEqual(
    update_connection.close.call_count, 1
        )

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
        select_connection, select_cursor = self.make_connection([
            self.pending_job(),
            ("test-reservation-id",)
        ])

        update_connection, update_cursor = self.make_connection()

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

        self.assertEqual(result["status"], "error")

        mock_refund.assert_called_once_with(
            "test-user-id",
            "test-reservation-id",
            "character_replacement"
        )

        mock_release.assert_called_once_with(
            "test-reservation-id"
        )

        self.assertGreaterEqual(
    update_connection.close.call_count, 1
        )

    @patch("thomas_ai.record_generation")
    @patch("thomas_ai.cloudinary.uploader.upload")
    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_repeated_completed_polling(
        self,
        mock_connect,
        mock_status,
        mock_upload,
        mock_record
    ):
        completed_job = (
            "completed",
            "test-reservation-id",
            "https://cloudinary.com/result.mp4",
            {"predict_time": 12},
            5,
            "completed",
            None
        )

        connection1, cursor1 = self.make_connection([
            completed_job
        ])

        connection2, cursor2 = self.make_connection([
            completed_job
        ])

        mock_connect.side_effect = [
            connection1,
            connection2
        ]

        user = {"user_id": "test-user-id"}

        for _ in range(2):
            result = thomas_ai.character_replacement_status(
                "test-generation-id",
                user
            )

            self.assertEqual(result["status"], "completed")
            self.assertEqual(
                result["video"]["url"],
                "https://cloudinary.com/result.mp4"
            )

        mock_status.assert_not_called()
        mock_upload.assert_not_called()
        mock_record.assert_not_called()

        connection1.close.assert_called_once()
        connection2.close.assert_called_once()

    @patch("thomas_ai.release_provider_budget")
    @patch("thomas_ai.refund_credits")
    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_repeated_failed_polling(
        self,
        mock_connect,
        mock_status,
        mock_refund,
        mock_release
    ):
        failed_job = (
            "error",
            "test-reservation-id",
            None,
            {},
            None,
            "completed",
            None
        )

        connection1, cursor1 = self.make_connection([
            failed_job
        ])

        connection2, cursor2 = self.make_connection([
            failed_job
        ])

        mock_connect.side_effect = [
            connection1,
            connection2
        ]

        user = {"user_id": "test-user-id"}

        for _ in range(2):
            result = thomas_ai.character_replacement_status(
                "test-generation-id",
                user
            )

            self.assertEqual(result["status"], "error")
            self.assertIsNone(result["video"])

        mock_status.assert_not_called()
        mock_refund.assert_not_called()
        mock_release.assert_not_called()

        connection1.close.assert_called_once()
        connection2.close.assert_called_once()

    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_unknown_replicate_status(
        self,
        mock_connect,
        mock_status
    ):
        connection, cursor = self.make_connection([
            self.pending_job(),
            ("test-reservation-id",)
        ])

        mock_connect.return_value = connection

        mock_status.return_value = {
            "status": "unexpected_status"
        }

        user = {"user_id": "test-user-id"}

        with self.assertRaises(HTTPException) as context:
            thomas_ai.character_replacement_status(
                "test-generation-id",
                user
            )

        self.assertEqual(context.exception.status_code, 502)
        connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
    
