import React from "react";
import { useStudio } from "../state/useStudioStore";
import { Waveform } from "./Waveform";

function getTruthfulStateLabel(
  state: string,
  micMuted: boolean,
  activeTask: string | null,
  lastError: string | null,
  connection: "ready" | "offline"
): string {
  if (state === "WAITING_APPROVAL") return "Waiting for approval";
  if (state === "EXECUTING") return activeTask ? `Executing: ${activeTask}` : "Executing...";
  if (state === "SPEAKING") return "Speaking...";
  if (state === "PROCESSING") return "Thinking...";
  if (state === "LISTENING") return micMuted ? "Mic muted" : "Listening...";
  if (state === "OFFLINE" || connection === "offline") return "Offline · Local commands ready";
  if (state === "ERROR") return lastError || "Assistant error";
  return micMuted ? "Ready · Mic muted" : "Ready";
}

export const HeroStage: React.FC<{ isCompact: boolean }> = ({ isCompact }) => {
  const { snapshot, audioLevels, effectiveReducedMotion, stopAll } = useStudio();

  const owner = snapshot.owner.trim();
  const greeting = owner ? `Hey, ${owner}` : "Hey there";
  const micMuted = snapshot.permissions.microphoneMuted;
  const stateLabel = getTruthfulStateLabel(
    snapshot.assistantState,
    micMuted,
    snapshot.activeTask,
    snapshot.lastError,
    snapshot.connection
  );

  const isApproval = snapshot.assistantState === "WAITING_APPROVAL";
  const isExecuting = snapshot.assistantState === "EXECUTING";

  return (
    <div
      style={{
        position: "relative",
        zIndex: 10,
        flex: 1,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "flex-end",
        paddingBottom: isCompact ? 12 : 26,
        pointerEvents: "none",
      }}
    >
      {/* Upper half intentionally open for the 3D scene */}
      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: isCompact ? 6 : 10,
          textAlign: "center",
          padding: "0 20px",
        }}
      >
        <h1
          style={{
            margin: 0,
            fontSize: isCompact ? "clamp(26px, 6vw, 34px)" : "clamp(32px, 4.2vw, 48px)",
            fontWeight: 600,
            letterSpacing: "-0.02em",
            lineHeight: 1.15,
            color: "#FFFFFF",
            textShadow: "0 4px 24px rgba(0, 0, 0, 0.75)",
          }}
        >
          {greeting}
        </h1>

        <Waveform
          assistantState={snapshot.assistantState}
          micMuted={micMuted}
          inputLevel={audioLevels.inputLevel}
          outputLevel={audioLevels.outputLevel}
          reducedMotion={effectiveReducedMotion}
        />

        <div
          role="status"
          aria-live="polite"
          style={{
            fontSize: 13.5,
            fontWeight: 400,
            color: isApproval ? "#fbbf24" : "var(--text-secondary)",
            textShadow: "0 2px 12px rgba(0, 0, 0, 0.85)",
            display: "flex",
            alignItems: "center",
            gap: 8,
            pointerEvents: "auto",
          }}
        >
          <span>{stateLabel}</span>
          {isExecuting && (
            <button
              type="button"
              onClick={() => void stopAll()}
              style={{
                background: "rgba(239, 68, 68, 0.2)",
                border: "1px solid rgba(239, 68, 68, 0.5)",
                color: "#fca5a5",
                borderRadius: 999,
                padding: "2px 10px",
                fontSize: 11.5,
                cursor: "pointer",
              }}
            >
              Cancel
            </button>
          )}
        </div>

        {isApproval && snapshot.pendingApproval && (
          <div
            className="glass-panel"
            style={{
              marginTop: 4,
              padding: "8px 14px",
              borderRadius: 12,
              borderColor: "var(--status-warn)",
              maxWidth: 420,
              fontSize: 12.5,
              color: "#fde68a",
              pointerEvents: "auto",
            }}
          >
            Pending native approval: <strong>{snapshot.pendingApproval.toolId}</strong> —{" "}
            {snapshot.pendingApproval.previewText}
          </div>
        )}
      </div>
    </div>
  );
};
