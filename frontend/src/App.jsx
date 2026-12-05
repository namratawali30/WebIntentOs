import { useCallback, useEffect, useState } from "react";

import Sidebar from "./components/Sidebar";
import AuthView from "./components/AuthView";
import IntentInput from "./components/IntentInput";
import SuggestedWorkflows from "./components/SuggestedWorkflows";
import ClarificationCard from "./components/ClarificationCard";
import WorkflowReview from "./components/WorkflowReview";
import WorkflowHistory from "./components/WorkflowHistory";
import TemplatesView from "./components/TemplatesView";
import AnalyticsView from "./components/AnalyticsView";
import IntegrationsView from "./components/IntegrationsView";
import GovernanceView from "./components/GovernanceView";

import {
  Clock3,
  ShieldCheck,
  Workflow,
} from "lucide-react";

import {
  registerUser,
  loginUser,
  logoutUser,
  getCurrentUser,
  getAuthToken,
  clearAuthToken,
  setUnauthorizedHandler,
  formatApiError,
  extractClarification,
  createWorkflowPreview,
  approveWorkflow,
  rejectWorkflow,
  executeWorkflow,
  getWorkflow,
  getWorkflowHistory,
  getWorkflowExecutions,
  createTemplate,
  listTemplates,
  instantiateTemplate,
  getAnalyticsSummary,
  listMerchantAccounts,
  planDynamicWorkflow,
  createWorkflowFromPlan,
  authorizeWorkflowApprover,
} from "./services/api";

import "./App.css";

function App() {
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [authBusy, setAuthBusy] = useState(false);
  const [authError, setAuthError] = useState("");
  const [authNotice, setAuthNotice] = useState("");

  const [activeView, setActiveView] = useState("overview");
  const [prompt, setPrompt] = useState("");

  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [executing, setExecuting] = useState(false);

  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");
  const [clarification, setClarification] = useState(null);

  const [workflow, setWorkflow] = useState(null);
  const [workflows, setWorkflows] = useState([]);
  const [execution, setExecution] = useState(null);
  const [liveExecution, setLiveExecution] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);

  const [templates, setTemplates] = useState([]);
  const [templatesLoading, setTemplatesLoading] = useState(false);

  const [analytics, setAnalytics] = useState(null);
  const [analyticsLoading, setAnalyticsLoading] = useState(false);

  const [merchants, setMerchants] = useState([]);
  const [selectedMerchantId, setSelectedMerchantId] = useState("");
  const [dynamicPlan, setDynamicPlan] = useState(null);

  const resetWorkspaceState = useCallback(() => {
    setActiveView("overview");
    setPrompt("");
    setWorkflow(null);
    setWorkflows([]);
    setExecution(null);
    setLiveExecution(null);
    setClarification(null);
    setTemplates([]);
    setAnalytics(null);
    setMerchants([]);
    setSelectedMerchantId("");
    setDynamicPlan(null);
    setError("");
    setSuccessMessage("");
    setLoading(false);
    setBusy(false);
    setExecuting(false);
  }, []);

  const refreshWorkspaceData = useCallback(async () => {
    setHistoryLoading(true);
    setTemplatesLoading(true);
    setAnalyticsLoading(true);

    try {
      const [historyData, templateData, analyticsData, merchantData] = await Promise.all([
        getWorkflowHistory(50),
        listTemplates(),
        getAnalyticsSummary(),
        listMerchantAccounts(),
      ]);
      setWorkflows(Array.isArray(historyData) ? historyData : []);
      setTemplates(Array.isArray(templateData) ? templateData : []);
      setAnalytics(analyticsData || null);
      setMerchants(Array.isArray(merchantData) ? merchantData : []);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setHistoryLoading(false);
      setTemplatesLoading(false);
      setAnalyticsLoading(false);
    }
  }, []);

  const refreshAnalyticsOnly = useCallback(async () => {
    setAnalyticsLoading(true);
    try {
      const data = await getAnalyticsSummary();
      setAnalytics(data);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setAnalyticsLoading(false);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      resetWorkspaceState();
      setAuthError("");
      setAuthNotice("Your session expired. Please sign in again.");
    });

    return () => {
      setUnauthorizedHandler(null);
    };
  }, [resetWorkspaceState]);

  useEffect(() => {
    let active = true;

    const verifySession = async () => {
      const token = getAuthToken();
      if (!token) {
        if (active) {
          setAuthChecking(false);
        }
        return;
      }

      try {
        const currentUser = await getCurrentUser();
        const [historyData, templateData, analyticsData, merchantData] = await Promise.all([
          getWorkflowHistory(50),
          listTemplates(),
          getAnalyticsSummary(),
          listMerchantAccounts(),
        ]);
        if (active) {
          setUser(currentUser);
          setWorkflows(Array.isArray(historyData) ? historyData : []);
          setTemplates(Array.isArray(templateData) ? templateData : []);
          setAnalytics(analyticsData || null);
          setMerchants(Array.isArray(merchantData) ? merchantData : []);
        }
      } catch {
        clearAuthToken();
        if (active) {
          setUser(null);
        }
      } finally {
        if (active) {
          setAuthChecking(false);
        }
      }
    };

    verifySession();

    return () => {
      active = false;
    };
  }, []);

  const handleLogin = async (email, password) => {
    setAuthBusy(true);
    setAuthError("");
    setAuthNotice("");

    try {
      await loginUser(email, password);
      const currentUser = await getCurrentUser();
      resetWorkspaceState();
      setUser(currentUser);
      await refreshWorkspaceData();
    } catch (err) {
      clearAuthToken();
      setAuthError(formatApiError(err));
    } finally {
      setAuthBusy(false);
    }
  };

  const handleRegister = async (email, password) => {
    setAuthBusy(true);
    setAuthError("");
    setAuthNotice("");

    try {
      await registerUser(email, password);
      await loginUser(email, password);
      const currentUser = await getCurrentUser();
      resetWorkspaceState();
      setUser(currentUser);
      await refreshWorkspaceData();
    } catch (err) {
      clearAuthToken();
      setAuthError(formatApiError(err));
    } finally {
      setAuthBusy(false);
    }
  };

  const handleLogout = async () => {
    setAuthBusy(true);
    try {
      await logoutUser();
    } finally {
      setUser(null);
      resetWorkspaceState();
      setAuthError("");
      setAuthNotice("You have been signed out.");
      setAuthBusy(false);
    }
  };

  const submitPrompt = async (targetPrompt) => {
    const cleanPrompt = targetPrompt.trim();

    if (cleanPrompt.length < 5) {
      setError("Enter an objective containing at least 5 characters.");
      return;
    }

    setLoading(true);
    setError("");
    setSuccessMessage("");
    setClarification(null);
    setWorkflow(null);
    setExecution(null);
    setDynamicPlan(null);

    try {
      if (selectedMerchantId) {
        const [planned, created] = await Promise.all([
          planDynamicWorkflow({
            prompt: cleanPrompt,
            merchant_account_id: selectedMerchantId,
          }),
          createWorkflowFromPlan({
            prompt: cleanPrompt,
            merchant_account_id: selectedMerchantId,
          }),
        ]);
        setDynamicPlan(planned);
        setWorkflow(created);
        await refreshWorkspaceData();
        setSuccessMessage(
          "Dynamic merchant workflow planned and payload-hashed. Review before approving."
        );
      } else {
        const data = await createWorkflowPreview(cleanPrompt);
        setWorkflow(data);
        await refreshWorkspaceData();
        setSuccessMessage(
          "Workflow plan generated. Review the explanation, parameters, and risk policy before approving."
        );
      }
    } catch (err) {
      const clarificationPayload = extractClarification(err);
      if (clarificationPayload) {
        setClarification(clarificationPayload);
      } else {
        setError(formatApiError(err));
      }
    } finally {
      setLoading(false);
    }
  };

  const handleIntentSubmit = async () => {
    await submitPrompt(prompt);
  };

  const handleClarificationResolve = async (updatedPrompt) => {
    setPrompt(updatedPrompt);
    await submitPrompt(updatedPrompt);
  };

  const handlePromptSelect = (selectedPrompt) => {
    setPrompt(selectedPrompt);
    setClarification(null);
    setWorkflow(null);
    setExecution(null);
    setError("");
    setSuccessMessage("");
  };

  const handleApprove = async (decision = {}) => {
    if (!workflow?.workflow_id || busy) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");

    try {
      const updatedWorkflow = await approveWorkflow(workflow.workflow_id, decision);
      setWorkflow(updatedWorkflow);
      setSuccessMessage("Workflow approved and payload hash locked. Confirm execution when ready.");
      await refreshWorkspaceData();
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleAuthorizeApprover = async (workflowId, approverEmail) => {
    if (busy) return false;
    setBusy(true);
    setError("");
    setSuccessMessage("");
    try {
      const updated = await authorizeWorkflowApprover(workflowId, approverEmail);
      setWorkflow(updated);
      setSuccessMessage(`Authorized ${approverEmail} as dual-control co-approver.`);
      return true;
    } catch (err) {
      setError(formatApiError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleReject = async (reason) => {
    if (!workflow?.workflow_id || busy) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");

    try {
      const updatedWorkflow = await rejectWorkflow(workflow.workflow_id, reason);
      setWorkflow(updatedWorkflow);
      setExecution(null);
      setSuccessMessage("Workflow rejected successfully.");
      await refreshWorkspaceData();
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleExecute = async () => {
    if (
      !workflow?.workflow_id ||
      busy ||
      executing ||
      workflow.status !== "approved" ||
      execution
    ) {
      return;
    }

    setBusy(true);
    setExecuting(true);
    setLiveExecution(null);
    setError("");
    setSuccessMessage("");

    const poller = window.setInterval(async () => {
      try {
        const records = await getWorkflowExecutions(workflow.workflow_id);
        if (Array.isArray(records) && records.length > 0) {
          setLiveExecution(records[0]);
        }
      } catch {
        // Ignore transient poll errors while execution is in progress.
      }
    }, 350);

    try {
      const result = await executeWorkflow(workflow.workflow_id);
      setExecution(result);

      if (result.status === "completed") {
        setSuccessMessage(
          "Workflow execution and state verification completed successfully."
        );
      } else {
        setError(
          result.error_message ||
            "Workflow execution failed. Review the execution evidence and logs."
        );
      }

      const refreshedWorkflow = await getWorkflow(workflow.workflow_id);
      setWorkflow(refreshedWorkflow);
      await refreshWorkspaceData();
    } catch (err) {
      setError(formatApiError(err));
      try {
        const records = await getWorkflowExecutions(workflow.workflow_id);
        if (records.length > 0) {
          setExecution(records[0]);
        }
      } catch {
        // Ignore secondary refresh error.
      }
    } finally {
      window.clearInterval(poller);
      setLiveExecution(null);
      setExecuting(false);
      setBusy(false);
    }
  };

  const handleHistorySelect = async (workflowId) => {
    if (busy) return;

    setBusy(true);
    setError("");
    setSuccessMessage("");
    setClarification(null);
    setExecution(null);

    try {
      const selectedWorkflow = await getWorkflow(workflowId);
      setWorkflow(selectedWorkflow);

      const records = await getWorkflowExecutions(workflowId);
      if (records.length > 0) {
        setExecution(records[0]);
      }

      setActiveView("overview");
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveTemplate = async (workflowId, name) => {
    setBusy(true);
    setError("");
    setSuccessMessage("");
    try {
      await createTemplate(workflowId, name);
      await refreshWorkspaceData();
      setSuccessMessage(`Saved reusable template "${name}".`);
      return true;
    } catch (err) {
      setError(formatApiError(err));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const handleInstantiateTemplate = async (templateId, overrides) => {
    setBusy(true);
    setError("");
    setSuccessMessage("");
    setClarification(null);
    try {
      const created = await instantiateTemplate(templateId, overrides);
      setWorkflow(created);
      setExecution(null);
      setActiveView("overview");
      await refreshWorkspaceData();
      setSuccessMessage(
        "Workflow instantiated from template. Review and approve before execution."
      );
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  if (authChecking) {
    return (
      <div className="auth-shell">
        <div className="auth-card auth-loading">
          <p className="muted-text">Verifying session...</p>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <AuthView
        onLogin={handleLogin}
        onRegister={handleRegister}
        busy={authBusy}
        error={authError}
        notice={authNotice}
      />
    );
  }

  const approvedCount = workflows.filter((item) =>
    item.status === "approved"
  ).length;

  const pendingCount = workflows.filter((item) =>
    item.status === "pending_approval"
  ).length;

  return (
    <div className="app-layout">
      <Sidebar
        user={user}
        onLogout={handleLogout}
        busy={authBusy || busy}
        activeView={activeView}
        onSelectView={setActiveView}
      />

      <main className="main-content" id="overview">
        <header className="topbar">
          <span className="breadcrumb">
            Workspace / {activeView === "overview"
              ? "Workflow builder"
              : activeView === "integrations"
                ? "Integrations & Razorpay"
                : activeView === "governance"
                  ? "Governance & Audit"
                  : activeView === "templates"
                    ? "Workflow templates"
                    : activeView === "analytics"
                      ? "Operational analytics"
                      : "Execution history"}
          </span>

          <div className="topbar-status">
            <span className="status-dot"></span>
            Controlled execution environment
          </div>
        </header>

        <section className="dashboard-content">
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

          {activeView === "overview" && (
            <>
              <div className="welcome-section">
                <span className="eyebrow">
                  EXPLAINABLE WORKFLOW AUTOMATION
                </span>

                <h1>Operations workspace</h1>

                <p>
                  Convert natural-language instructions into verified, permission-aware, evidence-backed browser workflows.
                </p>
              </div>

              <IntentInput
                prompt={prompt}
                setPrompt={setPrompt}
                onSubmit={handleIntentSubmit}
                loading={loading}
                merchants={merchants}
                selectedMerchantId={selectedMerchantId}
                onSelectMerchant={setSelectedMerchantId}
              />

              {clarification && (
                <ClarificationCard
                  clarification={clarification}
                  onResolve={handleClarificationResolve}
                  loading={loading}
                />
              )}

              <SuggestedWorkflows onSelect={handlePromptSelect} />

              {workflow && (
                <WorkflowReview
                  key={workflow.workflow_id}
                  workflow={workflow}
                  dynamicPlan={dynamicPlan}
                  onApprove={handleApprove}
                  onReject={handleReject}
                  onExecute={handleExecute}
                  onSaveTemplate={handleSaveTemplate}
                  onAuthorizeApprover={handleAuthorizeApprover}
                  onOpenGovernance={() => setActiveView("governance")}
                  busy={busy}
                  executing={executing}
                  execution={execution}
                  liveExecution={liveExecution}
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
                    <h3>Workspace snapshot</h3>
                    <p>Measured from your persisted workflow records.</p>
                  </div>
                </div>

                <div className="overview-grid">
                  <div className="overview-card">
                    <div className="overview-card-icon">
                      <Workflow size={19} />
                    </div>

                    <span>Approved workflows</span>
                    <strong>{approvedCount}</strong>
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

                    <span>Security policy</span>
                    <strong className="status-text">
                      Zero-Trust Enforced
                    </strong>

                    <small>
                      Registry allowlist · Origin locked · Atomic execution
                    </small>
                  </div>
                </div>
              </section>
            </>
          )}

          {activeView === "integrations" && (
            <IntegrationsView
              merchants={merchants}
              selectedMerchantId={selectedMerchantId}
              onSelectMerchant={setSelectedMerchantId}
              onMerchantsChanged={async (newMerchantId) => {
                await refreshWorkspaceData();
                if (newMerchantId) {
                  setSelectedMerchantId(newMerchantId);
                }
              }}
            />
          )}

          {activeView === "governance" && <GovernanceView />}

          {activeView === "templates" && (
            <TemplatesView
              templates={templates}
              loading={templatesLoading}
              onInstantiate={handleInstantiateTemplate}
              busy={busy}
            />
          )}

          {activeView === "analytics" && (
            <AnalyticsView
              analytics={analytics}
              loading={analyticsLoading}
              onRefresh={refreshAnalyticsOnly}
            />
          )}

          {activeView === "history" && (
            <WorkflowHistory
              workflows={workflows}
              onSelect={handleHistorySelect}
              loading={historyLoading}
              selectedWorkflowId={workflow?.workflow_id}
            />
          )}

          <footer className="dashboard-footer">
            WebIntentOS · Explainable, permission-aware operational automation
          </footer>
        </section>
      </main>
    </div>
  );
}

export default App;
