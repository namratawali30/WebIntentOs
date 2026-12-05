import { useState } from "react";
import { BookmarkCheck, Play, ShieldCheck } from "lucide-react";

const formatLabel = (value) =>
  String(value || "")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());

const TemplatesView = ({ templates, loading, onInstantiate, busy }) => {
  const [activeTemplateId, setActiveTemplateId] = useState(null);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [localError, setLocalError] = useState("");

  const handleOpenLauncher = (template) => {
    setActiveTemplateId(template.template_id);
    setDateFrom(template.default_parameters?.date_from || "");
    setDateTo(template.default_parameters?.date_to || "");
    setLocalError("");
  };

  const handleLaunch = async (event, templateId) => {
    event.preventDefault();
    if (!dateFrom || !dateTo) {
      setLocalError("Both start and end dates are required.");
      return;
    }
    if (dateFrom > dateTo) {
      setLocalError("Start date cannot be later than end date.");
      return;
    }
    setLocalError("");
    await onInstantiate(templateId, { date_from: dateFrom, date_to: dateTo });
    setActiveTemplateId(null);
  };

  return (
    <section className="history-section" id="templates-section">
      <div className="section-heading">
        <div>
          <span className="eyebrow">WORKFLOW REUSABILITY</span>
          <h3>Reusable workflow templates</h3>
          <p>
            Save validated workflows and re-instantiate them with updated date boundaries. Every run still requires approval.
          </p>
        </div>

        <span className="history-count">{templates.length} templates</span>
      </div>

      {loading ? (
        <p className="muted-text">Loading templates...</p>
      ) : templates.length === 0 ? (
        <div className="history-empty">
          <BookmarkCheck size={25} />
          <strong>No saved templates yet</strong>
          <p>
            Generate or select a workflow and click &ldquo;Save as template&rdquo; to build your reusable library.
          </p>
        </div>
      ) : (
        <div className="template-list">
          {templates.map((template) => {
            const isLaunching = activeTemplateId === template.template_id;
            return (
              <div className="template-card" key={template.template_id}>
                <div className="template-card-header">
                  <div>
                    <div className="template-title-row">
                      <strong>{template.name}</strong>
                      <span className="version-badge">v{template.version}</span>
                      <span className={`risk-badge risk-${template.risk_level}`}>
                        {formatLabel(template.risk_level)}
                      </span>
                    </div>
                    <p>{template.description}</p>
                  </div>

                  {!isLaunching && (
                    <button
                      type="button"
                      className="primary-button compact-button"
                      disabled={busy}
                      onClick={() => handleOpenLauncher(template)}
                    >
                      <Play size={14} />
                      Use template
                    </button>
                  )}
                </div>

                <div className="template-meta">
                  <span>
                    <ShieldCheck size={13} />
                    {template.steps.length} registered action(s) · Approval required
                  </span>
                  <span>
                    Intent: {formatLabel(template.intent)}
                  </span>
                </div>

                {isLaunching && (
                  <form
                    className="template-launch-form"
                    onSubmit={(event) => handleLaunch(event, template.template_id)}
                  >
                    <div className="clarification-date-inputs">
                      <div>
                        <label htmlFor={`tpl-from-${template.template_id}`}>From date</label>
                        <input
                          id={`tpl-from-${template.template_id}`}
                          type="date"
                          value={dateFrom}
                          onChange={(e) => setDateFrom(e.target.value)}
                          disabled={busy}
                          required
                        />
                      </div>
                      <div>
                        <label htmlFor={`tpl-to-${template.template_id}`}>To date</label>
                        <input
                          id={`tpl-to-${template.template_id}`}
                          type="date"
                          value={dateTo}
                          onChange={(e) => setDateTo(e.target.value)}
                          disabled={busy}
                          required
                        />
                      </div>
                    </div>

                    {localError && <div className="error-message">{localError}</div>}

                    <div className="workflow-buttons">
                      <button
                        type="button"
                        className="secondary-button"
                        onClick={() => setActiveTemplateId(null)}
                        disabled={busy}
                      >
                        Cancel
                      </button>
                      <button type="submit" className="primary-button" disabled={busy}>
                        Create pending workflow
                      </button>
                    </div>
                  </form>
                )}
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
};

export default TemplatesView;
