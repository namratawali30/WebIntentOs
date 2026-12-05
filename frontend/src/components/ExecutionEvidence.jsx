import { useState } from "react";
import { CheckCircle2, Code2, Download, FileCheck2, ShieldAlert, ShieldCheck } from "lucide-react";

const formatLabel = (value) =>
  String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());

const ExecutionEvidence = ({ execution }) => {
  const [showRaw, setShowRaw] = useState(false);

  if (!execution) return null;

  const evidence = execution.evidence;
  const sourceRecords = evidence?.source_records || [];
  const columns = sourceRecords.length > 0 ? Object.keys(sourceRecords[0]) : [];
  const appliedFilters = evidence?.applied_filters || {};

  const summaryResults = (execution.results || []).filter(
    (item) =>
      item.total_amount !== undefined ||
      item.report !== undefined ||
      item.transaction_count !== undefined
  );

  const handleDownloadJson = () => {
    const blob = new Blob([JSON.stringify(execution, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `webintentos-evidence-${execution.execution_id}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="execution-result">
      <div className="execution-result-heading">
        <div>
          <span className="eyebrow">EVIDENCE-BACKED EXECUTION</span>
          <h3>Execution audit & verified evidence</h3>
        </div>

        <div className="evidence-header-actions">
          <button
            type="button"
            className="secondary-button compact-button"
            onClick={handleDownloadJson}
          >
            <Download size={14} />
            Export evidence
          </button>

          <span className={`execution-status ${execution.status}`}>
            {formatLabel(execution.status)}
          </span>
        </div>
      </div>

      <div className="execution-metadata">
        <div>
          <span>Execution ID</span>
          <strong>{execution.execution_id}</strong>
        </div>

        <div>
          <span>Duration</span>
          <strong>
            {evidence?.total_duration_ms
              ? `${evidence.total_duration_ms} ms`
              : "Recorded"}
          </strong>
        </div>

        <div>
          <span>Records inspected</span>
          <strong>{evidence?.source_records_count ?? 0}</strong>
        </div>

        <div>
          <span>Started</span>
          <strong>
            {execution.started_at
              ? new Date(execution.started_at).toLocaleString()
              : "Not available"}
          </strong>
        </div>

        <div>
          <span>Finished</span>
          <strong>
            {execution.finished_at
              ? new Date(execution.finished_at).toLocaleString()
              : "Not available"}
          </strong>
        </div>

        <div>
          <span>Verified origin</span>
          <strong>{evidence?.target_url || "Mock operations dashboard"}</strong>
        </div>
      </div>

      {Object.keys(appliedFilters).length > 0 && (
        <div className="evidence-section">
          <h4>Applied filters</h4>
          <div className="filter-pills">
            {Object.entries(appliedFilters).map(([key, value]) => (
              <span className="filter-pill" key={key}>
                {formatLabel(key)}: <strong>{String(value)}</strong>
              </span>
            ))}
          </div>
        </div>
      )}

      {summaryResults.length > 0 && (
        <div className="evidence-section">
          <h4>Verified report metrics</h4>
          <div className="summary-metrics-grid">
            {summaryResults.map((res, idx) => {
              const payload = res.report ? res.report : res;
              return (
                <div className="summary-metric-card" key={`${res.action}-${idx}`}>
                  <div className="summary-metric-title">
                    <FileCheck2 size={15} />
                    <strong>{formatLabel(res.action)}</strong>
                  </div>
                  <div className="summary-kv-list">
                    {Object.entries(payload)
                      .filter(([k]) => k !== "action")
                      .map(([k, v]) => (
                        <div className="summary-kv" key={k}>
                          <span>{formatLabel(k)}</span>
                          <strong>
                            {typeof v === "object" && v !== null
                              ? Object.entries(v)
                                  .map(([sk, sv]) => `${sk}: ${sv}`)
                                  .join(", ")
                              : String(v)}
                          </strong>
                        </div>
                      ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {evidence && (
        <div className="evidence-section">
          <h4>Source records inspected ({sourceRecords.length})</h4>
          {sourceRecords.length === 0 ? (
            <p className="muted-text">
              No individual row records were attached (0 matched or aggregate-only report).
            </p>
          ) : (
            <div className="evidence-table-wrap">
              <table className="evidence-table">
                <thead>
                  <tr>
                    {columns.map((col) => (
                      <th key={col}>{formatLabel(col)}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {sourceRecords.map((row, idx) => (
                    <tr key={idx}>
                      {columns.map((col) => (
                        <td key={col}>{row[col]}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {evidence?.verification && (
        <div className="evidence-section">
          <div className="verification-header-row">
            <h4>Independent state verification</h4>
            <span
              className={`verification-pill ${
                evidence.verification.passed ? "passed" : "failed"
              }`}
            >
              <ShieldCheck size={13} />
              {evidence.verification.passed
                ? "Verification Passed"
                : "Verification Failed"}
            </span>
          </div>

          <div className="verification-checks-list">
            {evidence.verification.checks.map((chk, idx) => (
              <div
                className={`verification-check-item ${chk.passed ? "ok" : "fail"}`}
                key={`${chk.name}-${idx}`}
              >
                <strong>{formatLabel(chk.name)}</strong>
                <span>{chk.detail}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {evidence?.step_evidence?.length > 0 && (
        <div className="evidence-section">
          <h4>Step-level provenance</h4>
          <div className="step-evidence-list">
            {evidence.step_evidence.map((step, index) => (
              <div className="step-evidence-item" key={`${step.action}-${index}`}>
                <div className="step-evidence-top">
                  <div className="step-evidence-name">
                    <CheckCircle2 size={15} />
                    <strong>{formatLabel(step.action)}</strong>
                  </div>
                  <span>
                    {step.records_count} record(s) · {step.duration_ms} ms
                  </span>
                </div>
                <p>{step.summary}</p>
                {step.selectors_used?.length > 0 && (
                  <div className="selector-chips">
                    {step.selectors_used.map((sel) => (
                      <code key={sel}>{sel}</code>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {execution.error_message && (
        <div className="error-message" role="alert">
          <div className="exception-inline">
            <ShieldAlert size={16} />
            <div>
              {execution.exception_type && (
                <strong>
                  [{formatLabel(execution.exception_type)}]{" "}
                </strong>
              )}
              {execution.failed_step && (
                <span>
                  (Step: <code>{execution.failed_step}</code>){" "}
                </span>
              )}
              {execution.error_message}
            </div>
          </div>
        </div>
      )}

      {execution.logs?.length > 0 && (
        <div className="execution-logs">
          <h4>Execution audit logs</h4>

          {execution.logs.map((log, index) => (
            <div className="execution-log" key={index}>
              <span className={`log-level ${log.level.toLowerCase()}`}>
                {log.level}
              </span>

              <span>{log.action}</span>
              <p>{log.message}</p>

              <small>
                {new Date(log.timestamp).toLocaleTimeString()}
              </small>
            </div>
          ))}
        </div>
      )}

      {execution.results?.length > 0 && (
        <div className="raw-toggle-wrap">
          <button
            type="button"
            className="secondary-button compact-button"
            onClick={() => setShowRaw((prev) => !prev)}
          >
            <Code2 size={14} />
            {showRaw ? "Hide raw action payload" : "Inspect raw action payload"}
          </button>

          {showRaw && (
            <div className="execution-action-result">
              <pre>{JSON.stringify(execution.results, null, 2)}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
};

export default ExecutionEvidence;
