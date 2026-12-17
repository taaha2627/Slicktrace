export default function StatCard({ title, value, icon: Icon, color, trend }) {
  return (
    <div className="stat-card">
      <div className="stat-header">
        <span>{title}</span>
        <div className={`stat-icon ${color}`}><Icon size={21} /></div>
      </div>
      <h2>{value}</h2>
      <p className="stat-trend">{trend}</p>
    </div>
  );
}
