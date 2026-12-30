import React, { useState } from "react";
import { Minus, Monitor, MonitorOff, Pause, Square, X } from "lucide-react";
import { useStudio } from "../state/useStudioStore";

export const TitleBar: React.FC<{ isCompact: boolean }> = ({ isCompact }) => {
  const { snapshot, setActiveTab, setMonitoringMode, windowAction } = useStudio();
  const [popoverOpen, setPopoverOpen] = useState(false);

  const isOffline = snapshot.connection === "offline" || snapshot.assistantState === "OFFLINE";
  const isApproval = snapshot.assistantState === "WAITING_APPROVAL";
  const screenActive = snapshot.permissions.monitoringMode !== "off";

  const dotColor = isOffline
    ? "var(--status-danger)"
    : isApproval
      ? "var(--status-warn)"
      : "var(--status-ok)";

  const modeLabel = isOffline ? "Offline" : snapshot.providerLabel;
  const screenLabel = screenActive
    ? `Screen: ${snapshot.permissions.monitoringMode.toUpperCase()}`
    : "Screen off";

  return (
    <header
      onMouseDown={(e) => {
        if ((e.target as HTMLElement).closest("button")) return;
        if (e.detail === 2) {
          windowAction("maximize");
        } else {
          windowAction("drag");
        }
      }}
      style={{
        position: "relative",
        zIndex: 20,
        height: "var(--header-height)",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        padding: isCompact ? "0 12px" : "0 18px",
        flexShrink: 0,
      }}
    >
      {/* Left: 4-point sparkle + spaced SHRI wordmark */}
      <div style={{ display: "flex", alignItems: "center", gap: 12, pointerEvents: "none" }}>
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path
            d="M12 2L14.4 9.6L22 12L14.4 14.4L12 22L9.6 14.4L2 12L9.6 9.6L12 2Z"
            fill="#FFFFFF"
          />
        </svg>
        <span
          style={{
            fontSize: 13,
            fontWeight: 500,
            letterSpacing: "0.34em",
            color: "var(--text-primary)",
          }}
        >
          SHRI
        </span>
      </div>

      {/* Right: status indicators & window controls */}
      <div style={{ display: "flex", alignItems: "center", gap: isCompact ? 6 : 12 }}>
        {isCompact ? (
          <div style={{ position: "relative" }}>
            <button
              type="button"
              onClick={() => setPopoverOpen((v) => !v)}
              aria-label={`Status: ${modeLabel}, ${screenLabel}`}
              className="glass-pill"
              style={{
                height: 34,
                padding: "0 10px",
                borderRadius: 999,
                color: "var(--text-primary)",
                display: "flex",
                alignItems: "center",
                gap: 6,
                cursor: "pointer",
                fontSize: 12,
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  background: dotColor,
                  boxShadow: `0 0 8px ${dotColor}`,
                }}
              />
              {screenActive ? <Monitor size={14} /> : <MonitorOff size={14} />}
            </button>

            {popoverOpen && (
              <div
                className="glass-panel"
                role="dialog"
                aria-label="Assistant status details"
                style={{
                  position: "absolute",
                  right: 0,
                  top: 40,
                  width: 220,
                  padding: 12,
                  borderRadius: 14,
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  zIndex: 35,
                }}
              >
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  Provider: <strong style={{ color: "var(--text-primary)" }}>{modeLabel}</strong>
                </div>
                <div style={{ fontSize: 12, color: "var(--text-secondary)" }}>
                  {screenLabel}
                </div>
                <div style={{ display: "flex", gap: 6 }}>
                  <button
                    type="button"
                    onClick={() => {
                      setPopoverOpen(false);
                      setActiveTab("usage");
                    }}
                    style={compactActionBtnStyle}
                  >
                    Usage
                  </button>
                  {screenActive && (
                    <button
                      type="button"
                      onClick={() => {
                        void setMonitoringMode("off");
                        setPopoverOpen(false);
                      }}
                      style={compactActionBtnStyle}
                    >
                      Pause screen
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        ) : (
          <>
            <button
              type="button"
              onClick={() => setActiveTab("usage")}
              title="View usage and provider mode"
              aria-label={`Provider mode: ${modeLabel}. Open usage details`}
              style={{
                background: "transparent",
                border: "none",
                color: "var(--text-primary)",
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "6px 8px",
                borderRadius: 8,
                cursor: "pointer",
                fontSize: 12.5,
                fontWeight: 500,
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  background: dotColor,
                  boxShadow: `0 0 8px ${dotColor}`,
                }}
              />
              <span>{modeLabel}</span>
            </button>

            <span style={{ width: 1, height: 14, background: "var(--border-subtle)" }} />

            <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
              <button
                type="button"
                onClick={() => setActiveTab("privacy")}
                title="Screen monitoring settings"
                aria-label={`${screenLabel}. Open privacy settings`}
                style={{
                  background: screenActive ? "rgba(245, 158, 11, 0.14)" : "transparent",
                  border: screenActive ? "1px solid rgba(245, 158, 11, 0.4)" : "1px solid transparent",
                  color: screenActive ? "#fbbf24" : "var(--text-secondary)",
                  display: "flex",
                  alignItems: "center",
                  gap: 7,
                  padding: "5px 9px",
                  borderRadius: 8,
                  cursor: "pointer",
                  fontSize: 12.5,
                }}
              >
                {screenActive ? <Monitor size={15} /> : <MonitorOff size={15} />}
                <span>{screenLabel}</span>
              </button>

              {screenActive && (
                <button
                  type="button"
                  onClick={() => void setMonitoringMode("off")}
                  aria-label="Pause screen monitoring"
                  title="Pause screen monitoring"
                  style={{
                    background: "rgba(255,255,255,0.08)",
                    border: "1px solid var(--border-subtle)",
                    color: "var(--text-primary)",
                    height: 26,
                    padding: "0 8px",
                    borderRadius: 7,
                    fontSize: 11,
                    display: "flex",
                    alignItems: "center",
                    gap: 4,
                    cursor: "pointer",
                  }}
                >
                  <Pause size={11} />
                  Pause
                </button>
              )}
            </div>

            <span style={{ width: 1, height: 14, background: "var(--border-subtle)" }} />
          </>
        )}

        {/* Native window controls */}
        <div style={{ display: "flex", alignItems: "center", gap: 2 }}>
          <button
            type="button"
            onClick={() => windowAction("minimize")}
            aria-label="Minimize window"
            style={winBtnStyle}
          >
            <Minus size={14} />
          </button>
          <button
            type="button"
            onClick={() => windowAction("maximize")}
            aria-label="Maximize or restore window"
            style={winBtnStyle}
          >
            <Square size={12} />
          </button>
          <button
            type="button"
            onClick={() => windowAction("close")}
            aria-label="Close window"
            style={winBtnStyle}
          >
            <X size={15} />
          </button>
        </div>
      </div>
    </header>
  );
};

const winBtnStyle: React.CSSProperties = {
  width: 34,
  height: 30,
  borderRadius: 8,
  background: "transparent",
  border: "none",
  color: "var(--text-secondary)",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  cursor: "pointer",
};

const compactActionBtnStyle: React.CSSProperties = {
  flex: 1,
  height: 32,
  borderRadius: 8,
  background: "rgba(255,255,255,0.08)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 12,
  cursor: "pointer",
};
