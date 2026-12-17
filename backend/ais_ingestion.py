
import asyncio
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import websockets
from dotenv import load_dotenv
from sqlalchemy import text

from database import SessionLocal


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

load_dotenv(
    dotenv_path=Path(__file__).resolve().parent / ".env"
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s"
)

logger = logging.getLogger("slicktrace.ais")

OPENWATERS_URL = "wss://ais.openwaters.io/v1/stream"

OPENWATERS_TOKEN = os.getenv("OPENWATERS_TOKEN")

OPENWATERS_USER_AGENT = os.getenv(
    "OPENWATERS_USER_AGENT",
    "Slicktrace/1.0 (research project)"
)

# Bay of Bengal and eastern Indian coastline.
INDIA_BBOX = [[10, 80, 22, 90]]

POSITION_MESSAGE_TYPES = {
    "PositionReport",
    "StandardClassBPositionReport",
    "ExtendedClassBPositionReport",
    "LongRangeAisBroadcastMessage",
}


# --------------------------------------------------
# INGESTION STATUS
# --------------------------------------------------

AIS_STATE = {
    "status": "stopped",
    "connected": False,
    "received": 0,
    "stored": 0,
    "duplicates": 0,
    "invalid": 0,
    "last_event_at": None,
    "last_error": None
}


# --------------------------------------------------
# TIMESTAMP NORMALIZATION
# --------------------------------------------------

def parse_timestamp(value):

    if not value:
        return None

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc)

    except (ValueError, TypeError, AttributeError):
        return None


# --------------------------------------------------
# FALLBACK EVENT ID
# --------------------------------------------------

def generate_fallback_event_id(
    mmsi,
    recorded_at,
    latitude,
    longitude,
    message_type,
    source
):

    unique_value = "|".join([
        str(mmsi),
        recorded_at.isoformat(),
        str(latitude),
        str(longitude),
        str(message_type),
        str(source)
    ])

    digest = hashlib.sha256(
        unique_value.encode("utf-8")
    ).hexdigest()

    return f"fallback-{digest}"


# --------------------------------------------------
# NORMALIZE AIS EVENT
# --------------------------------------------------

def normalize_event(event):

    if not isinstance(event, dict):
        return None

    if event.get("type") != "event":
        return None

    message_type = event.get("msg_type")

    if message_type not in POSITION_MESSAGE_TYPES:
        return None

    mmsi = event.get("mmsi")
    latitude = event.get("lat")
    longitude = event.get("lon")

    recorded_at = parse_timestamp(event.get("time"))

    if mmsi is None or latitude is None or longitude is None:
        return None

    try:
        mmsi = str(int(mmsi))
        latitude = float(latitude)
        longitude = float(longitude)

    except (ValueError, TypeError, OverflowError):
        return None

    if not 100000000 <= int(mmsi) <= 999999999:
        return None

    if not -90 <= latitude <= 90:
        return None

    if not -180 <= longitude <= 180:
        return None

    if recorded_at is None:
        return None

    message = event.get("message") or {}

    if not isinstance(message, dict):
        message = {}

    # Speed over ground.
    speed = message.get("Sog")

    try:
        speed = float(speed) if speed is not None else None

        if speed is not None and not 0 <= speed <= 102.3:
            speed = None

    except (ValueError, TypeError, OverflowError):
        speed = None

    # True heading. 511 means unavailable.
    heading = message.get("TrueHeading")

    try:
        heading = int(heading) if heading is not None else None

        if heading is not None and not 0 <= heading <= 359:
            heading = None

    except (ValueError, TypeError, OverflowError):
        heading = None

    # Vessel metadata, when supplied.
    vessel_name = message.get("ShipName")
    vessel_type = message.get("ShipType")

    if isinstance(vessel_name, str):
        vessel_name = vessel_name.strip().replace("@", "").strip()

        if not vessel_name:
            vessel_name = None
    else:
        vessel_name = None

    source = str(
        event.get("source") or "OpenWaters"
    )[:80]

    # Prefer provider event ID.
    provider_event_id = event.get("id")

    if provider_event_id is not None:
        provider_event_id = str(provider_event_id).strip()

    if provider_event_id:
        event_id = provider_event_id[:100]
    else:
        # Generate a non-null fallback ID.
        event_id = generate_fallback_event_id(
            mmsi,
            recorded_at,
            latitude,
            longitude,
            message_type,
            source
        )

    return {
        "event_id": event_id,
        "mmsi": mmsi,
        "vessel_name": vessel_name,
        "vessel_type": (
            str(vessel_type)
            if vessel_type is not None
            else None
        ),
        "recorded_at": recorded_at,
        "latitude": latitude,
        "longitude": longitude,
        "speed_knots": speed,
        "heading": heading,
        "source": source,
        "provider_license": event.get("license"),
        "attribution": event.get("attribution"),
        "synthesized": bool(event.get("synthesized", False)),
        "message_type": message_type,
        "data_quality": {
            "valid": bool(message.get("Valid", True)),
            "position_accuracy": message.get("PositionAccuracy"),
            "source_station": event.get("station"),
            "channel": event.get("channel"),
            "nmea": event.get("nmea"),
            "provider_event_id_missing": not bool(
                provider_event_id
            )
        }
    }


# --------------------------------------------------
# STORE AIS EVENT IN POSTGRESQL
# --------------------------------------------------

def store_event(record):

    db = SessionLocal()

    try:

        with db.begin():

            # Insert or update vessel metadata.
            vessel_result = db.execute(
                text("""
                    INSERT INTO vessels (
                        mmsi,
                        vessel_name,
                        vessel_type
                    )
                    VALUES (
                        :mmsi,
                        :vessel_name,
                        :vessel_type
                    )
                    ON CONFLICT (mmsi)
                    DO UPDATE SET
                        vessel_name = COALESCE(
                            EXCLUDED.vessel_name,
                            vessels.vessel_name
                        ),
                        vessel_type = COALESCE(
                            EXCLUDED.vessel_type,
                            vessels.vessel_type
                        )
                    RETURNING id;
                """),
                {
                    "mmsi": record["mmsi"],
                    "vessel_name": record["vessel_name"],
                    "vessel_type": record["vessel_type"]
                }
            )

            vessel_id = vessel_result.scalar_one()

            # Insert position observation.
            result = db.execute(
                text("""
                    INSERT INTO ais_records (
                        vessel_id,
                        recorded_at,
                        latitude,
                        longitude,
                        speed_knots,
                        heading,
                        position,
                        source,
                        data_quality,
                        event_id,
                        provider_license,
                        attribution,
                        synthesized,
                        message_type
                    )
                    VALUES (
                        :vessel_id,
                        :recorded_at,
                        :latitude,
                        :longitude,
                        :speed_knots,
                        :heading,
                        ST_SetSRID(
                            ST_MakePoint(
                                :longitude,
                                :latitude
                            ),
                            4326
                        )::geography,
                        :source,
                        CAST(:data_quality AS JSONB),
                        :event_id,
                        :provider_license,
                        :attribution,
                        :synthesized,
                        :message_type
                    )
                    ON CONFLICT (event_id, recorded_at)
                    WHERE event_id IS NOT NULL
                    DO NOTHING
                    RETURNING id;
                """),
                {
                    "vessel_id": vessel_id,
                    "recorded_at": record["recorded_at"],
                    "latitude": record["latitude"],
                    "longitude": record["longitude"],
                    "speed_knots": record["speed_knots"],
                    "heading": record["heading"],
                    "source": record["source"],
                    "data_quality": json.dumps(
                        record["data_quality"]
                    ),
                    "event_id": record["event_id"],
                    "provider_license": record["provider_license"],
                    "attribution": record["attribution"],
                    "synthesized": record["synthesized"],
                    "message_type": record["message_type"]
                }
            )

            inserted_id = result.scalar_one_or_none()

            return inserted_id is not None

    finally:
        db.close()


# --------------------------------------------------
# OPEN WATERS WEBSOCKET INGESTION
# --------------------------------------------------

async def run_ais_ingestion():

    if not OPENWATERS_TOKEN:

        AIS_STATE["status"] = "error"
        AIS_STATE["connected"] = False
        AIS_STATE["last_error"] = "OPENWATERS_TOKEN is missing"

        logger.error("OPENWATERS_TOKEN is missing")

        return

    headers = {
        "Authorization": f"Bearer {OPENWATERS_TOKEN}",
        "User-Agent": OPENWATERS_USER_AGENT
    }

    while True:

        AIS_STATE["status"] = "connecting"

        try:

            async with websockets.connect(
                OPENWATERS_URL,
                additional_headers=headers,
                open_timeout=20,
                ping_interval=20,
                ping_timeout=20
            ) as ws:

                # Receive authentication welcome.
                welcome = json.loads(await ws.recv())

                if welcome.get("type") != "welcome":
                    raise RuntimeError(
                        "Invalid Open Waters welcome frame"
                    )

                logger.info(
                    "Connected to Open Waters. Role: %s",
                    welcome.get("role")
                )

                # Subscribe to India AIS region.
                await ws.send(json.dumps({
                    "type": "subscribe",
                    "bbox": INDIA_BBOX,
                    "snapshot": True
                }))

                AIS_STATE["connected"] = True
                AIS_STATE["status"] = "running"
                AIS_STATE["last_error"] = None

                logger.info(
                    "Subscribed to India AIS bounding box: %s",
                    INDIA_BBOX
                )

                # Continuously receive messages.
                while True:

                    raw = await ws.recv()

                    event = json.loads(raw)

                    logger.info(
                        "Open Waters message received: %s",
                        json.dumps(event)[:1000]
                    )

                    # Handle provider errors.
                    if event.get("type") == "error":

                        raise RuntimeError(
                            event.get(
                                "error",
                                "AIS subscription error"
                            )
                        )

                    # Ignore welcome, acknowledgement,
                    # heartbeat and other non-event messages.
                    if event.get("type") != "event":
                        continue

                    AIS_STATE["received"] += 1

                    # Normalize position event.
                    record = normalize_event(event)

                    if record is None:

                        AIS_STATE["invalid"] += 1

                        logger.debug(
                            "Ignored invalid or unsupported AIS event"
                        )

                        continue

                    # Store in PostgreSQL without blocking
                    # the asynchronous WebSocket loop.
                    inserted = await asyncio.to_thread(
                        store_event,
                        record
                    )

                    if inserted:

                        AIS_STATE["stored"] += 1

                        AIS_STATE["last_event_at"] = (
                            record["recorded_at"].isoformat()
                        )

                        logger.info(
                            "Stored AIS position for MMSI %s",
                            record["mmsi"]
                        )

                    else:

                        AIS_STATE["duplicates"] += 1

                        logger.info(
                            "Duplicate AIS event ignored for MMSI %s",
                            record["mmsi"]
                        )

        except asyncio.CancelledError:

            AIS_STATE["status"] = "stopped"
            AIS_STATE["connected"] = False

            logger.info("AIS ingestion task stopped")

            raise

        except Exception as exc:

            AIS_STATE["connected"] = False
            AIS_STATE["status"] = "reconnecting"
            AIS_STATE["last_error"] = str(exc)

            logger.exception(
                "AIS ingestion connection failed"
            )

            await asyncio.sleep(10)
