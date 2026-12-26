import os
import time
import requests
import hashlib
import uuid
from decimal import Decimal
from fastapi import HTTPException, Depends
from fastapi.security import HTTPAuthorizationCredentials
from fastapi import Form, File
from fastapi import UploadFile, File, HTTPException
from pydantic import BaseModel

import cloudinary

from urllib.parse import urlparse

import thomas_ai


app = thomas_ai.app

REPLICATE_API_URL = "https://api.replicate.com/v1"
REPLICATE_MODEL = "openai/gpt-image-2"

REPLICATE_PRICES = {
    "low": Decimal("0.012"),
    "medium": Decimal("0.047"),
    "high": Decimal("0.128")
}

# Provider-cost reservation includes a small safety margin.
REPLICATE_RESERVATION_MULTIPLIER = Decimal("1.10")


def replicate_headers():
    token = os.getenv("REPLICATE_API_TOKEN")

    if not token:
        raise HTTPException(
            status_code=503,
            detail="Replicate provider is not configured."
        )

    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }


@app.get("/replicate/status")
def replicate_status():
    return {
        "configured": bool(os.getenv("REPLICATE_API_TOKEN")),
        "provider": "replicate",
        "model": REPLICATE_MODEL
    }



@app.post("/replicate/generate")
def replicate_generate(
    request: thomas_ai.ImageRequest,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):
    started = time.perf_counter()

    prompt = request.prompt.strip()
    quality = request.quality.lower().strip()
    request_id = str(request.request_id)

    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Prompt cannot be empty."
        )

    if quality not in REPLICATE_PRICES:
        raise HTTPException(
            status_code=400,
            detail="Invalid image quality."
        )

    expected_credits = {
        "low": 1,
        "medium": 4,
        "high": 10
    }[quality]

    if request.confirmed_credits != expected_credits:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Credit confirmation required.",
                "required_credits": expected_credits
            }
        )

    credits_used = expected_credits

    request_payload = (
        f"{prompt}|{quality}|1:1|png|1|auto|opaque"
    )

    request_hash = hashlib.sha256(
        request_payload.encode("utf-8")
    ).hexdigest()

    # ATOMIC CUSTOMER RESERVATION
    reservation = thomas_ai.reserve_image_request(
        current_user["user_id"],
        request_id,
        credits_used,
        quality,
        "image_generate",
        request_hash
    )

    reservation_id = reservation["reservation_id"]
    new_balance = reservation["balance"]

    # HANDLE EXISTING REQUEST
    if not reservation["is_new"]:

        existing_status = reservation["status"]

        if existing_status == "completed":
            return {
                "image": reservation["result_url"],
                "provider": "replicate",
                "model": REPLICATE_MODEL,
                "quality": quality,
                "credits_used": credits_used,
                "remaining_credits": new_balance,
                "status": "success",
                "generation_seconds": 0.0,
                "accounting_status": "pending"
            }

        if existing_status == "failed":
            raise HTTPException(
                status_code=409,
                detail=(
                    "This generation request failed. "
                    "Use a new request ID for a new attempt."
                )
            )

        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "This generation request already exists. "
                    "Do not submit it again."
                ),
                "request_status": existing_status
            }
        )

    # PROVIDER BUDGET RESERVATION
    provider_cost_estimate = (
        REPLICATE_PRICES[quality]
        * REPLICATE_RESERVATION_MULTIPLIER
    )

    try:
        budget_reserved = (
            thomas_ai.reserve_provider_budget(
                "replicate",
                reservation_id,
                provider_cost_estimate
            )
        )

    except Exception as error:
        print(
            "REPLICATE BUDGET ERROR:",
            repr(error),
            flush=True
        )

        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "failed",
                error_message="Provider budget reservation failed."
            )
        except Exception as status_error:
            print(
                "IMAGE STATUS ERROR:",
                repr(status_error),
                flush=True
            )

        thomas_ai.refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail="Replicate budget reservation failed."
        )

    if not budget_reserved:

        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "failed",
                error_message="Provider budget unavailable."
            )
        except Exception as status_error:
            print(
                "IMAGE STATUS ERROR:",
                repr(status_error),
                flush=True
            )

        thomas_ai.refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail="Replicate generation budget unavailable."
        )

    generation_succeeded = False
    provider_submission_started = False
    submission_uncertain = False
    provider_failed = False

    prediction_id = None
    prediction = {}

    try:

        # MARK SUBMISSION
        thomas_ai.update_image_request_status(
            current_user["user_id"],
            request_id,
            "submitting"
        )

        provider_submission_started = True

        # SUBMIT TO REPLICATE
        try:
            response = requests.post(
                f"{REPLICATE_API_URL}/models/{REPLICATE_MODEL}/predictions",
                headers=replicate_headers(),
                json={
                    "input": {
                        "prompt": prompt,
                        "quality": quality,
                        "aspect_ratio": "1:1",
                        "output_format": "png",
                        "number_of_images": 1,
                        "moderation": "auto",
                        "background": "opaque"
                    }
                },
                timeout=60
            )

        except Exception:
            submission_uncertain = True
            raise

        if response.status_code >= 400:
            provider_failed = True
            response.raise_for_status()

        try:
            prediction = response.json()
        except Exception:
            submission_uncertain = True
            raise RuntimeError(
                "Could not read Replicate submission response."
            )

        prediction_id = prediction.get("id")

        if not prediction_id:
            submission_uncertain = True
            raise RuntimeError(
                "Replicate returned no prediction ID."
            )

        # SAVE PREDICTION ID BEFORE POLLING
        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "processing",
                prediction_id=prediction_id
            )
        except Exception:
            submission_uncertain = True
            raise

        # POLL REPLICATE
        deadline = time.time() + 240

        while time.time() < deadline:

            try:
                check = requests.get(
                    f"{REPLICATE_API_URL}/predictions/{prediction_id}",
                    headers=replicate_headers(),
                    timeout=30
                )

                check.raise_for_status()
                prediction = check.json()

            except Exception:
                submission_uncertain = True
                raise

            status = prediction.get("status")

            if status == "succeeded":
                generation_succeeded = True
                break

            if status in ("failed", "canceled"):
                provider_failed = True

                raise RuntimeError(
                    prediction.get("error")
                    or f"Replicate prediction {status}."
                )

            time.sleep(2)

        if not generation_succeeded:
            submission_uncertain = True

            raise TimeoutError(
                "Replicate generation is still processing."
            )

        # EXTRACT OUTPUT
        output = prediction.get("output")

        if isinstance(output, list):
            image_url = output[0] if output else None
            output_count = len(output)
        else:
            image_url = output
            output_count = 1 if output else 0

        if not image_url:
            raise RuntimeError(
                "Replicate returned no image."
            )

        # DOWNLOAD TEMPORARY IMAGE
        image_response = requests.get(
            image_url,
            timeout=90
        )

        image_response.raise_for_status()

        image_data = image_response.content

        if not image_data:
            raise RuntimeError(
                "Downloaded image is empty."
            )

        # UPLOAD PERMANENT IMAGE
        upload = thomas_ai.cloudinary.uploader.upload(
            image_data,
            folder="thomas_ai/generated",
            resource_type="image"
        )

        permanent_url = upload.get("secure_url")

        if not permanent_url:
            raise RuntimeError(
                "Cloudinary returned no image URL."
            )

        # RECORD PROVIDER ACCOUNTING
        metrics = prediction.get("metrics") or {}

        model_variant = (
            metrics.get("model_variant") or quality
        )

        actual_output_count = (
            metrics.get("image_output_count") or output_count
        )

        accounting_recorded = False

        if model_variant in REPLICATE_PRICES:

            provider_cost = (
                REPLICATE_PRICES[model_variant]
                * Decimal(str(actual_output_count))
            )

            try:
                accounting_recorded = (
                    thomas_ai.record_generation(
                        current_user["user_id"],
                        quality,
                        "replicate",
                        reservation_id,
                        REPLICATE_MODEL,
                        provider_cost
                    )
                )

            except Exception as accounting_error:
                print(
                    "REPLICATE ACCOUNTING ERROR:",
                    repr(accounting_error),
                    flush=True
                )

            print(
                "REPLICATE COST:",
                str(provider_cost),
                "USD",
                flush=True
            )

        else:
            print(
                "UNKNOWN REPLICATE MODEL VARIANT:",
                model_variant,
                flush=True
            )

        print(
            "REPLICATE METRICS:",
            prediction.get("metrics"),
            flush=True
        )

        print(
            "REPLICATE PREDICTION:",
            prediction_id,
            flush=True
        )

        print(
            "REPLICATE OUTPUT STORED:",
            permanent_url,
            flush=True
        )

        # MARK COMPLETED
        thomas_ai.update_image_request_status(
            current_user["user_id"],
            request_id,
            "completed",
            prediction_id=prediction_id,
            result_url=permanent_url
        )

        total_seconds = time.perf_counter() - started

        return {
            "image": permanent_url,
            "provider": "replicate",
            "model": REPLICATE_MODEL,
            "quality": quality,
            "credits_used": credits_used,
            "remaining_credits": new_balance,
            "status": "success",
            "generation_seconds": round(total_seconds, 2),
            "accounting_status": (
                "recorded" if accounting_recorded else "pending"
            )
        }

    except Exception as error:

        print(
            "REPLICATE GENERATION ERROR:",
            repr(error),
            flush=True
        )

        # REPLICATE SUCCEEDED:
        # Never refund or release provider budget.
        if generation_succeeded:

            # Retry idempotent provider accounting.
            try:
                metrics = prediction.get("metrics") or {}

                model_variant = (
                    metrics.get("model_variant") or quality
                )

                output_count = (
                    metrics.get("image_output_count") or 1
                )

                if model_variant in REPLICATE_PRICES:

                    provider_cost = (
                        REPLICATE_PRICES[model_variant]
                        * Decimal(str(output_count))
                    )

                    thomas_ai.record_generation(
                        current_user["user_id"],
                        quality,
                        "replicate",
                        reservation_id,
                        REPLICATE_MODEL,
                        provider_cost
                    )

            except Exception as accounting_error:
                print(
                    "DELIVERY RECOVERY ACCOUNTING ERROR:",
                    repr(accounting_error),
                    flush=True
                )

            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "delivery_pending",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "IMAGE DELIVERY STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Generation succeeded, but image delivery is pending. "
                    "Do not submit this request again."
                )
            )

        # UNCERTAIN PROVIDER OUTCOME
        if submission_uncertain or (
            provider_submission_started and not provider_failed
        ):

            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "unknown",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "IMAGE UNKNOWN STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Generation outcome is uncertain. "
                    "Do not resubmit this request."
                )
            )

        # DEFINITE FAILURE
        if provider_failed or not provider_submission_started:

            try:
                thomas_ai.release_provider_budget(
                    reservation_id
                )
            except Exception as release_error:
                print(
                    "REPLICATE RELEASE ERROR:",
                    repr(release_error),
                    flush=True
                )

            try:
                thomas_ai.refund_credits(
                    current_user["user_id"],
                    reservation_id,
                    quality
                )
            except Exception as refund_error:
                print(
                    "REPLICATE REFUND ERROR:",
                    repr(refund_error),
                    flush=True
                )

            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "failed",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "IMAGE FAILED STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

        raise HTTPException(
            status_code=502,
            detail="Replicate image generation failed."
        )





@app.post("/replicate/edit")
async def replicate_edit(
    prompt: str = Form(...),
    quality: str = Form(...),
    confirmed_credits: int = Form(...),
    request_id: str = Form(...),
    image: UploadFile = File(...),
    current_user: dict = Depends(thomas_ai.get_authenticated_user)
):
    prompt = prompt.strip()
    quality = quality.lower().strip()

    # VALIDATE REQUEST ID
    try:
        request_id = str(uuid.UUID(request_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid request ID."
        )

    # VALIDATE PROMPT
    if not prompt or len(prompt) > 1000:
        raise HTTPException(
            status_code=400,
            detail="Invalid editing prompt."
        )

    # VALIDATE QUALITY
    if quality not in REPLICATE_PRICES:
        raise HTTPException(
            status_code=400,
            detail="Invalid quality."
        )

    # VALIDATE IMAGE
    if (
        not image.content_type
        or not image.content_type.startswith("image/")
    ):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid image."
        )

    image_data = await image.read()

    if not image_data or len(image_data) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Image must be between 1 byte and 10 MB."
        )

    # VALIDATE CUSTOMER CREDITS
    credits_required = {
        "low": 1,
        "medium": 4,
        "high": 10
    }[quality]

    if confirmed_credits != credits_required:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "Credit confirmation does not match.",
                "credits_required": credits_required
            }
        )

    # HASH IMAGE CONTENT AND REQUEST SETTINGS
    image_hash = hashlib.sha256(image_data).hexdigest()

    request_payload = (
        prompt.encode("utf-8")
        + b"\0"
        + quality.encode("utf-8")
        + b"\0"
        + image_hash.encode("utf-8")
        + b"\0auto\0png\01"
    )

    request_hash = hashlib.sha256(
        request_payload
    ).hexdigest()

    # ATOMIC CUSTOMER CREDIT RESERVATION
    reservation = thomas_ai.reserve_image_request(
        current_user["user_id"],
        request_id,
        credits_required,
        quality,
        "image_edit",
        request_hash
    )

    reservation_id = reservation["reservation_id"]
    new_balance = reservation["balance"]

    # HANDLE DUPLICATE REQUESTS
    if not reservation["is_new"]:

        existing_status = reservation["status"]

        if existing_status == "completed":
            return {
                "image": reservation["result_url"],
                "provider": "replicate",
                "model": REPLICATE_MODEL,
                "quality": quality,
                "credits_used": credits_required,
                "remaining_credits": new_balance,
                "status": "success",
                "accounting_status": "pending"
            }

        if existing_status == "failed":
            raise HTTPException(
                status_code=409,
                detail=(
                    "This editing request failed. "
                    "Use a new request ID for another attempt."
                )
            )

        raise HTTPException(
            status_code=409,
            detail={
                "message": (
                    "This editing request already exists. "
                    "Do not submit it again."
                ),
                "request_status": existing_status
            }
        )

    # RESERVE PROVIDER BUDGET
    estimated_cost = (
        REPLICATE_PRICES[quality]
        * REPLICATE_RESERVATION_MULTIPLIER
    )

    try:
        budget_reserved = (
            thomas_ai.reserve_provider_budget(
                "replicate",
                reservation_id,
                estimated_cost
            )
        )

    except Exception as error:
        print(
            "REPLICATE EDIT BUDGET ERROR:",
            repr(error),
            flush=True
        )

        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "failed",
                error_message="Provider budget reservation failed."
            )
        except Exception as status_error:
            print(
                "EDIT STATUS ERROR:",
                repr(status_error),
                flush=True
            )

        thomas_ai.refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail="Replicate budget reservation failed."
        )

    if not budget_reserved:

        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "failed",
                error_message="Provider budget unavailable."
            )
        except Exception as status_error:
            print(
                "EDIT STATUS ERROR:",
                repr(status_error),
                flush=True
            )

        thomas_ai.refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail="Replicate budget unavailable."
        )

    # GENERATION STATE
    generation_succeeded = False
    provider_request_started = False
    submission_uncertain = False
    replicate_failed = False

    prediction_id = None
    prediction = {}

    try:

        # UPLOAD ORIGINAL IMAGE TO CLOUDINARY
        original_upload = thomas_ai.cloudinary.uploader.upload(
            image_data,
            folder="thomas_ai/originals",
            resource_type="image"
        )

        original_image_url = original_upload.get("secure_url")

        if not original_image_url:
            raise RuntimeError(
                "Cloudinary returned no original image URL."
            )

        headers = {
            "Authorization": (
                f"Bearer {os.getenv('REPLICATE_API_TOKEN')}"
            ),
            "Content-Type": "application/json"
        }

        # MARK REQUEST AS SUBMITTING
        thomas_ai.update_image_request_status(
            current_user["user_id"],
            request_id,
            "submitting"
        )

        # START REPLICATE GENERATION
        provider_request_started = True

        try:
            response = requests.post(
                f"{REPLICATE_API_URL}/models/{REPLICATE_MODEL}/predictions",
                headers=headers,
                json={
                    "input": {
                        "prompt": prompt,
                        "input_images": [original_image_url],
                        "quality": quality,
                        "aspect_ratio": "auto",
                        "output_format": "png",
                        "number_of_images": 1
                    }
                },
                timeout=60
            )

        except Exception:
            submission_uncertain = True
            raise

        # SERVER ERRORS MAY HAVE AN UNCERTAIN OUTCOME
        if response.status_code >= 500:
            submission_uncertain = True
            response.raise_for_status()

        # DEFINITE PROVIDER REJECTION
        if response.status_code >= 400:
            replicate_failed = True

            print(
                "REPLICATE EDIT REJECTION:",
                response.status_code,
                response.text[:3000],
                flush=True
            )

            response.raise_for_status()

        # READ SUBMISSION RESPONSE
        try:
            prediction = response.json()
        except Exception:
            submission_uncertain = True
            raise RuntimeError(
                "Could not read Replicate response."
            )

        prediction_id = prediction.get("id")

        if not prediction_id:
            submission_uncertain = True
            raise RuntimeError(
                "Replicate returned no prediction ID."
            )

        # SAVE PREDICTION ID BEFORE POLLING
        try:
            thomas_ai.update_image_request_status(
                current_user["user_id"],
                request_id,
                "processing",
                prediction_id=prediction_id
            )
        except Exception:
            submission_uncertain = True
            raise

        # POLL REPLICATE
        deadline = time.time() + 240

        while time.time() < deadline:

            try:
                result = requests.get(
                    f"{REPLICATE_API_URL}/predictions/{prediction_id}",
                    headers=headers,
                    timeout=30
                )

                result.raise_for_status()
                prediction = result.json()

            except Exception:
                submission_uncertain = True
                raise

            status = prediction.get("status")

            if status == "succeeded":
                generation_succeeded = True
                break

            if status in ("failed", "canceled"):
                replicate_failed = True

                raise RuntimeError(
                    prediction.get("error")
                    or "Replicate editing failed."
                )

            time.sleep(2)

        if not generation_succeeded:
            submission_uncertain = True

            raise TimeoutError(
                "Replicate editing is still processing."
            )

        # RECORD PROVIDER COST
        provider_cost = REPLICATE_PRICES[quality]

        try:
            accounting_recorded = thomas_ai.record_generation(
                current_user["user_id"],
                quality,
                "replicate",
                reservation_id,
                REPLICATE_MODEL,
                provider_cost
            )
        except Exception as accounting_error:
            accounting_recorded = False

            print(
                "REPLICATE EDIT ACCOUNTING ERROR:",
                repr(accounting_error),
                flush=True
            )

        # GET GENERATED IMAGE
        output = prediction.get("output")

        if isinstance(output, list):
            edited_image_url = output[0] if output else None
        else:
            edited_image_url = output

        if not edited_image_url:
            raise RuntimeError(
                "Replicate returned no edited image."
            )

        # DOWNLOAD GENERATED IMAGE
        image_response = requests.get(
            edited_image_url,
            timeout=90
        )

        image_response.raise_for_status()

        if not image_response.content:
            raise RuntimeError(
                "Downloaded edited image is empty."
            )

        # SAVE PERMANENT IMAGE TO CLOUDINARY
        upload = thomas_ai.cloudinary.uploader.upload(
            image_response.content,
            folder="thomas_ai/edited",
            resource_type="image"
        )

        permanent_url = upload.get("secure_url")

        if not permanent_url:
            raise RuntimeError(
                "Cloudinary returned no edited image URL."
            )

        # MARK REQUEST COMPLETED
        thomas_ai.update_image_request_status(
            current_user["user_id"],
            request_id,
            "completed",
            prediction_id=prediction_id,
            result_url=permanent_url
        )

        print(
            "REPLICATE EDIT ACCOUNTING:",
            accounting_recorded,
            flush=True
        )

        print(
            "REPLICATE EDIT COMPLETED:",
            prediction_id,
            flush=True
        )

        print(
            "REPLICATE EDIT METRICS:",
            prediction.get("metrics"),
            flush=True
        )

        return {
            "image": permanent_url,
            "provider": "replicate",
            "model": REPLICATE_MODEL,
            "quality": quality,
            "credits_used": confirmed_credits,
            "remaining_credits": new_balance,
            "status": "success",
            "accounting_status": (
                "recorded" if accounting_recorded else "pending"
            )
        }

    except Exception as error:

        print(
            "REPLICATE EDIT ERROR:",
            repr(error),
            flush=True
        )

        # REPLICATE SUCCEEDED:
        # Preserve credits and provider accounting.
        if generation_succeeded:

            # RETRY IDEMPOTENT PROVIDER ACCOUNTING
            try:
                accounting_recorded = thomas_ai.record_generation(
                    current_user["user_id"],
                    quality,
                    "replicate",
                    reservation_id,
                    REPLICATE_MODEL,
                    REPLICATE_PRICES[quality]
                )
            except Exception as accounting_error:
                print(
                    "EDIT RECOVERY ACCOUNTING ERROR:",
                    repr(accounting_error),
                    flush=True
                )

            # MARK DELIVERY AS PENDING
            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "delivery_pending",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "EDIT DELIVERY STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Editing succeeded, but image delivery is pending. "
                    "Do not submit this request again."
                )
            )

        # UNCERTAIN PROVIDER OUTCOME
        if submission_uncertain or (
            provider_request_started and not replicate_failed
        ):

            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "unknown",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "EDIT UNKNOWN STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

            raise HTTPException(
                status_code=502,
                detail=(
                    "Editing outcome is uncertain. "
                    "Do not resubmit this request."
                )
            )

        # DEFINITE FAILURE BEFORE SUCCESSFUL GENERATION
        if not provider_request_started or replicate_failed:

            try:
                thomas_ai.release_provider_budget(
                    reservation_id
                )
            except Exception as release_error:
                print(
                    "EDIT RELEASE ERROR:",
                    repr(release_error),
                    flush=True
                )

            try:
                thomas_ai.refund_credits(
                    current_user["user_id"],
                    reservation_id,
                    quality
                )
            except Exception as refund_error:
                print(
                    "EDIT REFUND ERROR:",
                    repr(refund_error),
                    flush=True
                )

            try:
                thomas_ai.update_image_request_status(
                    current_user["user_id"],
                    request_id,
                    "failed",
                    prediction_id=prediction_id,
                    error_message=str(error)[:1000]
                )
            except Exception as status_error:
                print(
                    "EDIT FAILED STATUS ERROR:",
                    repr(status_error),
                    flush=True
                )

        raise HTTPException(
            status_code=502,
            detail="Image editing failed."
        )




@app.post("/replicate/image-recover/{request_id}")
def recover_image_request(
    request_id: str,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):
    # VALIDATE REQUEST ID
    try:
        parsed_request_id = uuid.UUID(request_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid image request ID."
        )

    user_id = current_user["user_id"]

    # LOAD ORIGINAL REQUEST
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        with connection.cursor() as cur:
            cur.execute("""
                SELECT
                    generation_type,
                    reservation_id,
                    quality,
                    status,
                    result_url,
                    provider_prediction_id
                FROM generation_requests
                WHERE user_id = %s::uuid
                  AND request_id = %s::uuid
                LIMIT 1
            """, (
                user_id,
                str(parsed_request_id)
            ))

            job = cur.fetchone()

    finally:
        if connection:
            connection.close()

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Image request not found."
        )

    (
        generation_type,
        reservation_id,
        quality,
        saved_status,
        saved_result_url,
        prediction_id
    ) = job

    # ALREADY COMPLETED
    if saved_status == "completed" and saved_result_url:
        return {
            "status": "completed",
            "image": saved_result_url,
            "recovered": True
        }

    # VALIDATE GENERATION TYPE
    if generation_type not in {
        "image_generate",
        "image_edit"
    }:
        raise HTTPException(
            status_code=400,
            detail="Unsupported generation type."
        )

    # NEVER SUBMIT A SECOND PREDICTION
    if not prediction_id:
        return {
            "status": saved_status,
            "image": None,
            "recovered": False,
            "message": (
                "Prediction ID is unavailable. "
                "Request requires reconciliation."
            )
        }

    # RETRIEVE EXISTING REPLICATE PREDICTION
    try:
        check = requests.get(
            f"{REPLICATE_API_URL}/predictions/{prediction_id}",
            headers=replicate_headers(),
            timeout=30
        )

        check.raise_for_status()
        prediction = check.json()

    except Exception as error:
        print(
            "IMAGE RECOVERY PREDICTION ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail="Could not retrieve Replicate prediction."
        )

    provider_status = prediction.get("status")

    # STILL PROCESSING
    if provider_status in {
        "starting",
        "processing",
        "queued"
    }:
        return {
            "status": "processing",
            "image": None,
            "recovered": False
        }

    # PROVIDER CONFIRMED FAILURE
    if provider_status in {
        "failed",
        "canceled"
    }:
        try:
            thomas_ai.release_provider_budget(
                reservation_id
            )

            thomas_ai.refund_credits(
                user_id,
                reservation_id,
                quality
            )

            thomas_ai.update_image_request_status(
                user_id,
                parsed_request_id,
                "failed",
                prediction_id=prediction_id,
                error_message=(
                    prediction.get("error")
                    or "Replicate generation failed."
                )
            )

            return {
                "status": "failed",
                "image": None,
                "recovered": True
            }

        except Exception as error:
            print(
                "IMAGE RECOVERY REFUND ERROR:",
                repr(error),
                flush=True
            )

            raise HTTPException(
                status_code=503,
                detail="Could not finalize failed image request."
            )

    # WAIT FOR A KNOWN SUCCESS STATE
    if provider_status != "succeeded":
        return {
            "status": "unknown",
            "image": None,
            "recovered": False
        }

    # PROVIDER SUCCEEDED.
    # DO NOT REFUND OR RELEASE THE RESERVATION.

    # RECORD PROVIDER ACCOUNTING
    accounting_recorded = False

    try:
        provider_cost = REPLICATE_PRICES[quality]

        accounting_recorded = (
            thomas_ai.record_generation(
                user_id,
                quality,
                "replicate",
                reservation_id,
                REPLICATE_MODEL,
                provider_cost
            )
        )

    except Exception as accounting_error:
        print(
            "IMAGE RECOVERY ACCOUNTING ERROR:",
            repr(accounting_error),
            flush=True
        )

    # GET PROVIDER OUTPUT
    output = prediction.get("output")

    if isinstance(output, list):
        output_url = output[0] if output else None
    else:
        output_url = output

    
    # RECORD PROVIDER ACCOUNTING
    accounting_recorded = False

    try:
        if generation_type == "image_generate":
            metrics = prediction.get("metrics") or {}

            if isinstance(output, list):
                output_count = len(output)
            else:
                output_count = 1 if output else 0

            model_variant = (
                metrics.get("model_variant") or quality
            )

            actual_output_count = (
                metrics.get("image_output_count") or output_count
            )

            provider_cost = (
                REPLICATE_PRICES[model_variant]
                * Decimal(str(actual_output_count))
            )

        else:
            # Match the existing image-edit endpoint.
            provider_cost = REPLICATE_PRICES[quality]

        accounting_recorded = (
            thomas_ai.record_generation(
                user_id,
                quality,
                "replicate",
                reservation_id,
                REPLICATE_MODEL,
                provider_cost
            )
        )

    except Exception as accounting_error:
        print(
            "IMAGE RECOVERY ACCOUNTING ERROR:",
            repr(accounting_error),
            flush=True
        )
        
    

    # DOWNLOAD PROVIDER IMAGE
    try:
        image_response = requests.get(
            output_url,
            timeout=60
        )

        image_response.raise_for_status()

        image_data = image_response.content

        if not image_data:
            raise RuntimeError(
                "Downloaded image is empty."
            )

        # SELECT ORIGINAL IMAGE DESTINATION
        cloudinary_folder = (
            "thomas_ai/generated"
            if generation_type == "image_generate"
            else "thomas_ai/edited"
        )

        # UPLOAD PERMANENT IMAGE
        upload = thomas_ai.cloudinary.uploader.upload(
            image_data,
            folder=cloudinary_folder,
            resource_type="image"
        )

        permanent_url = upload.get("secure_url")

        if not permanent_url:
            raise RuntimeError(
                "Cloudinary did not return a permanent image URL."
            )

    except Exception as delivery_error:
        print(
            "IMAGE RECOVERY DELIVERY ERROR:",
            repr(delivery_error),
            flush=True
        )

        thomas_ai.update_image_request_status(
            user_id,
            parsed_request_id,
            "delivery_pending",
            prediction_id=prediction_id,
            error_message=str(delivery_error)
        )

        return {
            "status": "delivery_pending",
            "image": None,
            "accounting_status": (
                "recorded" if accounting_recorded else "pending"
            )
        }

    # SAVE COMPLETED RESULT
    try:
        updated = thomas_ai.update_image_request_status(
            user_id,
            parsed_request_id,
            "completed",
            prediction_id=prediction_id,
            result_url=permanent_url,
            error_message=None
        )

        if not updated:
            # Another request may have completed it already.
            connection = psycopg2.connect(
                os.getenv("DATABASE_URL")
            )

            try:
                with connection.cursor() as cur:
                    cur.execute("""
                        SELECT status, result_url
                        FROM generation_requests
                        WHERE user_id = %s::uuid
                          AND request_id = %s::uuid
                    """, (
                        user_id,
                        str(parsed_request_id)
                    ))

                    existing = cur.fetchone()

            finally:
                connection.close()

            if existing and existing[0] == "completed":
                return {
                    "status": "completed",
                    "image": existing[1],
                    "recovered": True
                }

            raise RuntimeError(
                "Could not save recovered image result."
            )

    except Exception as save_error:
        print(
            "IMAGE RECOVERY SAVE ERROR:",
            repr(save_error),
            flush=True
        )

        try:
            thomas_ai.update_image_request_status(
                user_id,
                parsed_request_id,
                "delivery_pending",
                prediction_id=prediction_id,
                error_message=str(save_error)
            )
        except Exception as status_error:
            print(
                "IMAGE RECOVERY STATUS ERROR:",
                repr(status_error),
                flush=True
            )

        raise HTTPException(
            status_code=503,
            detail="Image recovered but completion could not be confirmed."
        )

    return {
        "status": "completed",
        "image": permanent_url,
        "recovered": True,
        "accounting_status": (
            "recorded" if accounting_recorded else "pending"
        )
    }
    





# ==========================================
# THOMAS AI — GENERIC REPLICATE VIDEO SYSTEM
# ==========================================

import os
import math
import uuid
import requests
import psycopg2
import cloudinary.uploader

from decimal import Decimal, ROUND_CEILING
from pydantic import BaseModel
from fastapi import HTTPException, Depends


# ==========================================
# MODEL CONFIGURATION
# ==========================================

VIDEO_MODEL = "alibaba/wan-3"

# WAN 3 pricing at 480p: $0.05 per second.
VIDEO_PRICE_PER_SECOND_USD = Decimal("0.05")

VIDEO_SUPPORTED_DURATIONS = (5, 10, 15)
VIDEO_RESOLUTION = "480p"

VIDEO_PROVIDER = "replicate"
VIDEO_CLOUDINARY_FOLDER = "thomas_ai/audio_video"

VIDEO_RESERVATION_MULTIPLIER = Decimal("1.10")

VIDEO_USD_TO_NGN_RATE = Decimal("1500")
VIDEO_PROVIDER_ALLOWANCE_NGN_PER_CREDIT = Decimal("20")

# ==========================================
# REQUEST FORMAT
# ==========================================

class AudioVideoRequest(BaseModel):
    prompt: str
    duration: int
    aspect_ratio: str = "16:9"
    
#================================
class ImageVideoRequest(BaseModel):
    prompt: str
    image_url: str
    duration: int
    aspect_ratio: str = "16:9"


# ==========================================
# MODEL INPUT ADAPTER
# ==========================================

def build_audio_video_input(data: AudioVideoRequest):

    return {
        "prompt": data.prompt,
        "duration": data.duration,
        "resolution": VIDEO_RESOLUTION,
        "aspect_ratio": data.aspect_ratio
    }

#======={{{{{{===========
def build_image_video_input(data: ImageVideoRequest):

    return {
        "prompt": data.prompt,
        "image": data.image_url,
        "duration": data.duration,
        "resolution": VIDEO_RESOLUTION,
        "aspect_ratio": data.aspect_ratio
    }


# ==========================================
# VALIDATION AND PRICING
# ==========================================

def validate_audio_video_request(data):

    if not data.prompt or not data.prompt.strip():
        raise HTTPException(
            status_code=400,
            detail="Prompt is required."
        )

    if len(data.prompt) > 5000:
        raise HTTPException(
            status_code=400,
            detail="Prompt is too long."
        )
        
#_____________&_&&__________
def validate_image_video_request(data):

    validate_audio_video_request(data)

    if not data.image_url or not data.image_url.strip():
        raise HTTPException(
            status_code=400,
            detail="An image URL is required."
        )

    from urllib.parse import urlparse

    parsed_url = urlparse(data.image_url)

    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "res.cloudinary.com"
    ):
        raise HTTPException(
            status_code=400,
            detail="Only HTTPS Cloudinary image URLs are supported."
        )

    if data.duration not in VIDEO_SUPPORTED_DURATIONS:
        raise HTTPException(
            status_code=400,
            detail="Duration must be 5, 10, or 15 seconds."
        )

    if data.aspect_ratio not in ("16:9", "9:16", "1:1"):
        raise HTTPException(
            status_code=400,
            detail="Unsupported aspect ratio."
        )


def estimate_audio_video_cost(duration):

    return (
        VIDEO_PRICE_PER_SECOND_USD
        * Decimal(str(duration))
    )


def calculate_audio_video_credits(provider_cost):

    naira_cost = (
        provider_cost * VIDEO_USD_TO_NGN_RATE
    )

    credits = (
        naira_cost / VIDEO_PROVIDER_ALLOWANCE_NGN_PER_CREDIT
    ).to_integral_value(rounding=ROUND_CEILING)

    return max(1, int(credits))


# ==========================================
# DATABASE
# ==========================================

def audio_video_db():

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise RuntimeError("DATABASE_URL is missing.")

    return psycopg2.connect(database_url)


def ensure_audio_video_table():

    connection = audio_video_db()

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    CREATE TABLE IF NOT EXISTS
                    replicate_audio_video_jobs (

                        reservation_id UUID PRIMARY KEY,
                        user_id UUID NOT NULL,
                        provider_request_id TEXT UNIQUE,
                        model TEXT NOT NULL,
                        duration INTEGER NOT NULL,
                        status TEXT NOT NULL DEFAULT 'processing',
                        output_url TEXT,
                        error TEXT,
                        accounting_status TEXT
                            NOT NULL DEFAULT 'pending',
                        refund_status TEXT
                            NOT NULL DEFAULT 'not_required',
                        created_at TIMESTAMPTZ
                            NOT NULL DEFAULT NOW(),
                        updated_at TIMESTAMPTZ
                            NOT NULL DEFAULT NOW()
                    );
                """)
                
                cur.execute("""
                    ALTER TABLE replicate_audio_video_jobs
                    ADD COLUMN IF NOT EXISTS refund_status TEXT
                    NOT NULL DEFAULT 'not_required';
                 """)
                

                # ADD THIS IMMEDIATELY AFTER THE CREATE TABLE
                cur.execute("""
                    CREATE INDEX IF NOT EXISTS
                    idx_replicate_audio_video_user
                    ON replicate_audio_video_jobs
                    (user_id, created_at DESC);
                """)

    finally:
        connection.close()


# ==========================================
# DATABASE UPDATE HELPER
# ==========================================

def update_audio_video_job(
    reservation_id,
    status=None,
    output_url=None,
    error=None,
    accounting_status=None
):

    connection = audio_video_db()

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    UPDATE replicate_audio_video_jobs

                    SET
                        status = COALESCE(%s, status),
                        output_url = COALESCE(%s, output_url),
                        error = %s,
                        accounting_status =
                            COALESCE(%s, accounting_status),
                        updated_at = NOW()

                    WHERE reservation_id = %s::uuid
                """, (
                    status,
                    output_url,
                    error,
                    accounting_status,
                    reservation_id
                ))

    finally:
        connection.close()


# ==========================================
# VIDEO GENERATION ENDPOINT
# ==========================================


def submit_audio_video_job(
    data,
    current_user,
    validator,
    input_builder
):

    validator(data)

    if VIDEO_MODEL == "OWNER/MODEL_NAME":
        raise HTTPException(
            status_code=503,
            detail="Video model has not been configured."
        )

    if VIDEO_PRICE_PER_SECOND_USD <= 0:
        raise HTTPException(
            status_code=503,
            detail="Video pricing is not configured."
        )

    api_key = os.getenv("REPLICATE_API_TOKEN")

    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Replicate is not configured."
        )

    ensure_audio_video_table()

    user_id = current_user["user_id"]
    quality = "standard"

    provider_cost = estimate_audio_video_cost(
        data.duration
    )

    provider_reservation = (
        provider_cost * VIDEO_RESERVATION_MULTIPLIER
    )

    credits_used = calculate_audio_video_credits(
        provider_reservation
    )

    # 1. Reserve customer credits.

    new_balance, reservation_id = (
        thomas_ai.reserve_credits(
            user_id,
            credits_used,
            quality,
            generation_type="video"
        )
    )

    # 2. Reserve provider budget.

    try:
        provider_reserved = (
            thomas_ai.reserve_provider_budget(
                VIDEO_PROVIDER,
                reservation_id,
                provider_reservation
            )
        )

    except Exception as error:

        print(
            "AUDIO VIDEO BUDGET ERROR:",
            repr(error),
            flush=True
        )

        thomas_ai.refund_credits(
            user_id,
            reservation_id,
            quality,
            generation_type="video"
        )

        raise HTTPException(
            status_code=503,
            detail="Could not reserve provider budget."
        )

    if not provider_reserved:

        thomas_ai.refund_credits(
            user_id,
            reservation_id,
            quality,
            generation_type="video"
        )

        raise HTTPException(
            status_code=503,
            detail="Video provider budget is unavailable."
        )

    # 3. Create database records.

    connection = audio_video_db()

    try:
        with connection:
            with connection.cursor() as cur:

                
                cur.execute("""
                    INSERT INTO generation_history (
                        user_id,
                        quality,
                        provider,
                        status,
                        reservation_id,
                        model,
                         accounting_status
                    )
                    VALUES (
                         %s, %s, %s, 'processing',
                        %s::uuid, %s, 'pending'
                    )
               """, (
                    user_id,
                    quality,
                    VIDEO_PROVIDER,
                    reservation_id,
                    VIDEO_MODEL
                 ))

                cur.execute("""
                    INSERT INTO replicate_audio_video_jobs (
                        reservation_id,
                        user_id,
                        model,
                        duration,
                        status
                    )
                    VALUES (
                        %s::uuid, %s::uuid, %s, %s, 'processing'
                    )
                """, (
                    reservation_id,
                    user_id,
                    VIDEO_MODEL,
                    data.duration
                ))

    except Exception as error:

        print(
            "AUDIO VIDEO JOB INSERT ERROR:",
            repr(error),
            flush=True
        )

        thomas_ai.refund_credits(
            user_id,
            reservation_id,
            quality,
            generation_type="video"
        )

        thomas_ai.release_provider_budget(
            reservation_id
        )

        raise HTTPException(
            status_code=503,
            detail="Could not create video job."
        )

    finally:
        connection.close()

    # 4. Submit prediction.

    endpoint = (
        f"{REPLICATE_API_URL}/models/"
        f"{VIDEO_MODEL}/predictions"
    )

    payload = {
        "input": input_builder(data)
    }

    try:

        response = requests.post(
            endpoint,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json=payload,
            timeout=60
        )

        if response.status_code >= 500:

            raise HTTPException(
                status_code=503,
                detail="Provider submission is uncertain."
            )

        if response.status_code >= 400:

            update_audio_video_job(
                reservation_id,
                status="failed",
                error="Provider rejected submission."
            )

            connection = audio_video_db()

            try:
                with connection:
                    with connection.cursor() as cur:
                        cur.execute("""
                            UPDATE generation_history
                            SET status = 'failed'
                            WHERE reservation_id = %s::uuid
                        """, (reservation_id,))
            finally:
                connection.close()

            thomas_ai.refund_credits(
                user_id,
                reservation_id,
                quality,
                generation_type="video"
            )

            thomas_ai.release_provider_budget(
                reservation_id
            )

            raise HTTPException(
                status_code=502,
                detail="Video submission was rejected."
            )

        prediction = response.json()

        prediction_id = prediction.get("id")

        if not prediction_id:
            raise ValueError(
                "Replicate returned no prediction ID."
            )

    except HTTPException:
        raise

    except Exception as error:

        print(
            "AUDIO VIDEO SUBMISSION UNCERTAIN:",
            repr(error),
            "RESERVATION:",
            reservation_id,
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail="Submission status is uncertain. Contact support if it does not appear."
        )

    # 5. Save prediction ID.

    connection = audio_video_db()

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    UPDATE replicate_audio_video_jobs
                    SET provider_request_id = %s,
                        updated_at = NOW()
                    WHERE reservation_id = %s::uuid
                """, (
                    prediction_id,
                    reservation_id
                ))

                cur.execute("""
                    UPDATE generation_history
                    SET provider_request_id = %s
                    WHERE reservation_id = %s::uuid
                """, (
                    prediction_id,
                    reservation_id
                ))

    except Exception as error:

        print(
            "AUDIO VIDEO ID SAVE ERROR:",
            repr(error),
            prediction_id,
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail="Video submitted. Job tracking needs reconciliation."
        )

    finally:
        connection.close()

    return {
        "status": "processing",
        "video_id": prediction_id,
        "reservation_id": reservation_id,
        "duration": data.duration,
        "credits_used": credits_used,
        "remaining_credits": new_balance,
        "model": VIDEO_MODEL
    }


@app.post("/replicate/generate-audio-video")
def generate_audio_video(
    data: AudioVideoRequest,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):

    return submit_audio_video_job(
        data,
        current_user,
        validate_audio_video_request,
        build_audio_video_input
    )


@app.post("/replicate/generate-image-video")
def generate_image_video(
    data: ImageVideoRequest,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):

    return submit_audio_video_job(
        data,
        current_user,
        validate_image_video_request,
        build_image_video_input
    )
    

# ==========================================
# VIDEO STATUS ENDPOINT
# ==========================================

@app.get("/replicate/audio-video-status/{video_id}")
def get_audio_video_status(
    video_id: str,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):

    if not video_id or len(video_id) > 150:
        raise HTTPException(
            status_code=400,
            detail="Invalid video ID."
        )

    ensure_audio_video_table()

    # 1. Verify job ownership.

    connection = audio_video_db()

    try:
        with connection.cursor() as cur:

            cur.execute("""
                SELECT
                    reservation_id,
                    duration,
                    status,
                    output_url,
                    model,
                    accounting_status
                FROM replicate_audio_video_jobs

                WHERE provider_request_id = %s
                  AND user_id = %s::uuid

                LIMIT 1
            """, (
                video_id,
                current_user["user_id"]
            ))

            job = cur.fetchone()

    finally:
        connection.close()

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Video job not found."
        )

    reservation_id = str(job[0])
    duration = job[1]
    local_status = job[2]
    saved_url = job[3]
    model = job[4]

    # 2. Return already completed jobs.

    
    
    if local_status == "completed":

        accounting_ok = job[5] == "recorded"

        if not accounting_ok:

            accounting_ok = thomas_ai.record_generation(
                user_id=current_user["user_id"],
                quality="standard",
                provider=VIDEO_PROVIDER,
                reservation_id=reservation_id,
                model=model,
                provider_cost_usd=estimate_audio_video_cost(duration)
            )

            if accounting_ok:
                update_audio_video_job(
                    reservation_id,
                    accounting_status="recorded"
                )

        return {
            "status": "completed",
            "video_id": video_id,
            "video_url": saved_url,
            "accounting_status": (
                "recorded" if accounting_ok else "pending"
            )
        }

    
    if local_status == "failed":
        
        thomas_ai.release_provider_budget(reservation_id)

        connection = audio_video_db()

        try:
            with connection:
                with connection.cursor() as cur:

                    cur.execute("""
                        SELECT refund_status, error
                        FROM replicate_audio_video_jobs
                        WHERE reservation_id = %s::uuid
                    """, (reservation_id,))

                    failed_job = cur.fetchone()

        finally:
            connection.close()

        
        if not failed_job:
            raise HTTPException(
                status_code=404,
                detail="Failed video job not found."
            )

        refund_status, saved_error = failed_job

        if refund_status != "recorded":

            thomas_ai.refund_credits(
                current_user["user_id"],
                reservation_id,
                "standard",
                generation_type="video"
            )

            connection = audio_video_db()

            try:
                with connection:
                    with connection.cursor() as cur:

                        cur.execute("""
                            SELECT 1
                            FROM credit_transactions
                            WHERE reservation_id = %s::uuid
                              AND transaction_type = 'generation_refund'
                        """, (reservation_id,))

                        if cur.fetchone():
                            cur.execute("""
                                UPDATE replicate_audio_video_jobs
                                SET refund_status = 'recorded',
                                    updated_at = NOW()
                                WHERE reservation_id = %s::uuid
                            """, (reservation_id,))

            finally:
                connection.close()

        

        return {
            "status": "error",
            "video_id": video_id,
            "error": saved_error or "Video generation failed."
}

    # 3. Retrieve provider status.
    
    api_key = os.getenv("REPLICATE_API_TOKEN")

    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Replicate is not configured."
        )

    try:

        response = requests.get(
            f"{REPLICATE_API_URL}/predictions/{video_id}",
            headers={
                "Authorization": f"Bearer {api_key}"
            },
            timeout=30
        )

        response.raise_for_status()

        prediction = response.json()

    except requests.RequestException as error:

        print(
            "AUDIO VIDEO STATUS ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not retrieve video status."
        )

    provider_status = prediction.get("status")

    # 4. Still processing.

    if provider_status in ("starting", "processing"):

        return {
            "status": "processing",
            "video_id": video_id
        }

    # 5. Confirmed provider failure.

    if provider_status in ("failed", "canceled"):

        connection = audio_video_db()

        try:
            with connection:
                with connection.cursor() as cur:

                    cur.execute("""
                        UPDATE replicate_audio_video_jobs
                        SET status = 'failed',
                            error = %s,
                            updated_at = NOW()
                        WHERE reservation_id = %s::uuid
                          AND status = 'processing'
                    """, (
                        str(prediction.get("error") or "Provider failed."),
                        reservation_id
                    ))

                    changed = cur.rowcount

                    cur.execute("""
                        UPDATE generation_history
                        SET status = 'failed'
                        WHERE reservation_id = %s::uuid
                          AND status = 'processing'
                    """, (reservation_id,))

        finally:
            connection.close()

        
        
        if changed:
            thomas_ai.release_provider_budget(reservation_id)

            refund_result = thomas_ai.refund_credits(
                current_user["user_id"],
                reservation_id,
                "standard",
                generation_type="video"
            )

            connection = audio_video_db()

            try:
                with connection:
                    with connection.cursor() as cur:

                        cur.execute("""
                            SELECT 1
                            FROM credit_transactions
                            WHERE reservation_id = %s::uuid
                              AND transaction_type = 'generation_refund'
                        """, (reservation_id,))

                        refund_already_exists = cur.fetchone() is not None

                        if refund_result is not False or refund_already_exists:
                            cur.execute("""
                                UPDATE replicate_audio_video_jobs
                                SET refund_status = 'recorded',
                                    updated_at = NOW()
                                WHERE reservation_id = %s::uuid
                            """, (reservation_id,))

            finally:
                connection.close()

        return {
            "status": "error",
            "video_id": video_id,
            "error": str(prediction.get("error") or "Generation failed.")
        }

    # 6. Provider completed.

    if provider_status != "succeeded":

        return {
            "status": "processing",
            "video_id": video_id
        }

    output = prediction.get("output")

    if isinstance(output, str):
        video_url = output

    elif isinstance(output, list) and output:
        video_url = output[0]

    else:
        raise HTTPException(
            status_code=502,
            detail="Provider completed without a usable video URL."
        )

    # 7. Upload video to Cloudinary.

    try:

        uploaded = cloudinary.uploader.upload(
            video_url,
            resource_type="video",
            folder=VIDEO_CLOUDINARY_FOLDER,
            public_id=reservation_id,
            overwrite=True
          )

        permanent_url = uploaded.get("secure_url")

        if not permanent_url:
            raise ValueError(
                "Cloudinary returned no permanent URL."
            )

    except Exception as error:

        print(
            "AUDIO VIDEO CLOUDINARY ERROR:",
            repr(error),
            flush=True
        )

        # Do not refund: the provider already generated the video.
        raise HTTPException(
            status_code=503,
            detail="Video generated, but permanent storage needs retry."
        )

    # 8. Save completed video.

    connection = audio_video_db()

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    UPDATE replicate_audio_video_jobs
                    SET status = 'completed',
                        output_url = %s,
                        updated_at = NOW()
                    WHERE reservation_id = %s::uuid
                      AND status = 'processing'
                """, (
                    permanent_url,
                    reservation_id
                ))

                cur.execute("""
                    UPDATE generation_history
                    SET status = 'success'
                    WHERE reservation_id = %s::uuid
                      AND status = 'processing'
                """, (reservation_id,))

    finally:
        connection.close()

    # 9. Settle provider cost and record generation.

    actual_cost = estimate_audio_video_cost(duration)

    accounting_ok = thomas_ai.record_generation(
        user_id=current_user["user_id"],
        quality="standard",
        provider=VIDEO_PROVIDER,
        reservation_id=reservation_id,
        model=model,
        provider_cost_usd=actual_cost
    )

    if accounting_ok:

        update_audio_video_job(
            reservation_id,
            accounting_status="recorded"
        )

    else:

        print(
            "AUDIO VIDEO ACCOUNTING PENDING:",
            video_id,
            flush=True
        )

    return {
        "status": "completed",
        "video_id": video_id,
        "video_url": permanent_url,
        "accounting_status": (
            "recorded" if accounting_ok else "pending"
        )
    }




@app.get("/replicate/image-status/{request_id}")
def get_image_request_status(
    request_id: str,
    current_user: dict = Depends(
        thomas_ai.get_authenticated_user
    )
):
    try:
        parsed_request_id = uuid.UUID(request_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Invalid image request ID."
        )

    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        with connection.cursor() as cur:
            cur.execute("""
                SELECT
                    status,
                    result_url,
                    error_message,
                    provider_prediction_id
                FROM generation_requests
                WHERE user_id = %s::uuid
                  AND request_id = %s
                LIMIT 1
            """, (
                current_user["user_id"],
                str(parsed_request_id)
            ))

            job = cur.fetchone()

    finally:
        connection.close()

    if not job:
        raise HTTPException(
            status_code=404,
            detail="Image request not found."
        )

    status, result_url, error_message, prediction_id = job

    return {
        "status": status,
        "image": result_url,
        "error": error_message,
        "prediction_id": prediction_id
    }
    

