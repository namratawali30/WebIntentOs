import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";

import {
  formatApiError,
  listAuditEvents,
  listReconciliations,
  reconcileExecution,
  verifyAuditChain,
} from "../services/api";

const GovernanceView = () => {
  const [reconciliations, setReconciliations] = useState([]);
  const [auditEvents, setAuditEvents] = useState([]);
  const [chainStatus, setChainStatus] = useState(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const loadGovernanceData = useCallback(async () => {
    setBusy(true);
    setError("");
    try {
      const [reconRows, events, verification] = await Promise.all([
        listReconciliations(),
        listAuditEvents(100),
        verifyAuditChain(),
      ]);
      setReconciliations(Array.isArray(reconRows) ? reconRows : []);
      setAuditEvents(Array.isArray(events) ? events : []);
      setChainStatus(verification || null);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    const fetchInitial = async () => {
      try {
        const [reconRows, events, verification] = await Promise.all([
          listReconciliations(),
          listAuditEvents(100),
          verifyAuditChain(),
        ]);
        if (active) {
          setReconciliations(Array.isArray(reconRows) ? reconRows : []);
          setAuditEvents(Array.isArray(events) ? events : []);
          setChainStatus(verification || null);
        }
      } catch (err) {
        if (active) {
          setError(formatApiError(err));
        }
      }
    };
    fetchInitial();
    return () => {
      active = false;
    };
  }, []);

  const handleReconcile = async (reconciliationId) => {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await reconcileExecution(reconciliationId);
      setNotice(
        `Reconciliation ${updated.reconciliation_id} resolved with status: ${updated.status}.`
      );
      await loadGovernanceData();
    } catch (err) {
      setError(formatApiError(err));
      setBusy(false);
    }
  };

  return (
    <section className="governance-view" id="governance-section">
      <div className="welcome-section">
        <span className="eyebrow">RECONCILIATION &amp; TAMPER-EVIDENT AUDIT</span>
        <h1>Governance &amp; Audit Ledger</h1>
        <p>
          Resolve uncertain provider outcomes safely without blind retries and verify the integrity of the SHA-256 hash-chained audit trail.
        </p>
      </div>

      {error && <div className="error-message" role="alert">{error}</div>}
      {notice && <div className="notice-message" role="status">{notice}</div>}

      <div className="ops-panel">
        <div className="panel-header-row">
          <h3>Reconciliation queue</h3>
          <button
            type="button"
            className="secondary-button compact-button"
            onClick={loadGovernanceData}
            disabled={busy}
          >
            <RefreshCw size={14} />
            Refresh
          </button>
        </div>

        {reconciliations.length === 0 ? (
          <p className="muted-text">No pending or historical reconciliation records.</p>
        ) : (
          <div className="compact-table-wrap">
            <table className="compact-table">
              <thead>
                <tr>
                  <th>Reconciliation ID</th>
                  <th>Action &amp; Resource</th>
                  <th>Status</th>
                  <th>Reason</th>
                  <th>Control</th>
                </tr>
              </thead>
              <tbody>
                {reconciliations.map((rec) => (
                  <tr key={rec.reconciliation_id}>
                    <td><code>{rec.reconciliation_id}</code></td>
                    <td>
                      <code>{rec.action_id}</code>
                      {rec.resource_id ? ` · ${rec.resource_id}` : ""}
                    </td>
                    <td>
                      <span className={`cap-pill cap-${rec.status}`}>{rec.status}</span>
                    </td>
                    <td>{rec.reason}</td>
                    <td>
                      {rec.status === "pending" ? (
                        <button
                          type="button"
                          className="primary-button compact-button"
                          onClick={() => handleReconcile(rec.reconciliation_id)}
                          disabled={busy}
                        >
                          Reconcile now
                        </button>
                      ) : (
                        <span className="muted-text">Resolved</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="ops-panel">
        <div className="panel-header-row">
          <h3>Hash-chained audit ledger</h3>
          {chainStatus && (
            <span
              className={`verification-pill ${
                chainStatus.chain_valid ? "passed" : "failed"
              }`}
            >
              {chainStatus.chain_valid ? (
                <CheckCircle2 size={14} />
              ) : (
                <ShieldAlert size={14} />
              )}
              {chainStatus.chain_valid
                ? `SHA-256 Chain Verified (${chainStatus.events_verified} events)`
                : "Audit Chain Integrity Violation"}
            </span>
          )}
        </div>

        {auditEvents.length === 0 ? (
          <p className="muted-text">No audit events recorded for this account yet.</p>
        ) : (
          <div className="compact-table-wrap">
            <table className="compact-table">
              <thead>
                <tr>
                  <th>Seq</th>
                  <th>Event</th>
                  <th>Resource</th>
                  <th>Event Hash</th>
                  <th>Timestamp (UTC)</th>
                </tr>
              </thead>
              <tbody>
                {auditEvents.map((evt) => (
                  <tr key={evt.event_id}>
                    <td>#{evt.sequence_no}</td>
                    <td><code>{evt.event_type}</code></td>
                    <td>
                      {evt.resource_type}: <code>{evt.resource_id}</code>
                    </td>
                    <td>
                      <code title={evt.event_hash}>
                        <ShieldCheck size={12} /> {evt.event_hash.slice(0, 14)}...
                      </code>
                    </td>
                    <td>{new Date(evt.created_at).toISOString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
};

export default GovernanceView;
