import axios from "axios";

const API_URL = import.meta.env.VITE_API_URL || "";

export async function fetchVessels() {
  const response = await axios.get(`${API_URL}/api/vessels`);

  return response.data.map((vessel) => ({
    id: vessel.id,
    name: vessel.vessel_name || "Unknown",
    mmsi: vessel.mmsi,
    type: vessel.vessel_type || "Unknown",
    speed: vessel.speed_knots == null ? null : Number(vessel.speed_knots),
    heading: vessel.heading == null ? null : Number(vessel.heading),
    status:
      vessel.speed_knots == null
        ? "Unknown"
        : Number(vessel.speed_knots) <= 0.5
          ? "Stopped"
          : "Underway",
    risk: "Unclassified",
    latitude: vessel.latitude == null ? null : Number(vessel.latitude),
    longitude: vessel.longitude == null ? null : Number(vessel.longitude),
    destination: "Not provided",
    recordedAt: vessel.recorded_at,
    flag: vessel.flag_country,
  }));
}

export async function fetchDetections() {
  const response = await axios.get(`${API_URL}/api/detections`);
  return response.data;
}
