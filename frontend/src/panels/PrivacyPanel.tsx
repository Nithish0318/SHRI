import React, { useState } from "react";
import { KeyRound, Lock, Mic, MicOff, Monitor, MonitorOff, ShieldAlert, ShieldCheck, Trash2 } from "lucide-react";
import type { MonitoringMode, ToolPolicyItem } from "../bridge/contracts";
import { useStudio } from "../state/useStudioStore";

export const PrivacyPanel: React.FC = () => {
  const {
    snapshot,
    toggleMic,
    setMonitoringMode,
    togglePaidApi,
    saveApiKey,
    chatgptSignin,
    chatgptDisconnect,
    revokePermission,
    revokeAllPermissions,
  } = useStudio();

  const toolPolicies = snapshot.toolPermissions?.policies ?? [];
  const storedApprovals = snapshot.toolPermissions?.storedApprovals ?? [];
  const riskLabel: Record<ToolPolicyItem["riskLevel"], string> = {
    low_risk: "Level 1 · Auto Execute",
    medium_risk: "Level 2 · Configurable",
    high_risk: "Level 3 · Always Confirm",
    blocked: "Disabled by Policy",
  };

  const [geminiKey, setGeminiKey] = useState("");
  const [openaiKey, setOpenaiKey] = useState("");
  const [customKey, setCustomKey] = useState("");
  const [keyStatus, setKeyStatus] = useState("");
  const [oauthMsg, setOauthMsg] = useState(snapshot.oauthStatus);

  const micMuted = snapshot.permissions.microphoneMuted;
  const monMode = snapshot.permissions.monitoringMode;

  const handleSaveKey = async (secretName: string, value: string, clearFn: () => void) => {
    if (!value.trim()) return;
    const msg = await saveApiKey(secretName, value.trim());
    clearFn();
    setKeyStatus(msg);
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* Microphone & Screen independent permissions */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Hardware &amp; Capture Permissions</h3>
        <div style={rowBetween}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            {micMuted ? <MicOff size={16} /> : <Mic size={16} color="var(--accent-primary)" />}
            <span>Microphone: {micMuted ? "Muted" : "Live"}</span>
          </div>
          <button
            type="button"
            onClick={() => void toggleMic()}
            style={toggleBtn(micMuted)}
          >
            {micMuted ? "Unmute" : "Mute"}
          </button>
        </div>

        <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 13 }}>
            <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {monMode === "off" ? <MonitorOff size={16} /> : <Monitor size={16} color="#fbbf24" />}
              Screen Monitoring: {monMode.toUpperCase()}
            </span>
            {monMode !== "off" && (
              <button
                type="button"
                onClick={() => void setMonitoringMode("off")}
                style={neutralBtn}
              >
                Pause
              </button>
            )}
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(4, 1fr)", gap: 6 }}>
            {(["off", "basic", "smart", "intelligent"] as MonitoringMode[]).map((mode) => (
              <button
                key={mode}
                type="button"
                onClick={() => void setMonitoringMode(mode)}
                style={{
                  padding: "6px 4px",
                  borderRadius: 8,
                  border:
                    monMode === mode
                      ? "1px solid var(--accent-primary)"
                      : "1px solid var(--border-subtle)",
                  background: monMode === mode ? "rgba(255,255,255,0.1)" : "transparent",
                  color: "var(--text-primary)",
                  fontSize: 11.5,
                  textTransform: "capitalize",
                  cursor: "pointer",
                }}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>
      </section>

      {/* Paid API toggle */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>Cloud &amp; Paid APIs</h3>
        <label style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 13, cursor: "pointer" }}>
          <input
            type="checkbox"
            checked={snapshot.permissions.paidApiEnabled}
            onChange={(e) => void togglePaidApi(e.target.checked)}
          />
          <span>Enable Paid APIs (Gemini / OpenAI API Key)</span>
        </label>
      </section>

      {/* ChatGPT Plan OAuth */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>ChatGPT Plan (OAuth PKCE)</h3>
        <div style={{ fontSize: 12.5, color: "var(--text-secondary)", marginBottom: 10 }}>
          Status: <strong style={{ color: "var(--text-primary)" }}>{oauthMsg || snapshot.oauthStatus}</strong>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button
            type="button"
            onClick={async () => setOauthMsg(await chatgptSignin())}
            style={accentBtn}
          >
            <ShieldCheck size={14} /> Sign in with ChatGPT
          </button>
          <button
            type="button"
            onClick={async () => setOauthMsg(await chatgptDisconnect())}
            style={neutralBtn}
          >
            Disconnect
          </button>
        </div>
      </section>

      {/* Credential Vault API Keys */}
      <section style={cardStyle}>
        <h3 style={sectionTitle}>API Keys (Windows Credential Manager)</h3>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          <div style={{ display: "flex", gap: 6 }}>
            <input
              type="password"
              value={geminiKey}
              onChange={(e) => setGeminiKey(e.target.value)}
              placeholder="Paste Gemini API Key"
              aria-label="Gemini API Key"
              style={inputStyle}
            />
            <button
              type="button"
              onClick={() => void handleSaveKey("gemini_api_key", geminiKey, () => setGeminiKey(""))}
              style={neutralBtn}
            >
              <KeyRound size={13} /> Save
            </button>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <input
              type="password"
              value={openaiKey}
              onChange={(e) => setOpenaiKey(e.target.value)}
              placeholder="Paste OpenAI API Key"
              aria-label="OpenAI API Key"
              style={inputStyle}
            />
            <button
              type="button"
              onClick={() => void handleSaveKey("openai_api_key", openaiKey, () => setOpenaiKey(""))}
              style={neutralBtn}
            >
              <KeyRound size={13} /> Save
            </button>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <input
              type="password"
              value={customKey}
              onChange={(e) => setCustomKey(e.target.value)}
              placeholder="Paste Custom Model API Key (Optional)"
              aria-label="Custom Model API Key"
              style={inputStyle}
            />
            <button
              type="button"
              onClick={() => void handleSaveKey("custom_api_key", customKey, () => setCustomKey(""))}
              style={neutralBtn}
            >
              <KeyRound size={13} /> Save
            </button>
          </div>
          {keyStatus && <div style={{ fontSize: 12, color: "var(--status-ok)" }}>{keyStatus}</div>}
        </div>
      </section>

      {/* Settings > Privacy > Permissions */}
      <section style={cardStyle} aria-label="Permissions">
        <div style={{ ...rowBetween, marginBottom: 10 }}>
          <h3 style={{ ...sectionTitle, margin: 0 }}>Permissions</h3>
          {storedApprovals.length > 0 && (
            <button
              type="button"
              onClick={() => void revokeAllPermissions()}
              style={neutralBtn}
            >
              <Trash2 size={12} /> Revoke All
            </button>
          )}
        </div>

        {/* Stored Level 2 Approvals */}
        <div style={{ marginBottom: 12 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 6 }}>
            Stored Approvals ({storedApprovals.length})
          </div>
          {storedApprovals.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
              No stored session or scope approvals.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {storedApprovals.map((grant) => (
                <div
                  key={`${grant.toolId}:${grant.scopeKey}`}
                  style={{
                    ...rowBetween,
                    padding: "8px 10px",
                    borderRadius: 8,
                    background: "rgba(255,255,255,0.04)",
                    border: "1px solid var(--border-subtle)",
                  }}
                >
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 12.5, fontWeight: 600 }}>
                      {grant.toolId} <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>({grant.scopeKey})</span>
                    </div>
                    <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {grant.persistent ? "Always allowed for scope" : "Allowed for this session"}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void revokePermission(grant.toolId, grant.scopeKey)}
                    style={neutralBtn}
                  >
                    Revoke
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Categorized Tool Policy Registry */}
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div style={{ fontSize: 12, color: "var(--text-secondary)", marginBottom: 2 }}>
            Tool Risk Policies
          </div>
          {toolPolicies.map((policy) => (
            <div
              key={policy.toolId}
              style={{
                ...rowBetween,
                padding: "7px 10px",
                borderRadius: 8,
                background: "rgba(255,255,255,0.03)",
                border: "1px solid var(--border-subtle)",
              }}
            >
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: 12.5, fontWeight: 600, display: "flex", alignItems: "center", gap: 6 }}>
                  {policy.protected ? <Lock size={12} color="#f87171" /> : <ShieldAlert size={12} color="var(--accent-primary)" />}
                  <span>{policy.displayName}</span>
                </div>
                <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                  {policy.category.replace(/_/g, " ")} · {riskLabel[policy.riskLevel]}
                </div>
              </div>
              <span
                style={{
                  fontSize: 10.5,
                  padding: "3px 7px",
                  borderRadius: 6,
                  background: policy.protected ? "rgba(248,113,113,0.14)" : "rgba(255,255,255,0.06)",
                  color: policy.protected ? "#fca5a5" : "var(--text-secondary)",
                  whiteSpace: "nowrap",
                }}
              >
                {policy.protected ? "Protected" : policy.riskLevel === "low_risk" ? "Auto" : "Ask / Scope"}
              </span>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

const cardStyle: React.CSSProperties = {
  padding: 13,
  borderRadius: 14,
  background: "rgba(255,255,255,0.04)",
  border: "1px solid var(--border-subtle)",
};

const sectionTitle: React.CSSProperties = {
  margin: "0 0 10px",
  fontSize: 12,
  textTransform: "uppercase",
  letterSpacing: "0.08em",
  color: "var(--text-muted)",
};

const rowBetween: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  gap: 8,
};

const inputStyle: React.CSSProperties = {
  flex: 1,
  padding: "7px 10px",
  borderRadius: 8,
  background: "rgba(255,255,255,0.06)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 12.5,
};

const neutralBtn: React.CSSProperties = {
  padding: "6px 10px",
  borderRadius: 8,
  background: "rgba(255,255,255,0.08)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 12,
  display: "flex",
  alignItems: "center",
  gap: 5,
  cursor: "pointer",
};

const accentBtn: React.CSSProperties = {
  padding: "7px 12px",
  borderRadius: 8,
  background: "var(--accent-primary)",
  border: "none",
  color: "#08040C",
  fontWeight: 600,
  fontSize: 12,
  display: "flex",
  alignItems: "center",
  gap: 5,
  cursor: "pointer",
};

const toggleBtn = (muted: boolean): React.CSSProperties => ({
  padding: "6px 12px",
  borderRadius: 8,
  border: "1px solid var(--border-subtle)",
  background: muted ? "rgba(255,255,255,0.08)" : "var(--accent-primary)",
  color: muted ? "var(--text-primary)" : "#08040C",
  fontWeight: 600,
  fontSize: 12,
  cursor: "pointer",
});
