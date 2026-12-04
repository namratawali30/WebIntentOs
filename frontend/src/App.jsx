
import { useCallback, useEffect, useState } from "react";

import Sidebar from "./components/Sidebar";
import IntentInput from "./components/IntentInput";
import SuggestedWorkflows from "./components/SuggestedWorkflows";
import WorkflowReview from "./components/WorkflowReview";
import WorkflowHistory from "./components/WorkflowHistory";

import {
  Clock3,
  ShieldCheck,
  Workflow,
} from "lucide-react";

import {
  createWorkflowPreview,
  approveWorkflow,
  rejectWorkflow,
  executeWorkflow,
  getWorkflow,
  getWorkflowHistory,
  getWorkflowExecutions,
} from "./services/api";

import "./App.css";

function getErrorMessage(error) {
  const detail = error.response?.data?.detail;

  if (typeof detail === "string") {
    return detail;
  }

  if (Array.isArray(detail)) {
    return detail
      .map((item) => item.msg || "Invalid request")
      .join(", ");
  }

  return (
    error.response?.data?.message ||
    error.message ||
    "An unexpected error occurred."
  );
}

function App() {
  const [prompt, setPrompt] = useState("");

  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");

  const [workflow, setWorkflow] = useState(null);
  const [workflows, setWorkflows] = useState([]);

  const [execution, setExecution] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);

  const refreshHistory = useCallback(async () => {
    setHistoryLoading(true);

    try {
      const data = await getWorkflowHistory(50);
      setWorkflows(Array.isArray(data) ? data : []);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshHistory();
  }, [refreshHistory]);

  const handleIntentSubmit = async () => {
    const cleanPrompt = prompt.trim();

    if (cleanPrompt.length < 5) {
      setError("Enter an objective containing at least 5 characters.");
      return;
    }

    setLoading(true);
    setError("");
    setSuccessMessage("");
    setWorkflow(null);
    setExecution(null);

    try {
      const data = await createWorkflowPreview(cleanPrompt);

      setWorkflow(data);

      await refreshHistory();

      setSuccessMessage(
        "Workflow preview created. Review its actions before approval."
      );
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  const handlePromptSelect = (selectedPrompt) => {
    setPrompt(selectedPrompt);
    setWorkflow(null);
    setExecution(null);
    setError("");
    setSuccessMessage("");
  };

  const handleApprove = async () => {
    if (!workflow?.workflow_id) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");

    try {
      const updatedWorkflow = await approveWorkflow(
        workflow.workflow_id
      );

      setWorkflow(updatedWorkflow);

      setSuccessMessage(
        "Workflow approved. You can now execute it."
      );

      await refreshHistory();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async (reason) => {
    if (!workflow?.workflow_id) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");

    try {
      const updatedWorkflow = await rejectWorkflow(
        workflow.workflow_id,
        reason
      );

      setWorkflow(updatedWorkflow);
      setExecution(null);

      setSuccessMessage("Workflow rejected successfully.");

      await refreshHistory();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleExecute = async () => {
    if (!workflow?.workflow_id) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");
    setExecution(null);

    try {
      const result = await executeWorkflow(
        workflow.workflow_id
      );

      setExecution(result);

      if (result.status === "completed") {
        setSuccessMessage(
          "Workflow execution completed successfully."
        );
      } else {
        setError(
          result.error_message ||
          "Workflow execution failed. Review the execution logs."
        );
      }

      await refreshHistory();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleHistorySelect = async (workflowId) => {
    setBusy(true);
    setError("");
    setSuccessMessage("");
    setExecution(null);

    try {
      const selectedWorkflow = await getWorkflow(workflowId);

      setWorkflow(selectedWorkflow);

      const records = await getWorkflowExecutions(workflowId);

      if (records.length > 0) {
        setExecution(records[0]);
      }
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  function applyFilter(
    tableId,
    selectId,
    fromDateId,
    toDateId,
    countId,
    recordName
) {
    const selectedStatus = document.getElementById(selectId).value;
    const fromDate = document.getElementById(fromDateId).value;
    const toDate = document.getElementById(toDateId).value;

    const message = document.getElementById("dashboard-message");

    if (Boolean(fromDate) !== Boolean(toDate)) {
        message.textContent =
            "Please provide both a start date and an end date.";
        return;
    }

    if (fromDate && toDate && fromDate > toDate) {
        message.textContent =
            "Start date cannot be later than end date.";
        return;
    }

    const rows = document.querySelectorAll(
        `#${tableId} tbody tr`
    );

    let visibleCount = 0;

    rows.forEach((row) => {
        const rowStatus = row.dataset.status;
        const rowDate = row.dataset.date;

        const matchesStatus =
            selectedStatus === "all" ||
            rowStatus === selectedStatus;

        const matchesStartDate =
            !fromDate || rowDate >= fromDate;

        const matchesEndDate =
            !toDate || rowDate <= toDate;

        const matches =
            matchesStatus &&
            matchesStartDate &&
            matchesEndDate;

        row.hidden = !matches;

        if (matches) {
            visibleCount += 1;
        }
    });

    document.getElementById(countId).textContent =
        `Showing ${visibleCount} ${recordName}`;

    message.textContent =
        `Filter applied: ${selectedStatus}, ` +
        `${fromDate || "any date"} to ${toDate || "any date"}`;
}

document
    .getElementById("filter-transactions")
    .addEventListener("click", () => {
        applyFilter(
            "transactions-table",
            "transaction-status",
            "transaction-date-from",
            "transaction-date-to",
            "transaction-count",
            "transactions"
        );
    });

document
    .getElementById("filter-orders")
    .addEventListener("click", () => {
        applyFilter(
            "orders-table",
            "order-status",
            "order-date-from",
            "order-date-to",
            "order-count",
            "orders"
        );
    });

  const executedCount = workflows.filter((item) =>
    item.status === "approved"
  ).length;

  const pendingCount = workflows.filter((item) =>
    item.status === "pending_approval"
  ).length;

  return (
    <div className="app-layout">
      <Sidebar />

      <main className="main-content" id="overview">
        <header className="topbar">
          <span className="breadcrumb">
            Workspace / Workflow management
          </span>

          <div className="topbar-status">
            <span className="status-dot"></span>
            Controlled execution environment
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

          {successMessage && (
            <div className="notice-message" role="status">
              {successMessage}
            </div>
          )}

          <SuggestedWorkflows
            onSelect={handlePromptSelect}
          />

          {workflow && (
            <WorkflowReview
              workflow={workflow}
              onApprove={handleApprove}
              onReject={handleReject}
              onExecute={handleExecute}
              busy={busy}
              execution={execution}
            />
          )}

          <WorkflowHistory
            workflows={workflows}
            onSelect={handleHistorySelect}
            loading={historyLoading}
            selectedWorkflowId={workflow?.workflow_id}
          />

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

                <span>Approved workflows</span>
                <strong>{executedCount}</strong>
                <small>Eligible for execution</small>
              </div>

              <div className="overview-card">
                <div className="overview-card-icon">
                  <Clock3 size={19} />
                </div>

                <span>Pending workflows</span>
                <strong>{pendingCount}</strong>
                <small>Awaiting user approval</small>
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
                  Registered actions and approval checks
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
