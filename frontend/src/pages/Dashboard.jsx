import { lazy, Suspense, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Gauge,
  MapPin,
  Navigation,
  Search,
  Ship,
  Satellite,
  X,
} from "lucide-react";
import StatCard from "../components/StatCard";
import { fetchDetections, fetchVessels } from "../data/vessels.js";

const MonitoringMap = lazy(() => import("../components/MonitoringMap"));

const API_URL = import.meta.env.VITE_API_URL || "";

export default function Dashboard() {
  const [vessels, setVessels] = useState([]);
  const [candidates, setCandidates] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [detectionError, setDetectionError] = useState("");
  const [apiStatus, setApiStatus] = useState("checking");
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("All");
  const [statusFilter, setStatusFilter] = useState("All");
  const [selectedVessel, setSelectedVessel] = useState(null);

  useEffect(() => {
    let active = true;
    Promise.allSettled([
      fetchVessels(),
      fetchDetections(),
      fetch(`${API_URL}/health`).then((response) => {
        if (!response.ok) throw new Error("Health check failed");
        return response.json();
      }),
    ]).then(([vesselResult, detectionResult, healthResult]) => {
      if (!active) return;
      if (vesselResult.status === "fulfilled") setVessels(vesselResult.value);
      else setLoadError("Unable to load vessel records. Check the backend and database connection.");
      if (detectionResult.status === "fulfilled") setCandidates(detectionResult.value.candidates || []);
      else setDetectionError("The local SAR candidate report could not be loaded.");
      setApiStatus(healthResult.status === "fulfilled" && healthResult.value.status === "healthy" ? "connected" : "unavailable");
      setLoading(false);
    });
    return () => { active = false; };
  }, []);

  const filteredVessels = useMemo(() => vessels.filter((vessel) => {
    const matchesSearch = (vessel.name || "").toLowerCase().includes(search.toLowerCase()) ||
      String(vessel.mmsi || "").includes(search);
    return matchesSearch && (typeFilter === "All" || vessel.type === typeFilter) &&
      (statusFilter === "All" || vessel.status === statusFilter);
  }), [vessels, search, typeFilter, statusFilter]);

  const locatedVessels = filteredVessels.filter(
    (vessel) => Number.isFinite(vessel.latitude) && Number.isFinite(vessel.longitude),
  );
  const movingVessels = vessels.filter((vessel) => vessel.status === "Underway").length;
  const topCandidates = candidates.slice(0, 5);

  return (
    <div className="dashboard">
      <div className="welcome-row">
        <div>
          <h1>Dashboard Overview</h1>
          <p>Marine activity and preliminary satellite detections.</p>
        </div>
        <span className={`live-status ${apiStatus === "unavailable" ? "offline-status" : ""}`}><span aria-hidden="true">●</span> {apiStatus === "checking" ? "Connecting…" : apiStatus === "connected" ? "API connected" : "API unavailable"}</span>
      </div>

      <div className="stats-grid">
        <StatCard title="Vessels in database" value={loading ? "—" : String(vessels.length)} icon={Ship} color="blue" trend="Latest AIS records" />
        <StatCard title="With AIS position" value={loading ? "—" : String(vessels.filter((v) => Number.isFinite(v.latitude) && Number.isFinite(v.longitude)).length)} icon={MapPin} color="teal" trend="Position available" />
        <StatCard title="Moving vessels" value={loading ? "—" : String(movingVessels)} icon={Navigation} color="orange" trend="Speed above 0.5 kn" />
        <StatCard title="SAR candidates" value={detectionError ? "—" : String(candidates.length)} icon={Satellite} color="red" trend="Experimental ranking" />
      </div>

      <div className="dashboard-grid">
        <section className="panel">
          <h3>Preliminary SAR candidates</h3>
          <p>Dark backscatter regions ranked for review. Scores are not oil probabilities.</p>
          {detectionError ? (
            <p className="empty-state">{detectionError}</p>
          ) : topCandidates.length ? (
            <>
              <div className="candidate-list">
                {topCandidates.map((candidate, index) => (
                  <div className="candidate-row" key={`${candidate.x}-${candidate.y}-${index}`}>
                    <span className="candidate-rank">{index + 1}</span>
                    <div><strong>Candidate {index + 1}</strong><span>{candidate.area_pixels.toLocaleString()} pixels · {candidate.width} × {candidate.height}</span></div>
                    <b>{candidate.ranking_score.toFixed(1)}</b>
                  </div>
                ))}
              </div>
              <a className="preview-link" href={`${API_URL}/api/detections/preview`} target="_blank" rel="noreferrer">Open annotated SAR preview</a>
            </>
          ) : <p className="empty-state">No local SAR candidate report is available yet.</p>}
        </section>

        <section className="panel">
          <h3>Maritime monitoring</h3>
          <p>Latest AIS positions from the vessel database.</p>
          <div className="map-legend"><span><i className="legend-dot vessel-dot" />Vessels ({locatedVessels.length})</span><span><i className="legend-dot spill-dot" />SAR candidates ({candidates.filter((candidate) => Number.isFinite(candidate.latitude) && Number.isFinite(candidate.longitude)).slice(0, 10).length})</span><span><i className="legend-dot selected-dot" />Selected vessel</span></div>
          <Suspense fallback={<div className="interactive-map map-loading">Loading map…</div>}><MonitoringMap vessels={locatedVessels} candidates={candidates.filter((candidate) => Number.isFinite(candidate.latitude) && Number.isFinite(candidate.longitude)).slice(0, 10)} selectedVessel={selectedVessel} onSelectVessel={setSelectedVessel} /></Suspense>
        </section>
      </div>

      <section className="panel vessel-panel">
        <div className="vessel-heading">
          <div><h3>Vessel tracking</h3><p>Latest recorded positions and vessel details.</p></div>
          <span className="vessel-count">{loading ? "Loading…" : `${filteredVessels.length} vessels`}</span>
        </div>
        <div className="filter-bar">
          <label className="vessel-search"><Search size={18} /><input aria-label="Search vessel name or MMSI" placeholder="Search vessel name or MMSI…" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
          <select aria-label="Filter by vessel type" value={typeFilter} onChange={(event) => setTypeFilter(event.target.value)}><option value="All">All vessel types</option>{[...new Set(vessels.map((v) => v.type).filter(Boolean))].sort().map((type) => <option key={type}>{type}</option>)}</select>
          <select aria-label="Filter by speed status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="All">All speed statuses</option><option value="Underway">Underway</option><option value="Stopped">Stopped</option><option value="Unknown">Unknown</option></select>
          <button className="clear-filters" onClick={() => { setSearch(""); setTypeFilter("All"); setStatusFilter("All"); setSelectedVessel(null); }}>Clear filters</button>
        </div>
        <div className="table-scroll"><table className="vessel-table">
          <thead><tr><th>Vessel name</th><th>MMSI</th><th>Type</th><th>Speed</th><th>Heading</th><th>Status</th><th>Flag</th><th>Action</th></tr></thead>
          <tbody>
            {loading && <tr><td colSpan="8" className="empty-state">Loading vessels from database…</td></tr>}
            {!loading && loadError && <tr><td colSpan="8" className="empty-state">{loadError}</td></tr>}
            {!loading && !loadError && filteredVessels.map((vessel) => (
              <tr key={vessel.id} className={selectedVessel?.id === vessel.id ? "selected-row" : ""}>
                <td className="vessel-name"><Ship size={17} />{vessel.name}</td><td>{vessel.mmsi || "—"}</td><td>{vessel.type}</td>
                <td>{vessel.speed == null ? "—" : `${vessel.speed} kn`}</td><td>{vessel.heading == null ? "—" : `${vessel.heading}°`}</td>
                <td><span className={`status ${vessel.status === "Stopped" ? "warning" : vessel.status === "Underway" ? "success" : "info"}`}>{vessel.status}</span></td><td>{vessel.flag || "—"}</td>
                <td><button className="view-vessel" onClick={() => setSelectedVessel(vessel)}>View</button></td>
              </tr>
            ))}
            {!loading && !loadError && filteredVessels.length === 0 && <tr><td colSpan="8" className="empty-state">No vessels match your search.</td></tr>}
          </tbody>
        </table></div>
        {selectedVessel && <div className="vessel-details">
          <div className="details-header"><div><span className="details-label">SELECTED VESSEL</span><h3>{selectedVessel.name}</h3><p>MMSI: {selectedVessel.mmsi || "Not provided"} · {selectedVessel.flag || "Flag unknown"}</p></div><button className="close-details" aria-label="Close vessel details" onClick={() => setSelectedVessel(null)}><X size={19} /></button></div>
          <div className="details-grid">
            <div className="detail-item"><Gauge size={19} /><span>Speed</span><strong>{selectedVessel.speed == null ? "Not available" : `${selectedVessel.speed} knots`}</strong></div>
            <div className="detail-item"><Navigation size={19} /><span>Heading</span><strong>{selectedVessel.heading == null ? "Not available" : `${selectedVessel.heading}°`}</strong></div>
            <div className="detail-item"><MapPin size={19} /><span>Coordinates</span><strong>{selectedVessel.latitude == null || selectedVessel.longitude == null ? "AIS coordinates not available" : `${selectedVessel.latitude}, ${selectedVessel.longitude}`}</strong></div>
            <div className="detail-item"><AlertTriangle size={19} /><span>Last recorded</span><strong>{selectedVessel.recordedAt ? new Date(selectedVessel.recordedAt).toLocaleString() : "Not provided"}</strong></div>
          </div>
          <p className="demo-note">Speed status is inferred from the latest stored AIS speed. Pollution attribution and risk scoring are not connected.</p>
        </div>}
      </section>
    </div>
  );
}
