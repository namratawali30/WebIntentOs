
import {
  CreditCard,
  Package,
  ChartColumn,
} from "lucide-react";

const workflows = [
  {
    title: "Payment investigation",
    description: "Find failed payments and investigate reasons.",
    prompt: "Find all failed payments from November 2026.",
    icon: CreditCard,
  },
  {
    title: "Order management",
    description: "Identify pending and delayed orders.",
    prompt: "Show all pending orders from yesterday.",
    icon: Package,
  },
  {
    title: "Operational reporting",
    description: "Generate summaries of operational activity.",
    prompt: "Generate an operational report for November 2026.",
    icon: ChartColumn,
  },
];

const SuggestedWorkflows = ({ onSelect }) => {
  return (
    <section className="suggested-section">

      <div className="section-heading">
        <div>
          <h3>Suggested workflows</h3>
          <p>Start with one of the supported operations.</p>
        </div>
      </div>

      <div className="workflow-grid">

        {workflows.map((workflow) => {
          const Icon = workflow.icon;

          return (
            <button
              type="button"
              className="workflow-card"
              key={workflow.title}
              onClick={() => onSelect(workflow.prompt)}
            >
              <div className="workflow-icon">
                <Icon size={21} />
              </div>

              <h4>{workflow.title}</h4>

              <p>{workflow.description}</p>
            </button>
          );
        })}

      </div>

    </section>
  );
};

export default SuggestedWorkflows;
