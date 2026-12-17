
import rasterio

with rasterio.open("sentinel1_vv.tiff") as src:
    gcps, gcp_crs = src.gcps

    print("Raster width:", src.width)
    print("Raster height:", src.height)
    print("Raster CRS:", src.crs)
    print("GCP count:", len(gcps))
    print("GCP CRS:", gcp_crs)

    print("\nGCP coordinate range:")
    print("Longitude:", min(g.x for g in gcps), "to", max(g.x for g in gcps))
    print("Latitude:", min(g.y for g in gcps), "to", max(g.y for g in gcps))

    print("\nGCP pixel range:")
    print("Columns:", min(g.col for g in gcps), "to", max(g.col for g in gcps))
    print("Rows:", min(g.row for g in gcps), "to", max(g.row for g in gcps))
