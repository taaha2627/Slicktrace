
import rasterio
import numpy as np

from rasterio.transform import from_gcps, xy
from rasterio.crs import CRS


INPUT_IMAGE = "sentinel1_vv.tiff"
OUTPUT_IMAGE = "sentinel1_vv_georeferenced.tiff"


print("Reading Sentinel-1 image...")

with rasterio.open(INPUT_IMAGE) as src:

    gcps, gcp_crs = src.gcps

    if not gcps:
        raise ValueError("No Ground Control Points found.")

    print("GCP count:", len(gcps))
    print("GCP CRS:", gcp_crs)

    # Estimate an affine transform from all GCPs
    transform = from_gcps(gcps)

    print("\nEstimated transform:")
    print(transform)

    # Check how closely the estimated transform fits the GCPs
    errors = []

    for point in gcps:

        estimated_lon, estimated_lat = xy(
            transform,
            point.row,
            point.col,
            offset="ul"
        )

        error = np.sqrt(
            (estimated_lon - point.x) ** 2 +
            (estimated_lat - point.y) ** 2
        )

        errors.append(error)

    print("\nGCP fitting error:")
    print("Mean error (degrees):", np.mean(errors))
    print("Maximum error (degrees):", np.max(errors))

    # Save a copy with estimated georeferencing
    profile = src.profile.copy()

    profile.update(
        driver="GTiff",
        crs=gcp_crs,
        transform=transform
    )

    with rasterio.open(OUTPUT_IMAGE, "w", **profile) as dst:

        for band in range(1, src.count + 1):
            dst.write(src.read(band), band)

        dst.update_tags(
            GEOREFERENCING_METHOD="Affine approximation from GCPs",
            SOURCE_IMAGE=INPUT_IMAGE
        )

print("\nGeoreferenced image created:", OUTPUT_IMAGE)
