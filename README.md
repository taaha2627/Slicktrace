# Slicktrace

Slicktrace combines a React/Vite monitoring dashboard, a FastAPI service, PostgreSQL/PostGIS vessel and scene data, and a local Sentinel‑1 SAR candidate detector.

## Run locally (Windows PowerShell)

1. Install PostgreSQL with the PostGIS extension and create the database named in `backend/.env`. Use `backend/schema.sql` for a new database. Existing databases can keep their current tables.
2. Copy `backend/.env.example` to `backend/.env` and set the database connection values. Copernicus object storage credentials are optional and only used by `copernicus_s3.py`.
3. Install backend dependencies and start the API:

   ```powershell
   cd backend
   py -m venv venv
   .\venv\Scripts\python.exe -m pip install -r requirements.txt
   .\venv\Scripts\python.exe -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
   ```

4. In a second terminal, install frontend dependencies and start Vite:

   ```powershell
   cd frontend
   npm ci
   npm run dev
   ```

   From the project root, run `npm ci --prefix frontend` followed by `npm run dev`; the root scripts forward to `frontend`.

The frontend proxies API calls to `http://127.0.0.1:8000`. The API docs are at `http://127.0.0.1:8000/docs`; `/health` and `/db-check` report service and database health.

## Data flow and current limits

- `/api/vessels` returns each vessel with its latest stored AIS record. The dashboard labels movement from the recorded speed; it is not a live AIS feed.
- `/api/satellite/search` queries the Copernicus STAC catalogue for the previous 30 days by default. Set `west`, `south`, `east`, `north`, `start`, `end`, and `limit` to refine the search. `/api/satellite/sync` stores discovered scenes in PostgreSQL.
- `/api/satellite/scenes/{scene_id}/download?polarization=vv` downloads a discovered VV or VH asset to `backend/satellite_data` using the Copernicus S3 credentials in `.env`.
- `/api/detections` serves the local candidate report; `/api/detections/preview` serves its annotated image. `POST /api/detections/run` starts the detector against `backend/sentinel1_vv.tiff`; poll `/api/detections/status` for completion.
- Detector scores rank dark backscatter candidates. They are not oil-spill probabilities. The detector converts each candidate center to latitude and longitude with the source raster's GCPs; these are center points, not spill boundaries. Candidates are not inserted as confirmed incidents.
- Drift forecasting needs a georeferenced incident plus wind/current inputs. Vessel attribution needs a recorded incident and associated AIS tracks. Those data connections are not present yet, so the workspace reports the missing inputs rather than producing unsupported results.

## Project layout

- `frontend/src`: dashboard, map, and monitoring workspaces
- `backend/main.py`: REST API and detection job endpoints
- `backend/database.py`, `backend/schema.sql`: PostgreSQL connection and initial PostGIS schema
- `backend/satellite_service.py`: Copernicus STAC collection and scene search
- `backend/oil_slick_detector.py`: local Sentinel‑1 candidate extraction and report generation
