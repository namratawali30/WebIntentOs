import { useState } from "react";
import {
  BookmarkPlus,
  CheckCircle2,
  Clock3,
  Info,
  Loader2,
  Lock,
  Play,
  ShieldAlert,
  ShieldCheck,
  XCircle,
} from "lucide-react";

import ExecutionEvidence from "./ExecutionEvidence";

const formatLabel = (value) => {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
};

const WorkflowReview = ({
  workflow,
  dynamicPlan,
  onApprove,
  onReject,
  onExecute,
  onSaveTemplate,
  onAuthorizeApprover,
  onOpenGovernance,
  busy,
  executing,
  execution,
  liveExecution,
}) => {
  const [rejectionReason, setRejectionReason] = useState("");
  const [stepUpPassword, setStepUpPassword] = useState("");
  const [delegateEmail, setDelegateEmail] = useState("");
  const [confirmingExecution, setConfirmingExecution] = useState(false);
  const [showTemplateForm, setShowTemplateForm] = useState(false);
  const [templateName, setTemplateName] = useState("");
  const [templateError, setTemplateError] = useState("");

  if (!workflow) return null;

  const status = workflow.status;
  const explanation = workflow.explanation;

  const parameters = workflow.parameters || {};
  const steps = workflow.steps || [];

  const isPending = status === "pending_approval";
  const isApproved = status === "approved";
  const isRejected = status === "rejected";
  const requiresReconciliation =
    status === "requires_reconciliation" || execution?.status === "requires_reconciliation";
  const hasCriticalAction = steps.some(
    (s) => s.action === "razorpay_create_refund" || s.action === "razorpay_capture_payment"
  );

  const hasExecution = Boolean(execution);
  const executionFailed = execution?.status === "failed";

  const handleApproveClick = async () => {
    const pwd = stepUpPassword;
    setStepUpPassword("");
    await onApprove({
      expected_payload_hash: workflow.approval_payload_hash || undefined,
      step_up_password: pwd || undefined,
    });
  };

  const handleDelegateSubmit = async (e) => {
    e.preventDefault();
    if (!delegateEmail.trim() || !onAuthorizeApprover || busy) return;
    const ok = await onAuthorizeApprover(workflow.workflow_id, delegateEmail.trim());
    if (ok) {
      setDelegateEmail("");
    }
  };

  const handleConfirmExecute = async () => {
    if (busy || executing || !isApproved || isRejected || hasExecution) {
      return;
    }
    setConfirmingExecution(false);
    await onExecute();
  };

  const handleTemplateSubmit = async (event) => {
    event.preventDefault();
    const trimmed = templateName.trim();
    if (trimmed.length < 3) {
      setTemplateError("Template name must be at least 3 characters.");
      return;
    }
    setTemplateError("");
    const saved = await onSaveTemplate(workflow.workflow_id, trimmed);
    if (saved) {
      setShowTemplateForm(false);
      setTemplateName("");
    }
  };

  return (
    <section className="workflow-review" id="workflow-review">
      <div className="workflow-review-header">
        <div>
          <span className="eyebrow">WORKFLOW EXPLANATION &amp; APPROVAL</span>
          <h2>Review proposed workflow</h2>
          <p>
            Inspect what WebIntentOS understood, its risk tier, and security boundaries before approving execution.
          </p>
        </div>

        <div className="review-header-badges">
          {explanation?.risk_level && (
            <span className={`risk-badge risk-${explanation.risk_level}`}>
              Risk: {formatLabel(explanation.risk_level)}
            </span>
          )}
          <span className={`workflow-status ${status}`}>
            {formatLabel(status)}
          </span>
        </div>
      </div>

      <div className="workflow-description">
        <div className="workflow-desc-top">
          <div>
            <span>{explanation ? "UNDERSTOOD OBJECTIVE" : "WORKFLOW DESCRIPTION"}</span>
            <h3>{explanation?.understood_summary || workflow.description}</h3>
            {explanation?.intent_rationale && (
              <p className="rationale-text">{explanation.intent_rationale}</p>
            )}
            <p>
              Workflow ID: <code>{workflow.workflow_id}</code> · Confidence:{" "}
              <strong>{Math.round((workflow.confidence ?? 1) * 100)}%</strong>
            </p>
            {workflow.original_prompt && (
              <p className="rationale-text">
                Original instruction: &ldquo;{workflow.original_prompt}&rdquo;
              </p>
            )}
            {workflow.approved_at && (
              <p className="rationale-text">
                Approved by <code>{workflow.approved_by || workflow.owner_id}</code> at{" "}
                {new Date(workflow.approved_at).toLocaleString()}
              </p>
            )}
            {workflow.approval_payload_hash && (
              <div className="hash-binding-strip">
                <Lock size={13} />
                <span>Canonical Payload SHA-256:</span>
                <code title={workflow.approval_payload_hash}>
                  {workflow.approval_payload_hash.slice(0, 20)}...{workflow.approval_payload_hash.slice(-8)}
                </code>
                {workflow.approval_id && (
                  <span>
                    · Binding ID: <code>{workflow.approval_id}</code>
                  </span>
                )}
              </div>
            )}
            {dynamicPlan?.plan && (
              <div className="dag-plan-strip">
                <strong>DAG Optimization:</strong> {dynamicPlan.plan.optimization_summary}
                {dynamicPlan.payment_eligibility && (
                  <span>
                    {" "}· Live Refundable Balance:{" "}
                    <strong>
                      {dynamicPlan.payment_eligibility.currency}{" "}
                      {(dynamicPlan.payment_eligibility.refundable_amount_minor / 100).toFixed(2)}
                    </strong>
                  </span>
                )}
              </div>
            )}
          </div>

          {onSaveTemplate && !isRejected && (
            <button
              type="button"
              className="secondary-button compact-button"
              onClick={() => setShowTemplateForm((prev) => !prev)}
              disabled={busy}
            >
              <BookmarkPlus size={15} />
              Save as template
            </button>
          )}
        </div>

        {showTemplateForm && (
          <form className="inline-template-form" onSubmit={handleTemplateSubmit}>
            <input
              type="text"
              placeholder="Template name (e.g., Monthly Failed Payment Triage)"
              value={templateName}
              maxLength={100}
              onChange={(e) => setTemplateName(e.target.value)}
              disabled={busy}
              required
            />
            <button type="submit" className="primary-button compact-button" disabled={busy}>
              Save
            </button>
            <button
              type="button"
              className="secondary-button compact-button"
              onClick={() => setShowTemplateForm(false)}
              disabled={busy}
            >
              Cancel
            </button>
            {templateError && <div className="error-message">{templateError}</div>}
          </form>
        )}
      </div>

      <div className="workflow-review-section">
        <h3>Extracted parameters &amp; provenance</h3>

        {explanation?.extracted_parameters?.length > 0 ? (
          <div className="parameter-grid">
            {explanation.extracted_parameters.map((param) => (
              <div className="parameter-item" key={param.name}>
                <span>{formatLabel(param.name)}</span>
                <strong>{param.value}</strong>
                <small className="param-reason">{param.source_reason}</small>
              </div>
            ))}
          </div>
        ) : Object.keys(parameters).length === 0 ? (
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
        <h3>Proposed registered actions</h3>

        <div className="workflow-action-list">
          {steps.map((step, index) => {
            const actionInfo = explanation?.action_rationales?.[index];
            const riskTier = actionInfo?.risk_level || "read_only";
            return (
              <div className="workflow-action" key={`${step.action}-${index}`}>
                <div className="workflow-action-number">
                  {index + 1}
                </div>

                <div className="workflow-action-content">
                  <div className="action-title-row">
                    <strong>{formatLabel(step.action)}</strong>
                    <span className={`risk-badge risk-${riskTier}`}>
                      {formatLabel(riskTier)}
                    </span>
                  </div>
                  <p>{actionInfo?.policy_note || step.description}</p>
                  <small>
                    {step.requires_approval
                      ? "Action-level reporting approval required"
                      : "Registered read-only action"}
                  </small>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {explanation && (
        <div className="explainability-panels">
          <div className="explain-panel">
            <h4>
              <Lock size={14} />
              Enforced security boundaries
            </h4>
            <ul>
              {explanation.security_boundaries.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </div>

          <div className="explain-panel">
            <h4>
              <Info size={14} />
              Anticipated failure modes
            </h4>
            <ul>
              {explanation.potential_failure_modes.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </div>
        </div>
      )}

      <div className="approval-notice">
        <ShieldCheck size={19} />
        <div>
          <strong>Permission &amp; approval policy</strong>
          <p>
            {explanation?.approval_policy ||
              workflow.approval_message ||
              "Review the proposed actions before execution."}
          </p>
        </div>
      </div>

      {isPending && (
        <div className="workflow-controls">
          {hasCriticalAction && (
            <div className="stepup-box">
              <label htmlFor="stepup-password">
                Step-up account password (required for critical financial actions)
              </label>
              <input
                id="stepup-password"
                type="password"
                value={stepUpPassword}
                onChange={(e) => setStepUpPassword(e.target.value)}
                placeholder="Confirm your WebIntentOS password"
                disabled={busy}
                autoComplete="current-password"
              />
              {onAuthorizeApprover && (
                <form className="delegate-row" onSubmit={handleDelegateSubmit}>
                  <input
                    type="email"
                    value={delegateEmail}
                    onChange={(e) => setDelegateEmail(e.target.value)}
                    placeholder="Authorize dual-control co-approver email (optional)"
                    disabled={busy}
                  />
                  <button
                    type="submit"
                    className="secondary-button compact-button"
                    disabled={busy || !delegateEmail.trim()}
                  >
                    Authorize co-approver
                  </button>
                </form>
              )}
            </div>
          )}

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
              disabled={busy}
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
              onClick={handleApproveClick}
              disabled={busy || (hasCriticalAction && !stepUpPassword.trim())}
              type="button"
            >
              <CheckCircle2 size={16} />
              Approve workflow
            </button>
          </div>
        </div>
      )}

      {isApproved && !hasExecution && !executing && !confirmingExecution && (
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
            onClick={() => setConfirmingExecution(true)}
            disabled={busy || hasExecution || isRejected}
            type="button"
          >
            <Play size={16} />
            Execute workflow
          </button>
        </div>
      )}

      {isApproved && confirmingExecution && !executing && !hasExecution && (
        <div className="execution-confirm" role="region" aria-label="Execution confirmation">
          <div>
            <strong>Confirm controlled execution</strong>
            <p>
              Each approved workflow can be executed only once. Confirm to run registered browser actions.
            </p>
          </div>

          <div className="workflow-buttons">
            <button
              className="secondary-button"
              onClick={() => setConfirmingExecution(false)}
              disabled={busy}
              type="button"
            >
              Cancel
            </button>

            <button
              className="primary-button"
              onClick={handleConfirmExecute}
              disabled={busy || hasExecution}
              type="button"
            >
              <Play size={16} />
              Confirm and run
            </button>
          </div>
        </div>
      )}

      {executing && (
        <div className="execution-progress-card" role="status" aria-live="polite">
          <div className="execution-progress">
            <Loader2 size={18} className="spin-icon" />
            <div>
              <strong>Executing workflow in real time...</strong>
              <p>
                Running controlled Playwright actions and verifying DOM state. Duplicate requests are disabled.
              </p>
            </div>
          </div>

          {liveExecution?.logs?.length > 0 && (
            <div className="live-stream-logs">
              {liveExecution.logs.map((log, idx) => (
                <div className="live-stream-row" key={idx}>
                  <span className={`log-level ${log.level.toLowerCase()}`}>{log.level}</span>
                  <code>{log.action}</code>
                  <span>{log.message}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {isRejected && (
        <div className="execution-message rejected-message">
          <XCircle size={18} />
          <div>
            <strong>Workflow rejected</strong>
            <p>
              {workflow.rejection_reason ||
                "This workflow has been rejected and cannot be executed."}
            </p>
          </div>
        </div>
      )}

      {execution && <ExecutionEvidence execution={execution} />}

      {!execution && !executing && isApproved && (
        <div className="pending-execution-note">
          <Clock3 size={16} />
          Approved, awaiting execution confirmation.
        </div>
      )}

      {requiresReconciliation && onOpenGovernance && (
        <div className="execution-message">
          <ShieldAlert size={18} />
          <div>
            <strong>Reconciliation required</strong>
            <p>
              External provider response was uncertain; automatic retries are disabled. Reconcile state against Razorpay in Governance &amp; Audit.
            </p>
            <button
              type="button"
              className="secondary-button compact-button"
              onClick={onOpenGovernance}
            >
              Open Governance &amp; Audit
            </button>
          </div>
        </div>
      )}

      {executionFailed && (
        <p className="muted-text execution-retry-note">
          <ShieldAlert size={14} /> Automatic retries are blocked to prevent partial side effects; review the evidence logs or create a new workflow.
        </p>
      )}
    </section>
  );
};

export default WorkflowReview;
