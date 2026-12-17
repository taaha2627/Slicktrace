
import { useState } from "react";
import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import Dashboard from "./pages/Dashboard";
import WorkspacePage from "./pages/WorkspacePage";
import "./App.css";

export default function App() {
  const [active, setActive] = useState("Overview");
  const [menuOpen, setMenuOpen] = useState(false);

  return (
    <div className="app-layout">
      <Sidebar active={active} setActive={(page) => { setActive(page); setMenuOpen(false); }} isOpen={menuOpen} />

      <main className="main-content">
        <Header onMenuToggle={() => setMenuOpen((open) => !open)} />
        {menuOpen && <button className="sidebar-backdrop" aria-label="Close navigation menu" onClick={() => setMenuOpen(false)} />}

        <div key={active} className="page-content page-enter">
          {active === "Overview" ? <Dashboard /> : <WorkspacePage name={active} />}
        </div>
      </main>
    </div>
  );
}
