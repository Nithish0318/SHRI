import React, { useState } from "react";
import { KeyRound, Mic, MicOff, Monitor, MonitorOff, ShieldCheck } from "lucide-react";
import type { MonitoringMode } from "../bridge/contracts";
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
  } = useStudio();

  const [geminiKey, setGeminiKey] = useState("");
  const [openaiKey, setOpenaiKey] = useState("");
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
          {keyStatus && <div style={{ fontSize: 12, color: "var(--status-ok)" }}>{keyStatus}</div>}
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
