print("STARTUP CHECK 0: PYTHON FILE ENTERED", flush=True)
import os
import io
import requests
import psycopg2
import base64
import time
import uuid
import secrets
import hmac
import hashlib
import cloudinary
import cloudinary.uploader
from fastapi import UploadFile, File, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from decimal import Decimal
from fastapi import Request
from fastapi import Depends
from openai import OpenAI
import openai
print("OPENAI SDK VERSION:", openai.__version__, flush=True)
from PIL import Image
from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from pydantic import BaseModel, Field
from pwdlib import PasswordHash
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from pydantic import EmailStr
from pydantic import BaseModel, EmailStr
from decimal import Decimal, ROUND_HALF_UP
from pydantic import BaseModel
import ipaddress
from fastapi.responses import HTMLResponse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile
import urllib.request
import uuid

print("STARTUP CHECK 1: BEFORE SCENEDETECT", flush=True)

from scenedetect import AdaptiveDetector, open_video, SceneManager
print("STARTUP CHECK 2: SCENEDETECT IMPORTED", flush=True)

print("STARTUP CHECK 3: BEFORE PASSWORD HASH", flush=True)
password_hash = PasswordHash.recommended()
print("STARTUP CHECK 4: PASSWORD HASH READY", flush=True)

CHARACTER_REPLACEMENT_EXECUTOR = ThreadPoolExecutor(
    max_workers=2,
    thread_name_prefix="character-replacement"
)


app = FastAPI(title="Thomas AI Backend")
print("THOMAS AI: REACHED FASTAPI INITIALIZATION", flush=True)
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)

@app.get("/app-config")
def get_app_config():
    active_backend_url = os.getenv(
        "ACTIVE_BACKEND_URL",
        "https://thomas-ai-backend-2.onrender.com"
    ).rstrip("/")

    return {
        "backend_url": active_backend_url
    }
    
#credits costs 
CREDIT_COSTS = {
    "low": 1,
    "medium": 4,
    "high": 10
}

VIDEO_CREDIT_COST = 6
REPLICATE_VIDEO_ACTUAL_COST_USD = "0.065"

REPLICATE_VIDEO_ESTIMATED_COST = 0.065
VIDEO_MODEL = "wan-video/wan-2.2-i2v-fast"

OPENAI_MAX_IMAGE_RESERVATION_USD = Decimal("0.15")

REPLICATE_BILLING_MODE = os.getenv(
    "REPLICATE_BILLING_MODE",
    "prepaid"
).lower()

REPLICATE_SPENDING_LIMIT_USD = Decimal(
    os.getenv(
        "REPLICATE_SPENDING_LIMIT_USD",
        "0"
    )
)

REPLICATE_AUTO_RELOAD_ENABLED = (
    os.getenv(
        "REPLICATE_AUTO_RELOAD_ENABLED",
        "false"
    ).lower() == "true"
)



CREDIT_PACKAGES = {
    "starter": {
        "amount": 60000,
        "credits": 20
    },
    "basic": {
        "amount": 150000,
        "credits": 50
    },
    "standard": {
        "amount": 450000,
        "credits": 150
    },
    "growth": {
        "amount": 1500000,
        "credits": 500
    },
    "pro": {
        "amount": 3000000,
        "credits": 1000
    },
    "ultimate": {
        "amount": 6000000,
        "credits": 2000
    }
}


USD_CREDIT_PACKAGES = {
    "starter": {
        "amount": 199,
        "credits": 50
    },
    "basic": {
        "amount": 399,
        "credits": 150
    },
    "standard": {
        "amount": 999,
        "credits": 450
    },
    "growth": {
        "amount": 2499,
        "credits": 1200
    }
}



# International pricing conversion
INTERNATIONAL_USD_TO_NGN_RATE = 1500

PROVIDER_FUNDING_CONFIG = {
    "enabled": True,
    "reserve_currency": "NGN",
    "provider_currency": "USD",

    # Set this to the actual rate when funding USD.
    # None means USD allocations remain paused.
    "usd_to_ngn_rate": 1344.78,

    "minimum_reserve_minor": 0,

    "providers": {
    "cloudflare": 1,
    "openai": 1,
    "luma": 1,
    "pixverse": 1,
    "aimlapi": 1
    }
    
}



import asyncio
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import urllib.request
from scenedetect import AdaptiveDetector, open_video, SceneManager



def upload_generated_media_to_cloudinary(
    local_path: str,
    media_type: str,
    folder: str = None
) -> str:
    """
    Upload generated images or videos to Cloudinary.
    Returns the permanent secure URL.
    """
    import os
    import cloudinary
    import cloudinary.uploader

    media_type = media_type.lower().strip()

    if media_type not in ("image", "video"):
        raise ValueError("Media type must be image or video.")

    if not os.path.isfile(local_path):
        raise FileNotFoundError(
            f"Generated file not found: {local_path}"
        )

    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    )

    if not all([
        os.getenv("CLOUDINARY_CLOUD_NAME"),
        os.getenv("CLOUDINARY_API_KEY"),
        os.getenv("CLOUDINARY_API_SECRET")
    ]):
        raise ValueError("Cloudinary configuration is incomplete.")

    if folder is None:
        folder = f"thomas_ai/generated_{media_type}s"

    uploaded = cloudinary.uploader.upload(
        local_path,
        resource_type=media_type,
        folder=folder,
        timeout=1200
    )

    secure_url = uploaded.get("secure_url")

    if not secure_url:
        raise ValueError(
            f"Cloudinary {media_type} upload returned no secure URL."
        )

    return secure_url




def download_replicate_output(
    output_url: str,
    destination_path: str,
    replicate_token: str | None = None,
) -> str:
    """Download a completed Replicate output to local storage."""

    import os
    import urllib.parse
    import urllib.request
    import urllib.error

    if (
        not isinstance(output_url, str)
        or not output_url.startswith("https://")
    ):
        raise ValueError(
            f"Invalid Replicate output URL: {output_url!r}"
        )

    parsed = urllib.parse.urlparse(output_url)
    host = (parsed.hostname or "").lower()

    os.makedirs(
        os.path.dirname(os.path.abspath(destination_path)),
        exist_ok=True,
    )

    headers = {
        "User-Agent": "ThomasAI/1.0"
    }

    request = urllib.request.Request(
        output_url,
        headers=headers,
    )

    try:
        opener = urllib.request.urlopen(
            request,
            timeout=120,
        )

    except urllib.error.HTTPError as err:
        if (
            err.code not in (401, 403)
            or not replicate_token
            or not (
                host == "replicate.delivery"
                or host.endswith(".replicate.delivery")
            )
        ):
            print(
                "DOWNLOAD INITIAL REQUEST FAILED:",
                "HOST:", host,
                "HTTP:", err.code,
                flush=True,
            )
            raise

        print(
            "DOWNLOAD: RETRYING WITH REPLICATE AUTH",
            "HOST:", host,
            flush=True,
        )

        auth_headers = {
            "User-Agent": "ThomasAI/1.0",
            "Authorization": f"Bearer {replicate_token}",
        }

        auth_request = urllib.request.Request(
            output_url,
            headers=auth_headers,
        )

        try:
            opener = urllib.request.urlopen(
                auth_request,
                timeout=120,
            )

        except urllib.error.HTTPError as auth_error:
            print(
                "DOWNLOAD AUTHENTICATED RETRY FAILED:",
                "HOST:", host,
                "HTTP:", auth_error.code,
                flush=True,
            )
            raise

    with opener as response:
        if response.status != 200:
            raise RuntimeError(
                f"Replicate download failed: HTTP {response.status}"
            )

        with open(destination_path, "wb") as output_file:
            while True:
                chunk = response.read(1024 * 1024)

                if not chunk:
                    break

                output_file.write(chunk)

    if (
        not os.path.isfile(destination_path)
        or os.path.getsize(destination_path) == 0
    ):
        raise RuntimeError("Downloaded output is empty.")

    return destination_path
    


def finalize_generated_media(
    output_url: str,
    media_type: str,
    generation_id: str,
    folder: str = None
) -> str:
    """
    Download Replicate output, upload to Cloudinary,
    and return the permanent Cloudinary URL.
    """
    import os
    import tempfile

    extension = ".mp4" if media_type == "video" else ".png"

    temp_dir = tempfile.gettempdir()

    local_path = os.path.join(
        temp_dir,
        f"thomas_ai_{generation_id}{extension}"
    )

    try:
        print(
            "MEDIA FINALIZATION: DOWNLOAD STARTED",
            generation_id,
            flush=True
        )

        download_replicate_output(
            output_url,
            local_path,
            replicate_token=os.getenv("REPLICATE_API_TOKEN")
        )

        print(
            "MEDIA FINALIZATION: DOWNLOAD COMPLETED",
            generation_id,
            "SIZE:",
            os.path.getsize(local_path),
            flush=True
        )

        print(
            "MEDIA FINALIZATION: CLOUDINARY UPLOAD STARTED",
            generation_id,
            flush=True
        )

        permanent_url = upload_generated_media_to_cloudinary(
            local_path,
            media_type,
            folder
        )

        print(
            "MEDIA FINALIZATION: CLOUDINARY UPLOAD COMPLETED",
            generation_id,
            flush=True
        )

        return permanent_url

    finally:
        if os.path.exists(local_path):
            os.remove(local_path)



def save_generation_result(
    reservation_id: str,
    result_url: str,
    media_type: str
) -> bool:
    """Save the permanent Cloudinary URL to generation history."""
    if media_type not in ("image", "video"):
        raise ValueError("Invalid media type.")

    if not result_url.startswith("https://"):
        raise ValueError("Invalid permanent media URL.")

    connection = psycopg2.connect(os.getenv("DATABASE_URL"))

    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE generation_history
                    SET result_url = %s,
                        media_type = %s
                    WHERE reservation_id = %s::uuid
                      AND status IN ('processing', 'success')
                    RETURNING id;
                """, (result_url, media_type, reservation_id))

                return cursor.fetchone() is not None
    finally:
        connection.close()



def create_consistent_character_replacement(
    video_url: str,
    image_url: str,
    generation_id: str,
    duration: float,
    resolution: str = "480p",
    min_scene_sec: float = 0.8,
    max_concurrency: int = 3,
    poll_interval_sec: float = 3.0,
    max_wait_sec: float = 1800.0,
    cleanup_temp_cloudinary: bool = False,
) -> dict:
    """
    Fast standalone character replacement with scene-cut splitting:
    1. Downloads source video and detects scene cuts via PySceneDetect.
    2. If cuts exist, slices shots quickly, uploads to Cloudinary, submits & polls
    Replicate concurrently, stitches shots directly, and uploads the final MP4.
    3. Only normalizes mismatched shots before stitching if dimensions/FPS differ.
    Returns {"video_url": final_url, "was_split": bool, "segment_count": int}.
    """
    import os
    import cloudinary
    import cloudinary.uploader
    

    cloudinary.config(  
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),  
        api_key=os.getenv("CLOUDINARY_API_KEY"),  
        api_secret=os.getenv("CLOUDINARY_API_SECRET"),  
    )  

    temp_cloudinary_public_ids: list[str] = []  

    def _run_ffmpeg(cmd: list[str], step_name: str) -> None:
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                timeout=180,
            )

            if proc.returncode != 0:
                err_tail = (proc.stderr or "")[-800:]
                raise RuntimeError(
                    f"FFmpeg failed during {step_name}: {err_tail}"
                )

        except subprocess.TimeoutExpired:
            raise TimeoutError(
                f"FFmpeg timed out during {step_name} after 180 seconds."
            )
        
    def _download(url: str, dest: str) -> None:  
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})  
        with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:  
            shutil.copyfileobj(resp, out)  

    def _upload_video(local_path: str, folder: str, track_for_cleanup: bool = False) -> str:  
        uploaded = cloudinary.uploader.upload(  
            local_path,  
            resource_type="video",  
            folder=folder,  
        )  
        sec_url = uploaded.get("secure_url")  
        if not sec_url:  
            raise ValueError(f"Cloudinary upload missing secure_url: {uploaded}")  
        if track_for_cleanup and uploaded.get("public_id"):  
            temp_cloudinary_public_ids.append(uploaded["public_id"])  
            
        return sec_url  

    def _extract_url(payload: dict) -> str:  
        output = payload.get("output")  
        if isinstance(output, list) and output:  
            output = output[0]  
        if isinstance(output, str) and output.startswith("http"):  
            return output  
        raise ValueError(f"Missing output URL in prediction response: {payload}")  

    
    
    def _save_segment(
         segment_index,
        start_seconds,
        end_seconds,
        status,
        prediction_id=None,
        output_url=None,
        error=None,
        metrics=None
    ):
        import json

        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        try:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        INSERT INTO character_replacement_segments (
                            generation_id,
                            segment_index,
                            start_seconds,
                            end_seconds,
                            prediction_id,
                            status,
                            output_url,
                            error,
                            metrics,
                            updated_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s,
                            %s::jsonb, NOW()
                         )
                        ON CONFLICT (generation_id, segment_index)
                        DO UPDATE SET
                            prediction_id = COALESCE(
                                EXCLUDED.prediction_id,
                                character_replacement_segments.prediction_id
                            ),
                            status = EXCLUDED.status,
                            output_url = COALESCE(
                                EXCLUDED.output_url,
                                character_replacement_segments.output_url
                            ),
                            error = EXCLUDED.error,
                            metrics = COALESCE(
                                EXCLUDED.metrics,
                                character_replacement_segments.metrics
                            ),
                            updated_at = NOW()
                    """, (
                        generation_id,
                        segment_index,
                        start_seconds,
                        end_seconds,
                        prediction_id,
                        status,
                        output_url,
                        error,
                        json.dumps(metrics) if metrics is not None else None
                    ))
        finally:
            connection.close()

    
    def _submit_and_poll(
        clip_url: str,
        segment_index=None,
        start_seconds=0.0,
        end_seconds=0.0
    ) -> dict:

        if segment_index is not None:
            _save_segment(
                segment_index,
                start_seconds,
                end_seconds,
                "pending"
            )

        try:
            created = submit_character_replacement(
                clip_url,
                image_url,
                resolution,
                seed=12345
            )

            pred_id = created.get("id")

            if not pred_id:
                raise ValueError(
                    "Replicate did not return a prediction ID."
                )

            if segment_index is not None:
                _save_segment(
                    segment_index,
                    start_seconds,
                    end_seconds,
                    "processing",
                    prediction_id=pred_id
                )

        
            started_at = time.monotonic()
            consecutive_poll_errors = 0

            while time.monotonic() - started_at <= max_wait_sec:

                try:
                    state = get_character_replacement_status(pred_id)
                    consecutive_poll_errors = 0

                except Exception as poll_err:
                    consecutive_poll_errors += 1

                    if consecutive_poll_errors >= 5:
                        raise RuntimeError(
                            f"Repeated Replicate polling errors: {poll_err}"
                        )

                    time.sleep(poll_interval_sec)
                    continue

                status = (state.get("status") or "").lower()

                if status == "succeeded":

                    output_url = _extract_url(state)

                    if not output_url:
                        raise ValueError(
                            "Replicate completed without an output URL."
                        )

                    metrics = state.get("metrics") or {}
                    print(
                        "CHARACTER REPLACEMENT REPLICATE RESPONSE:",
                        {
                            "prediction_id": pred_id,
                            "metrics": metrics,
                            "status": state.get("status"),
                            "completed_at": state.get("completed_at")
                        },
                        flush=True
                                        )

                    
                    if segment_index is not None:
                        _save_segment(
                            segment_index,
                            start_seconds,
                            end_seconds,
                            "completed",
                            prediction_id=pred_id,
                            output_url=output_url,
                            metrics=metrics
                        )

                    return {
                        "prediction_id": pred_id,
                        "video_url": output_url,
                        "metrics": metrics
                    }

                if status in {"failed", "canceled", "cancelled"}:
                    raise RuntimeError(
                        f"Replicate prediction {pred_id} ended with "
                        f"status {status}: {state.get('error')}"
                    )

                time.sleep(poll_interval_sec)

            raise TimeoutError(
                f"Prediction {pred_id} timed out."
            )

        except Exception as exc:

            if segment_index is not None:
                try:
                    _save_segment(
                        segment_index,
                        start_seconds,
                        end_seconds,
                        "error",
                        error=str(exc)[:2000]
                    )
                except Exception as save_err:
                    print(
                        "SEGMENT ERROR SAVE FAILED:",
                        str(save_err)
                    )

            raise


    def _detect_segments(local_video: str) -> list[tuple[float, float]]:
    
        video = open_video(local_video)
        manager = SceneManager()
        manager.add_detector(AdaptiveDetector())
        manager.detect_scenes(video)

        scenes = manager.get_scene_list()

        if len(scenes) <= 1:
            return []

        raw_segments = []

        for start_tc, end_tc in scenes:
            start = start_tc.get_seconds()
            end = end_tc.get_seconds()

            if end > start:
                raw_segments.append((start, end))

        if len(raw_segments) <= 1:
            return []

        segments = []

        for start, end in raw_segments:
            if not segments:
                segments.append((start, end))
                continue

            previous_start, previous_end = segments[-1]

            if end - start < min_scene_sec:
                segments[-1] = (previous_start, end)
            else:
                segments.append((start, end))

        if len(segments) > 1:
            last_start, last_end = segments[-1]

            if last_end - last_start < min_scene_sec:
                previous_start, _ = segments[-2]
                segments[-2] = (previous_start, last_end)
                segments.pop()

        return segments if len(segments) > 1 else []
    
    def _slice_clip_fast(src: str, dst: str, start_s: float, end_s: float) -> None:
        dur = end_s - start_s

        if dur <= 0:
            raise ValueError("Invalid video segment duration.")

        _run_ffmpeg(
            [
                "ffmpeg", "-y",
                "-ss", f"{start_s:.3f}",
                "-i", src,
                "-t", f"{dur:.3f}",
                "-map", "0:v:0",
                "-map", "0:a?",
                "-c:v", "libx264",
                "-preset", "ultrafast",
                "-crf", "23",
                "-c:a", "aac",
                "-b:a", "128k",
                "-avoid_negative_ts", "make_zero",
                "-movflags", "+faststart",
                dst,
            ],
            step_name="slice_clip"
        ) 

    def _probe_stream_info(video_path: str) -> tuple[int, int, str]:
        try:
            proc = subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,r_frame_rate",
                    "-of", "csv=p=0:s=,",
                    video_path,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=30,
            )

            if proc.returncode == 0 and proc.stdout.strip():
                parts = proc.stdout.strip().split(",")

                if len(parts) >= 3:
                    w = int(parts[0])
                    h = int(parts[1])
                    fps = parts[2].strip()

                    if w >= 2 and h >= 2 and fps not in {"0/0", "0"}:
                        w -= w % 2
                        h -= h % 2

                        return max(2, w), max(2, h), fps

        except (subprocess.TimeoutExpired, ValueError, OSError) as exc:
            print("FFPROBE ERROR:", str(exc))

        return 480, 854, "30"


    def _stitch_shots_fast(
        shot_files: list[str],
        out_file: str,
        original_video: str
    ) -> None:

        if not shot_files:
            raise ValueError("No generated video segments to stitch.")

        work_dir = Path(out_file).parent

        specs = [_probe_stream_info(p) for p in shot_files]

        base_w, base_h, base_fps = specs[0]
 
        if base_w < 2 or base_h < 2:
            raise ValueError("Invalid video dimensions.")

        normalized_files = []

        for idx, shot in enumerate(shot_files):

            norm_path = str(
                work_dir / f"norm_{idx:02d}.mp4"
            )

            vf = (
                f"scale={base_w}:{base_h}:"
                f"force_original_aspect_ratio=decrease,"
                f"pad={base_w}:{base_h}:(ow-iw)/2:(oh-ih)/2,"
                f"fps={base_fps},format=yuv420p"
            )

            _run_ffmpeg(
                [
                    "ffmpeg", "-y",
                    "-i", shot,
                    "-vf", vf,
                    "-an",
                    "-c:v", "libx264",
                    "-preset", "medium",
                    "-crf", "18",
                    "-movflags", "+faststart",
                    norm_path,
                ],
                step_name=f"normalize_shot_{idx}",
            )

            normalized_files.append(norm_path)

        list_file = work_dir / "shots.txt"

        with open(list_file, "w", encoding="utf-8") as fh:
            for p in normalized_files:
                safe = (
                    Path(p).resolve()
                    .as_posix()
                    .replace("'", "'\\''")
                )
                fh.write(f"file '{safe}'\n")

        silent_video = str(
            work_dir / "stitched_silent.mp4"
        )

        _run_ffmpeg(
            [
                "ffmpeg", "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(list_file),
                "-an",
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                silent_video,
            ],
            step_name="stitch_video",
        )

        _run_ffmpeg(
            [
                "ffmpeg", "-y",
                "-i", silent_video,
                "-i", original_video,
                "-map", "0:v:0",
                "-map", "1:a:0?",
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "128k",
                "-shortest",
                "-movflags", "+faststart",
                out_file,
            ],
            step_name="restore_original_audio",
        )
    

    async def _run() -> dict:  
        tmp_dir = tempfile.mkdtemp(prefix="char_split_fast_")  
        try:  
            tmp_path = Path(tmp_dir)  
            orig_local = str(tmp_path / "source.mp4")  
            await asyncio.to_thread(_download, video_url, orig_local)  

            segments = await asyncio.to_thread(_detect_segments, orig_local)  
        
        
            if not segments:
                result = await asyncio.to_thread(
                    _submit_and_poll,
                    video_url,
                    0,
                    0.0,
                    duration
                )

                original_local = os.path.join(
                    tmp_dir,
                    "original.mp4"
                )

                final_local = os.path.join(
                    tmp_dir,
                    "final.mp4"
                )

                await asyncio.to_thread(
                    _download,
                    video_url,
                    original_local
                )

                generated_local = os.path.join(
                    tmp_dir,
                    "generated.mp4"
                )

                await asyncio.to_thread(
                    _download,
                    result["video_url"],
                    generated_local
                )

                await asyncio.to_thread(
                    _stitch_shots_fast,
                    [generated_local],
                    final_local,
                    original_local
                )

                final_url = await asyncio.to_thread(
                    upload_generated_media_to_cloudinary,
                    final_local,
                    "video",
                    "thomas_ai/character_replacement/results"
                )
                return {
                    "video_url": final_url,
                    "was_split": False,
                    "segment_count": 1,
                    "segments": [result]
                }

            sem = asyncio.Semaphore(max_concurrency)

            async def _process_shot(idx: int, start_s: float, end_s: float) -> dict:
                seg_in = str(tmp_path / f"seg_{idx:02d}_in.mp4")  
                seg_out = str(tmp_path / f"seg_{idx:02d}_out.mp4")  
                await asyncio.to_thread(_slice_clip_fast, orig_local, seg_in, start_s, end_s)  

                async with sem:  
                    seg_cloud_url = await asyncio.to_thread(  
                        _upload_video, seg_in, "character_replacement_temp_splits", cleanup_temp_cloudinary  
                    )  
                    result = await asyncio.to_thread(
                        _submit_and_poll,
                        seg_cloud_url,
                        idx,
                        start_s,
                        end_s
                    )

                    gen_url = result["video_url"]
                await asyncio.to_thread(_download, gen_url, seg_out)  
                return {
                     "file": seg_out,
                     "prediction_id": result["prediction_id"],
                    "metrics": result["metrics"],
                    "start_seconds": start_s,
                    "end_seconds": end_s
                }

        
            results = await asyncio.gather(
                *(
                    _process_shot(i, s, e)
                    for i, (s, e) in enumerate(segments)
                ),
                return_exceptions=True
            )

            failures = [
                result for result in results
                if isinstance(result, BaseException)
            ]

            if failures:
                raise RuntimeError(
                    f"{len(failures)} video segment(s) failed. "
                    f"First error: {failures[0]}"
                ) from failures[0]

            rendered_results = results

            rendered_shots = [
                item["file"] for item in rendered_results
            ]

            final_local = str(tmp_path / "final_output.mp4")  
            await asyncio.to_thread(
                _stitch_shots_fast,
                rendered_shots,
                final_local,
                orig_local
                    )  
            
            final_url = await asyncio.to_thread(
                upload_generated_media_to_cloudinary,
                final_local,
                "video",
                "thomas_ai/character_replacement/results"
            )

            return {
                "video_url": final_url,
                "was_split": True,
                "segment_count": len(segments),
                "segments": rendered_results
            }

        
        finally:
            
            shutil.rmtree(tmp_dir, ignore_errors=True)

            if cleanup_temp_cloudinary and temp_cloudinary_public_ids:
                for pub_id in temp_cloudinary_public_ids:
                    
                    try:
                        cloudinary.uploader.destroy(
                            pub_id,
                            resource_type="video"
                        )
                    except Exception:
                        pass
            
    
    try:
        asyncio.get_running_loop()
        
    except RuntimeError:
        return asyncio.run(_run())

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(
                asyncio.run,
                _run()
            ).result()

def calculate_character_replace_credits(duration_seconds):
    from decimal import Decimal, ROUND_CEILING

    duration = Decimal(str(duration_seconds))

    if (
        not duration.is_finite()
        or not Decimal("1") <= duration <= Decimal("30")
    ):
        raise ValueError(
            "Video duration must be between 1 and 30 seconds."
        )

    credits = duration * Decimal("2")

    return int(
        credits.to_integral_value(rounding=ROUND_CEILING)
    )
    
class CreditPurchaseRequest(BaseModel):
    package: str
    pricing_region: str
    pricing_token: str

    
class EmailRegisterRequest(BaseModel):
    name: str
    email: str
    password: str


class EmailLoginRequest(BaseModel):
    email: str
    password: str


class GoogleLoginRequest(BaseModel):
    credential: str
    
from fastapi import Header

security = HTTPBearer(auto_error=True)

@app.get("/payment-return", response_class=HTMLResponse)
def payment_return():
    return """
    <!DOCTYPE html>
    <html>
    <head>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Returning to Thomas AI</title>
    </head>
    <body style="background:#0d1210;color:white;
                 font-family:Arial;text-align:center;padding:50px 20px;">

        <h2>Returning to Thomas AI...</h2>
        <p>Your payment is being checked.</p>

        <a href="thomasai://payment-return"
           style="color:#4ade80;font-size:18px;">
           Open Thomas AI
        </a>

        <script>
            window.location.href = "thomasai://payment-return";
        </script>

    </body>
    </html>
    """


def reserve_provider_budget(
    provider,
    reservation_id,
    estimated_cost
):
    from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
    from datetime import datetime, timezone

    allowed_providers = {
        "openai",
        "cloudflare",
        "higgsfield",
        "luma",
        "provider_5",
        "aimlapi",
       "replicate"
    }

    if provider not in allowed_providers:
        raise ValueError("Unsupported provider.")

    if not reservation_id:
        raise ValueError("Reservation ID is required.")

    estimated = Decimal(str(estimated_cost))

    if not estimated.is_finite() or estimated <= 0:
        raise ValueError("Invalid provider cost estimate.")

    estimated_minor = int(
        (estimated * Decimal("100000000")).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

    if estimated_minor <= 0:
        raise ValueError("Provider estimate is below accounting precision.")

    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    INSERT INTO provider_funding (
                        provider,
                        currency
                    )
                    VALUES (%s, 'USD')
                    ON CONFLICT (provider, currency) DO NOTHING
                """, (provider,))

                cur.execute("""
                    SELECT funded_amount_minor, spent_amount_minor
                    FROM provider_funding
                    WHERE provider = %s
                      AND currency = 'USD'
                    FOR UPDATE
                """, (provider,))

                funding = cur.fetchone()

                if not funding:
                    raise ValueError(
                        "Provider funding record missing."
                    )

                funded, spent = funding

                cur.execute("""
                    SELECT provider, estimated_cost_minor, status
                    FROM provider_cost_reservations
                    WHERE reservation_id = %s
                    FOR UPDATE
                """, (reservation_id,))

                existing = cur.fetchone()

                if existing:
                    existing_provider, existing_estimate, existing_status = existing

                    return (
                        existing_provider == provider
                        and existing_estimate == estimated_minor
                        and existing_status == "reserved"
                    )

                if provider == "cloudflare":

                    day_start = datetime.now(
                        timezone.utc
                    ).replace(
                        hour=0,
                        minute=0,
                        second=0,
                        microsecond=0
                    )

                    # Actual Cloudflare usage today.
                    cur.execute("""
                       SELECT COALESCE(
                            SUM(
                                CEIL(amount_minor::numeric / 1100)
                             ),
                            0
                        )::bigint
                         FROM business_ledger
                         WHERE source = 'provider'
                          AND entry_type = 'provider_usage'
                          AND currency = 'USD'
                          AND metadata->>'provider' = 'cloudflare'
                          AND created_at >= %s
                    """, (day_start,))

                    used_neurons = cur.fetchone()[0]

                    # Pending reservations without recorded usage.
                    cur.execute("""
                        SELECT COALESCE(
                            SUM(
                                CEIL(
                                    r.estimated_cost_minor::numeric / 1100
                                )
                            ),
                            0
                        )::bigint
                        FROM provider_cost_reservations r
                        WHERE r.provider = 'cloudflare'
                          AND r.status = 'reserved'
                          AND NOT EXISTS (
                          
                                 SELECT 1
                                 FROM business_ledger b
                                 WHERE b.source = 'provider'
                                  AND b.entry_type = 'provider_usage'
                                  AND b.currency = 'USD'
                                  AND b.source_reference = r.reservation_id::text
                                  AND b.metadata->>'provider' = 'cloudflare'
)
                              """)

                    pending_neurons = cur.fetchone()[0]

                    estimated_neurons = int(
                        (
                            Decimal(estimated_minor)
                            / Decimal("1100")
                        ).quantize(
                            Decimal("1"),
                            rounding=ROUND_CEILING
                        )
                    )

            
                    available_neurons = (
                        10000
                        - used_neurons
                        - pending_neurons
                    )

                    if available_neurons < estimated_neurons:
                        return False

                
                elif provider == "replicate":
                    if REPLICATE_BILLING_MODE != "prepaid":
                        
                        return False

                    # Allow generation; provider funding records
                    # are accounting only, not an access restriction.
                

                
                else:
                    cur.execute("""
                        SELECT COALESCE(
                            SUM(estimated_cost_minor), 0
                        )
                        FROM provider_cost_reservations
                        WHERE provider = %s
                          AND status = 'reserved'
                    """, (provider,))

                    pending = cur.fetchone()[0]

                    available = funded - spent - pending

                    if available < estimated_minor:
                        return False

                cur.execute("""
                    INSERT INTO provider_cost_reservations (
                        reservation_id,
                        provider,
                        estimated_cost_minor
                    )
                    VALUES (%s, %s, %s)
                """, (
                    reservation_id,
                    provider,
                    estimated_minor
                ))

                return True

    finally:
        connection.close()




        



def release_provider_budget(reservation_id):
    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    SELECT status
                    FROM provider_cost_reservations
                    WHERE reservation_id = %s
                    FOR UPDATE
                """, (reservation_id,))

                reservation = cur.fetchone()

                if not reservation:
                    return False

                if reservation[0] != "reserved":
                    return False

                cur.execute("""
                    UPDATE provider_cost_reservations
                    SET status = 'released',
                        updated_at = NOW()
                    WHERE reservation_id = %s
                      AND status = 'reserved'
                """, (reservation_id,))

                return cur.rowcount == 1

    finally:
        connection.close()
        
        


def settle_provider_budget(
    reservation_id,
    actual_cost
):
    from decimal import Decimal, ROUND_HALF_UP

    actual = Decimal(str(actual_cost))

    if not actual.is_finite() or actual <= 0:
        raise ValueError("Invalid actual provider cost.")

    actual_minor = int(
        (actual * Decimal("100000000")).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

    if actual_minor <= 0:
        raise ValueError("Invalid provider cost precision.")

    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        with connection:
            with connection.cursor() as cur:

                cur.execute("""
                    SELECT provider, estimated_cost_minor, status
                    FROM provider_cost_reservations
                    WHERE reservation_id = %s
                    FOR UPDATE
                """, (reservation_id,))

                reservation = cur.fetchone()

                if not reservation:
                    raise ValueError("Provider reservation not found.")

                provider, estimated_minor, status = reservation

                if status == "settled":
                    return False

                if status != "reserved":
                    raise ValueError("Reservation is not active.")

                cur.execute("""
                    SELECT amount_minor, currency, unit_scale
                    FROM provider_transactions
                    WHERE provider = %s
                      AND transaction_type = 'usage'
                      AND source_reference = %s
                    FOR UPDATE
                """, (provider, str(reservation_id)))

                transaction = cur.fetchone()

                if not transaction:
                    return False

                if (
                    transaction[0] != actual_minor
                    or transaction[1] != "USD"
                    or transaction[2] != 100000000
                ):
                    raise ValueError(
                        "Existing usage transaction does not match."
                    )

                
                if provider != "cloudflare":
                    
                    cur.execute("""
                        UPDATE provider_funding
                        SET spent_amount_minor =
                            spent_amount_minor + %s,
                            updated_at = NOW()
                        WHERE provider = %s
                          AND currency = 'USD'
                        RETURNING id
                    """, (actual_minor, provider))
                    

                    if not cur.fetchone():
                        raise ValueError(
                            "Provider funding record not found."
                        )

                cur.execute("""
                    UPDATE provider_cost_reservations
                    SET actual_cost_minor = %s,
                        status = 'settled',
                        updated_at = NOW()
                    WHERE reservation_id = %s
                      AND status = 'reserved'
                """, (actual_minor, reservation_id))

                if cur.rowcount != 1:
                    raise ValueError(
                        "Reservation settlement failed."
                    )

                return True

    finally:
        connection.close()
                                  
        
def record_provider_transaction(
    provider,
    transaction_type,
    amount,
    source_reference,
    description
):
    from decimal import Decimal, ROUND_HALF_UP

    allowed_types = {
        "usage",
        "funding",
        "payment",
        "adjustment"
    }

    if transaction_type not in allowed_types:
        raise ValueError("Invalid provider transaction type.")

    value = Decimal(str(amount))

    if not value.is_finite() or value <= 0:
        raise ValueError("Invalid transaction amount.")

    amount_minor = int(
        (value * Decimal("100000000")).quantize(
            Decimal("1"),
            rounding=ROUND_HALF_UP
        )
    )

    if amount_minor <= 0:
        raise ValueError("Amount below accounting precision.")

    connection = psycopg2.connect(os.getenv("DATABASE_URL"))

    try:
        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    INSERT INTO provider_transactions (
                        provider,
                        transaction_type,
                        amount_minor,
                        currency,
                        unit_scale,
                        source_reference,
                        description
                    )
                    VALUES (%s, %s, %s, 'USD', 100000000, %s, %s)
                    ON CONFLICT (
                        provider,
                        transaction_type,
                        source_reference
                    )
                    WHERE source_reference IS NOT NULL
                    DO NOTHING
                    RETURNING id;
                """, (
                    provider,
                    transaction_type,
                    amount_minor,
                    source_reference,
                    description
                ))

                return cur.fetchone() is not None

    finally:
        connection.close()

        
        

def get_authenticated_user(
    credentials: HTTPAuthorizationCredentials = Depends(security)
):
    access_token = credentials.credentials

    token_hash = hashlib.sha256(
        access_token.encode()
    ).hexdigest()

    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        cursor.execute("""
            SELECT user_id, credits
            FROM app_users
            WHERE token_hash = %s;
        """, (token_hash,))

        user = cursor.fetchone()

        cursor.close()

        if not user:
            raise HTTPException(
                status_code=401,
                detail="Invalid access token."
            )

        return {
            "user_id": str(user[0]),
            "credits": user[1]
        }

    finally:
        if connection:
            connection.close()



@app.get("/history")
def get_user_history(
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None
    cursor = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        user_id = current_user["user_id"]
        print("HISTORY AUTHENTICATED USER:", user_id, flush=True)
        history = []

        # IMAGE GENERATIONS AND EDITS
        cursor.execute("""
            SELECT
                request_id,
                generation_type,
                status,
                result_url,
                created_at
            FROM generation_requests
            WHERE user_id = %s
            AND generation_type IN (
                'image_generate',
                'image_edit'
            )
            AND status = 'completed'
            AND result_url IS NOT NULL;
        """, (user_id,))

        for row in cursor.fetchall():
            history.append({
                "id": "image_" + str(row[0]),
                "type": row[1],
                "status": row[2],
                "result_url": row[3],
                "created_at": row[4].isoformat() if row[4] else None
            })

        # VIDEO GENERATIONS
        cursor.execute("""
            SELECT
                provider_request_id,
                model,
                duration,
                status,
                output_url,
                created_at
            FROM replicate_audio_video_jobs
            WHERE user_id = %s
            AND status = 'completed'
            AND output_url IS NOT NULL;
        """, (user_id,))

        for row in cursor.fetchall():
            history.append({
                "id": "video_" + str(row[0]),
                "type": "video",
                "model": row[1],
                "duration": row[2],
                "status": row[3],
                "result_url": row[4],
                "created_at": row[5].isoformat() if row[5] else None
            })

        # CHARACTER REPLACEMENT
        cursor.execute("""
            SELECT
                generation_id,
                status,
                result_video_url,
                duration_seconds,
                created_at
            FROM character_replacement_jobs
            WHERE user_id = %s
            AND status = 'completed'
            AND result_video_url IS NOT NULL;
        """, (user_id,))

        for row in cursor.fetchall():
            history.append({
                "id": "character_" + str(row[0]),
                "type": "character_replacement",
                "status": row[1],
                "result_url": row[2],
                "duration": row[3],
                "created_at": row[4].isoformat() if row[4] else None
            })

        history.sort(
            key=lambda item: item["created_at"] or "",
            reverse=True
        )

        return {
            "status": "success",
            "count": len(history),
            "history": history
        }

    except Exception as error:
        print(
            "HISTORY RETRIEVAL ERROR:",
            repr(error),
            flush=True
        )
        raise HTTPException(
            500,
            "Could not retrieve generation history."
        )

    finally:
        if cursor:
            cursor.close()

        if connection:
            connection.close()




def create_auth_session(cursor, user_id, credits):
    access_token = secrets.token_urlsafe(32)

    token_hash = hashlib.sha256(
        access_token.encode()
    ).hexdigest()

    cursor.execute("""
        UPDATE app_users
        SET token_hash = %s
        WHERE user_id = %s;
    """, (token_hash, user_id))

    return {
        "status": "success",
        "user_id": str(user_id),
        "access_token": access_token,
        "credits": credits
    }


@app.post("/auth/register")
def auth_register(data: EmailRegisterRequest):
    name = data.name.strip()
    email = data.email.strip().lower()
    password = data.password

    if not name or "@" not in email:
        raise HTTPException(400, "Enter a valid name and email.")

    if len(password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters.")

    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        cursor.execute("""
            SELECT user_id FROM app_users
            WHERE LOWER(email) = %s;
        """, (email,))

        if cursor.fetchone():
            raise HTTPException(409, "Email already registered.")

        user_id = str(uuid.uuid4())
        access_token = secrets.token_urlsafe(32)

        token_hash = hashlib.sha256(
            access_token.encode()
        ).hexdigest()

        hashed_password = password_hash.hash(password)

        cursor.execute("""
            INSERT INTO app_users (
                user_id, credits, token_hash,
                name, email, password_hash
            )
            VALUES (%s, 0, %s, %s, %s, %s);
        """, (
            user_id,
            token_hash,
            name,
            email,
            hashed_password
        ))

        connection.commit()
        cursor.close()

        return {
            "status": "success",
            "user_id": user_id,
            "access_token": access_token,
            "credits": 0
        }

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except psycopg2.errors.UniqueViolation:
        if connection:
            connection.rollback()
        raise HTTPException(409, "Email already registered.")

    except Exception as error:
        if connection:
            connection.rollback()

        print("AUTH REGISTER ERROR:", repr(error), flush=True)
        raise HTTPException(500, "Registration failed.")

    finally:
        if connection:
            connection.close()


@app.post("/auth/login")
def auth_login(data: EmailLoginRequest):
    email = data.email.strip().lower()

    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        cursor.execute("""
            SELECT user_id, credits, password_hash
            FROM app_users
            WHERE LOWER(email) = %s;
        """, (email,))

        user = cursor.fetchone()

        if (
            not user
            or not user[2]
            or not password_hash.verify(data.password, user[2])
        ):
            raise HTTPException(401, "Invalid email or password.")

        result = create_auth_session(
            cursor, user[0], user[1]
        )

        connection.commit()
        cursor.close()

        return result

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except Exception as error:
        if connection:
            connection.rollback()

        print("AUTH LOGIN ERROR:", repr(error), flush=True)
        raise HTTPException(500, "Login failed.")

    finally:
        if connection:
            connection.close()



@app.post("/auth/google")
def auth_google(data: GoogleLoginRequest):
    connection = None
    cursor = None

    try:
        client_id = os.getenv("GOOGLE_CLIENT_ID")

        if not client_id:
            raise HTTPException(
                500,
                "Google login is not configured."
            )

        # Verify Google's identity token with a 10-second
        # network timeout.
        google_request = google_requests.Request()

        def google_request_with_timeout(
            url,
            method="GET",
            body=None,
            headers=None,
            **kwargs
        ):
            return google_request(
                url,
                method=method,
                body=body,
                headers=headers,
                timeout=10,
                **kwargs
            )

        google_user = id_token.verify_oauth2_token(
            data.credential,
            google_request_with_timeout,
            client_id
        )

        email = google_user.get("email", "").strip().lower()
        google_sub = google_user.get("sub")
        name = google_user.get("name", "Thomas AI User")

        if (
            not email
            or not google_sub
            or not google_user.get("email_verified")
        ):
            raise HTTPException(
                401,
                "Google account verification failed."
            )

        database_url = os.getenv("DATABASE_URL")

        if not database_url:
            raise HTTPException(
                500,
                "Database configuration is missing."
            )

        # Limit database connection waiting time.
        connection = psycopg2.connect(
            database_url,
            connect_timeout=10
        )

        cursor = connection.cursor()

        cursor.execute("""
            SELECT user_id, credits, google_sub
            FROM app_users
            WHERE LOWER(email) = %s
            FOR UPDATE;
        """, (email,))

        user = cursor.fetchone()

        if user:

            if user[2] != google_sub:
                raise HTTPException(
                    409,
                    "An account with this email already exists. "
                    "Log in first and link Google from account settings."
                )

            user_id = user[0]
            credits = user[1]

        else:

            user_id = str(uuid.uuid4())
            credits = 0

            cursor.execute("""
                INSERT INTO app_users (
                    user_id,
                    credits,
                    name,
                    email,
                    google_sub
                )
                VALUES (%s, 0, %s, %s, %s);
            """, (
                user_id,
                name,
                email,
                google_sub
            ))

        result = create_auth_session(
            cursor,
            user_id,
            credits
        )

        connection.commit()

        print(
            "GOOGLE AUTH SUCCESS:",
            user_id,
            flush=True
        )

        return result

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except ValueError:
        if connection:
            connection.rollback()

        raise HTTPException(
            401,
            "Invalid Google identity token."
        )

    except Exception as error:

        if connection:
            connection.rollback()

        print(
            "GOOGLE AUTH ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            500,
            "Google login failed."
        )

    finally:

        if cursor:
            cursor.close()

        if connection:
            connection.close()
            


@app.post("/auth/link-google")
def link_google(
    data: GoogleLoginRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        client_id = os.getenv("GOOGLE_CLIENT_ID")

        if not client_id:
            raise HTTPException(500, "Google login is not configured.")

        google_user = id_token.verify_oauth2_token(
            data.credential,
            google_requests.Request(),
            client_id
        )

        email = google_user.get("email", "").strip().lower()
        google_sub = google_user.get("sub")

        if (
            not email
            or not google_sub
            or not google_user.get("email_verified")
        ):
            raise HTTPException(401, "Google verification failed.")

        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        # Lock the authenticated user's account.
        cursor.execute("""
            SELECT email, google_sub
            FROM app_users
            WHERE user_id = %s
            FOR UPDATE;
        """, (current_user["user_id"],))

        user = cursor.fetchone()

        if not user:
            raise HTTPException(404, "Thomas AI account not found.")

        existing_email, existing_google_sub = user

        if existing_google_sub == google_sub:
            
            if not existing_email:
                
                cursor.execute("""
                    SELECT 1 FROM app_users
                    WHERE LOWER(email) = %s AND user_id != %s;
                """, (email, current_user["user_id"]))
                if cursor.fetchone():
                    raise HTTPException(409, "This email belongs to another account.")

                cursor.execute("""
                    UPDATE app_users SET email = %s WHERE user_id = %s;
                """, (email, current_user["user_id"]))
                connection.commit()

            return {
                "status": "success",
                "message": "Google account is already linked."
            }

        if existing_google_sub:
            raise HTTPException(
                409,
                "Another Google account is already linked."
            )

        # Never link a Google identity already owned by another account.
        cursor.execute("""
            SELECT user_id
            FROM app_users
            WHERE google_sub = %s
            AND user_id != %s;
        """, (google_sub, current_user["user_id"]))

        if cursor.fetchone():
            raise HTTPException(
                409,
                "This Google account belongs to another Thomas AI account."
            )

        # If the Thomas AI account already has an email,
        # it must match the verified Google email.
        if existing_email and existing_email.lower() != email:
            raise HTTPException(
                409,
                "Google email does not match your Thomas AI account email."
            )

    
        cursor.execute("""
            SELECT 1 FROM app_users
            WHERE LOWER(email) = %s AND user_id != %s;
        """, (email, current_user["user_id"]))
        if cursor.fetchone():
            raise HTTPException(409, "This email belongs to another account.")

        cursor.execute("""
            UPDATE app_users
            SET google_sub = %s, email = %s
            WHERE user_id = %s;
        """, (google_sub, email, current_user["user_id"]))
        connection.commit()

        cursor.close()

        return {
            "status": "success",
            "message": "Google account linked successfully."
        }

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except ValueError:
        if connection:
            connection.rollback()
        raise HTTPException(401, "Invalid Google identity token.")

    except psycopg2.errors.UniqueViolation:
        if connection:
            connection.rollback()
        raise HTTPException(
            409,
            "This Google account is already linked elsewhere."
        )

    except Exception as error:
        if connection:
            connection.rollback()

        print("GOOGLE LINK ERROR:", repr(error), flush=True)
        raise HTTPException(500, "Google account linking failed.")

    finally:
        if connection:
            connection.close()


@app.post("/auth/link-email")
def link_email(
    data: EmailRegisterRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    name = data.name.strip()
    email = data.email.strip().lower()

    if not name or "@" not in email:
        raise HTTPException(400, "Enter a valid name and email.")

    if len(data.password) < 8:
        raise HTTPException(400, "Password must be at least 8 characters.")

    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        cursor.execute("""
            UPDATE app_users
            SET name = %s,
                email = %s,
                password_hash = %s
            WHERE user_id = %s
              AND email IS NULL;
        """, (
            name,
            email,
            password_hash.hash(data.password),
            current_user["user_id"]
        ))

        if cursor.rowcount == 0:
            raise HTTPException(
                409,
                "Account already has an email or does not exist."
            )

        connection.commit()
        cursor.close()

        return {"status": "success", "message": "Account linked successfully."}

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except psycopg2.errors.UniqueViolation:
        if connection:
            connection.rollback()
        raise HTTPException(409, "Email already belongs to another account.")

    except Exception as error:
        if connection:
            connection.rollback()

        print("ACCOUNT LINK ERROR:", repr(error), flush=True)
        raise HTTPException(500, "Account linking failed.")

    finally:
        if connection:
            connection.close()

@app.get("/auth/status")
def get_account_status(
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None
    cursor = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        cursor.execute("""
            SELECT name, email, credits
            FROM app_users
            WHERE user_id = %s;
        """, (current_user["user_id"],))

        account = cursor.fetchone()

        if account is None:
            raise HTTPException(404, "Account not found.")

        name, email, credits = account

        return {
            "status": "success",
            "name": name,
            "email": email,
            "has_email": email is not None,
            "credits": credits
        }

    except HTTPException:
        raise

    except Exception as error:
        print("ACCOUNT STATUS ERROR:", repr(error), flush=True)
        raise HTTPException(500, "Unable to retrieve account status.")

    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def reserve_image_request(
    user_id,
    request_id,
    amount,
    quality,
    generation_type,
    request_hash
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        # Lock the user's account to serialize reservations.
        cursor.execute("""
            SELECT credits
            FROM app_users
            WHERE user_id = %s
            FOR UPDATE;
        """, (user_id,))

        account = cursor.fetchone()

        if not account:
            raise HTTPException(
                status_code=401,
                detail="Account not found."
            )

        # Check whether this request already exists.
        cursor.execute("""
            SELECT
                request_hash,
                reservation_id,
                status,
                result_url
            FROM generation_requests
            WHERE user_id = %s
              AND request_id = %s::uuid
            FOR UPDATE;
        """, (user_id, request_id))

        existing = cursor.fetchone()

        if existing:
            if existing[0] != request_hash:
                raise HTTPException(
                    status_code=409,
                    detail="Request ID already used with different inputs."
                )

            connection.commit()

            return {
                "is_new": False,
                "reservation_id": existing[1],
                "status": existing[2],
                "result_url": existing[3],
                "balance": account[0]
            }

        # Deduct credits only for a new request.
        cursor.execute("""
            UPDATE app_users
            SET credits = credits - %s
            WHERE user_id = %s
              AND credits >= %s
            RETURNING credits;
        """, (amount, user_id, amount))

        result = cursor.fetchone()

        if not result:
            raise HTTPException(
                status_code=402,
                detail="Not enough credits."
            )

        new_balance = result[0]

        reservation_id = str(uuid.uuid4())

        # Record the credit reservation.
        cursor.execute("""
            INSERT INTO credit_transactions (
                user_id,
                amount,
                transaction_type,
                description,
                reservation_id
            )
            VALUES (%s, %s, %s, %s, %s::uuid);
        """, (
            user_id,
            -amount,
            "generation_reservation",
            f"Failed {quality} {generation_type} generation",
            reservation_id
        ))

        # Register the generation request.
        cursor.execute("""
            INSERT INTO generation_requests (
                user_id,
                request_id,
                generation_type,
                request_hash,
                quality,
                credits_reserved,
                reservation_id,
                status
            )
            VALUES (
                %s, %s::uuid, %s, %s, %s, %s, %s::uuid, 'reserved'
            );
        """, (
            user_id,
            request_id,
            generation_type,
            request_hash,
            quality,
            amount,
            reservation_id
        ))

        connection.commit()

        return {
            "is_new": True,
            "reservation_id": reservation_id,
            "status": "reserved",
            "result_url": None,
            "balance": new_balance
        }

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except Exception as error:
        if connection:
            connection.rollback()

        print(
            "IMAGE REQUEST RESERVATION ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail="Could not reserve generation credits."
        )

    finally:
        if connection:
            connection.close()



def update_image_request_status(
    user_id,
    request_id,
    status,
    prediction_id=None,
    result_url=None,
    error_message=None
):
    allowed_statuses = {
        "reserved",
        "submitting",
        "processing",
        "delivery_pending",
        "completed",
        "failed",
        "unknown"
    }

    if status not in allowed_statuses:
        raise ValueError("Invalid image request status.")

    if status == "completed" and not result_url:
        raise ValueError(
            "A completed image request must have a result URL."
        )

    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        cursor.execute("""
            UPDATE generation_requests
            SET
                status = %s,
                provider_prediction_id = COALESCE(
                    %s,
                    provider_prediction_id
                ),
                result_url = COALESCE(
                    %s,
                    result_url
                ),
                error_message = %s,
                updated_at = NOW()
            WHERE user_id = %s
              AND request_id = %s::uuid
              AND status != 'completed'
            RETURNING id;
        """, (
            status,
            prediction_id,
            result_url,
            error_message,
            user_id,
            request_id
        ))

        updated = cursor.fetchone()
        connection.commit()

        return updated is not None

    except Exception as error:
        if connection:
            connection.rollback()

        print(
            "IMAGE REQUEST STATUS UPDATE ERROR:",
            repr(error),
            flush=True
        )
        raise

    finally:
        if connection:
            connection.close()


def reserve_credits(user_id, amount, quality, generation_type="image"):
    connection = None
    reservation_id = str(uuid.uuid4())

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        cursor.execute("""
            UPDATE app_users
            SET credits = credits - %s
            WHERE user_id = %s
              AND credits >= %s
            RETURNING credits;
        """, (amount, user_id, amount))

        result = cursor.fetchone()

        if not result:
            cursor.execute("""
                SELECT credits
                FROM app_users
                WHERE user_id = %s;
            """, (user_id,))

            account = cursor.fetchone()

            if not account:
                raise HTTPException(
                    status_code=401,
                    detail="Account not found."
                )

            raise HTTPException(
                status_code=402,
                detail="Not enough credits."
            )

        new_balance = result[0]

        cursor.execute("""
            INSERT INTO credit_transactions
            (
                user_id,
                amount,
                transaction_type,
                description,
                reservation_id
            )
            VALUES (%s, %s, %s, %s, %s::uuid);
        """, (
            user_id,
            -amount,
            "generation_reservation",
            f"Failed {quality} {generation_type} generation",
            reservation_id
        ))

        connection.commit()

        return new_balance, reservation_id

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except Exception as error:
        if connection:
            connection.rollback()

        print(
            "CREDIT RESERVATION ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=503,
            detail="Could not verify your credits."
        )

    finally:
        if connection:
            connection.close()
            
def refund_credits(user_id, reservation_id, quality, generation_type="image"):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        cursor.execute("""
            INSERT INTO credit_transactions
            (
                user_id,
                amount,
                transaction_type,
                description,
                reservation_id
            )
            SELECT
                user_id,
                -amount,
                'generation_refund',
                %s,
                reservation_id
            FROM credit_transactions
            WHERE user_id = %s
              AND reservation_id = %s
              AND transaction_type = 'generation_reservation'
            ON CONFLICT (reservation_id, transaction_type)
            WHERE reservation_id IS NOT NULL
            DO NOTHING
            RETURNING amount;
        """, (
            f"Failed {quality} {generation_type} generation",
            user_id,
            reservation_id
        ))

        result = cursor.fetchone()

        if not result:
            connection.commit()
            print(
                "REFUND SKIPPED: Already refunded or reservation not found.",
                flush=True
            )
            return False

        refund_amount = result[0]

        cursor.execute("""
            UPDATE app_users
            SET credits = credits + %s
            WHERE user_id = %s
            RETURNING credits;
        """, (refund_amount, user_id))

        balance = cursor.fetchone()

        if not balance:
            raise Exception("Account not found during refund.")

        connection.commit()
        return balance[0]

    except Exception as error:
        if connection:
            connection.rollback()

        print(
            "CREDIT REFUND ERROR:",
            repr(error),
            flush=True
        )
        raise

    finally:
        if connection:
            connection.close()






def record_generation(
    user_id,
    quality,
    provider,
    reservation_id,
    model,
    provider_cost_usd=None
):
    connection = None

    try:
        from decimal import Decimal, ROUND_HALF_UP

        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        with connection:
            with connection.cursor() as cursor:
                # Validate actual provider cost first.
                if provider_cost_usd is None:
                    print("ACCOUNTING PENDING: Actual provider cost unavailable.", flush=True)
                    return False

                cost = Decimal(str(provider_cost_usd))

                if not cost.is_finite() or cost <= 0:
                    raise ValueError("Invalid actual provider cost.")
                
                cursor.execute("""
                    INSERT INTO generation_history (
                        user_id,
                        quality,
                        provider,
                        status,
                        reservation_id,
                        model,
                        provider_cost_usd,
                        accounting_status
                    )
                    VALUES (
                        %s, %s, %s, 'success',
                        %s, %s, %s, 'pending'
                    )
                    ON CONFLICT (reservation_id)
                    WHERE reservation_id IS NOT NULL
                    DO NOTHING;
                """, (
                    user_id,
                    quality,
                    provider,
                    reservation_id,
                    model,
                     (
                        Decimal(str(provider_cost_usd))
                        if provider_cost_usd is not None
                        else None
                    )
                ))

                

                cost = Decimal(str(provider_cost_usd))

                if not cost.is_finite() or cost <= 0:
                    raise ValueError("Invalid provider cost.")

                cost_minor = int(
                    (cost * Decimal("100000000")).quantize(
                        Decimal("1"),
                        rounding=ROUND_HALF_UP
                    )
                )

                if cost_minor <= 0:
                    raise ValueError(
                        "Provider cost is below accounting precision."
                    )

                # 2. Verify generation history.
                cursor.execute("""
                    SELECT
                        user_id,
                        provider,
                        model,
                        provider_cost_usd,
                        accounting_status
                    FROM generation_history
                    WHERE reservation_id = %s
                    FOR UPDATE;
                """, (reservation_id,))

                history = cursor.fetchone()

                if not history:
                    raise ValueError("Generation history not found.")

                if (
                    str(history[0]) != str(user_id)
                    or history[1] != provider
                    or history[2] != model
                ):
                    raise ValueError(
                        "Generation history does not match."
                    )

                if (
                    history[3] is not None
                    and Decimal(str(history[3])) != cost
                ):
                    raise ValueError(
                        "Generation cost does not match history."
                    )
                    
                # Ensure provider funding row exists before locking it.
                cursor.execute("""
                    INSERT INTO provider_funding (
                        provider,
                        currency
                    )
                    VALUES (%s, 'USD')
                    ON CONFLICT (provider, currency) DO NOTHING
                """, (provider,))

                cursor.execute("""
                    SELECT provider
                    FROM provider_funding
                    WHERE provider = %s
                      AND currency = 'USD'
                    FOR UPDATE
                """, (provider,))

                if not cursor.fetchone():
                    raise ValueError(
                        "Provider funding record not found."
                    )

                # 3. Lock provider reservation.
                cursor.execute("""
                    SELECT
                        provider,
                        estimated_cost_minor,
                        actual_cost_minor,
                        status
                    FROM provider_cost_reservations
                    WHERE reservation_id = %s
                    FOR UPDATE;
                """, (reservation_id,))

                reservation = cursor.fetchone()

                if not reservation or reservation[0] != provider:
                    raise ValueError(
                        "Matching provider reservation not found."
                    )

                estimated_cost_minor = reservation[1]
                actual_cost_minor = reservation[2]
                reservation_status = reservation[3]

                if reservation_status == "released":
                    raise ValueError(
                        "Provider reservation was already released."
                    )

                # 4. Handle an already-settled reservation.
                if reservation_status == "settled":

                    if actual_cost_minor != cost_minor:
                        raise ValueError(
                            "Settled reservation cost does not match."
                        )

                    cursor.execute("""
                        SELECT amount_minor, currency, direction
                        FROM business_ledger
                        WHERE source = 'provider'
                          AND source_reference = %s
                          AND entry_type = 'provider_usage';
                    """, (str(reservation_id),))

                    existing = cursor.fetchone()

                    if (
                        not existing
                        or existing[0] != cost_minor
                        or existing[1].strip() != "USD"
                        or existing[2] != "expense"
                    ):
                        raise ValueError(
                            "Settled provider ledger entry does not match."
                        )

                    cursor.execute("""
                        UPDATE generation_history
                        
                        SET
                        status = 'success',
                        provider_cost_usd = %s,
                        accounting_status = 'recorded'
                        WHERE reservation_id = %s;
                    """, (cost, reservation_id))

                    print(
                        "GENERATION ACCOUNTING ALREADY RECORDED",
                        flush=True
                    )

                    return True

                # 5. Warn about cost overruns.
                if cost_minor > estimated_cost_minor:
                    print(
                        "PROVIDER COST OVERRUN:",
                        f"Estimated: {estimated_cost_minor}",
                        f"Actual: {cost_minor}",
                        flush=True
                    )

                # 6. Insert provider usage ledger entry.
                description = f"{provider} usage: {model}"

                cursor.execute("""
                    INSERT INTO business_ledger (
                        entry_type,
                        direction,
                        amount_minor,
                        currency,
                        unit_scale,
                        source,
                        source_reference,
                        description,
                        metadata
                    )
                    VALUES (
                        'provider_usage',
                        'expense',
                        %s,
                        'USD',
                        100000000,
                        'provider',
                        %s,
                        %s,
                        jsonb_build_object(
                            'provider', %s,
                            'model', %s,
                            'user_id', %s
                        )
                    )
                    ON CONFLICT (
                        source,
                        source_reference,
                        entry_type
                    )
                    DO NOTHING
                    RETURNING amount_minor;
                """, (
                    cost_minor,
                    str(reservation_id),
                    description,
                    provider,
                    model,
                    str(user_id)
                ))

                new_ledger_entry = cursor.fetchone()

                # 7. Verify existing entry if this is a retry.
                if new_ledger_entry is None:

                    cursor.execute("""
                        SELECT amount_minor, currency, direction
                        FROM business_ledger
                        WHERE source = 'provider'
                          AND source_reference = %s
                          AND entry_type = 'provider_usage';
                    """, (str(reservation_id),))

                    existing = cursor.fetchone()

                    if (
                        not existing
                        or existing[0] != cost_minor
                        or existing[1].strip() != "USD"
                        or existing[2] != "expense"
                    ):
                        raise ValueError(
                            "Existing provider ledger entry does not match."
                        )

                else:
                    if provider != "cloudflare":
                        # 8. Increase spending only for a NEW ledger entry.
                        cursor.execute("""
                            INSERT INTO provider_funding (
                                 provider,
                                  currency,
                                  funded_amount_minor,
                                 spent_amount_minor,
                                 low_balance_threshold_minor
                              )
                             VALUES (
                                 %s, 'USD', 0, %s, 100000000
                            )
                             ON CONFLICT (provider, currency)
                             DO UPDATE SET
                                 spent_amount_minor =
                                    provider_funding.spent_amount_minor
                                     + EXCLUDED.spent_amount_minor,
                                updated_at = NOW();
                         """, (provider, cost_minor))
                        
                
                # 9. Settle the reservation.
                cursor.execute("""
                    UPDATE provider_cost_reservations
                    SET
                        actual_cost_minor = %s,
                        status = 'settled',
                        updated_at = NOW()
                    WHERE reservation_id = %s
                      AND provider = %s
                      AND status = 'reserved'
                    RETURNING id;
                """, (
                    cost_minor,
                    reservation_id,
                    provider
                ))

                settled_reservation = cursor.fetchone()

                if settled_reservation is None:
                    cursor.execute("""
                        SELECT status, actual_cost_minor
                        FROM provider_cost_reservations
                        WHERE reservation_id = %s
                          AND provider = %s
                        FOR UPDATE;
                    """, (
                        reservation_id,
                        provider
                    ))

                    existing = cursor.fetchone()

                                 
                    if (
                        existing is not None
                        and existing[0] == "settled"
                        and existing[1] == cost_minor
                    ):
                        cursor.execute("""
                            UPDATE generation_history
                            SET
                                status = 'success',
                                provider_cost_usd = %s,
                                accounting_status = 'recorded'
                            WHERE reservation_id = %s
                        """, (cost, reservation_id))

                        print(
                            "GENERATION ACCOUNTING RECOVERED",
                            flush=True
                        )

                        return True
                        

                    raise ValueError(
                        "Provider reservation could not be settled."
                    )
                # 10. Mark generation accounting as recorded.
                cursor.execute("""
                    UPDATE generation_history
                        SET
                            status = 'success',
                            provider_cost_usd = %s,
                            accounting_status = 'recorded'
                    WHERE reservation_id = %s;
                """, (cost, reservation_id))

                print(
                    "GENERATION ACCOUNTING RECORDED",
                    flush=True
                )

                return True

    except Exception as error:
        print(
            "GENERATION ACCOUNTING ERROR:",
            repr(error),
            flush=True
        )
        return False

    finally:
        if connection is not None:
            connection.close()







def record_provider_topup(
    provider,
    amount_usd,
    source_reference,
    description=None
):
    connection = None

    allowed_providers = {
        "cloudflare",
        "openai",
        "higgsfield",
        "luma"
    }

    if provider not in allowed_providers:
        raise ValueError("Unsupported provider")

    amount = Decimal(str(amount_usd))

    if amount <= 0:
        raise ValueError("Top-up amount must be positive")

    if not source_reference:
        raise ValueError("A unique top-up reference is required")

    amount_minor = int(
        (amount * Decimal("100000000")).quantize(
            Decimal("1")
        )
    )

    if amount_minor <= 0:
        raise ValueError("Top-up amount is too small")

    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        cursor = connection.cursor()

        description = description or (
            f"{provider} provider top-up"
        )

        cursor.execute("""
            INSERT INTO provider_accounts (
                provider,
                currency,
                balance_minor,
                unit_scale
            )
            VALUES (%s, 'USD', 0, 100000000)
            ON CONFLICT (provider)
            DO NOTHING;
        """, (provider,))

        cursor.execute("""
            INSERT INTO provider_transactions (
                provider,
                transaction_type,
                amount_minor,
                currency,
                unit_scale,
                source_reference,
                description
            )
            VALUES (
                %s,
                'topup',
                %s,
                'USD',
                100000000,
                %s,
                %s
            )
            ON CONFLICT (
                provider,
                transaction_type,
                source_reference
            )
            WHERE source_reference IS NOT NULL
            DO NOTHING
            RETURNING id;
        """, (
            provider,
            amount_minor,
            source_reference,
            description
        ))

        inserted = cursor.fetchone()

        if inserted is None:
            connection.rollback()
            print("TOP-UP ALREADY RECORDED", flush=True)
            return False

        cursor.execute("""
            UPDATE provider_accounts
            SET
                balance_minor = balance_minor + %s,
                updated_at = NOW()
            WHERE provider = %s
              AND currency = 'USD';
        """, (
            amount_minor,
            provider
        ))

        cursor.execute("""
            INSERT INTO business_ledger (
                entry_type,
                direction,
                amount_minor,
                currency,
                unit_scale,
                source,
                source_reference,
                description,
                metadata
            )
            VALUES (
                'provider_topup',
                'transfer',
                %s,
                'USD',
                100000000,
                'provider',
                %s,
                %s,
                jsonb_build_object(
                    'provider', %s
                )
            )
            ON CONFLICT (
                source,
                source_reference,
                entry_type
            )
            DO NOTHING;
        """, (
            amount_minor,
            source_reference,
            description,
            provider
        ))

        connection.commit()

        print(
            "PROVIDER TOP-UP RECORDED:",
            provider,
            amount_usd,
            flush=True
        )

        return True

    except Exception as error:
        connection.rollback()

        print(
            "PROVIDER TOP-UP ERROR:",
            repr(error),
            flush=True
        )

        raise

    finally:
        connection.close()
    
                    
        
@app.get("/diagnostics/media")
def media_diagnostics():
    import shutil
    import subprocess
    import importlib.util

    results = {}

    for command in ["ffmpeg", "ffprobe"]:
        path = shutil.which(command)
        results[command] = {
            "installed": path is not None,
            "path": path
        }

    results["scenedetect"] = (
        importlib.util.find_spec("scenedetect") is not None
    )

    results["cv2"] = (
        importlib.util.find_spec("cv2") is not None
    )

    return results                

        
            
# HOME ROUTE

@app.get("/")
def home():
    return {
        "message": "Thomas AI backend is running!",
        "status": "success"
    }


@app.get("/credits")
def get_credits(
    current_user: dict = Depends(get_authenticated_user)
):
    return {
        "status": "success",
        "user_id": current_user["user_id"],
        "credits": current_user["credits"]
}



@app.get("/debug-ip")
def debug_ip(request: Request):
    return {
        "client_host": (
            request.client.host
            if request.client else None
        ),
        "cf_connecting_ip": request.headers.get(
            "cf-connecting-ip"
        ),
        "x_forwarded_for": request.headers.get(
            "x-forwarded-for"
        ),
        "x_real_ip": request.headers.get(
            "x-real-ip"
        )
}
    

@app.get("/regional-pricing")
def get_regional_pricing(
    request: Request,
    current_user: dict = Depends(get_authenticated_user)
):
    raw_ip = (request.headers.get("cf-connecting-ip") or "").strip()
    country_code = (request.headers.get("cf-ipcountry") or "").upper()
    print("PRICING HEADERS:", repr(raw_ip), repr(country_code))

    # XX = unknown, T1 = Tor
    if country_code in ("", "XX", "T1"):
        country_code = None

        try:
            ip = ipaddress.ip_address(raw_ip)

            if ip.is_global:
                res = requests.get(f"https://ipwho.is/{ip}", timeout=5)
                res.raise_for_status()
                data = res.json()

                if data.get("success"):
                    code = (data.get("country_code") or "").upper()
                    country_code = code if len(code) == 2 else None
                else:
                    print("GEO FAILED:", data.get("message"))

        except Exception as e:
            print("REGIONAL PRICING ERROR:", repr(e))

    sim_country = (request.headers.get("x-sim-country") or "").upper()

    if sim_country == "NG":
        country_code = "NG"

    print("SIM:", repr(sim_country), "FINAL:", country_code)


    if not country_code:
        raise HTTPException(
            status_code=503,
            detail="Couldn't confirm your region. Please retry."
        )

    detection_status = "success"
    is_nigeria = country_code == "NG"
    

    if is_nigeria:
        packages = CREDIT_PACKAGES
        pricing_region = "NG"

    else:
        packages = {}

        for name, package in USD_CREDIT_PACKAGES.items():
            approximate_ngn = int(
                (
                    Decimal(package["amount"])
                    * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
                ).quantize(
                    Decimal("1"),
                    rounding=ROUND_HALF_UP
                )
            )

            packages[name] = {
                **package,
                "approximate_ngn_amount": approximate_ngn
            }

        pricing_region = "INTERNATIONAL"

        # -----------------------------------------
    # GENERATE SIGNED PRICING CONFIRMATION
    # -----------------------------------------

    pricing_secret = os.getenv("PRICING_SIGNING_SECRET")

    if not pricing_secret:
        raise HTTPException(
            status_code=503,
            detail="Pricing service unavailable."
        )

    issued_at = int(time.time())

    pricing_payload = (
        f"{issued_at}:{pricing_region}:{country_code or 'XX'}"
    )

    
    pricing_signature = hmac.new(
        pricing_secret.encode("utf-8"),
        f"{pricing_payload}:{current_user['user_id']}".encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    
    pricing_token = f"{pricing_payload}:{pricing_signature}"

    return {
        "status": "success",
        "detection_status": detection_status,
        "country_code": country_code,
        "pricing_region": pricing_region,
        "display_currency": (
            "NGN" if is_nigeria else "USD"
        ),
        "payment_currency": "NGN",
        "exchange_rate": (
            None if is_nigeria
            else INTERNATIONAL_USD_TO_NGN_RATE
        ),
        "pricing_token": pricing_token,
        "packages": packages
    }
    
                
# buying credits 

@app.post("/buy-credits")
def buy_credits(
    data: CreditPurchaseRequest,
    request: Request,
    current_user: dict = Depends(get_authenticated_user)
):
    package_name = data.package.lower().strip()

    # -----------------------------------------
    # 1. DETECT CUSTOMER COUNTRY ON THE SERVER
    # -----------------------------------------

    
    # -----------------------------------------
    # 1. VALIDATE SIGNED PRICING CONFIRMATION
    # -----------------------------------------

    pricing_secret = os.getenv("PRICING_SIGNING_SECRET")

    if not pricing_secret:
        raise HTTPException(
            status_code=503,
            detail="Pricing service unavailable."
        )

    try:
        token_parts = data.pricing_token.split(":")

        if len(token_parts) != 4:
            raise ValueError("Invalid pricing token.")

        issued_at, token_region, token_country, signature = token_parts

        pricing_payload = (
            f"{issued_at}:{token_region}:{token_country}"
        )

        expected_signature = hmac.new(
            pricing_secret.encode("utf-8"),
            f"{pricing_payload}:{current_user['user_id']}".encode("utf-8"),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(
            signature,
            expected_signature
        ):
            raise ValueError("Invalid pricing signature.")

        issued_at = int(issued_at)
        current_time = int(time.time())

        if issued_at > current_time + 60:
            raise ValueError("Invalid pricing timestamp.")

        if current_time - issued_at > 900:
            raise ValueError("Pricing confirmation expired.")

        if token_region not in ("NG", "INTERNATIONAL"):
            raise ValueError("Invalid pricing region.")

        if data.pricing_region != token_region:
            raise ValueError("Pricing region mismatch.")

        if (token_country == "NG") != (token_region == "NG"):
            raise ValueError("Pricing country mismatch.")

        pricing_region = token_region
        country_code = None if token_country == "XX" else token_country

    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Pricing confirmation is invalid or expired. Please reload the store."
        )


    # -----------------------------------------
    # 2. SELECT PRICING FROM DETECTED COUNTRY
    # -----------------------------------------

    if pricing_region == "NG":
        package = CREDIT_PACKAGES.get(package_name)

        if not package:
            raise HTTPException(
                status_code=400,
                detail="Invalid credit package."
            )

        amount_to_charge = package["amount"]
        display_amount = package["amount"]
        display_currency = "NGN"
        pricing_region = "NG"

    else:
        package = USD_CREDIT_PACKAGES.get(package_name)

        if not package:
            raise HTTPException(
                status_code=400,
                detail="Invalid international credit package."
            )

        # USD package amounts are in cents.
        # Convert USD cents to NGN kobo.

        amount_to_charge = int(
            (
                Decimal(package["amount"])
                * Decimal(str(INTERNATIONAL_USD_TO_NGN_RATE))
            ).quantize(
                Decimal("1"),
                rounding=ROUND_HALF_UP
            )
        )

        display_amount = package["amount"]
        display_currency = "USD"
        pricing_region = "INTERNATIONAL"

    # Paystack transactions remain in NGN.
    payment_currency = "NGN"

    # -----------------------------------------
    # 3. CHECK PAYSTACK CONFIGURATION
    # -----------------------------------------

    secret_key = os.getenv("PAYSTACK_SECRET_KEY")

    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Payment service is not configured."
        )

    lookup = psycopg2.connect(os.getenv("DATABASE_URL"), connect_timeout=10)
    try:
        cur = lookup.cursor()
        cur.execute(
            "SELECT email FROM app_users WHERE user_id = %s;",
            (current_user["user_id"],)
        )
        row = cur.fetchone()
        cur.close()
    finally:
        lookup.close()

    user_email = row[0] if row else None

    if not user_email:
        raise HTTPException(
            status_code=400,
            detail="Your account has no email."
        )

    reference = "thomas_" + uuid.uuid4().hex
    connection = None

    # -----------------------------------------
    # 4. SAVE PENDING PAYMENT
    # -----------------------------------------

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        cursor.execute("""
            INSERT INTO payment_transactions
            (user_id, reference, amount, credits, status, currency)
            VALUES (%s, %s, %s, %s, 'pending', %s);
        """, (
            current_user["user_id"],
            reference,
            amount_to_charge,
            package["credits"],
            payment_currency
        ))

        connection.commit()
        cursor.close()

    except Exception:
        if connection:
            connection.rollback()

        raise HTTPException(
            status_code=500,
            detail="Could not create payment record."
        )

    finally:
        if connection:
            connection.close()

    # -----------------------------------------
    # 5. INITIALIZE PAYSTACK PAYMENT
    # -----------------------------------------

    try:
        response = requests.post(
            "https://api.paystack.co/transaction/initialize",
            headers={
                "Authorization": f"Bearer {secret_key}",
                "Content-Type": "application/json"
            },
            json={
                "email": user_email,
                "amount": amount_to_charge,
                "currency": payment_currency,
                "reference": reference,
                "callback_url": (
    os.getenv(
        "ACTIVE_BACKEND_URL",
        "https://thomas-ai-backend-2.onrender.com"
    ).rstrip("/") + "/payment-return"
),
                "metadata": {
                    "user_id": str(current_user["user_id"]),
                    "package": package_name,
                    "currency": payment_currency,
                    "pricing_currency": display_currency,
                    "pricing_region": pricing_region,
                    "country_code": country_code
                }
            },
            timeout=30
        )
        print("PAYSTACK STATUS:", response.status_code, flush=True)
        print("PAYSTACK BODY:", response.text, flush=True)

        result = response.json()
        payment_data = result.get("data") or {}

        authorization_url = payment_data.get(
            "authorization_url"
        )

        returned_reference = payment_data.get("reference")

        if (
            not response.ok
            or not result.get("status")
            or not authorization_url
            or not authorization_url.startswith(
                "https://checkout.paystack.com/"
            )
            or returned_reference != reference
        ):
            raise HTTPException(
                status_code=502,
                detail="Could not initialize payment."
            )

        return {
            "status": "success",
            "authorization_url": authorization_url,
            "reference": reference,
            "currency": payment_currency,
            "amount": amount_to_charge,
            "credits": package["credits"],
            "display_currency": display_currency,
            "display_amount": display_amount,
            "approximate_ngn_amount": amount_to_charge,
            "country_code": country_code,
            "pricing_region": pricing_region
        }

    except requests.RequestException as e:
        print("PAYSTACK REQUEST ERROR:", repr(e), flush=True)
        raise HTTPException(
            status_code=502,
            detail="Payment service temporarily unavailable."
        )

    

@app.get("/payment-status/{reference}")
def payment_status(
    reference: str,
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        cursor.execute("""
            SELECT status, credits
            FROM payment_transactions
            WHERE reference = %s
            AND user_id = %s;
        """, (
            reference,
            current_user["user_id"]
        ))

        transaction = cursor.fetchone()

        if not transaction:
            raise HTTPException(
                status_code=404,
                detail="Payment not found."
            )

        return {
            "status": transaction[0],
            "credits": transaction[1]
        }

    finally:
        if connection:
            connection.close()

from decimal import Decimal
import os
import psycopg2




def get_provider_funding_report():
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        # 1. Customer revenue and business ledger
        cursor.execute("""
            SELECT
                currency,
                entry_type,
                direction,
                COALESCE(SUM(amount_minor), 0)
            FROM business_ledger
            GROUP BY currency, entry_type, direction
            ORDER BY currency, entry_type;
        """)

        ledger_rows = cursor.fetchall()

        # 2. Outstanding customer credits
        cursor.execute("""
            SELECT
                COUNT(*),
                COUNT(*) FILTER (WHERE credits > 0),
                COALESCE(SUM(GREATEST(credits, 0)), 0)
            FROM app_users;
        """)

        credit_row = cursor.fetchone()
        
        # 2B. Calculate average purchase value per credit
        cursor.execute("""
            SELECT
                COALESCE(SUM(amount), 0),
                COALESCE(SUM(credits), 0)
            FROM payment_transactions
            WHERE status = 'successful';
        """)

        purchase_row = cursor.fetchone()

        total_purchased_amount = int(purchase_row[0])
        total_purchased_credits = int(purchase_row[1])

        outstanding_credits = int(credit_row[2])

        estimated_credit_reserve_minor = 0

        if total_purchased_credits > 0:
            estimated_credit_reserve_minor = round(
                total_purchased_amount
                * outstanding_credits
                / total_purchased_credits
            )
            

        # 3. Provider costs, separated by provider
        cursor.execute("""
            SELECT
                provider,
                transaction_type,
                currency,
                unit_scale,
                COALESCE(SUM(amount_minor), 0)
            FROM provider_transactions
            GROUP BY
                provider,
                transaction_type,
                currency,
                unit_scale
            ORDER BY provider, transaction_type;
        """)

        provider_rows = cursor.fetchall()

        report = {
            "confirmed_customer_revenue": {},
            "recorded_payment_fees": {},
            "recorded_refunds": {},
            "provider_usage": {},
            "provider_activity_by_provider": {},
            "provider_activity_by_model": {},
            "customer_credit_obligations": {
                "total_users": credit_row[0],
                "users_with_credits": credit_row[1],
                "outstanding_credits": credit_row[2]
            },
            "estimated_customer_credit_reserve": {
            "currency": "NGN",
            "amount_minor": estimated_credit_reserve_minor,
            "amount_naira": round(
             estimated_credit_reserve_minor / 100, 2
             ),
             "basis": "Average successful purchase value per credit",
             "is_estimate": True
            },
            
            "other_entries": [],
            "safe_to_fund": False,
            "note": (
                "Read-only report. Provider transaction "
                "records are internal accounting records, "
                "not proof of external provider payments. "
                "Customer obligations and operating expenses "
                "must be calculated before funding."
            )
        }
        cursor.execute("""
            SELECT
                metadata->>'provider' AS provider,
                metadata->>'model' AS model,
                currency,
                unit_scale,
                COALESCE(SUM(amount_minor), 0)
            FROM business_ledger
            WHERE entry_type = 'provider_usage'
              AND direction = 'expense'
              AND metadata->>'model' IS NOT NULL
            GROUP BY
                metadata->>'provider',
                metadata->>'model',
                currency,
                unit_scale
            ORDER BY provider, model;
        """)
        model_rows = cursor.fetchall()
        
        cursor.execute("""
            SELECT
                accounting_status,
                COUNT(*)
            FROM generation_history
            WHERE accounting_status IN ('pending', 'not_checked')
            GROUP BY accounting_status
            ORDER BY accounting_status;
        """)

        unaccounted_generations = {
            row[0]: row[1]
            for row in cursor.fetchall()
        }
        
        report["unaccounted_generations"] = {
    "pending": unaccounted_generations.get("pending", 0),
    "not_checked": unaccounted_generations.get("not_checked", 0)
        }

        
        for provider, model, currency, unit_scale, amount in model_rows:
            key = f"{provider}:{model}"

            report["provider_activity_by_model"][key] = {
                "provider": provider,
                "model": model,
                "currency": currency,
                "amount_minor": int(amount),
                "unit_scale": int(unit_scale)
            }

        # 4. Categorize ledger entries
        for currency, entry_type, direction, amount in ledger_rows:
            amount = int(amount)

            if entry_type == "customer_payment" and direction == "income":
                report["confirmed_customer_revenue"][currency] = amount

            elif entry_type == "payment_fee":
                report["recorded_payment_fees"][currency] = (
                report["recorded_payment_fees"].get(currency, 0)
                + amount
                )
                
            elif entry_type == "refund":
                report["recorded_refunds"][currency] = (
                report["recorded_refunds"].get(currency, 0)
                + amount
               )

            elif entry_type == "provider_usage":
                report["provider_usage"][currency] = amount

            else:
                report["other_entries"].append({
                    "currency": currency,
                    "entry_type": entry_type,
                    "direction": direction,
                    "amount_minor": amount
                })

        # 5. Separate provider transactions
        for provider, transaction_type, currency, unit_scale, amount in provider_rows:

            if provider not in report["provider_activity_by_provider"]:
                report["provider_activity_by_provider"][provider] = []
            report["provider_activity_by_provider"][provider].append({
                "transaction_type": transaction_type,
                "currency": currency,
                "amount_minor": int(amount),
                "unit_scale": int(unit_scale)
            })

        
        # 6. Calculate available NGN funds
        revenue_minor = report[
            "confirmed_customer_revenue"
        ].get("NGN", 0)

        credit_reserve_minor = report[
            "estimated_customer_credit_reserve"
        ]["amount_minor"]

        payment_fees_minor = report[
            "recorded_payment_fees"
        ].get("NGN", 0)

        
        refunds_minor = report[
            "recorded_refunds"
        ].get("NGN", 0)

        operating_expenses_minor = sum(
    int(amount)
    for currency, entry_type, direction, amount in ledger_rows
    if currency == "NGN"
    and direction == "expense"
    and entry_type not in (
        "payment_fee",
        "provider_usage"
    )
        )
        available_minor = max(
            0,
            revenue_minor
            - credit_reserve_minor
            - payment_fees_minor
            - refunds_minor
            - operating_expenses_minor
        )
        

        
        report["funding_calculation"] = {
            "currency": "NGN",
            "confirmed_revenue_minor": revenue_minor,
            "customer_reserve_minor": credit_reserve_minor,
            "payment_fees_minor": payment_fees_minor,
            "refunds_minor": refunds_minor,
            "operating_expenses_minor": operating_expenses_minor,
            "available_before_provider_and_operating_costs_minor": available_minor,
            "available_before_provider_and_operating_costs_naira": round(
                available_minor / 100, 2
            )
        }
        

        report["safe_to_fund"] = False

        cursor.close()

        return report
            

    except Exception as error:
        print(
            "PROVIDER FUNDING REPORT ERROR:",
            repr(error),
            flush=True
        )
        raise

    finally:
        if connection:
            connection.close()

def calculate_provider_allocations(report):
    config = PROVIDER_FUNDING_CONFIG

    result = {
        "status": "paused",
        "allocations": {},
        "total_reserved_minor": 0,
        "currency": "NGN",
        "reason": None
    }

    if not config["enabled"]:
        result["reason"] = "Provider funding is disabled."
        return result

    if not config["usd_to_ngn_rate"]:
        result["reason"] = "Verified USD exchange rate required."
        return result

    if not report.get("safe_to_fund", False):
        result["reason"] = (
            "Funding is paused until customer obligations "
            "and operating costs are fully accounted for."
        )
        return result

    result["reason"] = "Ready for allocation calculation."
    result["status"] = "ready"

    return result
    

    

@app.post("/paystack-webhook")
async def paystack_webhook(request: Request):

    secret_key = os.getenv("PAYSTACK_SECRET_KEY")

    if not secret_key:
        raise HTTPException(
            status_code=503,
            detail="Payment service unavailable."
        )

    raw_body = await request.body()

    signature = request.headers.get(
        "x-paystack-signature", ""
    )

    expected_signature = hmac.new(
        secret_key.encode(),
        raw_body,
        hashlib.sha512
    ).hexdigest()

    if not hmac.compare_digest(
        signature, expected_signature
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid payment signature."
        )

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(
            status_code=400,
            detail="Invalid webhook data."
        )

    if payload.get("event") != "charge.success":
        return {"status": "ignored"}

    payment = payload.get("data") or {}

    reference = payment.get("reference")
    amount = payment.get("amount")
    currency = str(
        payment.get("currency") or ""
    ).upper()

    if (
        not reference
        or not isinstance(amount, int)
        or amount <= 0
        or currency not in ("NGN", "USD")
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid payment details."
        )

    # Verify payment directly with Paystack
    try:
        verification_response = requests.get(
            f"https://api.paystack.co/transaction/verify/{reference}",
            headers={
                "Authorization": f"Bearer {secret_key}"
            },
            timeout=20
        )

        verification = verification_response.json()
        verified_payment = verification.get("data") or {}

        if (
            not verification_response.ok
            or not verification.get("status")
            or verified_payment.get("status") != "success"
            or verified_payment.get("reference") != reference
            or verified_payment.get("amount") != amount
            or verified_payment.get("currency") != currency
        ):
            raise HTTPException(
                status_code=400,
                detail="Paystack payment verification failed."
            )

        verified_metadata = (
            verified_payment.get("metadata") or {}
        )

        paystack_fee_minor = verified_payment.get("fees")

        if paystack_fee_minor is None:
            paystack_fee_minor = 0
        else:
            paystack_fee_minor = int(paystack_fee_minor)

        if (
            paystack_fee_minor < 0
            or paystack_fee_minor > amount
        ):
            raise HTTPException(
                status_code=400,
                detail="Invalid Paystack fee."
            )

        print(
            "PAYSTACK VERIFIED:",
            reference,
            currency,
            "FEE:",
            paystack_fee_minor,
            flush=True
        )

    except requests.RequestException:
        raise HTTPException(
            status_code=502,
            detail="Could not verify payment with Paystack."
        )

    except (ValueError, TypeError):
        raise HTTPException(
            status_code=502,
            detail="Invalid Paystack verification response."
        )

    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        # Lock the pending transaction
        cursor.execute("""
            SELECT
                user_id,
                amount,
                credits,
                status,
                currency
            FROM payment_transactions
            WHERE reference = %s
            FOR UPDATE;
        """, (reference,))

        transaction = cursor.fetchone()

        if not transaction:
            raise HTTPException(
                status_code=404,
                detail="Payment reference not found."
            )

        (
            user_id,
            expected_amount,
            credits,
            status,
            expected_currency
        ) = transaction

        # Match Paystack payment against our database
        if (
            amount != expected_amount
            or currency != expected_currency
            or verified_metadata.get("user_id") != str(user_id)
        ):
            raise HTTPException(
                status_code=400,
                detail="Payment verification failed."
            )

        if status == "successful":
            connection.commit()
            return {"status": "already_processed"}
        if status == "region_mismatch":
            connection.commit()
            return {"status": "region_mismatch"}

        authorization = verified_payment.get("authorization") or {}
        card_country = str(
            authorization.get("country_code") or ""
        ).upper()

        if (
            status == "pending"
            and verified_metadata.get("pricing_region") == "NG"
            and verified_payment.get("channel") == "card"
            and card_country != "NG"
        ):
            cursor.execute("""
                UPDATE payment_transactions
                SET status = 'region_mismatch'
                WHERE reference = %s;
            """, (reference,))
            connection.commit()
            print("REGION MISMATCH:", reference, card_country, flush=True)
            return {"status": "region_mismatch"}
            
        if status != "pending":
            raise HTTPException(
                status_code=400,
                detail="Payment is not pending."
            )

        customer_obligation_minor = (
            expected_amount - paystack_fee_minor
        )

        provider_reserve_minor = 0
        business_profit_minor = 0

        # Add purchased credits
        cursor.execute("""
            UPDATE app_users
            SET credits = credits + %s
            WHERE user_id = %s;
        """, (credits, user_id))

        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=404,
                detail="User account not found."
            )

        # Mark payment successful
        cursor.execute("""
            UPDATE payment_transactions
            SET status = 'successful',
                paid_at = NOW()
            WHERE reference = %s
              AND status = 'pending';
        """, (reference,))

        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=409,
                detail="Payment status could not be updated."
            )

        # Record gross customer payment
        cursor.execute("""
            INSERT INTO business_ledger (
                entry_type,
                direction,
                amount_minor,
                currency,
                unit_scale,
                source,
                source_reference,
                description,
                metadata
            )
            VALUES (
                'customer_payment',
                'income',
                %s,
                %s,
                100,
                'paystack',
                %s,
                %s,
                jsonb_build_object(
                    'user_id', %s,
                    'credits', %s
                )
            );
        """, (
            expected_amount,
            currency,
            reference,
            f"Paystack credit purchase: {credits} credits",
            str(user_id),
            credits
        ))

        # Record Paystack transaction fee
        if paystack_fee_minor > 0:
            cursor.execute("""
                INSERT INTO business_ledger (
                    entry_type,
                    direction,
                    amount_minor,
                    currency,
                    unit_scale,
                    source,
                    source_reference,
                    description,
                    metadata
                )
                VALUES (
                    'payment_fee',
                    'expense',
                    %s,
                    %s,
                    100,
                    'paystack',
                    %s,
                    'Paystack transaction fee',
                    jsonb_build_object('user_id', %s)
                )
                ON CONFLICT (
                    source,
                    source_reference,
                    entry_type
                )
                DO NOTHING;
            """, (
                paystack_fee_minor,
                currency,
                reference,
                str(user_id)
            ))

        # Record payment allocation
        cursor.execute("""
            INSERT INTO payment_allocations (
                payment_reference,
                payment_amount_minor,
                payment_fee_minor,
                customer_obligation_minor,
                provider_reserve_minor,
                business_profit_minor,
                currency
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (payment_reference) DO NOTHING
            RETURNING id;
        """, (
            reference,
            expected_amount,
            paystack_fee_minor,
            customer_obligation_minor,
            provider_reserve_minor,
            business_profit_minor,
            currency
        ))

        allocation = cursor.fetchone()

        if not allocation:
            raise HTTPException(
                status_code=409,
                detail="Payment allocation already exists."
            )

        # Update the matching currency account
        cursor.execute("""
            UPDATE business_accounts
            SET balance_minor = balance_minor + %s,
                updated_at = NOW()
            WHERE account_name = 'customer_obligations'
              AND currency = %s;
        """, (
            customer_obligation_minor,
            currency
        ))

        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=500,
                detail="Customer obligation account missing."
            )

        # Commit everything together
        connection.commit()

        return {
            "status": "success",
            "credits_added": credits,
            "currency": currency
        }

    except HTTPException:
        if connection:
            connection.rollback()
        raise

    except Exception as error:
        if connection:
            connection.rollback()

        print(
            "PAYSTACK WEBHOOK ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Payment processing failed."
        )

    finally:
        if connection:
            connection.close()
        



class ImageRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)
    quality: str = "low"
    confirmed_credits: int | None = None
    request_id: uuid.UUID
    


class CharacterReplaceRequest(BaseModel):
    video_public_id: str = Field(min_length=1)
    image_public_id: str = Field(min_length=1)
    resolution: str = "480p"

    
    



def submit_character_replacement(
    video_url,
    image_url,
    resolution="480p",
    seed=None
):
    import os
    import requests

    api_key = os.getenv("REPLICATE_API_TOKEN")

    if not api_key:
        raise ValueError("REPLICATE_API_TOKEN is missing.")

    if resolution != "480p":
        raise ValueError("Only 480p is currently supported.")

    input_data = {
        "video": video_url,
        "character_image": image_url,
        "resolution": "480",
        "go_fast": False,
        "merge_audio": True
    }

    if seed is not None:
        input_data["seed"] = int(seed)

    response = requests.post(
        "https://api.replicate.com/v1/models/wan-video/wan-2.2-animate-replace/predictions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        json={"input": input_data},
        timeout=60
    )

    if response.status_code >= 400:
        raise ValueError(
            f"Replicate API error: {response.text[:1000]}"
        )

    data = response.json()

    if not data.get("id"):
        raise ValueError(
            "Replicate did not return a prediction ID."
        )

    return data
    
    


def get_character_replacement_status(generation_id):
    import os
    import requests

    api_key = os.getenv("REPLICATE_API_TOKEN")

    if not api_key:
        raise ValueError("REPLICATE_API_TOKEN is missing.")

    response = requests.get(
        f"https://api.replicate.com/v1/predictions/{generation_id}",
        headers={
            "Authorization": f"Bearer {api_key}"
        },
        timeout=30
    )

    if response.status_code >= 400:
        raise ValueError(
            f"Replicate status error: {response.text[:1000]}"
        )

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError(
            "Invalid Replicate status response."
        )

    return data
    
    
def validate_character_video_duration(duration):
    import math

    if duration is None:
        raise ValueError("Video duration is unavailable.")

    try:
        duration = float(duration)
    except (TypeError, ValueError):
        raise ValueError("Invalid video duration.")

    if not math.isfinite(duration) or not 1 <= duration <= 30:
        raise HTTPException(
            status_code=400,
            detail="Character replacement videos must be between 1 and 30 seconds."
        )

    return duration
    

def get_cloudinary_video(public_id):
    import os
    import cloudinary
    import cloudinary.api

    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET")
    )

    resource = cloudinary.api.resource(
        public_id,
        resource_type="video",
        media_metadata=True
    )

    duration = validate_character_video_duration(
        resource.get("duration")
    )

    return resource["secure_url"], duration




def get_cloudinary_image(public_id):
    import os
    import cloudinary
    import cloudinary.api

    cloudinary.config(
        cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
        api_key=os.getenv("CLOUDINARY_API_KEY"),
        api_secret=os.getenv("CLOUDINARY_API_SECRET")
    )

    resource = cloudinary.api.resource(
        public_id,
        resource_type="image"
    )

    return resource["secure_url"]
    



@app.post("/character-replacement-check")
def character_replacement_check(
    request: CharacterReplaceRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    import requests

    video_url, duration = get_cloudinary_video(
        request.video_public_id
    )

    image_url = get_cloudinary_image(
        request.image_public_id
    )

    results = {}

    for name, url in [
        ("video", video_url),
        ("image", image_url)
    ]:
        try:
            response = requests.get(
                url,
                headers={"Range": "bytes=0-0"},
                stream=True,
                timeout=20
            )

            results[name] = (
                response.status_code in (200, 206)
            )
            response.close()

        except Exception:
            results[name] = False

    return {
        "video_accessible": results["video"],
        "image_accessible": results["image"],
        "duration": duration
    }
    



def run_character_replacement_worker(
    video_url,
    image_url,
    generation_id,
    user_id,
    reservation_id,
    duration,
    resolution="480p"
):
    import json
    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE character_replacement_jobs
                    SET status = 'generating'
                    WHERE generation_id = %s
                    AND user_id = %s
                """, (generation_id, user_id))

    except Exception as exc:
        print("WORKER START ERROR:", generation_id, str(exc))
        return

    finally:
        if connection:
            connection.close()

    # 1. Run generation
    try:
        result = create_consistent_character_replacement(
            video_url=video_url,
            image_url=image_url,
            generation_id=generation_id,
            duration=duration,
            resolution=resolution
        )

        final_video_url = result.get("video_url")

        if not final_video_url:
            raise ValueError("Generation returned no final video URL.")

    except Exception as exc:
        print("GENERATION FAILED:", generation_id, str(exc))

        connection = None

        try:
            connection = psycopg2.connect(os.getenv("DATABASE_URL"))

            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        UPDATE character_replacement_jobs
                        SET status = 'error',
                            finalization_status = 'failed',
                            finalization_updated_at = NOW()
                        WHERE generation_id = %s
                        AND user_id = %s
                    """, (generation_id, user_id))

        except Exception as db_error:
            print("FAILURE STATUS SAVE ERROR:", str(db_error))

        finally:
            if connection:
                connection.close()

        try:
            refund_credits(
                user_id,
                reservation_id,
                "480p",
                "character_replacement"
            )
        except Exception as refund_error:
            print("REFUND ERROR:", str(refund_error))

        try:
            release_provider_budget(reservation_id)
        except Exception as budget_error:
            print("BUDGET RELEASE ERROR:", str(budget_error))

        return

    # 2. Save successful output separately.
    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    UPDATE character_replacement_jobs
                    SET
                        status = 'completed',
                        result_video_url = %s,
                        provider_usage = %s::jsonb,
                        output_duration = %s,
                        finalization_status = 'pending',
                        finalization_updated_at = NOW()
                    WHERE generation_id = %s
                    AND user_id = %s
                
                """, (
                    final_video_url,
                    json.dumps({
                        "segment_count": result.get("segment_count", 1),
                        "was_split": result.get("was_split", False),
                        "accounting_status": "pending_cost_verification"
                    }),
                    duration,
                    generation_id,
                    user_id
                ))

                if cursor.rowcount != 1:
                    raise RuntimeError(
                        "Successful generation did not update exactly one job."
                    )

                print(
                    "CHARACTER REPLACEMENT DATABASE SAVE COMPLETE:",
                    generation_id,
                    flush=True
                )
    except Exception as exc:
        print(
            "SUCCESSFUL GENERATION DATABASE SAVE FAILED:",
            generation_id,
            str(exc)
        )

        # Do not refund: the video was generated.
        # Keep the reservation for manual reconciliation.

    finally:
        if connection:
            connection.close()


@app.post("/character-replacement")
def character_replacement(
    request: CharacterReplaceRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    from decimal import Decimal

    user_id = current_user["user_id"]
    generation_id = str(uuid.uuid4())

    video_url, duration = get_cloudinary_video(
        request.video_public_id
    )
    image_url = get_cloudinary_image(
        request.image_public_id
    )

    if not video_url.startswith("https://"):
        raise HTTPException(
            status_code=400,
            detail="Invalid video URL."
        )

    if not image_url.startswith("https://"):
        raise HTTPException(
            status_code=400,
            detail="Invalid image URL."
        )

    if request.resolution != "480p":
        raise HTTPException(
            status_code=400,
            detail="Only 480p is supported."
        )

    if duration <= 0:
        raise HTTPException(
            status_code=400,
            detail="Invalid video duration."
        )

    credits_required = calculate_character_replace_credits(
        duration
    )

    new_balance, reservation_id = reserve_credits(
        user_id,
        credits_required,
        "character_replacement"
    )

    estimated_provider_cost = (
        Decimal(str(duration)) * Decimal("0.02")
    )

    try:
        budget_reserved = reserve_provider_budget(
            "replicate",
            reservation_id,
            estimated_provider_cost
        )
    except Exception as exc:
        refund_credits(
            user_id,
            reservation_id,
            "480p",
            "character_replacement"
        )
        raise HTTPException(
            status_code=503,
            detail="Could not reserve provider budget."
        )

    if not budget_reserved:
        refund_credits(
            user_id,
            reservation_id,
            "480p",
            "character_replacement"
        )
        raise HTTPException(
            status_code=503,
            detail="Provider budget is unavailable."
        )

    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    INSERT INTO character_replacement_jobs (
                        user_id,
                        reservation_id,
                        generation_id,
                        status,
                        video_url,
                        duration_seconds,
                        provider_cost,
                        finalization_status
                    )
                    VALUES (
                        %s, %s, %s, 'queued', %s, %s, NULL, 'pending'
                    )
                """, (
                    user_id,
                    reservation_id,
                    generation_id,
                    video_url,
                    duration
                ))

    except Exception as exc:
        print(
            "CHARACTER JOB INSERT ERROR:",
            str(exc)
        )

        release_provider_budget(reservation_id)

        refund_credits(
            user_id,
            reservation_id,
            "480p",
            "character_replacement"
        )

        raise HTTPException(
            status_code=500,
            detail="Could not create generation job."
        )

    finally:
        if connection:
            connection.close()

    try:
        CHARACTER_REPLACEMENT_EXECUTOR.submit(
            run_character_replacement_worker,
            video_url=video_url,
            image_url=image_url,
            generation_id=generation_id,
            user_id=user_id,
            reservation_id=reservation_id,
            duration=duration,
            resolution=request.resolution
        )
    except Exception as exc:
        print(
            "CHARACTER WORKER SUBMISSION ERROR:",
            str(exc)
        )

        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        try:
            with connection:
                with connection.cursor() as cursor:
                    cursor.execute("""
                        UPDATE character_replacement_jobs
                        SET status = 'error'
                        WHERE generation_id = %s
                    """, (generation_id,))
        finally:
            connection.close()

        release_provider_budget(reservation_id)

        refund_credits(
            user_id,
            reservation_id,
            "480p",
            "character_replacement"
        )

        raise HTTPException(
            status_code=503,
            detail="Could not start video generation."
        )

    return {
        "video_url": video_url,
        "image_url": image_url,
        "duration": duration,
        "credits_required": credits_required,
        "reservation_id": str(reservation_id),
        "remaining_credits": new_balance,
        "generation_id": generation_id,
        "status": "queued"
    }
    






@app.get("/character-replacement-status/{generation_id}")
def character_replacement_status(
    generation_id: str,
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        with connection.cursor() as cursor:
            cursor.execute("""
                SELECT status, result_video_url
                FROM character_replacement_jobs
                WHERE generation_id = %s
                AND user_id = %s
            """, (
                generation_id,
                current_user["user_id"]
            ))

            job = cursor.fetchone()

        if not job:
            raise HTTPException(
                status_code=404,
                detail="Generation not found."
            )

        status = (job[0] or "queued").lower()
        result_video_url = job[1]

        
        if status == "completed":
            if not result_video_url:
                return {
                    "generation_id": generation_id,
                    "status": "error",
                    "error": "Video completed, but its URL could not be retrieved.",
                    "video": None
                }

            return {
                "generation_id": generation_id,
                "status": "completed",
                "video": {
                    "url": result_video_url
                }
            }
        

        if status in ("error", "failed"):
            return {
                "generation_id": generation_id,
                "status": "error",
                "video": None
            }

        if status in ("queued", "submitted", "starting"):
            android_status = "queued"
        else:
            android_status = "generating"

        return {
            "generation_id": generation_id,
            "status": android_status,
            "video": None
        }

    except HTTPException:
        raise

    except Exception as exc:
        print(
            "CHARACTER STATUS ERROR:",
            str(exc)
        )

        raise HTTPException(
            status_code=500,
            detail="Could not retrieve generation status."
        )

    finally:
        if connection:
            connection.close()
        




def get_cloudflare_editing_cost(width, height):
    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        cursor = connection.cursor()

        cursor.execute("""
            SELECT feature, cost_per_unit, currency
            FROM provider_pricing
            WHERE provider = 'cloudflare'
              AND model = '@cf/black-forest-labs/flux-2-klein-4b'
              AND feature IN (
                  'image_editing_input',
                  'image_editing_output'
              );
        """)

        rows = cursor.fetchall()

        pricing = {
            row[0]: (Decimal(str(row[1])), row[2])
            for row in rows
        }

        input_price = pricing.get("image_editing_input")
        output_price = pricing.get("image_editing_output")

        if not input_price or not output_price:
            raise ValueError("Image editing pricing is incomplete")

        if input_price[1] != "USD" or output_price[1] != "USD":
            raise ValueError("Unexpected pricing currency")

        input_tiles = ((width + 511) // 512) * ((height + 511) // 512)
        output_tiles = input_tiles

        total = (
            input_tiles * input_price[0] +
            output_tiles * output_price[0]
        )

        return float(total)

    finally:
        connection.close()
    

def get_cloudflare_generation_cost(model, steps, output_tiles):
    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        cursor = connection.cursor()

        cursor.execute("""
            SELECT feature, cost_per_unit, currency
            FROM provider_pricing
            WHERE provider = 'cloudflare'
              AND model = %s
              AND feature IN (
                  'image_generation_step',
                  'image_generation_tile'
              )
        """, (model,))

        rows = cursor.fetchall()

        pricing = {
            row[0]: (Decimal(str(row[1])), row[2])
            for row in rows
        }

        step_price = pricing.get("image_generation_step")
        tile_price = pricing.get("image_generation_tile")

        if not step_price or not tile_price:
            raise ValueError("Cloudflare pricing is incomplete")

        if step_price[1] != "USD" or tile_price[1] != "USD":
            raise ValueError("Unexpected pricing currency")

        return (
            steps * step_price[0]
            + output_tiles * tile_price[0]
        )

    finally:
        connection.close()





from decimal import Decimal
import os
import psycopg2


def get_openai_image_cost(usage, model):
    if not usage:
        raise ValueError("OpenAI usage data is missing.")

    connection = psycopg2.connect(
        os.getenv("DATABASE_URL")
    )

    try:
        with connection.cursor() as cur:
            cur.execute("""
                SELECT feature, cost_per_unit
                FROM provider_pricing
                WHERE provider = 'openai'
                  AND model = %s
            """, (model,))

            pricing = {
                row[0]: Decimal(str(row[1]))
                for row in cur.fetchall()
            }
    finally:
        connection.close()

    required = {
        "text_input",
        "image_input",
        "image_output"
    }

    if not required.issubset(pricing):
        raise ValueError("OpenAI pricing records are incomplete.")

    input_details = getattr(
        usage,
        "input_tokens_details",
        None
    )

    output_tokens = getattr(usage, "output_tokens", None)

    if input_details is None or output_tokens is None:
        raise ValueError("OpenAI token details are incomplete.")
    text_tokens = getattr(input_details, "text_tokens", None)
    image_tokens = getattr(input_details, "image_tokens", None)
    image_output_tokens = output_tokens
    
    if (
        text_tokens is None
        or image_tokens is None
        or image_output_tokens is None
    ):
        raise ValueError("Required image usage values are missing.")

    values = [
        Decimal(str(text_tokens)),
        Decimal(str(image_tokens)),
        Decimal(str(image_output_tokens))
    ]

    if any(not value.is_finite() or value < 0 for value in values):
        raise ValueError("Invalid OpenAI usage values.")

    total = (
        values[0] * pricing["text_input"]
        + values[1] * pricing["image_input"]
        + values[2] * pricing["image_output"]
    ) / Decimal("1000000")

    return total

    
# IMAGE GENERATION
@app.post("/generate")
def generate_image(
    request: ImageRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    from decimal import Decimal

    request_started = time.perf_counter()
    prompt = request.prompt.strip()
    quality = request.quality.lower().strip()

    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Prompt cannot be empty."
        )

    if quality not in ["low", "medium", "high"]:
        raise HTTPException(
            status_code=400,
            detail="Invalid image quality."
        )

    
    
    # 1. RESERVE CUSTOMER CREDITS
    expected_credits = {
        "low": 1,
        "medium": 2,
        "high": 12
    }[quality]

    if request.confirmed_credits != expected_credits:
        raise HTTPException(
            status_code=409,
            detail="Credit confirmation required."
        )

    credits_used = expected_credits

    new_balance, reservation_id = reserve_credits(
        current_user["user_id"],
        credits_used,
        quality
    )
    # 2. SELECT PROVIDER
    if quality == "high":
        provider = "openai"
        model = "gpt-image-2.5-flare"
        estimated_cost = OPENAI_MAX_IMAGE_RESERVATION_USD
    else:
        provider = "cloudflare"
        model = "@cf/black-forest-labs/flux-1-schnell"
        estimated_cost = Decimal("0.0006336")

    # 3. RESERVE PROVIDER BUDGET
    try:
        budget_reserved = reserve_provider_budget(
            provider,
            reservation_id,
            estimated_cost
        )
    except Exception as error:
        print(
            "PROVIDER BUDGET ERROR:",
            repr(error),
            flush=True
        )

        refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail="Provider budget could not be reserved."
        )

    if not budget_reserved:
        refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        raise HTTPException(
            status_code=503,
            detail=f"{provider} generation budget is unavailable."
        )

    # 4. GENERATE IMAGE
    provider_generation_succeeded = False
    provider_cost = None
    image_data = None
    accounting_recorded = False

    try:

        # HIGH QUALITY: OPENAI
        if provider == "openai":

            api_key = os.getenv("OPENAI_API_KEY")

            if not api_key:
                raise HTTPException(
                    status_code=500,
                    detail="OpenAI API key is missing."
                )

            client = OpenAI(
                api_key=api_key,
                timeout=180.0,
                max_retries=1
            )

            response = client.images.generate(
                model=model,
                prompt=prompt,
                quality="high",
                size="1024x1024",
                output_format="png",
                n=1
            )
            usage = response.usage
            

            provider_generation_succeeded = True

            print(
                "OPENAI REAL USAGE:",
                repr(response.usage),
                flush=True
            )

            image_data = (
                response.data[0].b64_json
                if response.data
                else None
            )

            try:
                provider_cost = get_openai_image_cost(
                    response.usage,
                    model
                )
            except Exception as error:
                print(
                    "OPENAI COST ERROR:",
                    repr(error),
                    flush=True
                )
                provider_cost = None

        # LOW AND MEDIUM: CLOUDFLARE
        else:

            api_token = os.getenv("CLOUDFLARE_API_TOKEN")
            account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")

            if not api_token or not account_id:
                raise HTTPException(
                    status_code=500,
                    detail="Cloudflare credentials are missing."
                )

            cloudflare_started = time.perf_counter()

            response = requests.post(
    f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model}",
    headers={
        "Authorization": f"Bearer {api_token}",
        "Content-Type": "application/json"
    },
    json={
        "prompt": prompt,
        "steps": 4
    },
    timeout=150
            )

            response.raise_for_status()

            cloudflare_seconds = (
                time.perf_counter() - cloudflare_started
            )

            print(
                f"CLOUDFLARE GENERATION: {cloudflare_seconds:.2f} seconds",
                flush=True
            )

            result = response.json()

            
            if not result.get("success"):
                print(
                    "CLOUDFLARE ERROR:",
                      result.get("errors"),
                      flush=True
                )
                raise HTTPException(
                     status_code=502,
                    detail="Cloudflare image generation failed."
                )

            provider_generation_succeeded = True

            image_data = result.get("result", {}).get("image")
        
            try:
                provider_cost = get_cloudflare_generation_cost(
                    model=model,
                    steps=4,
                    output_tiles=4
                )

            except Exception as error:
                print(
                    "CLOUDFLARE COST ERROR:",
                    repr(error),
                    flush=True
                )

            
            

        # 5. HANDLE MISSING IMAGE
        if not image_data:
            refund_credits(
                current_user["user_id"],
                reservation_id,
                quality
             )

            print(
                "PROVIDER SUCCEEDED BUT RETURNED NO IMAGE DATA.",
                flush=True
            )

            accounting_recorded = record_generation(
                current_user["user_id"],
                quality,
                provider,
                reservation_id,
                model,
                provider_cost
            )

            print(
                "ACCOUNTING RESULT:",
                accounting_recorded,
                flush=True
            )

            # Customer receives a refund because no image was delivered.
            # Provider cost reservation is NOT released.
        

            raise HTTPException(
                status_code=502,
                detail="The provider returned no image."
            )
        
        

    except HTTPException:
        if not provider_generation_succeeded:

            release_provider_budget(reservation_id)

            refund_credits(
                current_user["user_id"],
                reservation_id,
                quality
            )

        raise

    except Exception as error:

        print(
            f"{provider.upper()} IMAGE ERROR:",
            repr(error),
            flush=True
        )

        if not provider_generation_succeeded:

            release_provider_budget(reservation_id)

            refund_credits(
                current_user["user_id"],
                reservation_id,
                quality
            )

        raise HTTPException(
            status_code=502,
            detail=f"{provider} image generation failed."
        )

    # 6. RECORD ACTUAL PROVIDER COST
    if provider_cost is not None:
        try:
            accounting_recorded = record_generation(
                current_user["user_id"],
                quality,
                provider,
                reservation_id,
                model,
                provider_cost
            )

            if not accounting_recorded:
                print(
                    "WARNING: GENERATION SUCCEEDED BUT ACCOUNTING IS PENDING.",
                    flush=True
                )

        except Exception as accounting_error:
            print(
                "POST-GENERATION ACCOUNTING ERROR:",
                repr(accounting_error),
                flush=True
            )
    else:
        print(
            "WARNING: PROVIDER COST UNKNOWN. "
            "RESERVATION REQUIRES RECONCILIATION.",
            flush=True
        )

    # 7. RETURN IMAGE
    total_seconds = time.perf_counter() - request_started

    print(
        f"TOTAL BACKEND TIME: {total_seconds:.2f} seconds",
        flush=True
    )

    return {
        "image": image_data,
        "provider": provider,
        "quality": quality,
        "status": "success"
                }


        

        
            

@app.get("/studiolm-check")
def studiolm_check():
    api_key = os.getenv("STUDIOLM_API_KEY")

    if not api_key:
        return {"status": "error", "message": "API key missing"}

    try:
        response = requests.get(
            "https://api.studiolm.dev/v1/models",
            headers={
                "Authorization": f"Bearer {api_key}"
            },
            timeout=30
        )

        return {
            "http_status": response.status_code,
            "authenticated": response.status_code == 200,
            "response": response.json()
            if response.status_code == 200
            else "Authentication or API request failed"
        }

    except requests.RequestException as error:
        print("MODEL CHECK ERROR:", repr(error), flush=True)

        raise HTTPException(
            status_code=502,
            detail="Could not reach StudioLM."
            )


# IMAGE UPLOAD AND AI EDITING


@app.post("/upload-image")
async def upload_image(
    prompt: str = Form(...),
    quality: str = Form("low"),
    image: UploadFile = File(...),
    current_user: dict = Depends(get_authenticated_user)
):
    prompt = prompt.strip()
    quality = quality.lower().strip()
    user_id = current_user["user_id"]

    # VALIDATE PROMPT
    if not prompt:
        raise HTTPException(
            status_code=400,
            detail="Please enter an editing prompt."
        )

    # VALIDATE QUALITY
    if quality not in ["low", "medium", "high"]:
        raise HTTPException(
            status_code=400,
            detail="Quality must be low, medium, or high."
        )

    # VALIDATE UPLOAD TYPE
    if not image.content_type or not image.content_type.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid image."
        )

    image_data = await image.read()

    if not image_data:
        raise HTTPException(
            status_code=400,
            detail="The uploaded image is empty."
        )

    if len(image_data) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=413,
            detail="Image must be 10 MB or smaller."
        )

    # RESERVE CREDITS
    credits_used = CREDIT_COSTS[quality]

    
    new_balance, reservation_id = reserve_credits(
        current_user["user_id"],
        credits_used,
        quality
    )

    try:
        # OPEN UPLOADED IMAGE
        original = Image.open(io.BytesIO(image_data))
        original = original.convert("RGB")

        generated_image = None
        provider = None

        # HIGH QUALITY: OPENAI
        if quality == "high":

            openai_key = os.getenv("OPENAI_API_KEY")

            if not openai_key:
                raise HTTPException(
                    status_code=500,
                    detail="OpenAI API key is missing."
                )

            openai_buffer = io.BytesIO()

            original.save(
                openai_buffer,
                format="JPEG",
                quality=95
            )

            openai_buffer.seek(0)

            client = OpenAI(
                api_key=openai_key,
                timeout=180.0,
                max_retries=1
            )

            result = client.images.edit(
                model="gpt-image-2.5-sunburst",
                image=(
                    "uploaded.jpg",
                    openai_buffer,
                    "image/jpeg"
                ),
                prompt=prompt,
                quality="high"
            )
            print("OPENAI USAGE STRUCTURE:", result.usage.model_dump(), flush=True)

            if not result.data or not result.data[0].b64_json:
                raise HTTPException(
                    status_code=502,
                    detail="OpenAI returned no edited image."
                )

            generated_image = result.data[0].b64_json
            provider = "openai"
            model = "gpt-image-2.5-sunburst"

            try:
                openai_cost = get_openai_image_cost(result.usage, model)
            except Exception as error:
                print("OPENAI EDIT COST ERROR:", repr(error), flush=True)
                openai_cost = None

        # LOW AND MEDIUM: CLOUDFLARE
        else:

            api_token = os.getenv("CLOUDFLARE_API_TOKEN")
            account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID")

            if not api_token or not account_id:
                raise HTTPException(
                    status_code=500,
                    detail="Cloudflare credentials are missing."
                )

            original.thumbnail((511, 511))

            width = max(256, (original.width // 8) * 8)
            height = max(256, (original.height // 8) * 8)

            original = original.resize((width, height))

            image_buffer = io.BytesIO()

            original.save(
                image_buffer,
                format="JPEG",
                quality=90
            )

            model = "@cf/black-forest-labs/flux-2-klein-4b"

            url = (
                f"https://api.cloudflare.com/client/v4/accounts/"
                f"{account_id}/ai/run/{model}"
            )

            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {api_token}"
                },
                data={
                    "prompt": prompt,
                    "width": width,
                    "height": height
                },
                files={
                    "input_image_0": (
                        "uploaded.jpg",
                        image_buffer.getvalue(),
                        "image/jpeg"
                    )
                },
                timeout=180
            )

            response.raise_for_status()

            provider = "cloudflare"

            if response.headers.get(
                "content-type", ""
            ).startswith("image/"):

                generated_image = base64.b64encode(
                    response.content
                ).decode("utf-8")

            else:
                result = response.json()

                if not result.get("success"):
                    raise HTTPException(
                        status_code=502,
                        detail=str(
                            result.get(
                                "errors",
                                "Image editing failed."
                            )
                        )
                    )

                output = result.get("result")

                if isinstance(output, dict):
                    generated_image = output.get("image")

                elif isinstance(output, str):
                    generated_image = output

        # VALIDATE GENERATED IMAGE
        if not generated_image:
            raise HTTPException(
                status_code=502,
                detail="The model returned no image."
            )

          # SAVE GENERATION HISTORY

        if provider == "openai":
            provider_cost = openai_cost

        else:
            try:
                provider_cost = get_cloudflare_editing_cost(
                    width,
                    height
                )
            except Exception as error:
                print(
                    "CLOUDFLARE EDIT COST ERROR:",
                    repr(error),
                    flush=True
                )
                provider_cost = None

        record_generation(
            user_id,
            quality,
            provider,
            reservation_id,
            model,
            provider_cost
        )
        return {
            "image": generated_image,
            "status": "success",
            "message": "Image edited successfully!"
        }

    except HTTPException:
        refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )
        raise

    except Exception as error:
        refund_credits(
            current_user["user_id"],
            reservation_id,
            quality
        )

        print(
            "IMAGE EDITING ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not edit the uploaded image."
        )
            

        


# DATABASE CONNECTION CHECK

@app.get("/db-check")
def database_check():

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise HTTPException(
            status_code=500,
            detail="DATABASE_URL is missing."
        )

    try:
        connection = psycopg2.connect(database_url)

        cursor = connection.cursor()

        cursor.execute("SELECT version();")

        result = cursor.fetchone()

        cursor.close()
        connection.close()

        return {
            "status": "success",

        }

    except Exception as error:

        print(
            "DATABASE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Database connection failed."
    )

# CREATE CREDIT SYSTEM TABLES

@app.post("/setup-database")
def setup_database():

    database_url = os.getenv("DATABASE_URL")

    if not database_url:
        raise HTTPException(
            status_code=500,
            detail="DATABASE_URL is missing."
        )

    try:
        connection = psycopg2.connect(database_url)
        cursor = connection.cursor()

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS app_users (
                id BIGSERIAL PRIMARY KEY,
                user_id UUID UNIQUE NOT NULL,
                credits INTEGER NOT NULL DEFAULT 0
                    CHECK (credits >= 0),
                created_at TIMESTAMPTZ
                    DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS name TEXT;
        """)

        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS email TEXT;
        """)

        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS password_hash TEXT;
        """)

        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS google_sub TEXT;
        """)

        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS token_hash TEXT UNIQUE;
         """)

        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            app_users_email_unique
            ON app_users (LOWER(email))
            WHERE email IS NOT NULL;
        """)

        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            app_users_google_sub_unique
            ON app_users (google_sub)
            WHERE google_sub IS NOT NULL;
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS credit_transactions (
                id BIGSERIAL PRIMARY KEY,
                user_id UUID NOT NULL
                    REFERENCES app_users(user_id),
                amount INTEGER NOT NULL,
                transaction_type VARCHAR(30) NOT NULL,
                description TEXT,
                created_at TIMESTAMPTZ
                    DEFAULT CURRENT_TIMESTAMP
            );
        """)

        
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS generation_history (
                id BIGSERIAL PRIMARY KEY,
                user_id UUID NOT NULL
                    REFERENCES app_users(user_id),
                quality VARCHAR(20) NOT NULL,
                provider VARCHAR(30),
                status VARCHAR(20) NOT NULL,
                created_at TIMESTAMPTZ
                    DEFAULT CURRENT_TIMESTAMP
            );
        """)
        cursor.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS
            generation_history_reservation_unique
            ON generation_history (reservation_id)
            WHERE reservation_id IS NOT NULL;
        """)

        cursor.execute("""
            ALTER TABLE generation_history
            ADD COLUMN IF NOT EXISTS result_url TEXT;
        """)

        cursor.execute("""
            ALTER TABLE generation_history
            ADD COLUMN IF NOT EXISTS media_type VARCHAR(20);
        """)

                
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS media_finalization_jobs (
                    id BIGSERIAL PRIMARY KEY,
                    generation_id VARCHAR(150) NOT NULL UNIQUE,
                    reservation_id UUID,
                    media_type VARCHAR(20) NOT NULL,
                    provider_output_url TEXT,
                    status VARCHAR(20) NOT NULL DEFAULT 'pending',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
            );
         """)
                
        cursor.execute("""
                ALTER TABLE media_finalization_jobs
                ADD COLUMN IF NOT EXISTS max_attempts INTEGER
                NOT NULL DEFAULT 5;
        """)

        connection.commit()
        cursor.close()
        connection.close()
        

        return {
            "status": "success",
            "message": "Credit system tables created."
        }

    except Exception as error:
        print(
            "DATABASE SETUP ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Database setup failed."
        )
# ANONYMOUS USER REGISTRATION

@app.post("/register")
def register_user():

    user_id = str(uuid.uuid4())

    access_token = secrets.token_urlsafe(32)

    token_hash = hashlib.sha256(
        access_token.encode()
    ).hexdigest()

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )

        cursor = connection.cursor()

        cursor.execute("""
            ALTER TABLE app_users
            ADD COLUMN IF NOT EXISTS token_hash TEXT UNIQUE;
        """)

        cursor.execute("""
            INSERT INTO app_users (
                user_id,
                credits,
                token_hash
            )
            VALUES (%s, 0, %s);
        """, (user_id, token_hash))

        connection.commit()

        cursor.close()
        connection.close()

        return {
            "status": "success",
            "user_id": user_id,
            "access_token": access_token,
            "credits": 0
        }

    except Exception as error:

        print(
            "REGISTRATION ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Account registration failed."
        )


# =====================================
# REPLICATE WAN 2.2 TEXT-TO-VIDEO
# =====================================

@app.post("/generate-video")
def generate_video(
    data: dict,
    user: dict = Depends(get_authenticated_user)
):
    import os
    import json
    import urllib.request
    import urllib.error

    model = "wan-video/wan-2.2-t2v-fast"

    if VIDEO_CREDIT_COST <= 0:
        raise HTTPException(
            status_code=503,
            detail="Video generation pricing is not configured."
        )

    api_key = os.getenv("REPLICATE_API_TOKEN")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Video service is not configured."
        )

    prompt = data.get("prompt", "").strip()
    aspect_ratio = data.get("aspect_ratio", "16:9")
    num_frames = data.get("num_frames", 81)

    if not prompt:
        raise HTTPException(status_code=400, detail="Prompt is required.")

    if len(prompt) > 5000:
        raise HTTPException(status_code=400, detail="Prompt is too long.")

    if aspect_ratio not in ["16:9", "9:16"]:
        raise HTTPException(
            status_code=400,
            detail="Aspect ratio must be 16:9 or 9:16."
        )

    if (
        not isinstance(num_frames, int)
        or isinstance(num_frames, bool)
        or not 81 <= num_frames <= 121
    ):
        raise HTTPException(
            status_code=400,
            detail="Frames must be between 81 and 121."
        )

    user_id = user["user_id"]
    quality = "standard"

    # 1. Reserve customer credits.
    new_balance, reservation_id = reserve_credits(
        user_id,
        VIDEO_CREDIT_COST,
        quality,
        generation_type="video"
    )

    # 2. Reserve provider budget.
    provider_reserved = reserve_provider_budget(
        "replicate",
        reservation_id,
        REPLICATE_VIDEO_ESTIMATED_COST
    )

    if not provider_reserved:
        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        raise HTTPException(
            status_code=503,
            detail="Video provider budget is unavailable."
        )

    # 3. Save the job before submitting it.
    connection = None
    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    INSERT INTO generation_history (
                        user_id, quality, provider, status,
                        reservation_id, model, accounting_status
                    )
                    VALUES (
                        %s, %s, 'replicate', 'processing',
                        %s::uuid, %s, 'pending'
                    )
                """, (user_id, quality, reservation_id, model))

                cur.execute("""
                    INSERT INTO replicate_audio_video_jobs (
                        reservation_id, user_id, model,
                        duration, status
                    )
                    VALUES (%s::uuid, %s::uuid, %s, 5, 'processing')
                """, (reservation_id, user_id, model))

    except Exception as error:
        print("VIDEO JOB INSERT ERROR:", repr(error), flush=True)
        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        release_provider_budget(reservation_id)
        raise HTTPException(
            status_code=503,
            detail="Could not create video job."
        )

    finally:
        if connection:
            connection.close()

    # 4. Submit the Text-to-Video prediction.
    payload = {
        "input": {
            "prompt": prompt,
            "go_fast": True,
            "num_frames": num_frames,
            "resolution": "480p",
            "aspect_ratio": aspect_ratio,
            "frames_per_second": 16,
            "interpolate_output": True,
            "optimize_prompt": False
        }
    }

    request = urllib.request.Request(
        f"https://api.replicate.com/v1/models/{model}/predictions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        prediction_id = result.get("id")

        if not prediction_id:
            raise ValueError("Replicate returned no prediction ID.")

    except urllib.error.HTTPError as error:
        print(
            "REPLICATE VIDEO SUBMISSION ERROR:",
            error.code,
            error.read().decode("utf-8", errors="replace"),
            flush=True
        )

        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        try:
            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE generation_history
                        SET status = 'failed'
                        WHERE reservation_id = %s::uuid
                    """, (reservation_id,))

                    cur.execute("""
                        UPDATE replicate_audio_video_jobs
                        SET status = 'failed'
                        WHERE reservation_id = %s::uuid
                    """, (reservation_id,))
        finally:
            connection.close()

        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        release_provider_budget(reservation_id)

        raise HTTPException(
            status_code=502,
            detail="Video submission failed."
        )

    except Exception as error:
        print(
            "VIDEO SUBMISSION RESULT UNKNOWN:",
            repr(error),
            "RESERVATION:",
            reservation_id,
            flush=True
        )
        raise HTTPException(
            status_code=503,
            detail="Submission status is uncertain. Please contact support."
        )

    # 5. Save Replicate's prediction ID.
    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        try:
            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE generation_history
                        SET provider_request_id = %s
                        WHERE reservation_id = %s::uuid
                    """, (prediction_id, reservation_id))

                    cur.execute("""
                        UPDATE replicate_audio_video_jobs
                        SET provider_request_id = %s,
                            updated_at = NOW()
                        WHERE reservation_id = %s::uuid
                    """, (prediction_id, reservation_id))
        finally:
            connection.close()

    except Exception as error:
        print(
            "VIDEO PREDICTION ID SAVE ERROR:",
            repr(error),
            "PREDICTION:",
            prediction_id,
            flush=True
        )
        raise HTTPException(
            status_code=503,
            detail="Video submitted, but job tracking needs reconciliation."
        )

    return {
        "status": "processing",
        "video_id": prediction_id,
        "reservation_id": reservation_id,
        "credits": new_balance
    }

# REPLICATE VIDEO STATUS
# =====================================

@app.get("/video-status/{video_id}")
def get_video_status(video_id: str):
    from fastapi.responses import RedirectResponse

    return RedirectResponse(
        f"/replicate/audio-video-status/{video_id}",
        status_code=307
    )


@app.post("/generate-image-video")
def generate_image_video(
    data: dict,
    user: dict = Depends(get_authenticated_user)
):
    import os
    import json
    import urllib.request
    import urllib.error
    from urllib.parse import urlparse

    model = "wan-video/wan-2.2-i2v-fast"

    if VIDEO_CREDIT_COST <= 0:
        raise HTTPException(
            status_code=503,
            detail="Video generation pricing is not configured."
        )

    api_key = os.getenv("REPLICATE_API_TOKEN")
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail="Video provider is unavailable."
        )

    prompt = data.get("prompt", "").strip()
    image_url = data.get("image_url", "").strip()

    if not prompt or len(prompt) > 5000:
        raise HTTPException(
            status_code=400,
            detail="Enter a valid video prompt."
        )

    parsed_url = urlparse(image_url)
    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname != "res.cloudinary.com"
    ):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid image first."
        )

    num_frames = data.get("num_frames", 81)
    if (
        isinstance(num_frames, bool)
        or not isinstance(num_frames, int)
        or not 81 <= num_frames <= 121
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid video frame count."
        )

    user_id = user["user_id"]
    quality = "standard"

    # 1. Reserve customer credits.
    new_balance, reservation_id = reserve_credits(
        user_id,
        VIDEO_CREDIT_COST,
        quality,
        generation_type="video"
    )

    # 2. Reserve provider budget.
    provider_reserved = reserve_provider_budget(
        "replicate",
        reservation_id,
        REPLICATE_VIDEO_ESTIMATED_COST
    )

    if not provider_reserved:
        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        raise HTTPException(
            status_code=503,
            detail="Video provider budget is unavailable."
        )

    # 3. Save the job before submitting it.
    connection = None
    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    INSERT INTO generation_history (
                        user_id, quality, provider, status,
                        reservation_id, model, accounting_status
                    )
                    VALUES (
                        %s, %s, 'replicate', 'processing',
                        %s::uuid, %s, 'pending'
                    )
                """, (user_id, quality, reservation_id, model))

                cur.execute("""
                    INSERT INTO replicate_audio_video_jobs (
                        reservation_id, user_id, model,
                        duration, status
                    )
                    VALUES (%s::uuid, %s::uuid, %s, 5, 'processing')
                """, (reservation_id, user_id, model))

    except Exception as error:
        print("VIDEO JOB INSERT ERROR:", repr(error), flush=True)
        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        release_provider_budget(reservation_id)
        raise HTTPException(
            status_code=503,
            detail="Could not create video job."
        )

    finally:
        if connection:
            connection.close()

    # 4. Submit the image-to-video prediction.
    payload = {
        "input": {
            "image": image_url,
            "prompt": prompt,
            "go_fast": True,
            "num_frames": num_frames,
            "resolution": "480p",
            "sample_shift": 12,
            "frames_per_second": 16,
            "interpolate_output": False
        }
    }

    request = urllib.request.Request(
        f"https://api.replicate.com/v1/models/{model}/predictions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        prediction_id = result.get("id")
        if not prediction_id:
            raise ValueError("Replicate returned no prediction ID.")

    except urllib.error.HTTPError as error:
        print(
            "REPLICATE VIDEO SUBMISSION ERROR:",
            error.code,
            error.read().decode("utf-8", errors="replace"),
            flush=True
        )

        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        try:
            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE generation_history
                        SET status = 'failed'
                        WHERE reservation_id = %s::uuid
                    """, (reservation_id,))

                    cur.execute("""
                        UPDATE replicate_audio_video_jobs
                        SET status = 'failed'
                        WHERE reservation_id = %s::uuid
                    """, (reservation_id,))
        finally:
            connection.close()

        refund_credits(
            user_id, reservation_id, quality,
            generation_type="video"
        )
        release_provider_budget(reservation_id)

        raise HTTPException(
            status_code=502,
            detail="Video submission failed."
        )

    except Exception as error:
        print(
            "VIDEO SUBMISSION RESULT UNKNOWN:",
            repr(error),
            "RESERVATION:",
            reservation_id,
            flush=True
        )
        raise HTTPException(
            status_code=503,
            detail="Submission status is uncertain. Please contact support."
        )

    # 5. Save Replicate's prediction ID.
    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        try:
            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE generation_history
                        SET provider_request_id = %s
                        WHERE reservation_id = %s::uuid
                    """, (prediction_id, reservation_id))

                    cur.execute("""
                        UPDATE replicate_audio_video_jobs
                        SET provider_request_id = %s,
                            updated_at = NOW()
                        WHERE reservation_id = %s::uuid
                    """, (prediction_id, reservation_id))
        finally:
            connection.close()

    except Exception as error:
        print(
            "VIDEO TRACKING ERROR:",
            repr(error),
            "PREDICTION:",
            prediction_id,
            flush=True
        )
        raise HTTPException(
            status_code=503,
            detail="Video submitted, but job tracking needs reconciliation."
        )

    return {
        "status": "processing",
        "video_id": prediction_id,
        "reservation_id": reservation_id,
        "credits": new_balance
    }


        



# =====================================
# CHECK VIDEO GENERATION STATUS
# =====================================


@app.get("/video-templates")
def get_video_templates(
    type: str = "1",
    page: int = 1,
    pageSize: int = 20,
    template_mode: str = None
):
    import os
    import json
    import uuid
    import urllib.request
    import urllib.error
    import urllib.parse

    api_key = os.getenv("PIXVERSE_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Video service is not configured."
        )

    if type not in ("1", "2"):
        raise HTTPException(
            status_code=400,
            detail="Invalid template type."
        )

    if page < 1 or pageSize not in (10, 20, 50, 100):
        raise HTTPException(
            status_code=400,
            detail="Invalid page or pageSize."
        )

    params = {
        "type": type,
        "page": page,
        "pageSize": pageSize
    }

    if template_mode:
        params["template_mode"] = template_mode

    query_string = urllib.parse.urlencode(params)

    url = (
        "https://app-api.pixverse.ai"
        "/openapi/v2/video/effects/templates/list?"
        + query_string
    )

    request = urllib.request.Request(
        url,
        headers={
            "API-KEY": api_key,
            "Ai-trace-id": str(uuid.uuid4()),
            "Accept-Language": "en"
        },
        method="GET"
    )

    try:
        with urllib.request.urlopen(
            request,
            timeout=30
        ) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        if result.get("ErrCode") != 0:
            print(
                "PIXVERSE TEMPLATE API ERROR:",
                result.get("ErrCode"),
                result.get("ErrMsg"),
                flush=True
            )

            raise HTTPException(
                status_code=502,
                detail="PixVerse could not retrieve templates."
            )

        data = result.get("Resp") or {}

        return {
            "templates": data.get("effect_items", []),
            "page": page,
            "pageSize": pageSize
        }

    except HTTPException:
        raise

    except urllib.error.HTTPError as error:
        error_body = error.read().decode(
            "utf-8",
            errors="replace"
        )

        print(
            "PIXVERSE TEMPLATE HTTP ERROR:",
            error.code,
            error_body,
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail=f"PixVerse returned HTTP {error.code}."
        )

    except urllib.error.URLError as error:
        print(
            "PIXVERSE CONNECTION ERROR:",
            repr(error.reason),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not connect to PixVerse."
        )

    except Exception as error:
        print(
            "PIXVERSE TEMPLATE ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="PixVerse template request failed."
    )
        


@app.get("/video-templates")
def get_video_templates():

    import os
    import json
    import uuid
    import urllib.request
    import urllib.error

    api_key = os.getenv("PIXVERSE_API_KEY")

    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="Video service is not configured."
        )

    trace_id = str(uuid.uuid4())

    print("PIXVERSE REQUEST TIME:", __import__("datetime").datetime.now().isoformat(), flush=True)
    print("PIXVERSE ENDPOINT:", url, flush=True)
    print("PIXVERSE TRACE ID:", trace_id, flush=True)

    request = urllib.request.Request(
       url,
       headers={
           "API-KEY": api_key,
            "Ai-trace-id": trace_id,
          "Accept-Language": "en"
       },
        method="GET"
  )
    try:
        with urllib.request.urlopen(
            request,
            timeout=30
        ) as response:

            result = json.loads(
                response.read().decode("utf-8")
            )

        if result.get("ErrCode") != 0:
            raise HTTPException(
                status_code=502,
                detail=result.get(
                    "ErrMsg",
                    "Could not retrieve video templates."
                )
            )

        data = result.get("Resp") or {}

        return {
            "templates": data.get("effect_items", [])
        }

    except HTTPException:
        raise

    except urllib.error.HTTPError as error:

        print(
            "PIXVERSE TEMPLATE ERROR:",
            error.code,
            error.read().decode("utf-8", errors="replace"),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not retrieve PixVerse templates."
        )

    except Exception as error:

        print(
            "TEMPLATE ERROR:",
            repr(error),
            flush=True
        )

        error_body = error.read().decode(
       "utf-8",
        errors="replace"
)

        print(
            "PIXVERSE TEMPLATE ERROR:",
             error.code,
             error_body,
             flush=True
)

        raise HTTPException(
             status_code=502,
             detail="PixVerse template request failed."
        )
@app.post("/upload-template-image")
async def upload_template_image(file: UploadFile = File(...)):

    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload an image."
        )

    try:
        result = cloudinary.uploader.upload(
            file.file,
            folder="thomas_ai/template_uploads",
            resource_type="image"
        )

        return {
            "secure_url": result.get("secure_url"),
            "public_id": result.get("public_id")
        }

    except Exception as error:
        print(
            "CLOUDINARY TEMPLATE UPLOAD ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not upload image."
        )

    finally:
        await file.close()


@app.post("/upload-character-image")
async def upload_character_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_authenticated_user)
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid character image."
        )

    try:
        image_data = await file.read()

        if not image_data:
            raise HTTPException(
                status_code=400,
                detail="The image is empty."
            )

        if len(image_data) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Image must be 10 MB or smaller."
            )

        result = cloudinary.uploader.upload(
            image_data,
            folder="thomas_ai/character_replacement/images",
            resource_type="image"
        )

        return {
            "secure_url": result.get("secure_url"),
            "public_id": result.get("public_id")
        }

    except HTTPException:
        raise

    except Exception as error:
        print(
            "CHARACTER IMAGE UPLOAD ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not upload character image."
        )

    finally:
        await file.close()
        

@app.post("/upload-character-video")
async def upload_character_video(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_authenticated_user)
):
    if not file.content_type or not file.content_type.startswith("video/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid video."
        )

    try:
        video_data = await file.read()

        if not video_data:
            raise HTTPException(
                status_code=400,
                detail="The video is empty."
            )

        if len(video_data) > 100 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Video must be 100 MB or smaller."
            )

        result = cloudinary.uploader.upload(
            video_data,
            folder="thomas_ai/character_replacement/videos",
            resource_type="video"
        )

        return {
            "secure_url": result.get("secure_url"),
            "public_id": result.get("public_id"),
            "duration": result.get("duration")
        }

    except HTTPException:
        raise

    except Exception as error:
        print(
            "CHARACTER VIDEO UPLOAD ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not upload character video."
        )

    finally:
        await file.close()
        
        

@app.post("/upload-video-image")
async def upload_video_image(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_authenticated_user)
):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a valid image."
        )

    try:
        image_data = await file.read()

        if not image_data:
            raise HTTPException(
                status_code=400,
                detail="The image is empty."
            )

        if len(image_data) > 10 * 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail="Image must be 10 MB or smaller."
            )

        result = cloudinary.uploader.upload(
            image_data,
            folder="thomas_ai/video_studio/images",
            resource_type="image"
        )

        return {
            "secure_url": result.get("secure_url"),
            "public_id": result.get("public_id")
        }

    except HTTPException:
        raise

    except Exception as error:
        print(
            "VIDEO IMAGE UPLOAD ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=502,
            detail="Could not upload video image."
        )

    finally:
        await file.close()


@app.get("/higgsfield-auth-check")
def higgsfield_auth_check():
    import os
    import requests

    key = os.getenv("HF_API_KEY")

    if not key:
        return {"error": "HF_API_KEY is missing"}

    response = requests.get(
        "https://api.higgsfield.ai/models/higgsfield/genjutsu/restyle/v1.0/presets",
        headers={
            "Authorization": f"Key {key}",
            "Accept": "application/json"
        },
        timeout=30
    )

    return {
        "status_code": response.status_code,
        "authenticated": response.status_code == 200,
        "result": response.text[:1500]
    }


from pydantic import BaseModel, Field
from typing import Literal

class MotionTransferRequest(BaseModel):
    video_url: str
    image_urls: list[str] = Field(min_length=1, max_length=8)
    prompt: str = ""
    resolution: Literal["480p", "720p", "1080p"] = "720p"
    duration_seconds: int = Field(ge=1, le=5)


@app.post("/motion-transfer")
def motion_transfer(data: MotionTransferRequest):
    import os
    import requests

    key = os.getenv("HF_API_KEY")
    if not key:
        raise HTTPException(
           status_code=500,
           detail="HF_API_KEY is missing"
       )

    try:
        response = requests.post(
            "https://api.higgsfield.ai/higgsfield/genjutsu/motion-transfer/v1.0",
            headers={
                "Authorization": f"Key {key}",
                "Content-Type": "application/json"
            },
            json=data.model_dump(),
            timeout=30
        )

        try:
            result = response.json()
        except ValueError:
            result = {"detail": response.text}

        return {
            "status_code": response.status_code,
            "result": result
        }

    except requests.RequestException as e:
        raise HTTPException(
          status_code=502,
          detail=f"Higgsfield connection failed: {str(e)}"
        )
        

@app.get("/motion-transfer-status/{request_id}")
def motion_transfer_status(request_id: str):
    import os
    import requests

    key = os.getenv("HF_API_KEY")

    if not key:
        raise HTTPException(
            status_code=500,
            detail="HF_API_KEY is missing"
        )

    try:
        response = requests.get(
            f"https://api.higgsfield.ai/requests/{request_id}/status",
            headers={"Authorization": f"Key {key}"},
            timeout=30
        )

        if response.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Higgsfield status error: {response.text[:1000]}"
            )

        return response.json()

    except requests.RequestException as e:
        raise HTTPException(
            status_code=502,
            detail=f"Status connection failed: {str(e)}"
        )

    except ValueError:
        raise HTTPException(
            status_code=502,
            detail="Invalid JSON from Higgsfield"
        )


@app.api_route("/", methods=["GET", "HEAD"])
def health_check():
    return {"status": "ok"}

@app.post("/upload-template-video")
async def upload_template_video(file: UploadFile = File(...)):
    import os
    import cloudinary
    import cloudinary.uploader

    if not file.content_type or not file.content_type.startswith("video/"):
        raise HTTPException(
            status_code=400,
            detail="Please upload a video file"
        )

    try:
        cloudinary.config(
            cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
            api_key=os.getenv("CLOUDINARY_API_KEY"),
            api_secret=os.getenv("CLOUDINARY_API_SECRET")
        )

        result = cloudinary.uploader.upload(
            file.file,
            resource_type="video",
            folder="thomas_ai/motion_transfer"
        )

        return {
            "success": True,
            "video_url": result["secure_url"],
            "public_id": result["public_id"],
            "duration": result.get("duration")
        }

    except Exception as e:
        raise HTTPException(
            status_code=500,
            detail=str(e)
        )
    finally:
        await file.close()
        


@app.get("/admin/financial-summary")
def financial_summary(
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        # Verify admin access
        cursor.execute("""
            SELECT is_admin
            FROM app_users
            WHERE user_id = %s;
        """, (current_user["user_id"],))

        admin = cursor.fetchone()

        if not admin or not admin[0]:
            raise HTTPException(
                status_code=403,
                detail="Admin access required."
            )

        cursor.execute("""
            SELECT
                l.currency,
                l.entry_type,
                l.direction,
                COALESCE(SUM(l.amount_minor), 0),
                MAX(r.rate_to_usd),
                MAX(l.unit_scale)
            FROM business_ledger l
            LEFT JOIN currency_rates r
                ON r.currency = l.currency
            GROUP BY
                l.currency,
                l.entry_type,
                l.direction
            ORDER BY l.currency, l.entry_type;
        """)

        rows = cursor.fetchall()

        totals = {}
        revenue_usd = 0.0
        expenses_usd = 0.0
        missing_rates = []

        for currency, entry_type, direction, amount, rate, scale in rows:
            if not rate:
                missing_rates.append(currency)
                continue

            if currency not in totals:
                totals[currency] = {
                    "revenue": 0,
                    "expenses": 0,
                    "refunds": 0
                }

            value = int(amount)

            if entry_type == "customer_payment":
                totals[currency]["revenue"] += value
                revenue_usd += (value / scale) * float(rate)

            elif direction == "expense":
                totals[currency]["expenses"] += value
                expenses_usd += (value / scale) * float(rate)

            elif entry_type == "refund":
                totals[currency]["refunds"] += value

        return {
            "reporting_currency": "USD",
            "currency_totals_minor": totals,
            "revenue_usd": round(revenue_usd, 8),
            "expenses_usd": round(expenses_usd, 8),
            "net_profit_usd": round(
                revenue_usd - expenses_usd, 8
            ),
            "missing_exchange_rates": list(set(missing_rates))
        }

    except HTTPException:
        raise

    except Exception as error:
        print("FINANCIAL SUMMARY ERROR:", repr(error))
        raise HTTPException(
            status_code=500,
            detail="Could not generate financial summary."
        )

    finally:
        if connection:
            connection.close()
            
class ProviderTopupRequest(BaseModel):
    provider: str
    amount_usd: Decimal = Field(gt=0)
    source_reference: str
    description: str | None = None
    
@app.post("/admin/provider-topup")
def admin_provider_topup(
    request: ProviderTopupRequest,
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        # Verify admin access
        cursor.execute("""
            SELECT is_admin
            FROM app_users
            WHERE user_id = %s;
        """, (current_user["user_id"],))

        admin = cursor.fetchone()

        if not admin or not admin[0]:
            raise HTTPException(
                status_code=403,
                detail="Admin access required."
            )

        cursor.close()
        connection.close()
        connection = None

        if not request.source_reference.strip():
            raise HTTPException(
                status_code=400,
                detail="Funding reference is required."
            )

        try:
            recorded = record_provider_topup(
                provider=request.provider,
                amount_usd=request.amount_usd,
                source_reference=request.source_reference.strip(),
                description=request.description
            )

        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail=str(error)
            )

        if not recorded:
            return {
                "status": "duplicate",
                "message": "This provider top-up was already recorded."
            }

        return {
            "status": "success",
            "provider": request.provider,
            "amount_usd": str(request.amount_usd),
            "message": "Provider top-up recorded successfully."
        }

    except HTTPException:
        raise

    except Exception as error:
        print(
            "PROVIDER TOP-UP ENDPOINT ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Could not record provider top-up."
        )

    finally:
        if connection:
            connection.close()

@app.get("/admin/provider-funding-report")
def admin_provider_funding_report(
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(
            os.getenv("DATABASE_URL")
        )
        cursor = connection.cursor()

        cursor.execute("""
            SELECT is_admin
            FROM app_users
            WHERE user_id = %s;
        """, (current_user["user_id"],))

        admin = cursor.fetchone()

        cursor.close()
        connection.close()
        connection = None

        if not admin or not admin[0]:
            raise HTTPException(
                status_code=403,
                detail="Admin access required."
            )

        return get_provider_funding_report()

    except HTTPException:
        raise

    except Exception as error:
        print(
            "PROVIDER FUNDING REPORT ENDPOINT ERROR:",
            repr(error),
            flush=True
        )

        raise HTTPException(
            status_code=500,
            detail="Could not generate provider funding report."
        )

    finally:
        if connection:
            connection.close()

@app.get("/admin/provider-allocations")
def admin_provider_allocations(
    current_user: dict = Depends(get_authenticated_user)
):
    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))
        cursor = connection.cursor()

        cursor.execute("""
            SELECT is_admin
            FROM app_users
            WHERE user_id = %s;
        """, (current_user["user_id"],))

        admin = cursor.fetchone()
        cursor.close()

        if not admin or not admin[0]:
            raise HTTPException(
                status_code=403,
                detail="Admin access required."
            )

        report = get_provider_funding_report()

        return calculate_provider_allocations(report)

    except HTTPException:
        raise

    except Exception as error:
        print("PROVIDER ALLOCATION ERROR:", repr(error), flush=True)
        raise HTTPException(
            status_code=500,
            detail="Could not calculate provider allocations."
        )

    finally:
        if connection:
            connection.close()
            
import replicate_routes




def process_media_finalization_job():
    import os
    import json
    import urllib.request
    import urllib.parse
    import psycopg2

    connection = None

    try:
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    WITH next_job AS (
                        SELECT id
                        FROM media_finalization_jobs
                        WHERE status = 'pending'
                        ORDER BY created_at
                        LIMIT 1
                        FOR UPDATE SKIP LOCKED
                    )
                    UPDATE media_finalization_jobs AS jobs
                    SET status = 'processing',
                        updated_at = CURRENT_TIMESTAMP
                    FROM next_job
                    WHERE jobs.id = next_job.id
                    RETURNING
                        jobs.generation_id,
                        jobs.reservation_id,
                        jobs.media_type
                """)

                job = cur.fetchone()

                if job:
                    print(
                        "MEDIA WORKER CLAIMED JOB:",
                        job[0],
                        "| TYPE:",
                        job[2],
                        flush=True
                    )

        connection.close()
        connection = None

        if not job:
            return

        generation_id, reservation_id, media_type = job

        # Get original generation details.
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        with connection.cursor() as cur:
            cur.execute("""
                SELECT user_id::text, quality, model
                FROM generation_history
                WHERE provider_request_id = %s
                  AND reservation_id = %s::uuid
                LIMIT 1
            """, (generation_id, reservation_id))

            history = cur.fetchone()

        connection.close()
        connection = None

        if not history:
            raise RuntimeError("Generation history not found.")

        user_id, quality, model = history

        # Check Replicate directly.
        api_token = os.getenv("REPLICATE_API_TOKEN")

        if not api_token:
            raise RuntimeError("Replicate API token missing.")

        request = urllib.request.Request(
            "https://api.replicate.com/v1/predictions/"
            + urllib.parse.quote(generation_id, safe=""),
            headers={
                "Authorization": f"Bearer {api_token}"
            },
            method="GET"
        )

        with urllib.request.urlopen(request, timeout=30) as response:
            prediction = json.loads(
                response.read().decode("utf-8")
            )

        provider_status = prediction.get("status")

        # Replicate is still generating.
        if provider_status in ("starting", "processing"):
            connection = psycopg2.connect(os.getenv("DATABASE_URL"))

            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE media_finalization_jobs
                        SET status = 'pending',
                            updated_at = CURRENT_TIMESTAMP
                        WHERE generation_id = %s
                    """, (generation_id,))

            connection.close()
            connection = None
            return

        # Replicate generation failed.
        if provider_status in ("failed", "canceled"):
            connection = psycopg2.connect(os.getenv("DATABASE_URL"))

            with connection:
                with connection.cursor() as cur:
                    cur.execute("""
                        UPDATE generation_history
                        SET status = 'failed'
                        WHERE provider_request_id = %s
                          AND reservation_id = %s::uuid
                    """, (generation_id, reservation_id))

                    cur.execute("""
                        UPDATE media_finalization_jobs
                        SET status = 'failed',
                            last_error = %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE generation_id = %s
                    """, (
                        str(prediction.get("error") or provider_status),
                        generation_id
                    ))

            connection.close()
            connection = None

            refund_credits(
                user_id,
                reservation_id,
                quality,
                generation_type="video"
            )

            release_provider_budget(reservation_id)
            return

        if provider_status != "succeeded":
            raise RuntimeError(
                f"Unexpected Replicate status: {provider_status}"
            )

        # Extract Replicate output URL.
        output = prediction.get("output")

        if isinstance(output, list):
            output_url = output[0] if output else None
        else:
            output_url = output

        if not output_url:
            raise RuntimeError(
                "Replicate returned no video output."
            )

        # Send the Replicate URL directly to Cloudinary.
        # This matches the sound-enabled video pipeline.
        uploaded = cloudinary.uploader.upload(
            output_url,
            resource_type="video",
            folder=VIDEO_CLOUDINARY_FOLDER,
            public_id=reservation_id,
            overwrite=True
        )

        permanent_url = uploaded.get("secure_url")

        if not permanent_url:
            raise RuntimeError(
                "Cloudinary returned no permanent video URL."
            )

        print(
            "VIDEO CLOUDINARY UPLOAD SUCCESS:",
            generation_id,
            flush=True
        )

        # Save permanent URL before marking the job completed.
        connection = psycopg2.connect(os.getenv("DATABASE_URL"))

        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    UPDATE generation_history
                    SET result_url = %s,
                        media_type = %s,
                        status = 'success'
                    WHERE provider_request_id = %s
                      AND reservation_id = %s::uuid
                """, (
                    permanent_url,
                    media_type,
                    generation_id,
                    reservation_id
                ))

                if cur.rowcount != 1:
                    raise RuntimeError(
                        "Could not save permanent generation result."
                    )

                cur.execute("""
                    UPDATE media_finalization_jobs
                    SET status = 'completed',
                        last_error = NULL,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE generation_id = %s
                """, (generation_id,))

        connection.close()
        connection = None

        # Settle provider accounting.
        accounting_ok = record_generation(
            user_id=user_id,
            quality=quality,
            provider="replicate",
            reservation_id=reservation_id,
            model=model,
            provider_cost_usd=REPLICATE_VIDEO_ACTUAL_COST_USD
        )

        if not accounting_ok:
            print(
                "VIDEO ACCOUNTING PENDING:",
                generation_id,
                flush=True
            )

        print(
            "VIDEO PERMANENT DELIVERY COMPLETE:",
            generation_id,
            flush=True
        )

    except Exception as error:
        print(
            "MEDIA FINALIZATION ERROR:",
            repr(error),
            flush=True
        )

        try:
            if connection:
                connection.close()
                connection = None

            if 'generation_id' in locals():
                connection = psycopg2.connect(
                    os.getenv("DATABASE_URL")
                )

                with connection:
                    with connection.cursor() as cur:
                        cur.execute("""
                            UPDATE media_finalization_jobs
                            SET attempts = attempts + 1,
                                status = CASE
                                    WHEN attempts + 1 >= max_attempts
                                    THEN 'failed'
                                    ELSE 'pending'
                                END,
                                last_error = %s,
                                updated_at = CURRENT_TIMESTAMP
                            WHERE generation_id = %s
                              AND status = 'processing'
                            RETURNING status
                        """, (
                            str(error)[:2000],
                            generation_id
                        ))

                        failed_job = cur.fetchone()

                connection.close()
                connection = None

                if failed_job and failed_job[0] == "failed":
                    refund_credits(
                        user_id,
                        reservation_id,
                        quality,
                        generation_type="video"
                    )

                    if (
                        'provider_status' in locals()
                        and provider_status == "succeeded"
                    ):
                        record_generation(
                            user_id=user_id,
                            quality=quality,
                            provider="replicate",
                            reservation_id=reservation_id,
                            model=model,
                            provider_cost_usd=REPLICATE_VIDEO_ACTUAL_COST_USD
                        )
                    else:
                        release_provider_budget(reservation_id)

        except Exception as retry_error:
            print(
                "MEDIA RETRY SAVE ERROR:",
                repr(retry_error),
                flush=True
            )

        finally:
            if connection:
                connection.close()




def media_finalization_worker():
    import time

    print("MEDIA FINALIZATION WORKER STARTED", flush=True)

    while True:
        try:
            process_media_finalization_job()

        except Exception as error:
            print(
                "MEDIA WORKER LOOP ERROR:",
                repr(error),
                flush=True
            )

        time.sleep(2)


@app.on_event("startup")
def start_media_finalization_worker():
    import threading
    import os
    import psycopg2

    # Recover jobs interrupted by a backend restart.
    connection = psycopg2.connect(os.getenv("DATABASE_URL"))

    try:
        with connection:
            with connection.cursor() as cur:
                cur.execute("""
                    UPDATE media_finalization_jobs
                    SET status = 'pending',
                        updated_at = CURRENT_TIMESTAMP
                    WHERE status = 'processing'
                """)
    finally:
        connection.close()

    worker = threading.Thread(
        target=media_finalization_worker,
        daemon=True,
        name="ThomasAIMediaFinalizer"
    )

    worker.start()

    print(
        "MEDIA FINALIZATION BACKGROUND WORKER INITIALIZED",
        flush=True
    )
    


    
