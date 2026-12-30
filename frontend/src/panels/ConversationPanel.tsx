import React, { useEffect, useRef, useState } from "react";
import { Check, Copy, RotateCcw, Trash2 } from "lucide-react";
import { useStudio } from "../state/useStudioStore";

export const ConversationPanel: React.FC = () => {
  const { snapshot, sendText, clearConversation } = useStudio();
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [snapshot.conversation.length]);

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1400);
    } catch {
      // Clipboard unavailable
    }
  };

  if (snapshot.conversation.length === 0) {
    return (
      <div style={{ color: "var(--text-secondary)", fontSize: 13.5, lineHeight: 1.6 }}>
        <p style={{ marginTop: 0 }}>
          No messages yet. Type a command below like <code>time</code>, <code>status</code>,{" "}
          <code>open calculator</code>, or ask SHRI a question.
        </p>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <div style={{ display: "flex", justifyContent: "flex-end" }}>
        <button
          type="button"
          onClick={() => void clearConversation()}
          style={{
            background: "rgba(255,255,255,0.06)",
            border: "1px solid var(--border-subtle)",
            color: "var(--text-secondary)",
            borderRadius: 8,
            padding: "5px 10px",
            fontSize: 12,
            display: "flex",
            alignItems: "center",
            gap: 6,
            cursor: "pointer",
          }}
        >
          <Trash2 size={13} />
          Clear
        </button>
      </div>

      {snapshot.conversation.map((msg) => {
        const isUser = msg.role === "user";
        return (
          <div
            key={msg.id}
            style={{
              alignSelf: isUser ? "flex-end" : "flex-start",
              maxWidth: "88%",
              padding: "10px 13px",
              borderRadius: 14,
              background: isUser ? "rgba(255, 255, 255, 0.1)" : "rgba(255, 255, 255, 0.04)",
              border: `1px solid ${isUser ? "var(--accent-primary)" : "var(--border-subtle)"}`,
              fontSize: 13.5,
              lineHeight: 1.5,
              whiteSpace: "pre-wrap",
              wordBreak: "break-word",
            }}
          >
            <div
              style={{
                fontSize: 11,
                color: "var(--text-muted)",
                marginBottom: 4,
                display: "flex",
                justifyContent: "space-between",
                gap: 12,
              }}
            >
              <span>{isUser ? snapshot.owner : snapshot.assistant}</span>
              <span>{msg.status === "streaming" ? "Thinking..." : msg.providerId}</span>
            </div>
            <div>{msg.text || (msg.status === "streaming" ? "…" : "")}</div>
            <div style={{ display: "flex", gap: 6, marginTop: 6, justifyContent: "flex-end" }}>
              {msg.text && (
                <button
                  type="button"
                  onClick={() => void handleCopy(msg.id, msg.text)}
                  aria-label="Copy message"
                  style={miniActionBtn}
                >
                  {copiedId === msg.id ? <Check size={12} /> : <Copy size={12} />}
                </button>
              )}
              {isUser && (
                <button
                  type="button"
                  onClick={() => void sendText(msg.text)}
                  aria-label="Retry message"
                  title="Send again"
                  style={miniActionBtn}
                >
                  <RotateCcw size={12} />
                </button>
              )}
            </div>
          </div>
        );
      })}
      <div ref={bottomRef} />
    </div>
  );
};

const miniActionBtn: React.CSSProperties = {
  width: 26,
  height: 24,
  borderRadius: 6,
  background: "transparent",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-secondary)",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  cursor: "pointer",
};
