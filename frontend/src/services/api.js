import axios from "axios";

const TOKEN_STORAGE_KEY = "webintentos_access_token";

let unauthorizedHandler = null;

export const getAuthToken = () => {
  try {
    return sessionStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    return null;
  }
};

export const setAuthToken = (token) => {
  try {
    if (token) {
      sessionStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      sessionStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage access errors in restricted environments.
  }
};

export const clearAuthToken = () => {
  setAuthToken(null);
};

export const setUnauthorizedHandler = (handler) => {
  unauthorizedHandler = handler;
};

const api = axios.create({
  baseURL:
    import.meta.env.VITE_API_BASE_URL ||
    "http://127.0.0.1:8000/api",
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

api.interceptors.request.use((config) => {
  const token = getAuthToken();
  if (token) {
    config.headers = config.headers || {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error.response?.status;
    const requestUrl = error.config?.url || "";
    const isAuthAttempt =
      requestUrl.includes("/auth/login") ||
      requestUrl.includes("/auth/register");

    if (status === 401 && !isAuthAttempt) {
      clearAuthToken();
      if (typeof unauthorizedHandler === "function") {
        unauthorizedHandler();
      }
    }

    return Promise.reject(error);
  }
);

export const formatApiError = (error) => {
  if (!error?.response) {
    if (error?.code === "ECONNABORTED") {
      return "The request timed out while waiting for the server.";
    }
    return "Unable to reach the WebIntentOS server. Check your connection and try again.";
  }

  const { status, data } = error.response;
  const detail = data?.detail;

  if (status === 401) {
    return typeof detail === "string"
      ? detail
      : "Authentication required or session expired. Please sign in.";
  }

  if (status === 403) {
    return typeof detail === "string"
      ? detail
      : "You do not have permission to perform this action.";
  }

  if (status === 404) {
    return typeof detail === "string"
      ? detail
      : "The requested resource was not found.";
  }

  if (status === 409) {
    return typeof detail === "string"
      ? detail
      : "This operation conflicts with the current workflow or execution state.";
  }

  if (status === 422) {
    if (typeof detail === "string") {
      return detail;
    }
    if (detail && typeof detail === "object" && typeof detail.message === "string") {
      return detail.message;
    }
    if (Array.isArray(detail)) {
      return detail
        .map((item) => item.msg || "Invalid input")
        .join(", ");
    }
    return "Validation failed. Please review your input.";
  }

  if (status === 429) {
    return typeof detail === "string"
      ? detail
      : "Too many requests. Please wait a moment and try again.";
  }

  if (status >= 500) {
    return "A server error occurred. Please try again later.";
  }

  if (typeof detail === "string") {
    return detail;
  }

  return "An unexpected error occurred.";
};

export const extractClarification = (error) => {
  const status = error?.response?.status;
  const detail = error?.response?.data?.detail;
  if (
    status === 422 &&
    detail &&
    typeof detail === "object" &&
    detail.code === "clarification_required"
  ) {
    return detail;
  }
  return null;
};

// Authentication endpoints
export const registerUser = async (email, password) => {
  const response = await api.post("/auth/register", {
    email,
    password,
  });
  return response.data;
};

export const loginUser = async (email, password) => {
  const response = await api.post("/auth/login", {
    email,
    password,
  });
  if (response.data?.access_token) {
    setAuthToken(response.data.access_token);
  }
  return response.data;
};

export const logoutUser = async () => {
  try {
    if (getAuthToken()) {
      await api.post("/auth/logout");
    }
  } finally {
    clearAuthToken();
  }
};

export const getCurrentUser = async () => {
  const response = await api.get("/auth/me");
  return response.data;
};

// Create a workflow preview from a natural-language prompt.
export const createWorkflowPreview = async (prompt) => {
  const response = await api.post("/workflows/preview", {
    prompt,
  });

  return response.data;
};

// Retrieve a workflow by ID.
export const getWorkflow = async (workflowId) => {
  const response = await api.get(`/workflows/${workflowId}`);

  return response.data;
};

// Approve a pending workflow (with optional payload-hash verification & step-up password).
export const approveWorkflow = async (workflowId, decision = {}) => {
  const payload = {};
  if (decision.expected_payload_hash) {
    payload.expected_payload_hash = decision.expected_payload_hash;
  }
  if (decision.step_up_password) {
    payload.step_up_password = decision.step_up_password;
  }
  if (decision.reason) {
    payload.reason = decision.reason;
  }

  const response = await api.post(
    `/workflows/${workflowId}/approve`,
    Object.keys(payload).length > 0 ? payload : undefined
  );

  return response.data;
};

// Reject a pending workflow.
export const rejectWorkflow = async (workflowId, reason = "") => {
  const response = await api.post(
    `/workflows/${workflowId}/reject`,
    { reason: reason || null }
  );

  return response.data;
};

// Execute an approved workflow (longer timeout for controlled browser execution).
export const executeWorkflow = async (workflowId) => {
  const response = await api.post(
    `/executions/${workflowId}`,
    null,
    { timeout: 60000 }
  );

  return response.data;
};

// Retrieve all workflows for the authenticated owner.
export const getWorkflowHistory = async (limit = 50) => {
  const response = await api.get("/workflows/", {
    params: { limit },
  });

  return response.data;
};

// Retrieve executions associated with a workflow.
export const getWorkflowExecutions = async (workflowId) => {
  const response = await api.get(
    `/executions/workflow/${workflowId}`
  );

  return response.data;
};

// Retrieve one execution record.
export const getExecution = async (executionId) => {
  const response = await api.get(
    `/executions/record/${executionId}`
  );

  return response.data;
};

// Reusable workflow templates
export const createTemplate = async (workflowId, name, description = "") => {
  const response = await api.post("/templates", {
    workflow_id: workflowId,
    name,
    description: description || null,
  });
  return response.data;
};

export const listTemplates = async () => {
  const response = await api.get("/templates");
  return response.data;
};

export const instantiateTemplate = async (templateId, overrides = {}) => {
  const response = await api.post(`/templates/${templateId}/instantiate`, overrides);
  return response.data;
};

// Operational analytics
export const getAnalyticsSummary = async () => {
  const response = await api.get("/analytics/summary");
  return response.data;
};

// Safe URL helper enforcing relative or http/https schemes only
export const sanitizeHref = (rawUrl) => {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (trimmed.startsWith("/")) return trimmed;
  try {
    const base = typeof window !== "undefined" ? window.location.origin : "http://localhost";
    const parsed = new URL(trimmed, base);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
};

export const getMockOperationsUrl = () => {
  const apiBase =
    import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api";
  const derived = apiBase.replace(/\/api\/?$/, "/mock-operations/");
  return sanitizeHref(derived) || "http://127.0.0.1:8000/mock-operations/";
};

// Merchant accounts & Razorpay server-side credential vault
export const createMerchantAccount = async ({
  display_name,
  environment_mode = "live",
  default_currency = "INR",
}) => {
  const response = await api.post("/merchants", {
    display_name,
    environment_mode,
    default_currency,
  });
  return response.data;
};

export const listMerchantAccounts = async () => {
  const response = await api.get("/merchants");
  return response.data;
};

export const configureRazorpayIntegration = async (
  merchantAccountId,
  { key_id, key_secret, webhook_secret }
) => {
  const body = { key_id, key_secret };
  if (webhook_secret && webhook_secret.trim()) {
    body.webhook_secret = webhook_secret.trim();
  }
  const response = await api.post(
    `/merchants/${merchantAccountId}/integrations/razorpay`,
    body
  );
  return response.data;
};

export const listMerchantIntegrations = async (merchantAccountId) => {
  const response = await api.get(`/merchants/${merchantAccountId}/integrations`);
  return response.data;
};

export const revokeMerchantIntegration = async (merchantAccountId, provider = "razorpay") => {
  const response = await api.post(
    `/merchants/${merchantAccountId}/integrations/${provider}/revoke`
  );
  return response.data;
};

export const probeRazorpayCapabilities = async (merchantAccountId) => {
  const response = await api.post(
    `/merchants/${merchantAccountId}/integrations/razorpay/probe`
  );
  return response.data;
};

export const getMerchantCapabilities = async (merchantAccountId, refreshLive = false) => {
  const response = await api.get(`/merchants/${merchantAccountId}/capabilities`, {
    params: { refresh_live: refreshLive },
  });
  return response.data;
};

export const listRazorpayPayments = async (merchantAccountId, count = 20) => {
  const response = await api.get(`/merchants/${merchantAccountId}/razorpay/payments`, {
    params: { count },
  });
  return response.data;
};

export const inspectPaymentEligibility = async (
  merchantAccountId,
  paymentId,
  requestedRefundMinor = null
) => {
  const params = {};
  if (requestedRefundMinor) {
    params.requested_refund_minor = requestedRefundMinor;
  }
  const response = await api.get(
    `/merchants/${merchantAccountId}/razorpay/payments/${paymentId}/eligibility`,
    { params }
  );
  return response.data;
};

// Dynamic DAG workflow planning & co-approver delegation
export const planDynamicWorkflow = async ({
  prompt,
  merchant_account_id = null,
  refresh_capabilities = false,
  inspect_live_state = true,
}) => {
  const response = await api.post("/workflows/plan", {
    prompt,
    merchant_account_id: merchant_account_id || null,
    refresh_capabilities,
    inspect_live_state,
  });
  return response.data;
};

export const createWorkflowFromPlan = async ({
  prompt,
  merchant_account_id = null,
  refresh_capabilities = false,
  inspect_live_state = true,
}) => {
  const response = await api.post("/workflows/from-plan", {
    prompt,
    merchant_account_id: merchant_account_id || null,
    refresh_capabilities,
    inspect_live_state,
  });
  return response.data;
};

export const authorizeWorkflowApprover = async (workflowId, approverEmail) => {
  const response = await api.post(`/workflows/${workflowId}/authorize-approver`, {
    approver_email: approverEmail,
  });
  return response.data;
};

// Reconciliations & tamper-evident SHA-256 audit log
export const listReconciliations = async (status = null) => {
  const params = status ? { status } : {};
  const response = await api.get("/executions/reconciliations", { params });
  return response.data;
};

export const reconcileExecution = async (reconciliationId) => {
  const response = await api.post(
    `/executions/reconciliations/${reconciliationId}/reconcile`
  );
  return response.data;
};

export const listAuditEvents = async (limit = 100) => {
  const response = await api.get("/audit/events", { params: { limit } });
  return response.data;
};

export const verifyAuditChain = async () => {
  const response = await api.get("/audit/verify");
  return response.data;
};

export default api;
