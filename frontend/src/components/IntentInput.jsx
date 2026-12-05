import { ArrowUp, Cpu } from "lucide-react";

const IntentInput = ({
  prompt,
  setPrompt,
  onSubmit,
  loading,
  merchants = [],
  selectedMerchantId = "",
  onSelectMerchant,
}) => {
  const handleSubmit = (event) => {
    event.preventDefault();
    if (!prompt.trim() || loading) return;
    onSubmit();
  };

  return (
    <form className="intent-card" onSubmit={handleSubmit}>
      <div className="input-heading">
        <div>
          <span className="eyebrow">YOUR OBJECTIVE</span>

          <h3>What would you like to accomplish?</h3>

          <p>
            Describe your task in natural language. WebIntentOS discovers enabled capabilities, validates policy, and builds an explainable workflow.
          </p>
        </div>

        <Cpu size={20} className="sparkle-icon" />
      </div>

      {merchants.length > 0 && onSelectMerchant && (
        <div className="target-selector-bar">
          <label htmlFor="execution-target-select">Execution target</label>
          <select
            id="execution-target-select"
            value={selectedMerchantId}
            onChange={(e) => onSelectMerchant(e.target.value)}
            disabled={loading}
          >
            <option value="">Internal Mock Operations Portal (Browser)</option>
            {merchants.map((m) => (
              <option key={m.merchant_account_id} value={m.merchant_account_id}>
                {m.display_name} ({m.environment_mode.toUpperCase()} · {m.default_currency})
              </option>
            ))}
          </select>
        </div>
      )}

      <textarea
        value={prompt}
        onChange={(event) => setPrompt(event.target.value)}
        placeholder={
          selectedMerchantId
            ? "Example: Inspect Razorpay payment pay_... or Refund ₹250 on payment pay_..."
            : "Example: Find all failed payments from November and generate a summary report..."
        }
        rows={4}
        maxLength={2000}
        required
      />

      <div className="input-footer">
        <span>{prompt.length}/2000 characters</span>

        <button
          className="primary-button"
          type="submit"
          disabled={!prompt.trim() || loading}
        >
          {loading ? "Processing..." : "Generate workflow"}

          <ArrowUp size={17} />
        </button>
      </div>
    </form>
  );
};

export default IntentInput;
