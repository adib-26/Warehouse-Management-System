import { NavLink } from "react-router-dom";
import { motion as Motion } from "motion/react";
import { useAuth } from "./AuthContext";
import { ease } from "./motionTokens";

function NavItem({ to, children, onNavigate, tapeId }) {
  return (
    <NavLink to={to} className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`} onClick={onNavigate}>
      {({ isActive }) => (
        <>
          {isActive && (
            <Motion.span
              className="nav-item__tape"
              layoutId={tapeId}
              transition={{ type: "spring", stiffness: 520, damping: 42, mass: 0.7, ease }}
            />
          )}
          <span className="nav-item__label">{children}</span>
        </>
      )}
    </NavLink>
  );
}

export default function Sidebar({ onNavigate, tapeId = "nav-tape" }) {
  const { user, can, logout } = useAuth();
  const handleNavigate = () => onNavigate?.();

  return (
    <nav aria-label="Primary navigation" style={{ display: "flex", flexDirection: "column" }}>
      {can("reports", "read") && (
        <div className="sidebar-section">
          <div className="sidebar-label">Overview</div>
          <NavItem to="/dashboard" tapeId={tapeId} onNavigate={handleNavigate}>Dashboard</NavItem>
        </div>
      )}

      {(can("products", "read") || can("stock", "read")) && (
        <div className="sidebar-section">
          <div className="sidebar-label">Inventory</div>
          {can("products", "read") && (
            <NavItem to="/products" tapeId={tapeId} onNavigate={handleNavigate}>Products</NavItem>
          )}
          {can("stock", "read") && (
            <NavItem to="/stock" tapeId={tapeId} onNavigate={handleNavigate}>Stock Adjust</NavItem>
          )}
        </div>
      )}

      {(can("inbound", "read") || can("outbound", "read") || can("suppliers", "read") || can("customers", "read")) && (
        <div className="sidebar-section">
          <div className="sidebar-label">Supply Chain</div>
          {can("inbound", "read") && (
            <NavItem to="/inbound" tapeId={tapeId} onNavigate={handleNavigate}>Inbound</NavItem>
          )}
          {can("outbound", "read") && (
            <NavItem to="/outbound" tapeId={tapeId} onNavigate={handleNavigate}>Outbound</NavItem>
          )}
          {can("suppliers", "read") && (
            <NavItem to="/suppliers" tapeId={tapeId} onNavigate={handleNavigate}>Suppliers</NavItem>
          )}
          {can("customers", "read") && (
            <NavItem to="/customers" tapeId={tapeId} onNavigate={handleNavigate}>Customers</NavItem>
          )}
        </div>
      )}

      {can("reports", "read") && (
        <div className="sidebar-section">
          <div className="sidebar-label">Reports</div>
          <NavItem to="/activity" tapeId={tapeId} onNavigate={handleNavigate}>Activity Log</NavItem>
          <NavItem to="/demand" tapeId={tapeId} onNavigate={handleNavigate}>Demand Dashboard</NavItem>
          <NavItem to="/forecasts" tapeId={tapeId} onNavigate={handleNavigate}>Forecasts</NavItem>
          <NavItem to="/audit" tapeId={tapeId} onNavigate={handleNavigate}>Audit Log</NavItem>
        </div>
      )}

      {can("admin", "read") && (
        <div className="sidebar-section">
          <div className="sidebar-label">Administration</div>
          <NavItem to="/users" tapeId={tapeId} onNavigate={handleNavigate}>Users</NavItem>
          <NavItem to="/permissions" tapeId={tapeId} onNavigate={handleNavigate}>Permissions</NavItem>
          {can("outbound", "read") && (
            <NavItem to="/warehouses" tapeId={tapeId} onNavigate={handleNavigate}>Warehouses</NavItem>
          )}
        </div>
      )}

      <div className="sidebar-section" style={{ marginTop: "auto", borderTop: "1px solid var(--border)", paddingTop: 12 }}>
        <div style={{ padding: "4px 12px 10px" }}>
          <div style={{ fontWeight: 600, fontSize: "0.8125rem" }}>{user?.full_name || user?.username}</div>
          <div className="muted" style={{ fontSize: "0.7rem", textTransform: "capitalize" }}>{user?.role}</div>
        </div>
        <button className="nav-item" onClick={logout} style={{ width: "100%", background: "none", border: "none", cursor: "pointer", textAlign: "left", fontFamily: "inherit" }}>
          Sign Out
        </button>
      </div>
    </nav>
  );
}
