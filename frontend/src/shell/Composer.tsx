import React, { useRef, useState } from "react";
import { ArrowUp, Mic, MicOff, Plus, Square } from "lucide-react";
import { useStudio } from "../state/useStudioStore";

export const Composer: React.FC<{ isCompact: boolean }> = ({ isCompact }) => {
  const {
    snapshot,
    draft,
    setDraft,
    sendText,
    toggleMic,
    stopAll,
    setActiveTab,
    clearConversation,
  } = useStudio();

  const [plusOpen, setPlusOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);
  const isComposingRef = useRef(false);

  const micMuted = snapshot.permissions.microphoneMuted;
  const isListening = snapshot.assistantState === "LISTENING" && !micMuted;
  const canSend = draft.trim().length > 0 && !sending;

  const handleSubmit = async () => {
    const text = draft.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      const ok = await sendText(text);
      if (ok) {
        setDraft("");
      }
    } finally {
      setSending(false);
      inputRef.current?.focus();
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (isComposingRef.current || e.nativeEvent.isComposing) return;
    if (e.repeat) return;
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSubmit();
    }
  };

  return (
    <div
      style={{
        position: "relative",
        zIndex: 18,
        width: isCompact ? "calc(100% - 24px)" : "min(860px, calc(100% - 140px))",
        margin: isCompact ? "0 auto 14px" : "0 auto 28px",
        display: "flex",
        alignItems: "center",
        gap: 10,
        flexShrink: 0,
      }}
    >
      {/* Plus quick menu */}
      {plusOpen && (
        <div
          className="glass-panel"
          role="menu"
          aria-label="Quick actions"
          style={{
            position: "absolute",
            left: 0,
            bottom: 64,
            width: 210,
            padding: 8,
            borderRadius: 16,
            display: "flex",
            flexDirection: "column",
            gap: 4,
            zIndex: 30,
          }}
        >
          <button
            type="button"
            role="menuitem"
            style={menuItemStyle}
            onClick={() => {
              setPlusOpen(false);
              setActiveTab("settings");
            }}
          >
            Appearance & Themes
          </button>
          <button
            type="button"
            role="menuitem"
            style={menuItemStyle}
            onClick={() => {
              setPlusOpen(false);
              setActiveTab("privacy");
            }}
          >
            Screen & Mic Privacy
          </button>
          <button
            type="button"
            role="menuitem"
            style={menuItemStyle}
            onClick={() => {
              setPlusOpen(false);
              void clearConversation();
            }}
          >
            Clear Conversation
          </button>
        </div>
      )}

      {/* Main pill */}
      <div
        className="glass-pill"
        style={{
          flex: 1,
          minHeight: 54,
          borderRadius: 999,
          display: "flex",
          alignItems: "center",
          padding: "5px 7px 5px 10px",
          gap: 10,
          borderColor:
            snapshot.assistantState === "WAITING_APPROVAL"
              ? "var(--status-warn)"
              : "var(--border-subtle)",
        }}
      >
        <button
          type="button"
          onClick={() => setPlusOpen((v) => !v)}
          aria-label="Quick actions menu"
          aria-expanded={plusOpen}
          style={{
            width: 40,
            height: 40,
            borderRadius: "50%",
            background: "transparent",
            border: "none",
            color: "var(--text-primary)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: "pointer",
            flexShrink: 0,
          }}
        >
          <Plus size={19} />
        </button>

        <span style={{ width: 1, height: 22, background: "var(--border-subtle)", flexShrink: 0 }} />

        <textarea
          ref={inputRef}
          rows={1}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={handleKeyDown}
          onCompositionStart={() => {
            isComposingRef.current = true;
          }}
          onCompositionEnd={() => {
            isComposingRef.current = false;
          }}
          placeholder="Ask SHRI anything"
          aria-label="Ask SHRI anything"
          style={{
            flex: 1,
            background: "transparent",
            border: "none",
            outline: "none",
            resize: "none",
            color: "var(--text-primary)",
            fontSize: 15.5,
            lineHeight: "22px",
            maxHeight: 96,
            padding: "8px 4px",
          }}
        />

        {/* Microphone button */}
        <button
          type="button"
          onClick={() => void toggleMic()}
          aria-label={micMuted ? "Unmute microphone" : "Mute microphone"}
          aria-pressed={!micMuted}
          title={micMuted ? "Microphone muted (click to unmute)" : "Microphone live (click to mute)"}
          style={{
            width: 42,
            height: 42,
            borderRadius: "50%",
            border: micMuted
              ? "1px solid rgba(184, 140, 255, 0.38)"
              : "1px solid rgba(255, 255, 255, 0.35)",
            background:
              isListening || !micMuted
                ? "linear-gradient(135deg, var(--accent-primary) 0%, var(--accent-secondary) 100%)"
                : "rgba(184, 140, 255, 0.14)",
            color: isListening || !micMuted ? "#FFFFFF" : "var(--text-primary)",
            boxShadow:
              isListening || !micMuted
                ? "0 0 24px var(--accent-glow)"
                : "0 0 12px rgba(184, 140, 255, 0.2)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: "pointer",
            flexShrink: 0,
            transition: "background 180ms ease, box-shadow 180ms ease",
          }}
        >
          {micMuted ? <MicOff size={18} /> : <Mic size={18} />}
        </button>

        {/* Send button */}
        <button
          type="button"
          onClick={() => void handleSubmit()}
          disabled={!canSend}
          aria-label="Send message"
          title="Send (Enter)"
          style={{
            width: 40,
            height: 40,
            borderRadius: "50%",
            border: "1px solid var(--border-subtle)",
            background: canSend ? "rgba(255,255,255,0.18)" : "rgba(255,255,255,0.06)",
            color: canSend ? "#FFFFFF" : "var(--text-muted)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            cursor: canSend ? "pointer" : "default",
            flexShrink: 0,
          }}
        >
          <ArrowUp size={18} />
        </button>
      </div>

      {/* Standalone Stop All square button */}
      <button
        type="button"
        onClick={() => void stopAll()}
        aria-label="Stop all active tasks, mute mic, and pause screen"
        title="Stop all (Ctrl+Alt+Shift+S)"
        className="glass-pill"
        style={{
          width: 52,
          height: 52,
          borderRadius: 15,
          color: "#FFFFFF",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          cursor: "pointer",
          flexShrink: 0,
        }}
      >
        <Square size={15} fill="#FFFFFF" />
      </button>
    </div>
  );
};

const menuItemStyle: React.CSSProperties = {
  width: "100%",
  textAlign: "left",
  padding: "9px 12px",
  borderRadius: 10,
  background: "transparent",
  border: "none",
  color: "var(--text-primary)",
  fontSize: 13,
  cursor: "pointer",
};
