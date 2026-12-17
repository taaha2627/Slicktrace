
import { lazy, Suspense, useEffect, useState } from "react";
import {
  AlertTriangle,
  Database,
  Download,
  Satellite,
} from "lucide-react";

const MonitoringMap = lazy(() =>
  import("../components/MonitoringMap")
);

const API_URL = import.meta.env.VITE_API_URL || "";

async function getJson(path, options = {}) {
  const response = await fetch(`${API_URL}${path}`, options);

  let result = {};
  try {
    result = await response.json();
  } catch {
    result = {};
  }

  if (!response.ok) {
    throw new Error(
      result.detail || result.message || `Request failed (${response.status})`
    );
  }

  return result;
}

function normalizeStatus(status) {
  return String(status || "idle").toLowerCase();
}

function asArray(payload, key) {
  if (Array.isArray(payload)) return payload;
  if (Array.isArray(payload?.[key])) return payload[key];
  return [];
}

function DataTable({ columns, rows, empty }) {
  return (
    <div className="table-scroll">
      <table>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column.label}>{column.label}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            rows.map((row, index) => (
              <tr key={row.id ?? row.scene_id ?? index}>
                {columns.map((column) => (
                  <td key={column.label}>
                    {column.render
                      ? column.render(row, index)
                      : row[column.key] ?? "—"}
                  </td>
                ))}
              </tr>
            ))
          ) : (
            <tr>
              <td className="empty-state" colSpan={columns.length}>
                {empty}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

export default function WorkspacePage({ name }) {
  const [data, setData] = useState({});
  const [error, setError] = useState("");

  const [job, setJob] = useState({
    status: "idle",
  });

  const [selectedSceneId, setSelectedSceneId] = useState("");

  const [sceneDownload, setSceneDownload] = useState({
    status: "idle",
    progress: 0,
    message: "",
  });

  const [satelliteSearch, setSatelliteSearch] = useState({
    status: "idle",
    scenes: [],
    error: "",
  });

  // Load the data needed by the workspace pages.
  useEffect(() => {
    let active = true;

    setError("");

    async function loadWorkspace() {
      const requests = [
        ["vessels", "/api/vessels", "vessels"],
        ["scenes", "/api/satellite/scenes", "scenes"],
        ["spills", "/api/oil-spills", "spills"],
        ["detections", "/api/detections", "detections"],
      ];

      const results = await Promise.allSettled(
        requests.map(([, path]) => getJson(path))
      );

      if (!active) return;

      const nextData = {};

      results.forEach((result, index) => {
        const [key] = requests[index];

        if (result.status === "fulfilled") {
          if (key === "vessels") {
            nextData.vessels = asArray(result.value, "vessels");
          } else if (key === "scenes") {
            nextData.scenes = asArray(result.value, "scenes");
          } else if (key === "spills") {
            nextData.spills = asArray(result.value, "spills");
          } else {
            nextData.detections = result.value;
          }
        } else {
          nextData[key] =
            key === "detections"
              ? { candidates: [] }
              : [];
        }
      });

      setData(nextData);

      const failed = results.find(
        (result) => result.status === "rejected"
      );

      if (failed) {
        setError(failed.reason?.message || "Some workspace data could not load.");
      }

      if (name === "Oil Spill Detection") {
        try {
          const status = await getJson("/api/detections/status");

          if (active) {
            setJob({
              ...status,
              status: normalizeStatus(status.status),
            });
          }
        } catch {
          // Keep the initial idle state if no previous run exists.
        }
      }

      if (name === "Settings") {
        const [dbResult, collectionsResult, healthResult] =
          await Promise.allSettled([
            getJson("/db-check"),
            getJson("/api/satellite/collections"),
            getJson("/health"),
          ]);

        if (!active) return;

        setData((current) => ({
          ...current,
          db:
            dbResult.status === "fulfilled"
              ? dbResult.value
              : { status: "unavailable" },
          collections:
            collectionsResult.status === "fulfilled"
              ? collectionsResult.value
              : { status: "unavailable" },
          health:
            healthResult.status === "fulfilled"
              ? healthResult.value
              : { status: "unavailable" },
        }));
      }
    }

    loadWorkspace();

    return () => {
      active = false;
    };
  }, [name]);

  // Poll detection status while a SAR analysis is running.
  useEffect(() => {
    if (
      name !== "Oil Spill Detection" ||
      job.status !== "running"
    ) {
      return undefined;
    }

    let active = true;

    const checkDetection = async () => {
      try {
        const result = await getJson("/api/detections/status");

        if (active) {
          setJob({
            ...result,
            status: normalizeStatus(result.status),
          });

          if (
            ["completed", "failed"].includes(
              normalizeStatus(result.status)
            )
          ) {
            const detections = await getJson("/api/detections");

            if (active) {
              setData((current) => ({
                ...current,
                detections,
              }));
            }
          }
        }
      } catch {
        // Retry on the next polling cycle.
      }
    };

    const timer = setInterval(checkDetection, 3000);

    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [name, job.status]);

  // Poll selected scene VV ingestion progress.
  useEffect(() => {
    if (
      !selectedSceneId ||
      !["queued", "downloading"].includes(sceneDownload.status)
    ) {
      return undefined;
    }

    let active = true;

    const checkDownload = async () => {
      try {
        const result = await getJson(
          `/api/satellite/scenes/${encodeURIComponent(
            selectedSceneId
          )}/ingestion?polarization=vv`
        );

        if (!active) return;

        setSceneDownload({
          status: normalizeStatus(result.status),
          progress: Number(result.progress ?? 0),
          message: result.error || "",
        });
      } catch (requestError) {
        if (!active) return;

        setSceneDownload((current) => ({
          ...current,
          message: requestError.message,
        }));
      }
    };

    checkDownload();

    const timer = setInterval(checkDownload, 2000);

    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [selectedSceneId, sceneDownload.status]);

  // Run detection on the local default raster or a selected scene.
  async function startDetection(sceneId = null) {
    try {
      setJob({
        status: "running",
        message: "Starting SAR analysis...",
      });

      const query = sceneId
        ? `?scene_id=${encodeURIComponent(sceneId)}`
        : "";

      const result = await getJson(
        `/api/detections/run${query}`,
        { method: "POST" }
      );

      setJob({
        ...result,
        status: normalizeStatus(result.status || "running"),
      });
    } catch (requestError) {
      setJob({
        status: "failed",
        error: requestError.message,
      });
    }
  }

  // Search the live Copernicus Sentinel-1 catalogue.
  async function searchSatelliteScenes() {
    setSatelliteSearch({
      status: "loading",
      scenes: [],
      error: "",
    });

    try {
      const result = await getJson(
        "/api/satellite/search?west=80&south=10&east=90&north=22&limit=20"
      );

      setSatelliteSearch({
        status: "success",
        scenes: result.scenes || [],
        error: "",
      });
    } catch (requestError) {
      setSatelliteSearch({
        status: "error",
        scenes: [],
        error: requestError.message,
      });
    }
  }

  // Start VV asset ingestion for the selected scene.
  async function startSceneDownload(sceneId) {
    if (!sceneId) {
      setSceneDownload({
        status: "error",
        message: "Select a satellite scene first.",
      });
      return;
    }

    try {
      setSelectedSceneId(sceneId);

      setSceneDownload({
        status: "queued",
        progress: 0,
        message: "Submitting VV download request...",
      });

      const result = await getJson(
        `/api/satellite/scenes/${encodeURIComponent(
          sceneId
        )}/ingestion?polarization=vv`,
        { method: "POST" }
      );

      setSceneDownload({
        status: normalizeStatus(result.status || "queued"),
        progress: Number(result.progress ?? 0),
        message: result.message || "",
      });
    } catch (requestError) {
      setSceneDownload({
        status: "error",
        progress: 0,
        message: requestError.message,
      });
    }
  }

  // Run detection only after the selected VV asset is downloaded.
  async function runSelectedSceneDetection() {
    if (
      !selectedSceneId ||
      sceneDownload.status !== "downloaded"
    ) {
      return;
    }

    await startDetection(selectedSceneId);
  }

  const vessels = data.vessels || [];

  const located = vessels
    .map((vessel) => ({
      ...vessel,
      latitude:
        vessel.latitude == null ? null : Number(vessel.latitude),
      longitude:
        vessel.longitude == null ? null : Number(vessel.longitude),
      speed:
        vessel.speed_knots == null
          ? null
          : Number(vessel.speed_knots),
      heading:
        vessel.heading == null
          ? null
          : Number(vessel.heading),
    }))
    .filter(
      (vessel) =>
        Number.isFinite(vessel.latitude) &&
        Number.isFinite(vessel.longitude)
    );

  const scenes = data.scenes || [];
  const spills = data.spills || [];
  const candidates = data.detections?.candidates || [];

  return (
    <section className="workspace-page">
      <div className="welcome-row">
        <div>
          <h1>{name}</h1>
          <p>{pageDescription(name)}</p>
        </div>
      </div>

      {error && (
        <div className="panel">
          <p className="empty-state">
            Some workspace data could not load: {error}
          </p>
        </div>
      )}

      {/* MARITIME MONITORING */}
      {name === "Maritime Monitoring" && (
        <section className="panel">
          <h3>Latest AIS positions</h3>
          <p>
            {located.length} vessels currently have usable coordinates.
          </p>

          <Suspense
            fallback={
              <div className="interactive-map map-loading">
                Loading map...
              </div>
            }
          >
            <MonitoringMap vessels={located} />
          </Suspense>
        </section>
      )}

      {/* OIL SPILL DETECTION */}
      {name === "Oil Spill Detection" && (
        <>
          <section className="panel">
            <h3>
              <Satellite size={18} /> Live Sentinel-1 Satellite Search
            </h3>

            <p>
              Search the Copernicus catalogue for Sentinel-1 scenes
              covering the configured India bounding box.
            </p>

            <button
              className="clear-filters"
              onClick={searchSatelliteScenes}
              disabled={satelliteSearch.status === "loading"}
            >
              {satelliteSearch.status === "loading"
                ? "Searching..."
                : "Search Satellite Scenes"}
            </button>

            {satelliteSearch.status === "error" && (
              <p className="empty-state">
                {satelliteSearch.error}
              </p>
            )}

            {satelliteSearch.status === "success" &&
              satelliteSearch.scenes.length === 0 && (
                <p>No Sentinel-1 scenes found for this search area.</p>
              )}

            {satelliteSearch.scenes.length > 0 && (
              <div className="scene-details">
                <p>
                  Found {satelliteSearch.scenes.length} Sentinel-1 scenes.
                </p>

                <label htmlFor="satellite-scene">
                  Select satellite scene
                </label>

                <select
                  id="satellite-scene"
                  value={selectedSceneId}
                  onChange={(event) => {
                    setSelectedSceneId(event.target.value);
                    setSceneDownload({
                      status: "idle",
                      progress: 0,
                      message: "",
                    });
                  }}
                >
                  <option value="">Select a satellite scene</option>

                  {satelliteSearch.scenes.map((scene) => (
                    <option
                      key={scene.scene_id}
                      value={scene.scene_id}
                    >
                      {scene.scene_id} — {formatDate(scene.acquisition_time)}
                    </option>
                  ))}
                </select>

                {selectedSceneId && (() => {
                  const selectedScene =
                    satelliteSearch.scenes.find(
                      (scene) => scene.scene_id === selectedSceneId
                    );

                  return (
                    <div className="scene-details">
                      <p>
                        <strong>Scene:</strong> {selectedSceneId}
                      </p>
                      <p>
                        <strong>Platform:</strong>{" "}
                        {selectedScene?.platform || "Sentinel-1"}
                      </p>
                      <p>
                        <strong>Product:</strong>{" "}
                        {selectedScene?.product_type || "—"}
                      </p>
                      <p>
                        <strong>Acquired:</strong>{" "}
                        {formatDate(selectedScene?.acquisition_time)}
                      </p>

                      <button
                        className="clear-filters"
                        onClick={() =>
                          startSceneDownload(selectedSceneId)
                        }
                        disabled={["queued", "downloading"].includes(
                          sceneDownload.status
                        )}
                      >
                        <Download size={16} />
                        Download VV Data
                      </button>

                      <p>
                        Download status:{" "}
                        <strong>{sceneDownload.status}</strong>
                      </p>

                      {["queued", "downloading"].includes(
                        sceneDownload.status
                      ) && (
                        <p>
                          Download progress: {sceneDownload.progress ?? 0}%
                        </p>
                      )}

                      {sceneDownload.message && (
                        <p>{sceneDownload.message}</p>
                      )}

                      {sceneDownload.status === "failed" && (
                        <p className="empty-state">
                          Download failed. Check the backend logs and retry.
                        </p>
                      )}

                      <button
                        className="clear-filters"
                        onClick={runSelectedSceneDetection}
                        disabled={
                          sceneDownload.status !== "downloaded" ||
                          job.status === "running"
                        }
                      >
                        Run Detection on Selected Scene
                      </button>
                    </div>
                  );
                })()}
              </div>
            )}
          </section>

          <section className="panel">
            <h3>Local SAR candidate results</h3>

            <p>
              Experimental dark backscatter ranking. A candidate is not
              a confirmed oil spill or a probability estimate.
            </p>

            <div className="detection-controls">
              <button
                className="clear-filters"
                onClick={() => startDetection()}
                disabled={job.status === "running"}
              >
                {job.status === "running"
                  ? "Analysis running..."
                  : "Run analysis on local Sentinel-1 image"}
              </button>

              <span>
                {job.status === "running"
                  ? "Processing may take a few minutes."
                  : job.status === "failed"
                    ? `Last run failed: ${job.error || "Unknown error"}`
                    : job.status === "completed"
                      ? `Last run completed ${formatDate(job.completed_at)}.`
                      : "Uses the locally stored VV raster."}
              </span>
            </div>

            <p>
              <strong>{candidates.length}</strong> candidate regions
              in the latest report.
            </p>

            {candidates.some(
              (candidate) =>
                Number.isFinite(Number(candidate.latitude)) &&
                Number.isFinite(Number(candidate.longitude))
            ) ? (
              <Suspense
                fallback={
                  <div className="interactive-map map-loading">
                    Loading map...
                  </div>
                }
              >
                <MonitoringMap candidates={candidates.slice(0, 50)} />
              </Suspense>
            ) : (
              <p className="demo-note">
                This report has no geographic candidate centers.
                Run the georeferenced SAR analysis to map candidate locations.
              </p>
            )}

            <a
              className="preview-link"
              href={`${API_URL}/api/detections/preview`}
              target="_blank"
              rel="noreferrer"
            >
              Open annotated Sentinel-1 preview
            </a>

            <DataTable
              columns={[
                { label: "Rank", render: (_, index) => index + 1 },
                { label: "Score", key: "ranking_score" },
                { label: "Area (pixels)", key: "area_pixels" },
                {
                  label: "Pixel position",
                  render: (row) => `${row.x}, ${row.y}`,
                },
                { label: "Latitude", key: "latitude" },
                { label: "Longitude", key: "longitude" },
                { label: "Contrast", key: "local_contrast" },
              ]}
              rows={candidates.slice(0, 50)}
              empty="No candidate report is available."
            />
          </section>

          <section className="panel">
            <h3>Recorded incidents</h3>
            <p>
              Confirmed incident records currently stored in the database.
            </p>

            <DataTable
              columns={[
                { label: "Code", key: "incident_code" },
                { label: "Detected", key: "detection_time" },
                { label: "Area (km²)", key: "area_km2" },
                { label: "Status", key: "status" },
              ]}
              rows={spills}
              empty="No oil spill incidents are recorded."
            />
          </section>
        </>
      )}

      {/* DRIFT PREDICTION */}
      {name === "Drift Prediction" && (
        <section className="panel status-panel">
          <AlertTriangle size={24} />
          <div>
            <h3>Prediction model unavailable</h3>
            <p>
              No current, georeferenced spill record or ocean current
              and wind feed is available to initialize a drift forecast.
            </p>
            <p>
              Predictions will appear here when an incident is recorded
              and environmental forcing data is connected.
            </p>
          </div>
        </section>
      )}

      {/* VESSEL ATTRIBUTION */}
      {name === "Vessel Attribution" && (
        <section className="panel">
          <h3>Incident and vessel evidence</h3>
          <p>
            Attribution requires recorded spill locations, detection
            times, and vessel tracks around each incident. The database
            currently contains {spills.length} spill incidents and{" "}
            {vessels.length} vessels.
          </p>

          <DataTable
            columns={[
              { label: "MMSI", key: "mmsi" },
              { label: "Vessel", key: "vessel_name" },
              { label: "Type", key: "vessel_type" },
              { label: "Latest AIS time", key: "recorded_at" },
            ]}
            rows={vessels}
            empty="No vessel records are available."
          />
        </section>
      )}

      {/* ANALYTICS */}
      {name === "Analytics" && (
        <>
          <div className="stats-grid">
            <div className="stat-card">
              <span>Vessels</span>
              <h2>{vessels.length}</h2>
            </div>

            <div className="stat-card">
              <span>AIS positions</span>
              <h2>{located.length}</h2>
            </div>

            <div className="stat-card">
              <span>Satellite scenes</span>
              <h2>{scenes.length}</h2>
            </div>

            <div className="stat-card">
              <span>Recorded spills</span>
              <h2>{spills.length}</h2>
            </div>
          </div>

          <section className="panel">
            <h3>Satellite scene processing</h3>

            <DataTable
              columns={[
                { label: "Scene", key: "scene_id" },
                { label: "Platform", key: "satellite_name" },
                {
                  label: "Acquired",
                  render: (row) => formatDate(row.acquisition_time),
                },
                { label: "Status", key: "processing_status" },
                {
                  label: "VV asset",
                  render: (row) => (
                    <a
                      href={`${API_URL}/api/satellite/scenes/${encodeURIComponent(
                        row.scene_id
                      )}/download?polarization=vv`}
                    >
                      Download
                    </a>
                  ),
                },
                {
                  label: "VH asset",
                  render: (row) => (
                    <a
                      href={`${API_URL}/api/satellite/scenes/${encodeURIComponent(
                        row.scene_id
                      )}/download?polarization=vh`}
                    >
                      Download
                    </a>
                  ),
                },
              ]}
              rows={scenes}
              empty="No satellite scenes are stored."
            />
          </section>
        </>
      )}

      {/* REPORTS */}
      {name === "Reports" && (
        <section className="panel">
          <h3>Available data exports</h3>

          <p>
            Download the existing local candidate report or open
            its annotated preview.
          </p>

          <div className="report-actions">
            <a
              className="clear-filters"
              href={`${API_URL}/api/detections`}
              download="slicktrace-detection-report.json"
            >
              <Download size={16} /> Candidate report (JSON)
            </a>

            <a
              className="preview-link"
              href={`${API_URL}/api/detections/preview`}
              target="_blank"
              rel="noreferrer"
            >
              Annotated image preview
            </a>
          </div>

          <h3>Stored Sentinel-1 scenes</h3>

          <DataTable
            columns={[
              { label: "Scene", key: "scene_id" },
              { label: "Satellite", key: "satellite_name" },
              {
                label: "Acquired",
                render: (row) => formatDate(row.acquisition_time),
              },
              { label: "Status", key: "processing_status" },
              {
                label: "VV asset",
                render: (row) => (
                  <a
                    href={`${API_URL}/api/satellite/scenes/${encodeURIComponent(
                      row.scene_id
                    )}/download?polarization=vv`}
                  >
                    Download
                  </a>
                ),
              },
            ]}
            rows={scenes}
            empty="No stored scenes."
          />
        </section>
      )}

      {/* SETTINGS */}
      {name === "Settings" && (
        <section className="panel">
          <h3>Service connections</h3>

          <div className="connection-row">
            <Database size={20} />
            <div>
              <strong>Backend API</strong>
              <span>
                {data.health?.status === "healthy"
                  ? "Connected"
                  : "Unavailable"}
              </span>
            </div>
          </div>

          <div className="connection-row">
            <Database size={20} />
            <div>
              <strong>PostgreSQL</strong>
              <span>
                {data.db?.status === "connected"
                  ? `Connected · ${data.db.database}`
                  : "Unavailable"}
              </span>
            </div>
          </div>

          <div className="connection-row">
            <Satellite size={20} />
            <div>
              <strong>Copernicus STAC</strong>
              <span>
                {data.collections?.status === "success"
                  ? `Connected · ${data.collections.count} collection available`
                  : data.collections?.status === "unavailable"
                    ? "Unavailable"
                    : "Checking..."}
              </span>
            </div>
          </div>

          <p className="demo-note">
            Connection checks use the live API, database, and
            Copernicus collection endpoint. Credentials are managed
            in backend environment configuration.
          </p>
        </section>
      )}
    </section>
  );
}

function pageDescription(name) {
  return {
    "Maritime Monitoring":
      "Vessel positions from the latest AIS records.",
    "Oil Spill Detection":
      "Search satellite scenes, inspect preliminary SAR candidates, and review incidents.",
    "Drift Prediction":
      "Forecast spill movement when incident and environmental data are available.",
    "Vessel Attribution":
      "Inspect vessel records relevant to recorded spill incidents.",
    Analytics:
      "Counts derived from the connected database and local detection report.",
    Reports:
      "Download existing analysis output and inspect stored satellite scenes.",
    Settings:
      "Check backend, database, and Copernicus catalogue connections.",
  }[name] || "Slicktrace workspace";
}

function formatDate(value) {
  if (!value) return "—";

  const date = new Date(value);

  return Number.isNaN(date.getTime())
    ? "—"
    : date.toLocaleString();
}
