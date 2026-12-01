
import { useState } from "react";

import Sidebar from "./components/Sidebar";
import IntentInput from "./components/IntentInput";
import SuggestedWorkflows from "./components/SuggestedWorkflows";
import IntentResult from "./components/IntentResult";

import { Clock3, ShieldCheck, Workflow } from "lucide-react";

import { parseIntent } from "./services/api";

import "./App.css";

function App() {
  const [prompt, setPrompt] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  const handleIntentSubmit = async () => {
    setLoading(true);
    setError("");
    setResult(null);

    try {
      const data = await parseIntent(prompt.trim());
      setResult(data);
    } catch (err) {
      const message = err.response?.data?.detail;

      setError(
        typeof message === "string"
          ? message
          : "Unable to process your request. Check the backend connection."
      );
    } finally {
      setLoading(false);
    }
  };

  const handlePromptSelect = (selectedPrompt) => {
    setPrompt(selectedPrompt);
    setResult(null);
    setError("");
  };

  return (
    <div className="app-layout">
      <Sidebar />

      <main className="main-content" id="overview">

        <header className="topbar">
          <span className="breadcrumb">
            Workspace / Overview
          </span>

          <div className="topbar-status">
            <span className="status-dot"></span>
            System interface ready
          </div>
        </header>

        <section className="dashboard-content">

          <div className="welcome-section">
            <span className="eyebrow">
              INTELLIGENT WORKFLOW EXECUTION
            </span>

            <h1>Good afternoon.</h1>

            <p>
              Turn operational objectives into structured,
              controlled workflows.
            </p>
          </div>

          <IntentInput
            prompt={prompt}
            setPrompt={setPrompt}
            onSubmit={handleIntentSubmit}
            loading={loading}
          />

          {error && (
            <div className="error-message" role="alert">
              {error}
            </div>
          )}

          <SuggestedWorkflows
            onSelect={handlePromptSelect}
          />

          {result && (
            <IntentResult result={result} />
          )}

          <section className="overview-section">

            <div className="section-heading">
              <div>
                <h3>Workflow overview</h3>
                <p>Your workspace at a glance.</p>
              </div>
            </div>

            <div className="overview-grid">

              <div className="overview-card">
                <div className="overview-card-icon">
                  <Workflow size={19} />
                </div>

                <span>Workflows executed</span>
                <strong>0</strong>
                <small>Since workspace creation</small>
              </div>

              <div className="overview-card">
                <div className="overview-card-icon">
                  <Clock3 size={19} />
                </div>

                <span>Pending workflows</span>
                <strong>0</strong>
                <small>Awaiting execution</small>
              </div>

              <div className="overview-card">
                <div className="overview-card-icon">
                  <ShieldCheck size={19} />
                </div>

                <span>Permission status</span>
                <strong className="status-text">
                  Protected
                </strong>

                <small>
                  Controlled execution architecture
                </small>
              </div>

            </div>

          </section>

          <footer className="dashboard-footer">
            WebIntentOS · Intent to execution
          </footer>

        </section>

      </main>
    </div>
  );
}

export default App;