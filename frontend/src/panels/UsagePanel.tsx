import React from "react";
import { useStudio } from "../state/useStudioStore";

export const UsagePanel: React.FC = () => {
  const { snapshot, setActiveTab } = useStudio();
  const { usage } = snapshot;
  const pct = Math.min(100, Math.round(usage.ratio * 100));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div
        style={{
          padding: 14,
          borderRadius: 14,
          background: "rgba(255,255,255,0.04)",
          border: "1px solid var(--border-subtle)",
        }}
      >
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>
          Estimated Monthly Spend
        </div>
        <div style={{ fontSize: 22, fontWeight: 600 }}>{usage.displayTotal}</div>
        <div style={{ fontSize: 12, color: "var(--text-secondary)", marginTop: 4 }}>
          Guardrail limit: ${usage.limitUsd.toFixed(2)} ({pct}% used)
        </div>

        <div
          style={{
            marginTop: 12,
            height: 6,
            borderRadius: 999,
            background: "rgba(255,255,255,0.1)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${pct}%`,
              height: "100%",
              background: usage.blocked
                ? "var(--status-danger)"
                : usage.warningReached
                  ? "var(--status-warn)"
                  : "var(--accent-primary)",
            }}
          />
        </div>

        {usage.hasUnknown && (
          <p style={{ margin: "10px 0 0", fontSize: 12, color: "#fbbf24" }}>
            Some provider calls did not report token/cost telemetry; actual spend may exceed the
            known total.
          </p>
        )}
      </div>

      <div
        style={{
          padding: 14,
          borderRadius: 14,
          background: "rgba(255,255,255,0.04)",
          border: "1px solid var(--border-subtle)",
          fontSize: 13,
          color: "var(--text-secondary)",
          lineHeight: 1.5,
        }}
      >
        <div>
          Active Provider: <strong style={{ color: "var(--text-primary)" }}>{snapshot.providerLabel}</strong>
        </div>
        <div style={{ marginTop: 6 }}>
          Local commands and Ollama run at $0.00. Paid cloud APIs require explicit opt-in in
          Privacy &amp; Settings.
        </div>
        <button
          type="button"
          onClick={() => setActiveTab("settings")}
          style={{
            marginTop: 12,
            padding: "7px 12px",
            borderRadius: 8,
            background: "rgba(255,255,255,0.08)",
            border: "1px solid var(--border-subtle)",
            color: "var(--text-primary)",
            fontSize: 12.5,
            cursor: "pointer",
          }}
        >
          Configure Provider
        </button>
      </div>
    </div>
  );
};
