
import { useEffect, useState } from "react";
import {
  MapContainer,
  TileLayer,
  Marker,
  Popup,
  CircleMarker,
  GeoJSON,
} from "react-leaflet";
import L from "leaflet";
import "leaflet/dist/leaflet.css";

const API_URL = import.meta.env.VITE_API_URL || "";

const createVesselIcon = (selected) =>
  L.divIcon({
    className: "vessel-marker",
    html: `<div style="background:${
      selected ? "#f59e0b" : "#2563eb"
    };color:white;width:34px;height:34px;border-radius:50%;display:flex;align-items:center;justify-content:center;border:3px solid white;box-shadow:0 2px 8px #64748b;font-size:16px">🚢</div>`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
  });

export default function MonitoringMap({
  vessels = [],
  candidates = [],
  selectedVessel,
  onSelectVessel,
}) {
  const [candidateGeoJSON, setCandidateGeoJSON] = useState(null);

  useEffect(() => {
    let active = true;

    const loadGeoJSON = async () => {
      try {
        const response = await fetch(`${API_URL}/api/detections/geojson`);

        if (!response.ok) {
          throw new Error(`GeoJSON request failed: ${response.status}`);
        }

        const data = await response.json();

        if (active) {
          setCandidateGeoJSON(data);
        }
      } catch (error) {
        console.error("Failed to load SAR candidate polygons:", error);
      }
    };

    loadGeoJSON();

    return () => {
      active = false;
    };
  }, []);

  const locatedVessels = vessels.filter(
    (vessel) =>
      Number.isFinite(vessel.latitude) &&
      Number.isFinite(vessel.longitude),
  );

  const locatedCandidates = candidates.filter(
    (candidate) =>
      Number.isFinite(candidate.latitude) &&
      Number.isFinite(candidate.longitude),
  );

  const mapPoints = locatedCandidates.length
    ? locatedCandidates
    : locatedVessels;

  const center = mapPoints.length
    ? [
        mapPoints.reduce((sum, point) => sum + point.latitude, 0) /
          mapPoints.length,
        mapPoints.reduce((sum, point) => sum + point.longitude, 0) /
          mapPoints.length,
      ]
    : [18, 83];

  const polygonStyle = () => ({
    color: "#dc2626",
    weight: 2,
    fillColor: "#ef4444",
    fillOpacity: 0.22,
  });

  const onPolygonFeature = (feature, layer) => {
    const properties = feature.properties || {};

    const rank =
      properties.candidate_rank ??
      properties.candidate_rank_number ??
      "Unknown";

    const score =
      properties.ranking_score ??
      properties.experimental_score ??
      "Unknown";

    const area = properties.area_km2 ?? "Unknown";

    layer.bindPopup(`
      <div>
        <strong>SAR Oil Spill Candidate</strong><br/>
        Rank: ${rank}<br/>
        Experimental score: ${score}<br/>
        Area: ${area} km²<br/>
        <em>Experimental anomaly. Not a confirmed spill.</em>
      </div>
    `);
  };

  return (
    <div className="interactive-map">
      <MapContainer
        key={center.join(",")}
        center={center}
        zoom={6}
        scrollWheelZoom
        style={{ height: "100%", width: "100%" }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {/* SAR candidate polygon footprints */}
        {candidateGeoJSON && (
          <GeoJSON
            key="sar-candidate-polygons"
            data={candidateGeoJSON}
            style={polygonStyle}
            onEachFeature={onPolygonFeature}
          />
        )}

        {/* Vessel markers */}
        {locatedVessels.map((vessel) => (
          <Marker
            key={vessel.id}
            position={[vessel.latitude, vessel.longitude]}
            icon={createVesselIcon(selectedVessel?.id === vessel.id)}
            eventHandlers={{
              click: () => onSelectVessel?.(vessel),
            }}
          >
            <Popup>
              <strong>{vessel.name}</strong>
              <br />
              MMSI: {vessel.mmsi}
              <br />
              Type: {vessel.type}
              <br />
              Speed: {vessel.speed ?? "Unknown"} knots
              <br />
              Status: {vessel.status}
            </Popup>
          </Marker>
        ))}

        {/* SAR candidate center markers */}
        {locatedCandidates.map((candidate, index) => (
          <CircleMarker
            key={`candidate-${candidate.id ?? index}`}
            center={[candidate.latitude, candidate.longitude]}
            radius={7}
            pathOptions={{
              color: "#dc2626",
              fillColor: "#ef4444",
              fillOpacity: 0.85,
              weight: 2,
            }}
          >
            <Popup>
              <strong>SAR Candidate {index + 1}</strong>
              <br />
              Experimental ranking score: {candidate.ranking_score}
              <br />
              Center: {candidate.latitude}, {candidate.longitude}
              <br />
              <em>Review candidate; this is not a confirmed spill.</em>
            </Popup>
          </CircleMarker>
        ))}

        {/* Selected vessel highlight */}
        {selectedVessel &&
          Number.isFinite(selectedVessel.latitude) &&
          Number.isFinite(selectedVessel.longitude) && (
            <CircleMarker
              center={[
                selectedVessel.latitude,
                selectedVessel.longitude,
              ]}
              radius={19}
              pathOptions={{
                color: "#f59e0b",
                fillOpacity: 0,
                weight: 3,
              }}
            />
          )}
      </MapContainer>
    </div>
  );
}
