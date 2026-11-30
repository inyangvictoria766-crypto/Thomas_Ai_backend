
import unittest
from unittest.mock import patch, MagicMock
import thomas_ai
from fastapi import HTTPException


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

        
        self.assertEqual(result["status"], "completed")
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
    
    
    def prepare_poll_connections(self, mock_connect, job, count=2):
        update_cursors = []
        update_connections = []

        connections = []

        for _ in range(count):
            select_cursor = MagicMock()
            select_cursor.fetchone.return_value = job

            select_connection = MagicMock()
            select_connection.cursor.return_value = select_cursor

            update_cursor = MagicMock()
            update_cursor.rowcount = 1

            update_connection = MagicMock()
            update_connection.cursor.return_value = update_cursor

            connections.extend([
                select_connection,
                update_connection
            ])

            update_cursors.append(update_cursor)
            update_connections.append(update_connection)

        mock_connect.side_effect = connections

        return update_cursors, update_connections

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
        job = (
            "completed",
            "test-reservation-id",
            5,
            "https://cloudinary.com/result.mp4",
            {"predict_time": 12},
            5
        )

        _, update_connections = self.prepare_poll_connections(
            mock_connect,
            job
        )

        mock_status.return_value = {
            "status": "succeeded",
            "output": "https://example.com/result.mp4",
            "metrics": {"predict_time": 12}
        }

        mock_record.return_value = True

        user = {"user_id": "test-user-id"}

        for _ in range(2):
            result = thomas_ai.character_replacement_status(
                "test-generation-id",
                user
            )

            self.assertEqual(result["status"], "completed")

        mock_upload.assert_not_called()
        self.assertEqual(mock_record.call_count, 2)

        for connection in update_connections:
            connection.commit.assert_called_once()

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
        job = (
            "error",
            "test-reservation-id",
            5,
            None,
            {},
            None
        )

        _, update_connections = self.prepare_poll_connections(
            mock_connect,
            job
        )

        mock_status.return_value = {
            "status": "failed"
        }

        user = {"user_id": "test-user-id"}

        for _ in range(2):
            result = thomas_ai.character_replacement_status(
                "test-generation-id",
                user
            )

            self.assertEqual(result["status"], "failed")

        self.assertEqual(mock_refund.call_count, 2)
        self.assertEqual(mock_release.call_count, 2)

        for connection in update_connections:
            connection.commit.assert_called_once()

    @patch("thomas_ai.get_character_replacement_status")
    @patch("thomas_ai.psycopg2.connect")
    def test_unknown_replicate_status(
        self,
        mock_connect,
        mock_status
    ):
        cursor = MagicMock()
        cursor.fetchone.return_value = (
            "generating",
            "test-reservation-id",
            5,
            None,
            {},
            None
        )

        connection = MagicMock()
        connection.cursor.return_value = cursor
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
        mock_connect.assert_called_once()
        


if __name__ == "__main__":
    unittest.main()
        
