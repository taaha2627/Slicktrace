
import {
  LayoutDashboard,
  Map,
  Satellite,
  Waves,
  Ship,
  ChartNoAxesCombined,
  FileText,
  Settings,
  WavesIcon
} from "lucide-react";

const menuItems = [
  { name: "Overview", icon: LayoutDashboard },
  { name: "Maritime Monitoring", icon: Map },
  { name: "Oil Spill Detection", icon: Satellite },
  { name: "Drift Prediction", icon: Waves },
  { name: "Vessel Attribution", icon: Ship },
  { name: "Analytics", icon: ChartNoAxesCombined },
  { name: "Reports", icon: FileText },
];

export default function Sidebar({ active, setActive, isOpen = false }) {
  return (
    <aside className={`sidebar ${isOpen ? "sidebar-open" : ""}`}>
      <div className="brand">
        <div className="brand-icon"><WavesIcon size={25}/></div>
        <div>
          <h2>SLICKTRACE</h2>
          <span>MARITIME INTELLIGENCE</span>
        </div>
      </div>

      <p className="nav-label">WORKSPACE</p>

      {menuItems.map(({ name, icon: Icon }) => (
        <button
          key={name}
          className={`nav-item ${active === name ? "active" : ""}`}
          onClick={() => setActive(name)}
        >
          <Icon size={19}/>
          <span>{name}</span>
        </button>
      ))}

      <div className="sidebar-bottom">
        <button className="nav-item" onClick={() => setActive("Settings")}>
          <Settings size={19}/>
          <span>Settings</span>
        </button>
        <div className="profile">
          <div className="avatar">ST</div>
          <div>
            <strong>Administrator</strong>
            <span>Slicktrace Account</span>
          </div>
        </div>
      </div>
    </aside>
  );
}
