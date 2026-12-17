import argparse
import rasterio
import numpy as np
import cv2
import json

from rasterio.transform import GCPTransformer, xy
from rasterio.warp import transform
from pathlib import Path


# -----------------------------
# Configuration
# -----------------------------

BASE_DIR = Path(__file__).resolve().parent
_parser = argparse.ArgumentParser(description="Rank potential dark SAR surface anomalies.")
_parser.add_argument("--input", type=Path, default=BASE_DIR / "sentinel1_vv.tiff")
_parser.add_argument("--output", type=Path, default=BASE_DIR / "detection_results")
_args = _parser.parse_args()
IMAGE_PATH = _args.input.resolve()
OUTPUT_DIR = _args.output.resolve()

# Downsample for efficient initial detection
PROCESS_WIDTH = 3200

# Dark backscatter percentile threshold
DARK_PERCENTILE = 15

# Minimum connected candidate area in processed pixels
MIN_CANDIDATE_AREA = 150
MAX_CANDIDATE_AREA = 50000


# -----------------------------
# Geographic Coordinate Mapping
# -----------------------------

def pixels_to_geo(points):
    """
    Convert processed-image (x, y) points to WGS84 using source GCPs
    or the raster's affine transform.
    """

    with rasterio.open(IMAGE_PATH) as src:
        gcps, gcp_crs = src.gcps
        processed_height = int(
            src.height * PROCESS_WIDTH / src.width
        )
        original_cols = [point[0] * src.width / PROCESS_WIDTH for point in points]
        original_rows = [point[1] * src.height / processed_height for point in points]

        if gcps:
            if gcp_crs is None:
                raise ValueError("Ground control points do not have a coordinate system.")
            with GCPTransformer(gcps) as gcp_transformer:
                source_x, source_y = gcp_transformer.xy(
                    original_rows,
                    original_cols,
                    offset="ul",
                )
            source_crs = gcp_crs
        else:
            if src.crs is None:
                raise ValueError("The source raster has no georeferencing information.")
            source_x, source_y = xy(
                src.transform,
                original_rows,
                original_cols,
                offset="ul",
            )
            source_crs = src.crs

        longitude, latitude = transform(
            source_crs,
            "EPSG:4326",
            source_x,
            source_y,
        )

    return list(zip(longitude, latitude))


def pixel_to_geo(x, y):
    return pixels_to_geo([(x, y)])[0]


# -----------------------------
# Load SAR Image
# -----------------------------

print("Loading Sentinel-1 VV image...")

with rasterio.open(IMAGE_PATH) as src:

    if src.count < 1 or src.width < 2 or src.height < 2:
        raise ValueError("Raster must contain at least one band and be at least 2 by 2 pixels.")

    scale = PROCESS_WIDTH / src.width

    masked_image = src.read(
        1,
        out_shape=(
            int(src.height * scale),
            PROCESS_WIDTH
        ),
        masked=True,
        resampling=rasterio.enums.Resampling.average,
    )

    valid_mask = (
        ~np.ma.getmaskarray(masked_image)
        & np.isfinite(masked_image.data)
        & (masked_image.data > 0)
    )
    image = masked_image.filled(0).astype(np.float32)

print("Image loaded:", image.shape)


# -----------------------------
# Convert to Float
# -----------------------------

if not np.any(valid_mask):
    raise ValueError("No valid pixels found in SAR image.")

valid_pixels = image[valid_mask]

print("Valid pixels:", len(valid_pixels))
print("Intensity range:", valid_pixels.min(), valid_pixels.max())


# -----------------------------
# Contrast Enhancement
# -----------------------------

low = np.percentile(valid_pixels, 2)
high = np.percentile(valid_pixels, 98)

image_normalized = np.clip(
    (image - low) / (high - low + 1e-6),
    0,
    1
)

image_8bit = (image_normalized * 255).astype(np.uint8)


# -----------------------------
# Noise Reduction
# -----------------------------

print("Applying noise reduction...")

filtered = cv2.medianBlur(image_8bit, 5)
filtered[~valid_mask] = 0


# -----------------------------
# Dark Region Detection
# -----------------------------

threshold = np.percentile(
    filtered[valid_mask],
    DARK_PERCENTILE
)

print("Dark region threshold:", threshold)

dark_mask = (
    (filtered < threshold) &
    valid_mask
).astype(np.uint8) * 255


# -----------------------------
# Morphological Cleanup
# -----------------------------

kernel = np.ones((5, 5), np.uint8)

clean_mask = cv2.morphologyEx(
    dark_mask,
    cv2.MORPH_OPEN,
    kernel
)

clean_mask = cv2.morphologyEx(
    clean_mask,
    cv2.MORPH_CLOSE,
    kernel
)
clean_mask[~valid_mask] = 0


# -----------------------------
# Candidate Extraction & Ranking
# -----------------------------

contours, _ = cv2.findContours(
    clean_mask,
    cv2.RETR_EXTERNAL,
    cv2.CHAIN_APPROX_SIMPLE
)

candidates = []

for contour in contours:

    area = cv2.contourArea(contour)

    if area < MIN_CANDIDATE_AREA or area > MAX_CANDIDATE_AREA:
        continue

    x, y, w, h = cv2.boundingRect(contour)

    image_height, image_width = clean_mask.shape

    if (
        x <= 0 or
        y <= 0 or
        x + w >= image_width or
        y + h >= image_height
    ):
        continue

    candidate_mask = np.zeros_like(clean_mask)

    cv2.drawContours(
        candidate_mask,
        [contour],
        -1,
        255,
        thickness=cv2.FILLED
    )

    candidate_pixels = filtered[(candidate_mask == 255) & valid_mask]

    if len(candidate_pixels) == 0:
        continue

    candidate_mean = float(candidate_pixels.mean())

    # Surrounding region comparison
    margin = 40

    x1 = max(0, x - margin)
    y1 = max(0, y - margin)

    x2 = min(filtered.shape[1], x + w + margin)
    y2 = min(filtered.shape[0], y + h + margin)

    surrounding = filtered[y1:y2, x1:x2]

    surrounding_mask = candidate_mask[y1:y2, x1:x2]

    surrounding_valid = valid_mask[y1:y2, x1:x2]
    background_pixels = surrounding[(surrounding_mask == 0) & surrounding_valid]

    if len(background_pixels) == 0:
        continue

    background_mean = float(background_pixels.mean())

    local_contrast = background_mean - candidate_mean

    # Shape analysis
    perimeter = cv2.arcLength(contour, True)

    circularity = (
        4 * np.pi * area / (perimeter * perimeter + 1e-6)
    )

    circularity = min(circularity, 1.0)

    aspect_ratio = max(w, h) / (min(w, h) + 1e-6)

    # Relative darkness score
    darkness_score = max(
        0,
        min(100, (255 - candidate_mean) / 255 * 100)
    )

    # Relative contrast score
    contrast_score = max(
        0,
        min(100, local_contrast / 50 * 100)
    )

    # Experimental ranking score, not probability of oil
    score = (
        0.60 * contrast_score +
        0.25 * darkness_score +
        0.15 * (100 * (1 - circularity))
    )

    # Candidate center pixel
    center_x = x + w / 2
    center_y = y + h / 2

    # Geographic coordinate conversion
    perimeter_points = cv2.approxPolyDP(
        contour,
        max(1.0, perimeter * 0.003),
        True,
    ).reshape(-1, 2)
    mapped_points = pixels_to_geo(
        [(center_x, center_y), *perimeter_points.tolist()]
    )
    longitude, latitude = mapped_points[0]
    ring = [[round(lon, 6), round(lat, 6)] for lon, lat in mapped_points[1:]]
    if ring and ring[0] != ring[-1]:
        ring.append(ring[0])

    candidates.append({
        "area_pixels": int(area),
        "x": int(x),
        "y": int(y),
        "width": int(w),
        "height": int(h),
        "center_x": round(center_x, 2),
        "center_y": round(center_y, 2),
        "latitude": round(latitude, 6),
        "longitude": round(longitude, 6),
        "geometry": {"type": "Polygon", "coordinates": [ring]},
        "mean_intensity": round(candidate_mean, 2),
        "background_mean": round(background_mean, 2),
        "local_contrast": round(local_contrast, 2),
        "circularity": round(circularity, 3),
        "aspect_ratio": round(aspect_ratio, 2),
        "ranking_score": round(score, 2)
    })


# -----------------------------
# Sort Candidates
# -----------------------------

candidates.sort(
    key=lambda item: item["ranking_score"],
    reverse=True
)

print("\nCandidate regions found:", len(candidates))
print("\nTOP 20 RANKED CANDIDATES")

for i, candidate in enumerate(candidates[:20], start=1):

    print(
        f"Candidate {i}: "
        f"Score={candidate['ranking_score']}, "
        f"Area={candidate['area_pixels']} px, "
        f"Contrast={candidate['local_contrast']}, "
        f"Darkness={candidate['mean_intensity']}, "
        f"Circularity={candidate['circularity']}, "
        f"Pixel=({candidate['x']},{candidate['y']}), "
        f"Latitude={candidate['latitude']}, "
        f"Longitude={candidate['longitude']}"
    )


# -----------------------------
# Top Candidate Visualization
# -----------------------------

OUTPUT_DIR.mkdir(exist_ok=True)

overlay = cv2.cvtColor(
    image_8bit,
    cv2.COLOR_GRAY2BGR
)

top_candidates = candidates[:10]

for rank, candidate in enumerate(top_candidates, start=1):

    x = candidate["x"]
    y = candidate["y"]
    w = candidate["width"]
    h = candidate["height"]

    cv2.rectangle(
        overlay,
        (x, y),
        (x + w, y + h),
        (0, 0, 255),
        2
    )

    label = (
        f"#{rank} Score:{candidate['ranking_score']} "
        f"Lat:{candidate['latitude']} "
        f"Lon:{candidate['longitude']}"
    )

    cv2.putText(
        overlay,
        label,
        (x, max(y - 8, 20)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.4,
        (0, 0, 255),
        1,
        cv2.LINE_AA
    )

cv2.imwrite(
    str(OUTPUT_DIR / "top10_candidates.png"),
    overlay
)


# -----------------------------
# Save Candidate Ranking Report
# -----------------------------

report_path = OUTPUT_DIR / "candidate_report.json"
temporary_report_path = report_path.with_suffix(".json.tmp")

with temporary_report_path.open("w", encoding="utf-8") as report_file:
    json.dump(candidates, report_file, indent=4)

temporary_report_path.replace(report_path)

print("\nTop 10 visualization saved.")
print("Candidate report saved.")
print("Output folder:", OUTPUT_DIR.resolve())
