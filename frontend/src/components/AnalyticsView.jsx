import { Activity, CheckCircle2, Clock3, Database, Gauge, Layers } from "lucide-react";

const AnalyticsView = ({ analytics, loading, onRefresh }) => {
  return (
    <section className="history-section" id="analytics-section">
      <div className="section-heading">
        <div>
          <span className="eyebrow">OPERATIONAL IMPACT</span>
          <h3>Measured execution analytics</h3>
          <p>
            Derived directly from your persisted workflows, execution runs, and inspected records.
          </p>
        </div>

        <button
          type="button"
          className="secondary-button compact-button"
          onClick={onRefresh}
          disabled={loading}
        >
          {loading ? "Refreshing..." : "Refresh metrics"}
        </button>
      </div>

      {loading && !analytics ? (
        <p className="muted-text">Loading operational analytics...</p>
      ) : !analytics ? (
        <p className="muted-text">Analytics are not available yet.</p>
      ) : (
        <>
          <div className="analytics-grid">
            <div className="overview-card">
              <div className="overview-card-icon">
                <Activity size={19} />
              </div>
              <span>Workflows executed</span>
              <strong>{analytics.total_executions}</strong>
              <small>
                {analytics.completed_executions} completed · {analytics.failed_executions} failed
              </small>
            </div>

            <div className="overview-card">
              <div className="overview-card-icon">
                <CheckCircle2 size={19} />
              </div>
              <span>Execution success rate</span>
              <strong>{analytics.success_rate_percent}%</strong>
              <small>Measured across {analytics.total_executions} run(s)</small>
            </div>

            <div className="overview-card">
              <div className="overview-card-icon">
                <Clock3 size={19} />
              </div>
              <span>Average duration</span>
              <strong>{analytics.avg_execution_duration_ms} ms</strong>
              <small>End-to-end Playwright execution time</small>
            </div>

            <div className="overview-card">
              <div className="overview-card-icon">
                <Database size={19} />
              </div>
              <span>Records processed</span>
              <strong>{analytics.total_records_processed}</strong>
              <small>Actual DOM table records inspected</small>
            </div>

            <div className="overview-card">
              <div className="overview-card-icon">
                <Layers size={19} />
              </div>
              <span>Saved templates</span>
              <strong>{analytics.templates_count}</strong>
              <small>{analytics.total_workflows} total workflows created</small>
            </div>

            <div className="overview-card estimate-card">
              <div className="overview-card-icon">
                <Gauge size={19} />
              </div>
              <span>
                Manual steps avoided <em className="estimate-tag">ESTIMATE</em>
              </span>
              <strong>{analytics.estimated_manual_steps_avoided}</strong>
              <small>
                Across {analytics.total_actions_executed} automated action(s)
              </small>
            </div>
          </div>

          <div className="methodology-note">
            <strong>Measurement &amp; estimation methodology:</strong>{" "}
            {analytics.estimation_methodology}
          </div>
        </>
      )}
    </section>
  );
};

export default AnalyticsView;
