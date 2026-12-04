
import axios from "axios";

const api = axios.create({
  baseURL:
    import.meta.env.VITE_API_BASE_URL ||
    "http://127.0.0.1:8000/api",
  timeout: 30000,
  headers: {
    "Content-Type": "application/json",
  },
});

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

// Approve a pending workflow.
export const approveWorkflow = async (workflowId) => {
  const response = await api.post(
    `/workflows/${workflowId}/approve`
  );

  return response.data;
};

// Reject a pending workflow.
export const rejectWorkflow = async (workflowId, reason = "") => {
  const response = await api.post(
    `/workflows/${workflowId}/reject`,
    { reason }
  );

  return response.data;
};

// Execute an approved workflow.
export const executeWorkflow = async (workflowId) => {
  const response = await api.post(
    `/executions/${workflowId}`
  );

  return response.data;
};

// Retrieve all workflows.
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

export default api;
