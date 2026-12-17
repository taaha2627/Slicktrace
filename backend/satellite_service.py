
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, urljoin

import httpx


STAC_URL = "https://stac.dataspace.copernicus.eu/v1"
SENTINEL1_COLLECTION = "sentinel-1-grd"


async def get_sentinel1_collections():
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{STAC_URL}/collections/sentinel-1-grd"
        )
        response.raise_for_status()

        collection = response.json()

        return [{
            "id": collection.get("id"),
            "title": collection.get("title"),
            "description": collection.get("description"),
        }]


async def get_sentinel1_scene(scene_id):
    item_url = (
        f"{STAC_URL}/collections/{SENTINEL1_COLLECTION}/items/"
        f"{quote(scene_id, safe='')}"
    )
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.get(item_url)
        response.raise_for_status()
        return response.json()


async def search_sentinel1_scenes(
    bbox=(80, 10, 90, 22),
    start=None,
    end=None,
    limit=10,
):
    search_url = f"{STAC_URL}/search"

    now = datetime.now(timezone.utc)
    end = end or now
    start = start or end - timedelta(days=30)
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if start > end:
        raise ValueError("Search start must be before or equal to search end.")

    payload = {
        "collections": [SENTINEL1_COLLECTION],
        "bbox": list(bbox),
        "datetime": f"{start.isoformat()}/{end.isoformat()}",
        "limit": min(limit, 100),
    }

    async with httpx.AsyncClient(timeout=60.0) as client:
        scenes = []
        method = "POST"
        page_url = search_url
        page_payload = payload

        while page_url and len(scenes) < limit:
            if method == "GET":
                response = await client.get(page_url, params=page_payload)
            else:
                response = await client.post(page_url, json=page_payload)
            response.raise_for_status()
            data = response.json()

            for item in data.get("features", []):
                properties = item.get("properties", {})
                scenes.append({
                    "scene_id": item.get("id"),
                    "collection": item.get("collection"),
                    "acquisition_time": properties.get("datetime"),
                    "platform": properties.get("platform"),
                    "product_type": properties.get("productType"),
                    "geometry": item.get("geometry"),
                    "properties": properties,
                    "assets": {
                        name: {
                            "href": asset.get("href"),
                            "type": asset.get("type"),
                            "title": asset.get("title"),
                            "roles": asset.get("roles", []),
                        }
                        for name, asset in item.get("assets", {}).items()
                    },
                })
                if len(scenes) >= limit:
                    break

            next_link = next(
                (link for link in data.get("links", []) if link.get("rel") == "next"),
                None,
            )
            if not next_link:
                break
            method = next_link.get("method", "GET").upper()
            page_url = urljoin(page_url, next_link.get("href", ""))
            continuation = next_link.get("body") or next_link.get("merge") or {}
            page_payload = {**payload, **continuation} if method == "POST" else continuation

        return scenes[:limit]
