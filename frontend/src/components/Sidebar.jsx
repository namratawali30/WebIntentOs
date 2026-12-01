
import {
  LayoutDashboard,
  History,
  Settings,
  Workflow,
  ShieldCheck
} from "lucide-react";

const Sidebar = () => {
  return (
    <aside className="sidebar">

      <div className="brand">
        <div className="brand-icon">
          <Workflow size={22} />
        </div>

        <div>
          <h2>WebIntentOS</h2>
          <span>Intent-based workflows</span>
        </div>
      </div>

      <div className="sidebar-section">
        <span className="sidebar-label">WORKSPACE</span>

        <nav>
          <a className="nav-link active" href="#overview">
            <LayoutDashboard size={18} />
            Overview
          </a>

          <a className="nav-link" href="#history">
            <History size={18} />
            Execution history
          </a>
        </nav>
      </div>

      <div className="sidebar-bottom">

        <div className="security-indicator">
          <ShieldCheck size={18} />

          <div>
            <strong>Controlled execution</strong>
            <span>Permission-aware workflows</span>
          </div>
        </div>

        <a className="nav-link" href="#settings">
          <Settings size={18} />
          Settings
        </a>

        <div className="sidebar-footer">
          WebIntentOS v1.0.0
        </div>

      </div>

    </aside>
  );
};

export default Sidebar;
