
import { Menu } from "lucide-react";

export default function Header({ onMenuToggle }) {
  return (
    <header className="topbar">
      <div className="topbar-leading"><button className="menu-toggle" aria-label="Open navigation menu" onClick={onMenuToggle}><Menu size={20} /></button><span className="topbar-label">Marine surveillance workspace</span></div>
      <div className="header-actions"><div className="top-avatar" aria-label="Slicktrace">ST</div></div>
    </header>
  );
}
