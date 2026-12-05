import { useState } from "react";
import { AlertTriangle, Calendar, Sparkles } from "lucide-react";

const ClarificationCard = ({ clarification, onResolve, loading }) => {
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [localError, setLocalError] = useState("");

  if (!clarification) return null;

  const handleOptionClick = (suffix) => {
    if (loading) return;
    setLocalError("");
    const base = clarification.original_prompt.trim().replace(/[.!?]+$/, "");
    onResolve(`${base} ${suffix}.`);
  };

  const handleCustomSubmit = (event) => {
    event.preventDefault();
    if (loading) return;

    if (!dateFrom || !dateTo) {
      setLocalError("Select both a start date and an end date.");
      return;
    }

    if (dateFrom > dateTo) {
      setLocalError("Start date cannot be later than end date.");
      return;
    }

    setLocalError("");
    const base = clarification.original_prompt.trim().replace(/[.!?]+$/, "");
    onResolve(`${base} from ${dateFrom} to ${dateTo}.`);
  };

  return (
    <section className="clarification-card" role="region" aria-label="Workflow clarification">
      <div className="clarification-header">
        <div className="clarification-title">
          <AlertTriangle size={19} />
          <div>
            <span className="eyebrow">INTELLIGENT EXCEPTION MANAGEMENT</span>
            <h3>Clarification required before planning</h3>
          </div>
        </div>

        <span className="exception-badge">
          {String(clarification.exception_type || "clarification").replaceAll("_", " ")}
        </span>
      </div>

      <p className="clarification-message">{clarification.message}</p>

      {clarification.clarification_questions?.length > 0 && (
        <div className="clarification-question">
          <Sparkles size={15} />
          <strong>{clarification.clarification_questions[0]}</strong>
        </div>
      )}

      {clarification.suggested_options?.length > 0 && (
        <div className="clarification-options">
          <span>Quick date options:</span>
          <div className="clarification-chips">
            {clarification.suggested_options.map((opt) => (
              <button
                key={opt.label}
                type="button"
                className="chip-button"
                disabled={loading}
                onClick={() => handleOptionClick(opt.prompt_suffix)}
              >
                <Calendar size={13} />
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}

      <form className="clarification-custom" onSubmit={handleCustomSubmit}>
        <div className="clarification-date-inputs">
          <div>
            <label htmlFor="clarify-date-from">From date</label>
            <input
              id="clarify-date-from"
              type="date"
              value={dateFrom}
              onChange={(event) => setDateFrom(event.target.value)}
              disabled={loading}
            />
          </div>
          <div>
            <label htmlFor="clarify-date-to">To date</label>
            <input
              id="clarify-date-to"
              type="date"
              value={dateTo}
              onChange={(event) => setDateTo(event.target.value)}
              disabled={loading}
            />
          </div>
        </div>

        <button type="submit" className="primary-button" disabled={loading}>
          Apply dates & generate workflow
        </button>
      </form>

      {localError && (
        <div className="error-message" role="alert">
          {localError}
        </div>
      )}
    </section>
  );
};

export default ClarificationCard;
