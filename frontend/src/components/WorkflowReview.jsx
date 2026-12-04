
import { useState } from "react";
import {
  CheckCircle2,
  Circle,
  Clock3,
  Play,
  ShieldCheck,
  XCircle,
} from "lucide-react";

const formatLabel = (value) => {
  return String(value)
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
};

const WorkflowReview = ({
  workflow,
  onApprove,
  onReject,
  onExecute,
  busy,
  execution,
}) => {
  const [rejectionReason, setRejectionReason] = useState("");

  if (!workflow) return null;

  const status = workflow.status;

  const parameters = workflow.parameters || {};
  const steps = workflow.steps || [];

  const isPending = status === "pending_approval";
  const isApproved = status === "approved";
  const isRejected = status === "rejected";

  const executionCompleted = execution?.status === "completed";
  const executionFailed = execution?.status === "failed";

  return (
    <section className="workflow-review" id="workflow-review">
      <div className="workflow-review-header">
        <div>
          <span className="eyebrow">WORKFLOW REVIEW</span>
          <h2>Review proposed workflow</h2>
          <p>
            Verify the requested operations before allowing execution.
          </p>
        </div>

        <span className={`workflow-status ${status}`}>
          {formatLabel(status)}
        </span>
      </div>

      <div className="workflow-description">
        <span>WORKFLOW DESCRIPTION</span>
        <h3>{workflow.description}</h3>
        <p>
          Workflow ID: <code>{workflow.workflow_id}</code>
        </p>
      </div>

      <div className="workflow-review-section">
        <h3>Requested parameters</h3>

        {Object.keys(parameters).length === 0 ? (
          <p className="muted-text">
            No additional parameters were specified.
          </p>
        ) : (
          <div className="parameter-grid">
            {Object.entries(parameters).map(([key, value]) => (
              <div className="parameter-item" key={key}>
                <span>{formatLabel(key)}</span>
                <strong>
                  {value === null || value === ""
                    ? "Not specified"
                    : typeof value === "object"
                      ? JSON.stringify(value)
                      : String(value)}
                </strong>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="workflow-review-section">
        <h3>Proposed actions</h3>

        <div className="workflow-action-list">
          {steps.map((step, index) => (
            <div className="workflow-action" key={`${step.action}-${index}`}>
              <div className="workflow-action-number">
                {index + 1}
              </div>

              <div className="workflow-action-content">
                <strong>{formatLabel(step.action)}</strong>
                <p>{step.description}</p>
                <small>
                  {step.requires_approval
                    ? "Action-level approval required"
                    : "Registered action"}
                </small>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div className="approval-notice">
        <ShieldCheck size={19} />
        <div>
          <strong>User approval required</strong>
          <p>
            {workflow.approval_message ||
              "Review the proposed actions before execution."}
          </p>
        </div>
      </div>

      {isPending && (
        <div className="workflow-controls">
          <div className="rejection-field">
            <label htmlFor="rejection-reason">
              Rejection reason (optional)
            </label>

            <input
              id="rejection-reason"
              type="text"
              maxLength={500}
              value={rejectionReason}
              onChange={(event) =>
                setRejectionReason(event.target.value)
              }
              placeholder="Explain why this workflow should be rejected"
            />
          </div>

          <div className="workflow-buttons">
            <button
              className="secondary-button danger-button"
              onClick={() => onReject(rejectionReason)}
              disabled={busy}
              type="button"
            >
              <XCircle size={16} />
              Reject
            </button>

            <button
              className="primary-button"
              onClick={onApprove}
              disabled={busy}
              type="button"
            >
              <CheckCircle2 size={16} />
              Approve workflow
            </button>
          </div>
        </div>
      )}

      {isApproved && (
        <div className="execution-ready">
          <div>
            <CheckCircle2 size={19} />
            <div>
              <strong>Workflow approved</strong>
              <p>
                This workflow is eligible for controlled execution.
              </p>
            </div>
          </div>

          <button
            className="primary-button"
            onClick={onExecute}
            disabled={busy || executionCompleted}
            type="button"
          >
            <Play size={16} />
            {busy
              ? "Executing..."
              : executionCompleted
                ? "Execution completed"
                : "Execute workflow"}
          </button>
        </div>
      )}

      {isRejected && (
        <div className="execution-message rejected-message">
          <XCircle size={18} />
          <div>
            <strong>Workflow rejected</strong>
            <p>
              {workflow.rejection_reason ||
                "This workflow will not be executed."}
            </p>
          </div>
        </div>
      )}

      {execution && (
        <div className="execution-result">
          <div className="execution-result-heading">
            <h3>Execution result</h3>

            <span
              className={`execution-status ${execution.status}`}
            >
              {formatLabel(execution.status)}
            </span>
          </div>

          <div className="execution-metadata">
            <div>
              <span>Execution ID</span>
              <strong>{execution.execution_id}</strong>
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
          </div>

          {execution.results?.map((result, index) => (
            <div className="execution-action-result" key={index}>
              <strong>{formatLabel(result.action)}</strong>
              <pre>{JSON.stringify(result, null, 2)}</pre>
            </div>
          ))}

          {execution.error_message && (
            <div className="error-message">
              {execution.error_message}
            </div>
          )}

          {execution.logs?.length > 0 && (
            <div className="execution-logs">
              <h4>Execution logs</h4>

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
        </div>
      )}

      {!execution && isApproved && (
        <div className="pending-execution-note">
          <Clock3 size={16} />
          Approved, but not yet executed.
        </div>
      )}

      {executionFailed && (
        <p className="muted-text">
          Execution failed. Review the error and logs before deciding what
          to do next.
        </p>
      )}
    </section>
  );
};

export default WorkflowReview;
