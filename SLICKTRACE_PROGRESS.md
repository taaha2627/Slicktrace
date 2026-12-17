# Slicktrace implementation progress

Updated: 2026-12-15

## Verified working

- React/Vite dashboard, frontend build and Oxlint pass.
- FastAPI API, PostgreSQL/PostGIS connectivity, and Vite same-origin API proxy.
- Vessel and latest-AIS queries. Current five vessel/position rows are sample data, not live feed.
- Copernicus Sentinel-1 STAC collection lookup, search by bbox/date, and scene item lookup.
- Local VV raster detector, GCP/affine point transform, annotated preview, atomic JSON report, and background API trigger/status. Latest run produced 42 experimental candidates.
- S3 URL handling has a mocked downloader test; no real asset has been downloaded yet.
- PostGIS bootstrap SQL and environment template are present.

## Active implementation

- Add safe additive schema for scene asset/job state, spatial candidate detections, and environmental observations.
- Persist ingestion and detection job status, retries, validation, and result metadata.
- Add real environmental observation adapter and a clearly preliminary drift calculation.
- Add configurable AIS provider adapter and sample-data provenance.
- Add paginated/filterable API responses and frontend scene search/selection controls.

## Confirmed limits / external dependencies

- No AIS provider credential or verified live feed is configured. AIS Stream documentation says its service is scheduled to shut down on 2026-12-31 and new account/key creation is disabled; do not use it as a durable provider.
- Open-Meteo marine and weather endpoints can supply forecast/current fields without a project key for eligible use; historical availability and coastal/current uncertainty must be surfaced with each result.
- Do not label heuristic SAR detections as confirmed incidents. The supplied local raster metadata does not contain a Copernicus scene ID, so scene association must be explicit or reported unknown.
- No deployment configuration or cloud credentials have been validated; do not deploy or create paid resources.
