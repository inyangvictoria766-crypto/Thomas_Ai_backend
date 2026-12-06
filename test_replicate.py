
import unittest
from unittest.mock import patch

from fastapi import HTTPException

import thomas_ai
import replicate_routes
from unittest.mock import MagicMock
import json
import urllib.request
    

class FakeResponse:
    def __init__(self, data=None, content=b"fake-image-data"):
        self.data = data or {}
        self.content = content

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class ReplicateTests(unittest.TestCase):

    def test_quality_levels(self):
        test_cases = [
            ("low", 1),
            ("medium", 4),
            ("high", 10),
        ]

        for quality, credits in test_cases:
            with self.subTest(quality=quality):

                request = thomas_ai.ImageRequest(
                    prompt="A beautiful mountain landscape",
                    quality=quality,
                    confirmed_credits=credits
                )

                current_user = {
                    "user_id": "test-user"
                }

                prediction_response = FakeResponse({
                    "id": "test-prediction"
                })

                completed_response = FakeResponse({
                    "id": "test-prediction",
                    "status": "succeeded",
                    "output": ["https://example.com/test.png"],
                    "metrics": {}
                })

                image_response = FakeResponse(
                    content=b"fake-image-data"
                )

                with patch.object(
                    thomas_ai,
                    "reserve_credits",
                    return_value=(99, "test-reservation")
                ) as reserve_credits, patch.object(
                    thomas_ai,
                    "reserve_provider_budget",
                    return_value=True
                ) as reserve_budget, patch.object(
                    thomas_ai,
                    "record_generation",
                    return_value=True
                ) as record_generation, patch.object(
                    replicate_routes.requests,
                    "post",
                    return_value=prediction_response
                ), patch.object(
                    replicate_routes.requests,
                    "get",
                    side_effect=[
                        completed_response,
                        image_response
                    ]
                ), patch.object(
                    replicate_routes,
                    "replicate_headers",
                    return_value={"Authorization": "Bearer test"}
                ), patch.object(
                    thomas_ai.cloudinary.uploader,
                    "upload",
                    return_value={
                        "secure_url": "https://cloudinary.com/test.png"
                    }
                ), patch.object(
                    replicate_routes.time,
                    "sleep"
                ):

                    result = replicate_routes.replicate_generate(
                        request,
                        current_user
                    )

                self.assertEqual(result["status"], "success")
                self.assertEqual(result["credits_used"], credits)
                self.assertEqual(result["quality"], quality)

                reserve_credits.assert_called_once()
                reserve_budget.assert_called_once()
                record_generation.assert_called_once()
    
    def test_image_video_rejects_unconfigured_pricing(self):
        
        user = {"user_id": "test-user"}

        with patch.object(thomas_ai, "VIDEO_CREDIT_COST", 0):
            with self.assertRaises(HTTPException) as context:
                thomas_ai.generate_image_video(
                    {
                        "prompt": "A car driving through a city",
                        "image_url": "https://res.cloudinary.com/test/image.jpg"
                    },
                    user
                )

        self.assertEqual(context.exception.status_code, 503)
        self.assertEqual(
            context.exception.detail,
            "Video generation pricing is not configured."
                )

    def test_budget_unavailable_refunds_customer(self):

        request = thomas_ai.ImageRequest(
            prompt="Test image",
            quality="low",
            confirmed_credits=1
        )

        current_user = {
            "user_id": "test-user"
        }

        with patch.object(
            thomas_ai,
            "reserve_credits",
            return_value=(99, "test-reservation")
        ), patch.object(
            thomas_ai,
            "reserve_provider_budget",
            return_value=False
        ), patch.object(
            thomas_ai,
            "refund_credits"
        ) as refund:

            with self.assertRaises(HTTPException) as error:
                replicate_routes.replicate_generate(
                    request,
                    current_user
                )

        self.assertEqual(error.exception.status_code, 503)
        refund.assert_called_once()

    
    def test_video_status_rejects_unknown_job(self):
        
        user = {"user_id": "test-user"}

        connection = unittest.mock.MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchone.return_value = None

        with patch.object(
            thomas_ai.psycopg2,
            "connect",
            return_value=connection
        ):
            with self.assertRaises(HTTPException) as context:
                thomas_ai.get_video_status("unknown-video", user)

        self.assertEqual(context.exception.status_code, 404)
        self.assertEqual(context.exception.detail, "Video job not found.")
    
    
    def test_audio_video_submission_success(self):

        from types import SimpleNamespace

        user = {
            "user_id": "12345678-1234-1234-1234-123456789012"
        }

        reservation_id = "12345678-1234-1234-1234-123456789012"

        mock_response = MagicMock()
        mock_response.status_code = 201
        mock_response.json.return_value = {
            "id": "test-video-id"
        }

        mock_connection = MagicMock()

        with patch.object(
            replicate_routes,
            "VIDEO_MODEL",
            "test-owner/test-model"
        ), patch.object(
            replicate_routes,
            "VIDEO_PRICE_PER_SECOND_USD",
            replicate_routes.Decimal("0.01")
        ), patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_credits",
            return_value=(95, reservation_id)
        ) as reserve_credits, patch.object(
            replicate_routes.thomas_ai,
            "reserve_provider_budget",
            return_value=True
        ) as reserve_budget, patch.object(
            replicate_routes,
            "ensure_audio_video_table"
        ), patch.object(
            replicate_routes,
            "audio_video_db",
            return_value=mock_connection
        ), patch.object(
            replicate_routes.requests,
            "post",
            return_value=mock_response
        ) as mock_post:

            result = replicate_routes.submit_audio_video_job(
                SimpleNamespace(
                    prompt="A car driving through a city",
                    duration=5
                ),
                user,
                lambda data: None,
                lambda data: {"prompt": data.prompt}
            )

        self.assertEqual(result["status"], "processing")
        self.assertEqual(result["video_id"], "test-video-id")
        self.assertEqual(result["reservation_id"], reservation_id)

        reserve_credits.assert_called_once()
        reserve_budget.assert_called_once()
        mock_post.assert_called_once()

    
    def test_audio_video_budget_failure_refunds(self):

        from types import SimpleNamespace

        user = {
            "user_id": "12345678-1234-1234-1234-123456789012"
        }

        reservation_id = "12345678-1234-1234-1234-123456789012"

        with patch.object(
            replicate_routes,
            "VIDEO_MODEL",
            "test-owner/test-model"
        ), patch.object(
            replicate_routes,
            "VIDEO_PRICE_PER_SECOND_USD",
            replicate_routes.Decimal("0.01")
        ), patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_credits",
            return_value=(95, reservation_id)
        
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_provider_budget",
            return_value=False
        ), patch.object(
            replicate_routes,
            "ensure_audio_video_table"
        ), patch.object(
            replicate_routes.thomas_ai,
            "refund_credits"
        ) as refund:

            with self.assertRaises(HTTPException) as context:
                replicate_routes.submit_audio_video_job(
                    SimpleNamespace(
                        prompt="A car driving through a city",
                        duration=5
                    ),
                    user,
                    lambda data: None,
                    lambda data: {"prompt": data.prompt}
                )

        self.assertEqual(context.exception.status_code, 503)
        refund.assert_called_once()
    
    def test_audio_video_provider_rejection_refunds(self):

        from types import SimpleNamespace

        user = {
            "user_id": "12345678-1234-1234-1234-123456789012"
        }

        reservation_id = "12345678-1234-1234-1234-123456789012"

        mock_connection = MagicMock()

        mock_response = MagicMock()
        mock_response.status_code = 422

        with patch.object(
            replicate_routes,
            "VIDEO_MODEL",
            "test-owner/test-model"
        ), patch.object(
            replicate_routes,
            "VIDEO_PRICE_PER_SECOND_USD",
            replicate_routes.Decimal("0.01")
        ), patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_credits",
            return_value=(95, reservation_id)
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_provider_budget",
            return_value=True
        ), patch.object(
            replicate_routes.thomas_ai,
            "refund_credits"
        ) as refund, patch.object(
            replicate_routes.thomas_ai,
            "release_provider_budget"
        ) as release, patch.object(
            replicate_routes,
            "ensure_audio_video_table"
        ), patch.object(
            replicate_routes,
            "audio_video_db",
            return_value=mock_connection
        ), patch.object(
            replicate_routes.requests,
            "post",
            return_value=mock_response
        ):

            with self.assertRaises(HTTPException) as context:
                replicate_routes.submit_audio_video_job(
                    SimpleNamespace(
                        prompt="A car driving through a city",
                        duration=5
                    ),
                    user,
                    lambda data: None,
                    lambda data: {"prompt": data.prompt}
                )

        self.assertEqual(context.exception.status_code, 502)
        refund.assert_called_once()
        release.assert_called_once_with(reservation_id)

    
    def test_audio_video_uncertain_submission_does_not_refund(self):

        from types import SimpleNamespace

        user = {
            "user_id": "12345678-1234-1234-1234-123456789012"
        }

        mock_connection = MagicMock()

        mock_response = MagicMock()
        mock_response.status_code = 500

        with patch.object(
            replicate_routes,
            "VIDEO_MODEL",
            "test-owner/test-model"
        ), patch.object(
            replicate_routes,
            "VIDEO_PRICE_PER_SECOND_USD",
            replicate_routes.Decimal("0.01")
        ), patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_credits",
            return_value=(95, "12345678-1234-1234-1234-123456789012")
        ), patch.object(
            replicate_routes.thomas_ai,
            "reserve_provider_budget",
            return_value=True
        ), patch.object(
            replicate_routes.thomas_ai,
            "refund_credits"
        ) as refund, patch.object(
            replicate_routes.thomas_ai,
            "release_provider_budget"
        ) as release, patch.object(
            replicate_routes,
            "ensure_audio_video_table"
        ), patch.object(
            replicate_routes,
            "audio_video_db",
            return_value=mock_connection
        ), patch.object(
            replicate_routes.requests,
            "post",
            return_value=mock_response
        ):

            with self.assertRaises(HTTPException) as context:
                replicate_routes.submit_audio_video_job(
                    SimpleNamespace(
                        prompt="A car driving through a city",
                        duration=5
                    ),
                    user,
                    lambda data: None,
                    lambda data: {"prompt": data.prompt}
                )

        self.assertEqual(context.exception.status_code, 503)
        refund.assert_not_called()
        release.assert_not_called()
    
    def test_image_video_provider_budget_failure_refunds(self):
        
        user = {"user_id": "test-user"}
        reservation_id = "12345678-1234-1234-1234-123456789012"

        with patch.object(
            thomas_ai,
            "VIDEO_CREDIT_COST",
            5
        ), patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            thomas_ai,
            "reserve_credits",
            return_value=(95, reservation_id)
        ) as reserve_credits, patch.object(
            thomas_ai,
            "reserve_provider_budget",
            return_value=False
        ), patch.object(
            thomas_ai,
            "refund_credits"
        ) as refund_credits:

            with self.assertRaises(HTTPException) as context:
                thomas_ai.generate_image_video(
                    {
                        "prompt": "A car driving through a city",
                        "image_url": "https://res.cloudinary.com/test/image.jpg"
                    },
                    user
                )

        self.assertEqual(context.exception.status_code, 503)
        reserve_credits.assert_called_once()
        refund_credits.assert_called_once_with(
            "test-user",
            reservation_id,
            "standard",
            generation_type="video"
            )
    
    def test_video_status_failed_refunds_credits(self):
        user = {"user_id": "test-user"}
        reservation_id = "12345678-1234-1234-1234-123456789012"

        mock_connection = MagicMock()
        mock_cursor = mock_connection.cursor.return_value.__enter__.return_value
        mock_cursor.fetchone.return_value = (
            reservation_id,
            "standard"
        )

        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({
            "id": "test-video-id",
            "status": "failed",
            "error": "Generation failed"
        }).encode("utf-8")

        with patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            thomas_ai.psycopg2,
            "connect",
            return_value=mock_connection
        ), patch.object(
            urllib.request,
            "urlopen"
        ) as mock_urlopen, patch.object(
            thomas_ai,
            "refund_credits"
        ) as refund, patch.object(
            thomas_ai,
            "release_provider_budget"
        ) as release:

            mock_urlopen.return_value.__enter__.return_value = mock_response

            result = thomas_ai.get_video_status("test-video-id", user)

        self.assertEqual(result["status"], "error")
        refund.assert_called_once_with(
            "test-user",
            reservation_id,
            "standard",
            generation_type="video"
        )
        release.assert_called_once_with(reservation_id)
    
    def test_video_status_repeated_completion_accounting(self):
        user = {"user_id": "test-user"}
        reservation_id = "12345678-1234-1234-1234-123456789012"

        connections = [MagicMock() for _ in range(4)]

        for connection in connections:
            cursor = connection.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = (
                    reservation_id,
                    "standard",
                   "wan-video/wan-2.2-t2v-fast"
                   )

        mock_response = MagicMock()
        mock_response.read.return_value = json.dumps({
            "id": "test-video-id",
            "status": "succeeded",
            "output": "https://example.com/video.mp4",
            "metrics": {"predict_time": 12}
        }).encode("utf-8")

        with patch.dict(
            "os.environ",
            {"REPLICATE_API_TOKEN": "test-token"}
        ), patch.object(
            thomas_ai.psycopg2,
            "connect",
            side_effect=connections
        ), patch.object(
            urllib.request,
            "urlopen"
        ) as mock_urlopen, patch.object(
            thomas_ai,
            "record_generation",
            return_value=True
        ) as record_generation:

            mock_urlopen.return_value.__enter__.return_value = mock_response

            for _ in range(2):
                result = thomas_ai.get_video_status(
                    "test-video-id",
                    user
                )

                self.assertEqual(result["status"], "completed")
                self.assertEqual(
                    result["video_url"],
                    "https://example.com/video.mp4"
                )

        self.assertEqual(record_generation.call_count, 2)
        
    def test_credit_confirmation_required(self):

        request = thomas_ai.ImageRequest(
            prompt="Test image",
            quality="medium",
            confirmed_credits=0
        )

        current_user = {
            "user_id": "test-user"
        }

        with patch.object(
            thomas_ai,
            "reserve_credits"
        ) as reserve_credits:

            with self.assertRaises(HTTPException) as error:
                replicate_routes.replicate_generate(
                    request,
                    current_user
                )

        self.assertEqual(error.exception.status_code, 409)
        reserve_credits.assert_not_called()
    

if __name__ == "__main__":
    unittest.main()
              
