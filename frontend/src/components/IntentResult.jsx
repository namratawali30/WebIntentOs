
import {
  CheckCircle2,
  CircleDot,
  ListChecks,
  ShieldCheck,
} from "lucide-react";

const IntentResult = ({ result }) => {

  if (!result) return null;

  const isSupported = result.intent !== "unsupported";

  return (
    <section className="result-card">

      <div className="result-header">
        <div>
          <span className="eyebrow">INTENT ANALYSIS</span>
          <h3>Interpreted objective</h3>
        </div>

        {isSupported ? (
          <CheckCircle2 color="#16877f" size={22} />
        ) : (
          <CircleDot color="#d97706" size={22} />
        )}
      </div>

      <div className="result-intent">
        <span>IDENTIFIED INTENT</span>

        <strong>{result.intent.replaceAll("_", " ")}</strong>

        <p>{result.description}</p>
      </div>

      {isSupported && (
        <>
          <div className="result-section">
            <h4>Extracted parameters</h4>

            <div className="parameter-grid">
              {Object.entries(result.parameters || {})
                .filter(([, value]) => value !== null)
                .map(([key, value]) => (
                  <div className="parameter-item" key={key}>
                    <span>{key.replaceAll("_", " ")}</span>
                    <strong>{String(value)}</strong>
                  </div>
                ))}
            </div>
          </div>

          <div className="result-section">
            <h4>
              <ListChecks size={17} />
              Proposed workflow
            </h4>

            <div className="steps-list">
              {result.steps.map((step, index) => (
                <div className="result-step" key={`${step.action}-${index}`}>

                  <div className="step-number">
                    {index + 1}
                  </div>

                  <div className="step-content">
                    <strong>{step.description}</strong>
                    <span>{step.action}</span>
                  </div>

                  {step.requires_approval && (
                    <ShieldCheck
                      size={17}
                      color="#d97706"
                    />
                  )}

                </div>
              ))}
            </div>
          </div>
        </>
      )}

      <div className="confidence-row">
        <span>Parser confidence</span>
        <strong>
          {Math.round(result.confidence * 100)}%
        </strong>
      </div>

      {!isSupported && (
        <p className="unsupported-message">
          This request is outside the currently supported
          operational workflows.
        </p>
      )}

    </section>
  );
};

export default IntentResult;