import {
  BarChart3,
  BookmarkCheck,
  History,
  KeyRound,
  LayoutDashboard,
  LogOut,
  ShieldAlert,
  ShieldCheck,
  Workflow,
} from "lucide-react";

import { getMockOperationsUrl } from "../services/api";

const Sidebar = ({ user, onLogout, busy, activeView, onSelectView }) => {
  const navItems = [
    { id: "overview", label: "Workflow builder", icon: LayoutDashboard },
    { id: "integrations", label: "Integrations & Razorpay", icon: KeyRound },
    { id: "governance", label: "Governance & Audit", icon: ShieldAlert },
    { id: "templates", label: "Workflow templates", icon: BookmarkCheck },
    { id: "analytics", label: "Operational analytics", icon: BarChart3 },
    { id: "history", label: "Execution history", icon: History },
  ];

  const mockOpsUrl = getMockOperationsUrl();

  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-icon">
          <Workflow size={22} />
        </div>

        <div>
          <h2>WebIntentOS</h2>
          <span>Explainable workflow OS</span>
        </div>
      </div>

      <div className="sidebar-section">
        <span className="sidebar-label">WORKSPACE</span>

        <nav>
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-link nav-button ${
                  activeView === item.id ? "active" : ""
                }`}
                onClick={() => onSelectView(item.id)}
              >
                <Icon size={18} />
                {item.label}
              </button>
            );
          })}
        </nav>
      </div>

      <div className="sidebar-bottom">
        <div className="security-indicator">
          <ShieldCheck size={18} />

          <div>
            <strong>Zero-trust automation</strong>
            <span>Registry &amp; approval enforced</span>
          </div>
        </div>

        <a
          className="nav-link"
          href={mockOpsUrl}
          target="_blank"
          rel="noopener noreferrer nofollow"
        >
          <Workflow size={18} />
          Mock operations site
        </a>

        {user && (
          <div className="sidebar-user">
            <span>Signed in as</span>
            <strong title={user.email}>{user.email}</strong>
          </div>
        )}

        {onLogout && (
          <button
            type="button"
            className="nav-link sidebar-logout"
            onClick={onLogout}
            disabled={busy}
          >
            <LogOut size={18} />
            Sign out
          </button>
        )}

        <div className="sidebar-footer">
          WebIntentOS v1.2.0
        </div>
      </div>
    </aside>
  );
};

export default Sidebar;
