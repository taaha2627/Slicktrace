
import rasterio
from rasterio.warp import calculate_default_transform, reproject, Resampling

input_file = "sentinel1_vv.tiff"
output_file = "sentinel1_georeferenced.tiff"

with rasterio.open(input_file) as src:
    gcps, gcp_crs = src.gcps

    if not gcps:
        raise ValueError("No Ground Control Points found.")

    print("Source dimensions:", src.width, "x", src.height)
    print("GCP count:", len(gcps))
    print("GCP CRS:", gcp_crs)

    dst_crs = "EPSG:4326"

    transform, width, height = calculate_default_transform(
        gcp_crs,
        dst_crs,
        src.width,
        src.height,
        gcps=gcps
    )

    profile = src.profile.copy()
    profile.update(
        driver="GTiff",
        crs=dst_crs,
        transform=transform,
        width=width,
        height=height,
        compress="deflate",
        tiled=True
    )

    with rasterio.open(output_file, "w", **profile) as dst:
        for band in range(1, src.count + 1):
            reproject(
                source=rasterio.band(src, band),
                destination=rasterio.band(dst, band),
                gcps=gcps,
                src_crs=gcp_crs,
                dst_transform=transform,
                dst_crs=dst_crs,
                resampling=Resampling.bilinear
            )

print("Georeferenced image saved:", output_file)

with rasterio.open(output_file) as result:
    print("Output CRS:", result.crs)
    print("Output dimensions:", result.width, "x", result.height)
    print("Output bounds:", result.bounds)
