
import { Clock3, Workflow } from "lucide-react";

const formatLabel = (value) => {
  return String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
};

const WorkflowHistory = ({
  workflows,
  onSelect,
  loading,
  selectedWorkflowId,
}) => {
  return (
    <section className="history-section" id="workflow-history">
      <div className="section-heading">
        <div>
          <h3>Workflow history</h3>
          <p>Previously created and reviewed workflows.</p>
        </div>

        <span className="history-count">
          {workflows.length} records
        </span>
      </div>

      {loading ? (
        <p className="muted-text">Loading workflow history...</p>
      ) : workflows.length === 0 ? (
        <div className="history-empty">
          <Workflow size={25} />
          <strong>No workflows yet</strong>
          <p>
            Create a workflow to see it appear in your history.
          </p>
        </div>
      ) : (
        <div className="history-list">
          {workflows.map((workflow) => (
            <button
              className={`history-item ${
                selectedWorkflowId === workflow.workflow_id
                  ? "selected"
                  : ""
              }`}
              key={workflow.workflow_id}
              onClick={() => onSelect(workflow.workflow_id)}
              type="button"
            >
              <div className="history-icon">
                <Clock3 size={18} />
              </div>

              <div className="history-details">
                <strong>{workflow.description}</strong>

                <span>
                  {workflow.intent
                    ? formatLabel(workflow.intent)
                    : "Workflow"}
                  {" · "}
                  {new Date(
                    workflow.created_at
                  ).toLocaleString()}
                </span>
              </div>

              <span
                className={`workflow-status ${workflow.status}`}
              >
                {formatLabel(workflow.status)}
              </span>
            </button>
          ))}
        </div>
      )}
    </section>
  );
};

export default WorkflowHistory;
