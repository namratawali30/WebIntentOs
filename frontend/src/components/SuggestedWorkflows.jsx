import {
  CreditCard,
  Flag,
  PackageSearch,
  ChartColumn,
} from "lucide-react";

const workflows = [
  {
    title: "Payment investigation",
    description: "Find failed payments, failure reasons, and verified report.",
    prompt:
      "Investigate failed payments from November 2026, identify the failure reasons, and prepare an operational summary.",
    icon: CreditCard,
  },
  {
    title: "Customer order lookup",
    description: "Search a customer by name and summarize their orders.",
    prompt: "Search for the customer named Rahul and retrieve his order details.",
    icon: PackageSearch,
  },
  {
    title: "Operational reporting",
    description: "Generate verified cross-table operational metrics.",
    prompt: "Generate an operational report for November 2026.",
    icon: ChartColumn,
  },
  {
    title: "Flag transaction (Write)",
    description: "Controlled high-impact write action with DOM verification.",
    prompt: "Flag transaction TXN1003 for review note: Escalated bank decline.",
    icon: Flag,
  },
];

const SuggestedWorkflows = ({ onSelect }) => {
  return (
    <section className="suggested-section">
      <div className="section-heading">
        <div>
          <h3>Suggested workflows</h3>
          <p>Start with one of the supported operations or try omitting dates to test clarification.</p>
        </div>
      </div>

      <div className="workflow-grid workflow-grid-4">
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
