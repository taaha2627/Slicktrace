import asyncio
import os
import re
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4

import boto3
import httpx
from botocore.config import Config


BACKEND_DIR = Path(__file__).resolve().parent
DOWNLOAD_DIR = BACKEND_DIR / "satellite_data"
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


async def download_sar_asset(asset_url, scene_id, polarization, on_progress=None):
    polarization = polarization.lower()
    if polarization not in {"vv", "vh"}:
        raise ValueError("Polarization must be 'vv' or 'vh'.")
    if not isinstance(scene_id, str) or not scene_id.strip():
        raise ValueError("A scene ID is required.")

    safe_scene_id = re.sub(r"[^A-Za-z0-9._-]+", "_", scene_id).strip("._")
    if not safe_scene_id:
        raise ValueError("Scene ID does not contain a valid filename.")

    file_path = DOWNLOAD_DIR / f"{safe_scene_id}_{polarization}.tif"
    if file_path.is_file() and file_path.stat().st_size > 0:
        return str(file_path)
    temporary_path = DOWNLOAD_DIR / f".{safe_scene_id}_{polarization}_{uuid4().hex}.download"
    parsed_url = urlparse(asset_url)

    try:
        if parsed_url.scheme == "s3":
            access_key = os.getenv("COPERNICUS_ACCESS_KEY")
            secret_key = os.getenv("COPERNICUS_SECRET_KEY")
            if not access_key or not secret_key:
                raise RuntimeError("Copernicus S3 credentials are not configured.")
            if not parsed_url.netloc or not parsed_url.path.lstrip("/"):
                raise ValueError("Copernicus S3 asset URL is malformed.")
            client = boto3.client(
                "s3",
                endpoint_url=os.getenv("COPERNICUS_S3_ENDPOINT"),
                aws_access_key_id=access_key,
                aws_secret_access_key=secret_key,
                region_name="default",
                config=Config(retries={"max_attempts": 5, "mode": "standard"}),
            )
            total_bytes = client.head_object(
                Bucket=parsed_url.netloc,
                Key=parsed_url.path.lstrip("/"),
            ).get("ContentLength")

            def s3_progress(downloaded):
                if on_progress and total_bytes:
                    on_progress(min(99, int(downloaded * 100 / total_bytes)))

            await asyncio.to_thread(
                client.download_file,
                parsed_url.netloc,
                parsed_url.path.lstrip("/"),
                str(temporary_path),
                Callback=s3_progress,
            )
        elif parsed_url.scheme in {"http", "https"}:
            last_error = None
            for attempt in range(3):
                downloaded = 0
                try:
                    async with httpx.AsyncClient(timeout=300.0, follow_redirects=True) as client:
                        async with client.stream("GET", asset_url) as response:
                            if response.status_code < 500 and response.status_code != 429:
                                response.raise_for_status()
                            response.raise_for_status()
                            total_bytes = int(response.headers.get("content-length", 0)) or None
                            with temporary_path.open("wb") as output_file:
                                async for chunk in response.aiter_bytes():
                                    output_file.write(chunk)
                                    downloaded += len(chunk)
                                    if on_progress and total_bytes:
                                        on_progress(min(99, int(downloaded * 100 / total_bytes)))
                    break
                except (httpx.HTTPError, OSError) as error:
                    last_error = error
                    temporary_path.unlink(missing_ok=True)
                    if attempt == 2:
                        raise
                    await asyncio.sleep(2 ** attempt)
            if last_error and not temporary_path.is_file():
                raise last_error
        else:
            raise ValueError("Asset URL must use HTTPS or the Copernicus S3 protocol.")

        os.replace(temporary_path, file_path)
        if on_progress:
            on_progress(100)
        return str(file_path)
    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise
