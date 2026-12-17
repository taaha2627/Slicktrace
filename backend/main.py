
import json
import asyncio
import re
from pathlib import Path
import subprocess
import sys
import uuid
from datetime import datetime, timezone
from threading import Lock
from typing import Literal

from fastapi import BackgroundTasks, FastAPI, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import SessionLocal, engine, get_db
from satellite_service import (
    get_sentinel1_collections,
    get_sentinel1_scene,
    search_sentinel1_scenes
)
from satellite_downloader import download_sar_asset
from contextlib import asynccontextmanager
from ais_ingestion import run_ais_ingestion, AIS_STATE


@asynccontextmanager
async def lifespan(app: FastAPI):
    ais_task = asyncio.create_task(run_ais_ingestion())

    yield

    ais_task.cancel()

    try:
        await ais_task
    except asyncio.CancelledError:
        pass


app = FastAPI(
    title="Slicktrace API",
    description="AI-Powered Marine Oil Spill Detection and Vessel Attribution System",
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/api/ais/status")
def get_ais_status():
    return AIS_STATE

BACKEND_DIR = Path(__file__).resolve().parent
DETECTION_DIR = BACKEND_DIR / "detection_results"
DETECTION_STATE = {"status": "idle", "run_id": None, "started_at": None, "completed_at": None, "error": None}
DETECTION_LOCK = Lock()
INGESTION_STATE = {}
INGESTION_LOCK = Lock()


class CandidateValidation(BaseModel):
    status: Literal["Unreviewed", "PotentialAnomaly", "Rejected", "ConfirmedIncident"]
    note: str | None = Field(default=None, max_length=1000)


# Allow communication with React + Vite frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173"
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Home endpoint
@app.get("/")
def home():
    return {
        "message": "Welcome to Slicktrace API",
        "status": "Backend is running successfully"
    }


# Health check
@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "project": "Slicktrace"
    }


# Database connection check
@app.get("/db-check")
def database_check():
    try:
        with engine.connect() as connection:
            result = connection.execute(
                text("SELECT current_database()")
            )
            database_name = result.scalar()

        return {
            "status": "connected",
            "database": database_name,
            "message": "Slicktrace database connection successful"
        }

    except Exception as e:
        raise HTTPException(status_code=503, detail="Database connection check failed.") from e


# Get vessels with their latest AIS positions
@app.get("/api/vessels")
def get_vessels(db: Session = Depends(get_db)):
    query = text("""
        SELECT
            v.id,
            v.mmsi,
            v.vessel_name,
            v.imo_number,
            v.vessel_type,
            v.flag_country,
            a.latitude,
            a.longitude,
            a.speed_knots,
            a.heading,
            a.recorded_at
        FROM vessels v
        LEFT JOIN LATERAL (
            SELECT
                latitude,
                longitude,
                speed_knots,
                heading,
                recorded_at
            FROM ais_records
            WHERE vessel_id = v.id
            ORDER BY recorded_at DESC, id DESC
            LIMIT 1
        ) a ON TRUE
        ORDER BY v.id;
    """)

    result = db.execute(query)

    return [
        dict(row)
        for row in result.mappings().all()
    ]


@app.get("/api/oil-spills")
def get_oil_spills(db: Session = Depends(get_db)):
    result = db.execute(text("""
        SELECT id, incident_code, detection_time, latitude, longitude,
               area_km2, confidence_score, status
        FROM oil_spills
        ORDER BY detection_time DESC, id DESC
    """))
    return [dict(row) for row in result.mappings().all()]


@app.get("/api/satellite/scenes")
def get_satellite_scenes(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    start: datetime | None = None,
    end: datetime | None = None,
    db: Session = Depends(get_db),
):
    if start and end and start > end:
        raise HTTPException(status_code=422, detail="Start date must not be after end date.")
    filters = []
    params = {"limit": limit, "offset": offset}
    if start:
        filters.append("acquisition_time >= :start")
        params["start"] = start
    if end:
        filters.append("acquisition_time <= :end")
        params["end"] = end
    where = "WHERE " + " AND ".join(filters) if filters else ""
    count = db.execute(text(f"SELECT count(*) FROM satellite_scenes {where}"), params).scalar_one()
    result = db.execute(text(f"""
        SELECT id, provider, satellite_name, scene_id, acquisition_time,
               ingestion_time, product_type, processing_status, download_status,
               download_progress, asset_metadata, created_at
        FROM satellite_scenes {where}
        ORDER BY acquisition_time DESC NULLS LAST, id DESC
        LIMIT :limit OFFSET :offset
    """), params)
    scenes = [dict(row) for row in result.mappings().all()]
    return {"count": count, "limit": limit, "offset": offset, "scenes": scenes}


@app.get("/api/satellite/scenes/{scene_id}")
async def get_satellite_scene_detail(scene_id: str, db: Session = Depends(get_db)):
    try:
        item = await get_sentinel1_scene(scene_id)
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Copernicus scene lookup failed: {error}") from error
    stored = db.execute(text("""
        SELECT download_status, download_progress, processing_status
        FROM satellite_scenes WHERE scene_id=:scene_id
    """), {"scene_id": scene_id}).mappings().first()
    properties = item.get("properties", {})
    assets = item.get("assets", {})
    return {
        "scene_id": item.get("id"),
        "satellite": properties.get("platform"),
        "acquisition_time": properties.get("datetime"),
        "product_type": properties.get("productType") or item.get("collection"),
        "geometry": item.get("geometry"),
        "stored_status": dict(stored) if stored else None,
        "assets": {
            name: {"href": asset.get("href"), "type": asset.get("type"), "title": asset.get("title")}
            for name, asset in assets.items()
        },
        "polarizations": [name.upper() for name in ("vv", "vh") if assets.get(name, {}).get("href")],
    }


@app.get("/api/satellite/scenes/{scene_id}/download")
async def download_satellite_scene(
    scene_id: str,
    polarization: Literal["vv", "vh"] = "vv",
):
    try:
        scene = await get_sentinel1_scene(scene_id)
        asset_url = scene.get("assets", {}).get(polarization, {}).get("href")
        if not asset_url:
            raise HTTPException(
                status_code=404,
                detail=f"The selected scene has no {polarization.upper()} asset.",
            )
        file_path = await download_sar_asset(asset_url, scene_id, polarization)
    except HTTPException:
        raise
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Copernicus scene download failed: {error}") from error

    return FileResponse(
        file_path,
        media_type="image/tiff",
        filename=Path(file_path).name,
    )


async def run_scene_ingestion(scene_id: str, polarization: str, job_id: str):
    db = SessionLocal()
    asset_url = None

    try:
        item = await get_sentinel1_scene(scene_id)
        asset = item.get("assets", {}).get(polarization, {})
        asset_url = asset.get("href")

        if not asset_url:
            raise ValueError(f"The scene has no {polarization.upper()} asset.")

        properties = item.get("properties", {})

        db.execute(text("""
            INSERT INTO satellite_scenes (
                provider, satellite_name, scene_id, acquisition_time,
                product_type, processing_status, geometry, asset_metadata
            ) VALUES (
                'Copernicus', :satellite, :scene_id, :acquisition_time,
                :product_type, 'Downloading',
                CASE
    WHEN CAST(:geometry AS TEXT) IS NULL THEN NULL
    ELSE ST_SetSRID(
        ST_GeomFromGeoJSON(CAST(:geometry AS TEXT)),
        4326
    )
END,
                CAST(:asset_metadata AS JSONB)
            )
            ON CONFLICT (scene_id) DO UPDATE SET
                processing_status = 'Downloading',
                asset_metadata = EXCLUDED.asset_metadata,
                geometry = COALESCE(EXCLUDED.geometry, satellite_scenes.geometry),
                updated_at = now()
        """), {
            "satellite": properties.get("platform"),
            "scene_id": scene_id,
            "acquisition_time": properties.get("datetime"),
            "product_type": properties.get("productType") or item.get("collection"),
            "geometry": json.dumps(item.get("geometry")) if item.get("geometry") else None,
            "asset_metadata": json.dumps(item.get("assets", {})),
        })

        db.execute(text("""
            INSERT INTO satellite_assets (
                scene_id, polarization, asset_url, download_status,
                download_progress, download_job_id, download_started_at,
                download_completed_at, download_error, updated_at
            ) VALUES (
                :scene_id, :polarization, :asset_url, 'Downloading',
                0, :job_id, now(), NULL, NULL, now()
            )
            ON CONFLICT (scene_id, polarization) DO UPDATE SET
                asset_url = EXCLUDED.asset_url,
                download_status = 'Downloading',
                download_progress = 0,
                download_job_id = EXCLUDED.download_job_id,
                download_path = NULL,
                download_error = NULL,
                download_started_at = now(),
                download_completed_at = NULL,
                updated_at = now()
        """), {
            "scene_id": scene_id,
            "polarization": polarization,
            "asset_url": asset_url,
            "job_id": job_id,
        })

        db.execute(text("""
            UPDATE satellite_scenes
            SET download_status = 'Downloading',
                download_progress = 0,
                download_job_id = :job_id,
                download_started_at = now(),
                download_completed_at = NULL,
                download_error = NULL,
                updated_at = now()
            WHERE scene_id = :scene_id
        """), {"job_id": job_id, "scene_id": scene_id})

        db.commit()

        with INGESTION_LOCK:
            INGESTION_STATE[job_id].update(status="Downloading", progress=0)

        def set_progress(progress):
            with INGESTION_LOCK:
                job = INGESTION_STATE.get(job_id)
                if job:
                    job["progress"] = progress

            if progress == 100 or progress % 5 == 0:
                progress_db = SessionLocal()
                try:
                    progress_db.execute(text("""
                        UPDATE satellite_assets
                        SET download_progress = :progress,
                            updated_at = now()
                        WHERE scene_id = :scene_id
                          AND polarization = :polarization
                          AND download_job_id = :job_id
                    """), {
                        "progress": progress,
                        "scene_id": scene_id,
                        "polarization": polarization,
                        "job_id": job_id,
                    })

                    progress_db.execute(text("""
                        UPDATE satellite_scenes
                        SET download_progress = :progress,
                            updated_at = now()
                        WHERE scene_id = :scene_id
                          AND download_job_id = :job_id
                    """), {
                        "progress": progress,
                        "scene_id": scene_id,
                        "job_id": job_id,
                    })

                    progress_db.commit()
                except Exception:
                    progress_db.rollback()
                finally:
                    progress_db.close()

        local_path = await download_sar_asset(
            asset_url,
            scene_id,
            polarization,
            on_progress=set_progress,
        )

        import rasterio

        with rasterio.open(local_path) as raster:
            if raster.count < 1 or raster.width < 1 or raster.height < 1:
                raise ValueError("Downloaded asset is not a readable raster.")

            if raster.width * raster.height > 2_000_000_000:
                raise ValueError("Raster dimensions exceed the supported processing limit.")

            raster_metadata = {
                "width": raster.width,
                "height": raster.height,
                "bands": raster.count,
                "crs": str(raster.crs) if raster.crs else None,
                "gcps": len(raster.gcps[0]),
                "size_bytes": Path(local_path).stat().st_size,
                "polarization": polarization,
            }

        db.execute(text("""
            UPDATE satellite_assets
            SET download_status = 'Downloaded',
                download_progress = 100,
                download_path = :path,
                download_completed_at = now(),
                download_error = NULL,
                asset_metadata = asset_metadata || CAST(:metadata AS JSONB),
                updated_at = now()
            WHERE scene_id = :scene_id
              AND polarization = :polarization
              AND download_job_id = :job_id
        """), {
            "path": local_path,
            "metadata": json.dumps(raster_metadata),
            "scene_id": scene_id,
            "polarization": polarization,
            "job_id": job_id,
        })

        db.execute(text("""
            UPDATE satellite_scenes
            SET download_status = 'Downloaded',
                processing_status = 'Downloaded',
                download_progress = 100,
                download_path = :path,
                download_completed_at = now(),
                download_error = NULL,
                asset_metadata = asset_metadata || CAST(:metadata AS JSONB),
                updated_at = now()
            WHERE scene_id = :scene_id
        """), {
            "path": local_path,
            "metadata": json.dumps(raster_metadata),
            "scene_id": scene_id,
        })

        db.commit()

        with INGESTION_LOCK:
            INGESTION_STATE[job_id].update(
                status="Downloaded",
                progress=100,
                completed_at=datetime.now(timezone.utc).isoformat(),
                file_name=Path(local_path).name,
                error=None,
            )

    except Exception as error:
        db.rollback()
        details = str(error)[:2000]

        try:
            db.execute(text("""
                UPDATE satellite_assets
                SET download_status = 'Failed',
                    download_error = :error,
                    download_completed_at = now(),
                    updated_at = now()
                WHERE scene_id = :scene_id
                  AND polarization = :polarization
                  AND download_job_id = :job_id
            """), {
                "error": details,
                "scene_id": scene_id,
                "polarization": polarization,
                "job_id": job_id,
            })

            db.execute(text("""
                UPDATE satellite_scenes
                SET download_status = 'Failed',
                    processing_status = 'Failed',
                    download_error = :error,
                    download_completed_at = now(),
                    updated_at = now()
                WHERE scene_id = :scene_id
            """), {
                "error": details,
                "scene_id": scene_id,
            })

            db.commit()

        except Exception:
            db.rollback()

        with INGESTION_LOCK:
            job = INGESTION_STATE.get(job_id)
            if job:
                job.update(
                    status="Failed",
                    error=details,
                    completed_at=datetime.now(timezone.utc).isoformat(),
                )

    finally:
        db.close()


@app.post("/api/satellite/scenes/{scene_id}/ingestion", status_code=202)
def start_scene_ingestion(
    scene_id: str,
    background_tasks: BackgroundTasks,
    polarization: Literal["vv", "vh"] = "vv",
    db: Session = Depends(get_db),
):
    existing = db.execute(text("""
        SELECT download_status, download_progress, download_job_id,
               download_path, download_error
        FROM satellite_assets
        WHERE scene_id = :scene_id AND polarization = :polarization
    """), {
        "scene_id": scene_id,
        "polarization": polarization,
    }).mappings().first()

    if (
        existing
        and existing["download_status"] == "Downloaded"
        and existing["download_path"]
        and Path(existing["download_path"]).is_file()
    ):
        return {
            "status": "Downloaded",
            "scene_id": scene_id,
            "polarization": polarization,
            "file_name": Path(existing["download_path"]).name,
            "progress": 100,
        }

    if existing and existing["download_status"] == "Downloading":
        with INGESTION_LOCK:
            active_job = INGESTION_STATE.get(existing["download_job_id"])
            if active_job and active_job.get("polarization") == polarization:
                return dict(active_job)

    with INGESTION_LOCK:
        active_job = next(
            (
                job for job in INGESTION_STATE.values()
                if job.get("scene_id") == scene_id
                and job.get("polarization") == polarization
                and job.get("status") in {"Queued", "Downloading"}
            ),
            None,
        )

        if active_job:
            return dict(active_job)

    job_id = str(uuid.uuid4())

    with INGESTION_LOCK:
        INGESTION_STATE[job_id] = {
            "job_id": job_id,
            "scene_id": scene_id,
            "polarization": polarization,
            "status": "Queued",
            "progress": 0,
            "started_at": datetime.now(timezone.utc).isoformat(),
            "completed_at": None,
            "file_name": None,
            "error": None,
        }

    background_tasks.add_task(
        run_scene_ingestion,
        scene_id,
        polarization,
        job_id,
    )

    return {
        "status": "Queued",
        "scene_id": scene_id,
        "polarization": polarization,
        "job_id": job_id,
        "progress": 0,
    }


@app.get("/api/satellite/scenes/{scene_id}/ingestion")
def get_scene_ingestion_status(
    scene_id: str,
    polarization: Literal["vv", "vh"] = "vv",
    db: Session = Depends(get_db),
):
    row = db.execute(text("""
        SELECT
            scene_id,
            polarization,
            download_status AS status,
            download_progress AS progress,
            download_job_id AS job_id,
            download_started_at AS started_at,
            download_completed_at AS completed_at,
            download_path,
            download_error AS error
        FROM satellite_assets
        WHERE scene_id = :scene_id
          AND polarization = :polarization
    """), {
        "scene_id": scene_id,
        "polarization": polarization,
    }).mappings().first()

    if not row:
        with INGESTION_LOCK:
            job = next(
                (
                    item for item in INGESTION_STATE.values()
                    if item.get("scene_id") == scene_id
                    and item.get("polarization") == polarization
                ),
                None,
            )

            if job:
                return dict(job)

        raise HTTPException(
            status_code=404,
            detail=f"No {polarization.upper()} ingestion record found for this scene.",
        )

    result = dict(row)

    if result.get("job_id"):
        with INGESTION_LOCK:
            current_job = INGESTION_STATE.get(result["job_id"])

            if current_job:
                result["progress"] = current_job.get(
                    "progress", result["progress"]
                )
                result["status"] = current_job.get(
                    "status", result["status"]
                )
                result["error"] = current_job.get("error") or result["error"]

    if result.get("download_path"):
        result["file_name"] = Path(result.pop("download_path")).name
    else:
        result.pop("download_path", None)

    return result
    row = db.execute(text("""
        SELECT scene_id, download_status AS status, download_progress AS progress,
               download_job_id AS job_id, download_started_at AS started_at,
               download_completed_at AS completed_at, download_path, download_error AS error
        FROM satellite_scenes WHERE scene_id=:scene_id
    """), {"scene_id": scene_id}).mappings().first()
    if not row:
        with INGESTION_LOCK:
            job = next((item for item in INGESTION_STATE.values() if item.get("scene_id") == scene_id), None)
            if job:
                return dict(job)
        raise HTTPException(status_code=404, detail="Scene has not been ingested.")
    result = dict(row)
    if result.get("job_id"):
        with INGESTION_LOCK:
            current_job = INGESTION_STATE.get(result["job_id"])
            if current_job:
                result["progress"] = current_job.get("progress", result["progress"])
                result["status"] = current_job.get("status", result["status"])
                result["error"] = current_job.get("error") or result["error"]
    if result.get("download_path"):
        result["file_name"] = Path(result.pop("download_path")).name
    else:
        result.pop("download_path", None)
    return result


# Get Sentinel-1 GRD collection information
@app.get("/api/satellite/collections")
async def sentinel1_collections():
    try:
        collections = await get_sentinel1_collections()

        return {
            "status": "success",
            "count": len(collections),
            "collections": collections
        }

    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Copernicus STAC collections request failed: {error}") from error


# Search Sentinel-1 satellite scenes
@app.get("/api/satellite/search")
async def search_satellite_scenes(
    west: float = Query(80, ge=-180, le=180),
    south: float = Query(10, ge=-90, le=90),
    east: float = Query(90, ge=-180, le=180),
    north: float = Query(22, ge=-90, le=90),
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(10, ge=1, le=100),
):
    if west >= east or south >= north:
        raise HTTPException(status_code=422, detail="Invalid bounding box.")
    try:
        scenes = await search_sentinel1_scenes(
            bbox=(west, south, east, north),
            start=start,
            end=end,
            limit=limit,
        )

        return {
            "status": "success",
            "count": len(scenes),
            "scenes": scenes
        }

    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except Exception as error:
        raise HTTPException(status_code=502, detail=f"Copernicus STAC search failed: {error}") from error

@app.post("/api/satellite/sync")
async def sync_satellite_scenes(
    west: float = Query(80, ge=-180, le=180),
    south: float = Query(10, ge=-90, le=90),
    east: float = Query(90, ge=-180, le=180),
    north: float = Query(22, ge=-90, le=90),
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(10, ge=1, le=500),
    db: Session = Depends(get_db),
):
    if west >= east or south >= north:
        raise HTTPException(status_code=422, detail="Invalid bounding box.")
    try:
        scenes = await search_sentinel1_scenes(
            bbox=(west, south, east, north), start=start, end=end, limit=limit,
        )

        inserted = 0

        for scene in scenes:
            query = text("""
                INSERT INTO satellite_scenes (
                    provider,
                    satellite_name,
                    scene_id,
                    acquisition_time,
                    product_type,
                    processing_status,
                    geometry,
                    asset_metadata
                )
                VALUES (
                    :provider,
                    :satellite_name,
                    :scene_id,
                    :acquisition_time,
                    :product_type,
                    'Discovered',
                    CASE WHEN :geometry IS NULL THEN NULL
                         ELSE ST_SetSRID(ST_GeomFromGeoJSON(:geometry), 4326) END,
                    CAST(:asset_metadata AS JSONB)
                )
                ON CONFLICT (scene_id) DO UPDATE SET
                    acquisition_time = COALESCE(EXCLUDED.acquisition_time, satellite_scenes.acquisition_time),
                    satellite_name = COALESCE(EXCLUDED.satellite_name, satellite_scenes.satellite_name),
                    product_type = COALESCE(EXCLUDED.product_type, satellite_scenes.product_type),
                    geometry = COALESCE(EXCLUDED.geometry, satellite_scenes.geometry),
                    asset_metadata = EXCLUDED.asset_metadata,
                    updated_at = now()
            """)

            result = db.execute(
                query,
                {
                    "provider": "Copernicus",
                    "satellite_name": scene.get("platform"),
                    "scene_id": scene.get("scene_id"),
                    "acquisition_time": scene.get("acquisition_time"),
                    "product_type": scene.get("product_type") or scene.get("collection"),
                    "geometry": json.dumps(scene.get("geometry")) if scene.get("geometry") else None,
                    "asset_metadata": json.dumps(scene.get("assets", {})),
                }
            )

            inserted += result.rowcount

        db.commit()

        return {
            "status": "success",
            "scenes_discovered": len(scenes),
            "scenes_inserted": inserted,
            "duplicates_skipped": len(scenes) - inserted
        }

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Satellite scene sync failed: {e}") from e
@app.get("/api/satellite/asset-check")
async def satellite_asset_check():
    try:
        scenes = await search_sentinel1_scenes()

        if not scenes:
            return {"status": "error", "message": "No scenes found"}

        return {
            "scene_id": scenes[0]["scene_id"],
            "vv_asset": scenes[0]["assets"].get("vv", {}).get("href"),
            "vh_asset": scenes[0]["assets"].get("vh", {}).get("href")
        }

    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Copernicus STAC search failed: {e}") from e


@app.get("/api/detections")
@app.get("/api/detections/candidates")
def get_detections(
    run_id: str | None = None,
    scene_id: str | None = None,
    min_score: float | None = Query(None, ge=0, le=100),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """List persisted candidate polygons for a run, falling back to the local report."""
    selected_run = run_id or db.execute(text("""
        SELECT id FROM detection_runs
        WHERE status='Completed'
AND (CAST(:scene_id AS TEXT) IS NULL OR scene_id=CAST(:scene_id AS TEXT))
        ORDER BY started_at DESC LIMIT 1
    """), {"scene_id": scene_id}).scalar()

    if selected_run:
        filters = ["run_id=:run_id"]
        params = {"run_id": selected_run, "limit": limit, "offset": offset}
        if min_score is not None:
            filters.append("experimental_score >= :min_score")
            params["min_score"] = min_score
        where = " AND ".join(filters)
        count = db.execute(text(f"SELECT count(*) FROM detection_candidates WHERE {where}"), params).scalar_one()
        rows = db.execute(text(f"""
            SELECT id, scene_id, source_path, candidate_rank, experimental_score,
                   area_pixels, area_km2, ST_AsGeoJSON(centroid) AS centroid,
                   ST_AsGeoJSON(boundary) AS geometry, metadata,
                   validation_status, processed_at
            FROM detection_candidates WHERE {where}
            ORDER BY candidate_rank LIMIT :limit OFFSET :offset
        """), params).mappings().all()
        candidates = []
        for row in rows:
            candidate = dict(row)
            candidate["geometry"] = json.loads(candidate["geometry"]) if candidate["geometry"] else None
            candidate["centroid"] = json.loads(candidate["centroid"]) if candidate["centroid"] else None
            metadata = candidate.pop("metadata") or {}
            if isinstance(metadata, str):
                metadata = json.loads(metadata)
            candidate.update(metadata)
            candidates.append(candidate)
        return {"status": "available", "run_id": selected_run, "count": count, "limit": limit, "offset": offset, "candidates": candidates}

    report_path = DETECTION_DIR / "candidate_report.json"
    if not report_path.is_file():
        return {"status": "unavailable", "count": 0, "candidates": []}
    try:
        with report_path.open(encoding="utf-8") as report_file:
            all_candidates = json.load(report_file)
    except (OSError, json.JSONDecodeError) as error:
        raise HTTPException(status_code=500, detail="Detection report could not be read.") from error
    if not isinstance(all_candidates, list):
        raise HTTPException(status_code=500, detail="Detection report has an invalid format.")
    if min_score is not None:
        all_candidates = [item for item in all_candidates if item.get("ranking_score", 0) >= min_score]
    return {
        "status": "available",
        "count": len(all_candidates),
        "updated_at": datetime.fromtimestamp(report_path.stat().st_mtime, timezone.utc),
        "candidates": all_candidates[offset:offset + limit],
        "limit": limit,
        "offset": offset,
    }


@app.get("/api/detections/geojson")
def get_detection_geojson(
    run_id: str | None = None,
    scene_id: str | None = None,
    min_score: float | None = Query(None, ge=0, le=100),
    db: Session = Depends(get_db),
):
    result = get_detections(run_id, scene_id, min_score, 1000, 0, db)
    features = []
    for candidate in result["candidates"]:
        geometry = candidate.get("geometry")
        if not geometry:
            continue
        properties = {key: value for key, value in candidate.items() if key != "geometry"}
        features.append({"type": "Feature", "id": candidate.get("id", candidate.get("candidate_rank")), "geometry": geometry, "properties": properties})
    return {"type": "FeatureCollection", "features": features}


@app.get("/api/detections/status")
def get_detection_status(db: Session = Depends(get_db)):
    with DETECTION_LOCK:
        current = dict(DETECTION_STATE)
    if current["status"] != "idle":
        return current
    latest = db.execute(text("""
        SELECT id AS run_id, status, started_at, completed_at, error,
               candidate_count, scene_id
        FROM detection_runs ORDER BY started_at DESC LIMIT 1
    """)).mappings().first()
    return dict(latest) if latest else current


def run_detection_task(run_id: str, scene_id: str | None, input_path: str, output_dir: str):
    db = SessionLocal()
    try:
        completed = subprocess.run(
            [
                sys.executable,
                str(BACKEND_DIR / "oil_slick_detector.py"),
                "--input", input_path,
                "--output", output_dir,
            ],
            cwd=BACKEND_DIR,
            capture_output=True,
            text=True,
            check=True,
        )
        report_path = Path(output_dir) / "candidate_report.json"
        with report_path.open(encoding="utf-8") as report_file:
            candidates = json.load(report_file)
        if not isinstance(candidates, list):
            raise ValueError("Detector output is not a candidate list.")

        for rank, candidate in enumerate(candidates, start=1):
            geometry = candidate.get("geometry")
            if not geometry or geometry.get("type") != "Polygon":
                continue
            metadata = {key: value for key, value in candidate.items() if key != "geometry"}
            db.execute(text("""
                INSERT INTO detection_candidates (
                    run_id, scene_id, source_path, candidate_rank,
                    experimental_score, area_pixels, area_km2, centroid,
                    boundary, metadata, processed_at
                ) VALUES (
                    :run_id, :scene_id, :source_path, :candidate_rank,
                    :score, :area_pixels,
                    ST_Area(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geometry),4326))::geography) / 1000000.0,
                    ST_Centroid(ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geometry),4326))),
                    ST_MakeValid(ST_SetSRID(ST_GeomFromGeoJSON(:geometry),4326)),
                    CAST(:metadata AS JSONB), now()
                )
                ON CONFLICT (scene_id, candidate_rank, source_path) DO UPDATE SET
                    run_id=EXCLUDED.run_id,
                    experimental_score=EXCLUDED.experimental_score,
                    area_pixels=EXCLUDED.area_pixels,
                    area_km2=EXCLUDED.area_km2,
                    centroid=EXCLUDED.centroid,
                    boundary=EXCLUDED.boundary,
                    metadata=EXCLUDED.metadata,
                    validation_status='Unreviewed',
                    processed_at=now()
            """), {
                "run_id": run_id,
                "scene_id": scene_id,
                "source_path": input_path,
                "candidate_rank": rank,
                "score": candidate["ranking_score"],
                "area_pixels": candidate.get("area_pixels"),
                "geometry": json.dumps(geometry),
                "metadata": json.dumps(metadata),
            })
        db.execute(text("""
            UPDATE detection_runs
            SET status='Completed', candidate_count=:count, completed_at=now(), error=NULL
            WHERE id=:run_id
        """), {"count": len(candidates), "run_id": run_id})
        if scene_id:
            db.execute(text("""
                UPDATE satellite_scenes SET processing_status='Processed', updated_at=now()
                WHERE scene_id=:scene_id
            """), {"scene_id": scene_id})
        db.commit()
        with DETECTION_LOCK:
            DETECTION_STATE.update(
                status="Completed",
                run_id=run_id,
                completed_at=datetime.now(timezone.utc).isoformat(),
                error=None,
                candidate_count=len(candidates),
            )
    except Exception as error:
        details = getattr(error, "stderr", None) or str(error)
        db.rollback()
        db.execute(text("""
            UPDATE detection_runs SET status='Failed', completed_at=now(), error=:error
            WHERE id=:run_id
        """), {"error": details[-2000:], "run_id": run_id})
        if scene_id:
            db.execute(text("""
                UPDATE satellite_scenes SET processing_status='Failed', updated_at=now()
                WHERE scene_id=:scene_id
            """), {"scene_id": scene_id})
        db.commit()
        with DETECTION_LOCK:
            DETECTION_STATE.update(
                status="Failed",
                run_id=run_id,
                completed_at=datetime.now(timezone.utc).isoformat(),
                error=details[-2000:],
            )
    finally:
        db.close()


@app.get("/api/detections/preview")
def get_detection_preview():
    preview_path = DETECTION_DIR / "top10_candidates.png"
    if not preview_path.is_file():
        raise HTTPException(status_code=404, detail="Detection preview is not available.")
    return FileResponse(preview_path, media_type="image/png", filename="top10_candidates.png")


@app.post("/api/detections/run", status_code=202)
def start_detection(
    background_tasks: BackgroundTasks,
    scene_id: str | None = None,
    db: Session = Depends(get_db),
):
    with DETECTION_LOCK:
        if DETECTION_STATE["status"] == "Running":
            raise HTTPException(status_code=409, detail="A SAR detection job is already running.")
    input_path = BACKEND_DIR / "sentinel1_vv.tiff"
    if scene_id:
        scene = db.execute(text("""
            SELECT download_path, download_status FROM satellite_scenes WHERE scene_id=:scene_id
        """), {"scene_id": scene_id}).mappings().first()
        if not scene or scene["download_status"] != "Downloaded" or not scene["download_path"]:
            raise HTTPException(status_code=409, detail="Download this scene before processing it.")
        input_path = Path(scene["download_path"])
        if not input_path.is_file():
            raise HTTPException(status_code=410, detail="Downloaded scene file is missing from local storage.")

    run_id = str(uuid.uuid4())
    output_dir = DETECTION_DIR
    db.execute(text("""
        INSERT INTO detection_runs (id, scene_id, source_path, status, started_at)
        VALUES (:id, :scene_id, :source_path, 'Running', now())
    """), {"id": run_id, "scene_id": scene_id, "source_path": str(input_path)})
    if scene_id:
        db.execute(text("""
            UPDATE satellite_scenes SET processing_status='Processing', updated_at=now()
            WHERE scene_id=:scene_id
        """), {"scene_id": scene_id})
    db.commit()

    with DETECTION_LOCK:
        DETECTION_STATE.update(
            status="Running",
            run_id=run_id,
            started_at=datetime.now(timezone.utc).isoformat(),
            completed_at=None,
            error=None,
        )
    background_tasks.add_task(run_detection_task, run_id, scene_id, str(input_path), str(output_dir))
    return {"status": "Running", "run_id": run_id, "message": "SAR candidate detection has started."}


@app.get("/api/detections/runs")
def get_detection_runs(
    scene_id: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    result = db.execute(text("""
        SELECT id AS run_id, scene_id, source_path, status, candidate_count,
               started_at, completed_at, error, metadata
        FROM detection_runs
       WHERE CAST(:scene_id AS TEXT) IS NULL
   OR scene_id = CAST(:scene_id AS TEXT)
        ORDER BY started_at DESC LIMIT :limit OFFSET :offset
    """), {"scene_id": scene_id, "limit": limit, "offset": offset})
    return [dict(row) for row in result.mappings().all()]


@app.get("/api/detections/candidates/{candidate_id}")
def get_detection_candidate(candidate_id: int, db: Session = Depends(get_db)):
    row = db.execute(text("""
        SELECT id, run_id, scene_id, source_path, candidate_rank,
               experimental_score, area_pixels, area_km2,
               ST_AsGeoJSON(centroid) AS centroid,
               ST_AsGeoJSON(boundary) AS geometry, metadata,
               validation_status, processed_at
        FROM detection_candidates WHERE id=:candidate_id
    """), {"candidate_id": candidate_id}).mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Detection candidate not found.")
    candidate = dict(row)
    for key in ("centroid", "geometry"):
        candidate[key] = json.loads(candidate[key]) if candidate[key] else None
    if isinstance(candidate["metadata"], str):
        candidate["metadata"] = json.loads(candidate["metadata"])
    return candidate


@app.post("/api/detections/candidates/{candidate_id}/validation")
def validate_detection_candidate(
    candidate_id: int,
    validation: CandidateValidation,
    db: Session = Depends(get_db),
):
    result = db.execute(text("""
        UPDATE detection_candidates
        SET validation_status=:status,
            metadata=metadata || jsonb_build_object(
                'validation_note', :note,
                'validated_at', now()
            )
        WHERE id=:candidate_id
        RETURNING id, validation_status, metadata
    """), {"status": validation.status, "note": validation.note, "candidate_id": candidate_id})
    row = result.mappings().first()
    if not row:
        raise HTTPException(status_code=404, detail="Detection candidate not found.")
    db.commit()
    return dict(row)
