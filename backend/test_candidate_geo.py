import rasterio
from rasterio.transform import GCPTransformer

IMAGE_PATH = "sentinel1_vv.tiff"
PROCESS_WIDTH = 3200

# Example candidate pixel from your detection output
candidate_x = 1864
candidate_y = 488

with rasterio.open(IMAGE_PATH) as src:
    gcps, gcp_crs = src.gcps

    processed_height = int(src.height * PROCESS_WIDTH / src.width)

    # Candidate center in processed image
    center_x = candidate_x
    center_y = candidate_y

    # Convert resized pixel coordinates back to original raster pixels
    original_col = center_x * src.width / PROCESS_WIDTH
    original_row = center_y * src.height / processed_height

    with GCPTransformer(gcps) as transformer:
        longitude, latitude = transformer.xy(
            original_row,
            original_col
        )

    print("Original pixel:", original_col, original_row)
    print("Longitude:", longitude)
    print("Latitude:", latitude)