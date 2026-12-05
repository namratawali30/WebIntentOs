import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CheckCircle2,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from "lucide-react";

import {
  configureRazorpayIntegration,
  createMerchantAccount,
  formatApiError,
  getMerchantCapabilities,
  inspectPaymentEligibility,
  listMerchantIntegrations,
  listRazorpayPayments,
  probeRazorpayCapabilities,
  revokeMerchantIntegration,
} from "../services/api";

const formatCurrencyMinor = (minor, currency = "INR") => {
  if (typeof minor !== "number") return "N/A";
  const major = (minor / 100).toFixed(2);
  return `${currency} ${major} (${minor} minor)`;
};

const IntegrationsView = ({
  merchants,
  selectedMerchantId,
  onSelectMerchant,
  onMerchantsChanged,
}) => {
  const [displayName, setDisplayName] = useState("");
  const [envMode, setEnvMode] = useState("live");
  const [defaultCurrency, setDefaultCurrency] = useState("INR");

  const [keyId, setKeyId] = useState("");
  const [keySecret, setKeySecret] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");

  const [integrations, setIntegrations] = useState([]);
  const [capabilities, setCapabilities] = useState([]);
  const [payments, setPayments] = useState([]);
  const [eligibility, setEligibility] = useState(null);

  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const activeMerchant = merchants.find(
    (m) => m.merchant_account_id === selectedMerchantId
  ) || null;

  const loadMerchantDetails = useCallback(async (merchantId) => {
    if (!merchantId) {
      setIntegrations([]);
      setCapabilities([]);
      setPayments([]);
      setEligibility(null);
      return;
    }
    try {
      const [intList, capSnapshot] = await Promise.all([
        listMerchantIntegrations(merchantId),
        getMerchantCapabilities(merchantId, false),
      ]);
      setIntegrations(Array.isArray(intList) ? intList : []);
      setCapabilities(capSnapshot?.capabilities || []);
    } catch (err) {
      setError(formatApiError(err));
    }
  }, []);

  useEffect(() => {
    let active = true;
    const syncDetails = async () => {
      if (!selectedMerchantId) {
        await Promise.resolve();
        if (active) {
          setIntegrations([]);
          setCapabilities([]);
          setPayments([]);
          setEligibility(null);
        }
        return;
      }
      try {
        const [intList, capSnapshot] = await Promise.all([
          listMerchantIntegrations(selectedMerchantId),
          getMerchantCapabilities(selectedMerchantId, false),
        ]);
        if (active) {
          setIntegrations(Array.isArray(intList) ? intList : []);
          setCapabilities(capSnapshot?.capabilities || []);
          setPayments([]);
          setEligibility(null);
        }
      } catch (err) {
        if (active) {
          setError(formatApiError(err));
        }
      }
    };
    syncDetails();
    return () => {
      active = false;
    };
  }, [selectedMerchantId]);

  const handleCreateMerchant = async (e) => {
    e.preventDefault();
    if (!displayName.trim() || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await createMerchantAccount({
        display_name: displayName.trim(),
        environment_mode: envMode,
        default_currency: defaultCurrency,
      });
      setDisplayName("");
      await onMerchantsChanged(created.merchant_account_id);
      setNotice(`Created merchant workspace "${created.display_name}".`);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSaveCredentials = async (e) => {
    e.preventDefault();
    if (!selectedMerchantId || !keyId.trim() || !keySecret.trim() || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const saved = await configureRazorpayIntegration(selectedMerchantId, {
        key_id: keyId.trim(),
        key_secret: keySecret.trim(),
        webhook_secret: webhookSecret.trim() || undefined,
      });
      setKeyId("");
      setKeySecret("");
      setWebhookSecret("");
      await loadMerchantDetails(selectedMerchantId);
      setNotice(`Credentials sealed server-side (${saved.key_id_masked}).`);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleProbe = async () => {
    if (!selectedMerchantId || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const matrix = await probeRazorpayCapabilities(selectedMerchantId);
      await loadMerchantDetails(selectedMerchantId);
      setNotice(
        `Verified ${matrix.enabled_capability_ids.length} enabled capability(ies) for ${matrix.environment_mode.toUpperCase()} account.`
      );
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = async () => {
    if (!selectedMerchantId || busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await revokeMerchantIntegration(selectedMerchantId, "razorpay");
      setPayments([]);
      setEligibility(null);
      await loadMerchantDetails(selectedMerchantId);
      setNotice("Razorpay credentials revoked and wiped from active rotation.");
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleFetchPayments = async () => {
    if (!selectedMerchantId || busy) return;
    setBusy(true);
    setError("");
    try {
      const rows = await listRazorpayPayments(selectedMerchantId, 15);
      setPayments(Array.isArray(rows) ? rows : []);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCheckEligibility = async (paymentId) => {
    if (!selectedMerchantId || busy) return;
    setBusy(true);
    setError("");
    try {
      const report = await inspectPaymentEligibility(selectedMerchantId, paymentId);
      setEligibility(report);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setBusy(false);
    }
  };

  const razorpayInt = integrations.find((i) => i.provider === "razorpay") || null;

  return (
    <section className="integrations-view" id="integrations-section">
      <div className="welcome-section">
        <span className="eyebrow">PRODUCTION CONNECTORS &amp; CREDENTIAL VAULT</span>
        <h1>Merchants &amp; Razorpay Integration</h1>
        <p>
          Configure server-side encrypted merchant credentials with strict live/test separation, probe account-level capabilities, and inspect live payment state.
        </p>
      </div>

      {error && <div className="error-message" role="alert">{error}</div>}
      {notice && <div className="notice-message" role="status">{notice}</div>}

      <div className="ops-grid">
        <div className="ops-panel">
          <div className="panel-header-row">
            <h3>Merchant accounts</h3>
            <span className="muted-count">{merchants.length} workspace(s)</span>
          </div>

          <div className="merchant-list">
            {merchants.length === 0 ? (
              <p className="muted-text">No merchant workspaces yet. Create one below.</p>
            ) : (
              merchants.map((m) => (
                <button
                  key={m.merchant_account_id}
                  type="button"
                  className={`merchant-item ${
                    m.merchant_account_id === selectedMerchantId ? "selected" : ""
                  }`}
                  onClick={() => onSelectMerchant(m.merchant_account_id)}
                >
                  <div>
                    <strong>{m.display_name}</strong>
                    <code>{m.merchant_account_id}</code>
                  </div>
                  <div className="merchant-item-badges">
                    <span className={`env-badge env-${m.environment_mode}`}>
                      {m.environment_mode.toUpperCase()}
                    </span>
                    <span className="currency-pill">{m.default_currency}</span>
                  </div>
                </button>
              ))
            )}
          </div>

          <form className="compact-form-stack" onSubmit={handleCreateMerchant}>
            <h4>Create merchant workspace</h4>
            <input
              type="text"
              placeholder="Merchant display name (e.g., Acme Live India)"
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              minLength={2}
              maxLength={120}
              required
              disabled={busy}
            />
            <div className="inline-two-cols">
              <select
                value={envMode}
                onChange={(e) => setEnvMode(e.target.value)}
                disabled={busy}
                aria-label="Environment mode"
              >
                <option value="live">LIVE Production</option>
                <option value="test">TEST Sandbox</option>
              </select>
              <select
                value={defaultCurrency}
                onChange={(e) => setDefaultCurrency(e.target.value)}
                disabled={busy}
                aria-label="Default currency"
              >
                <option value="INR">INR</option>
                <option value="USD">USD</option>
              </select>
            </div>
            <button type="submit" className="primary-button" disabled={busy || !displayName.trim()}>
              <Plus size={15} />
              Create merchant
            </button>
          </form>
        </div>

        <div className="ops-panel">
          <div className="panel-header-row">
            <h3>Razorpay server-side credential vault</h3>
            {activeMerchant && (
              <span className={`env-badge env-${activeMerchant.environment_mode}`}>
                Requires rzp_{activeMerchant.environment_mode}_*
              </span>
            )}
          </div>

          {!activeMerchant ? (
            <p className="muted-text">Select or create a merchant account to configure Razorpay.</p>
          ) : (
            <>
              {razorpayInt && (
                <div className="vault-status-card">
                  <div className="vault-status-meta">
                    <div>
                      <span>Key ID (masked)</span>
                      <strong><code>{razorpayInt.key_id_masked}</code></strong>
                    </div>
                    <div>
                      <span>Status</span>
                      <strong className={`status-tag status-${razorpayInt.status}`}>
                        {razorpayInt.status.toUpperCase()}
                      </strong>
                    </div>
                    <div>
                      <span>Fingerprint</span>
                      <code>{razorpayInt.credential_fingerprint.slice(0, 16)}...</code>
                    </div>
                  </div>
                  <div className="vault-action-row">
                    <button
                      type="button"
                      className="secondary-button compact-button"
                      onClick={handleProbe}
                      disabled={busy || razorpayInt.status === "revoked"}
                    >
                      <RefreshCw size={14} />
                      Probe live capabilities
                    </button>
                    <button
                      type="button"
                      className="secondary-button danger-button compact-button"
                      onClick={handleRevoke}
                      disabled={busy || razorpayInt.status === "revoked"}
                    >
                      <Trash2 size={14} />
                      Revoke credentials
                    </button>
                  </div>
                </div>
              )}

              <form className="compact-form-stack" onSubmit={handleSaveCredentials} autoComplete="off">
                <h4>{razorpayInt ? "Rotate Razorpay credentials" : "Store encrypted Razorpay credentials"}</h4>
                <input
                  type="text"
                  placeholder={`Key ID (rzp_${activeMerchant.environment_mode}_...)`}
                  value={keyId}
                  onChange={(e) => setKeyId(e.target.value)}
                  required
                  disabled={busy}
                  autoComplete="off"
                />
                <input
                  type="password"
                  placeholder="Key Secret (encrypted with AES-256-GCM at rest)"
                  value={keySecret}
                  onChange={(e) => setKeySecret(e.target.value)}
                  required
                  disabled={busy}
                  autoComplete="new-password"
                />
                <input
                  type="password"
                  placeholder="Webhook Secret (optional, for HMAC verification)"
                  value={webhookSecret}
                  onChange={(e) => setWebhookSecret(e.target.value)}
                  disabled={busy}
                  autoComplete="new-password"
                />
                <button
                  type="submit"
                  className="primary-button"
                  disabled={busy || !keyId.trim() || !keySecret.trim()}
                >
                  <KeyRound size={15} />
                  {razorpayInt ? "Rotate encrypted keys" : "Save encrypted keys"}
                </button>
              </form>
            </>
          )}
        </div>
      </div>

      {activeMerchant && (
        <div className="ops-grid">
          <div className="ops-panel">
            <div className="panel-header-row">
              <h3>Capability discovery matrix</h3>
              <ShieldCheck size={16} />
            </div>
            <div className="capability-list">
              {capabilities.map((cap) => (
                <div className="capability-row" key={cap.capability_id}>
                  <div>
                    <code>{cap.capability_id}</code>
                    <small>{cap.provider}</small>
                  </div>
                  <span className={`cap-pill cap-${cap.status}`}>
                    {cap.status === "approval_gated" ? "Approval gated" : cap.status}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="ops-panel">
            <div className="panel-header-row">
              <h3>Live payment inspector (read-only)</h3>
              <button
                type="button"
                className="secondary-button compact-button"
                onClick={handleFetchPayments}
                disabled={busy || !razorpayInt || razorpayInt.status !== "active"}
              >
                <Activity size={14} />
                Fetch payments
              </button>
            </div>

            {eligibility && (
              <div className={`eligibility-banner ${eligibility.eligible_for_refund ? "ok" : "warn"}`}>
                <div className="eligibility-title">
                  {eligibility.eligible_for_refund ? <CheckCircle2 size={16} /> : <ShieldAlert size={16} />}
                  <strong>{eligibility.payment_id}</strong>
                  <span>{eligibility.status.toUpperCase()}</span>
                </div>
                <p>
                  Refundable balance:{" "}
                  <strong>
                    {formatCurrencyMinor(eligibility.refundable_amount_minor, eligibility.currency)}
                  </strong>
                  {eligibility.disqualification_reason ? ` — ${eligibility.disqualification_reason}` : ""}
                </p>
              </div>
            )}

            {payments.length === 0 ? (
              <p className="muted-text">
                Click &ldquo;Fetch payments&rdquo; after configuring credentials to inspect live payment records.
              </p>
            ) : (
              <div className="compact-table-wrap">
                <table className="compact-table">
                  <thead>
                    <tr>
                      <th>Payment ID</th>
                      <th>Amount</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {payments.map((pay) => (
                      <tr key={pay.id}>
                        <td><code>{pay.id}</code></td>
                        <td>{formatCurrencyMinor(pay.amount, pay.currency)}</td>
                        <td>{pay.status}</td>
                        <td>
                          <button
                            type="button"
                            className="secondary-button compact-button"
                            onClick={() => handleCheckEligibility(pay.id)}
                            disabled={busy}
                          >
                            Eligibility
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
};

export default IntegrationsView;
