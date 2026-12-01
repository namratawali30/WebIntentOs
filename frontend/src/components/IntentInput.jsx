
import { ArrowUp, Sparkles } from "lucide-react";

const IntentInput = ({
  prompt,
  setPrompt,
  onSubmit,
  loading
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
            Describe your task in natural language.
            WebIntentOS will help translate it into a workflow.
          </p>
        </div>

        <Sparkles size={21} className="sparkle-icon" />
      </div>

      <textarea
        value={prompt}
        onChange={(event) => setPrompt(event.target.value)}
        placeholder="Example: Find all failed payments from November and generate a summary report..."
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
