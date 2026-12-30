import React, { useState } from "react";
import { Plus, Trash2 } from "lucide-react";
import { useStudio } from "../state/useStudioStore";

export const MemoryPanel: React.FC = () => {
  const { snapshot, createMemory, deleteMemory } = useStudio();
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!body.trim()) return;
    await createMemory(title.trim() || "Note", body.trim());
    setTitle("");
    setBody("");
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <form onSubmit={(e) => void handleAdd(e)} style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <label style={{ fontSize: 12, color: "var(--text-secondary)" }}>
          Save approved note
        </label>
        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          placeholder="Title (optional)"
          style={inputStyle}
        />
        <textarea
          rows={2}
          value={body}
          onChange={(e) => setBody(e.target.value)}
          placeholder="Fact or note to remember..."
          style={{ ...inputStyle, resize: "vertical" }}
        />
        <button type="submit" style={primaryBtnStyle}>
          <Plus size={14} /> Save Memory
        </button>
      </form>

      <div>
        <h3 style={sectionHeading}>Approved Memories ({snapshot.memories.length})</h3>
        {snapshot.memories.length === 0 ? (
          <p style={mutedText}>No saved memories yet.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {snapshot.memories.map((m) => (
              <div key={m.id} style={cardStyle}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <strong style={{ fontSize: 13 }}>{m.title}</strong>
                  {confirmDeleteId === m.id ? (
                    <div style={{ display: "flex", gap: 6 }}>
                      <button
                        type="button"
                        onClick={() => {
                          void deleteMemory(m.id);
                          setConfirmDeleteId(null);
                        }}
                        style={dangerMiniBtn}
                      >
                        Confirm
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        style={neutralMiniBtn}
                      >
                        Cancel
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteId(m.id)}
                      aria-label={`Delete memory ${m.title}`}
                      style={neutralMiniBtn}
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
                <p style={{ margin: "6px 0 0", fontSize: 12.5, color: "var(--text-secondary)" }}>
                  {m.body}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      <div>
        <h3 style={sectionHeading}>Reminders ({snapshot.reminders.length})</h3>
        {snapshot.reminders.length === 0 ? (
          <p style={mutedText}>No pending reminders.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {snapshot.reminders.map((r) => (
              <div key={r.id} style={cardStyle}>
                <div style={{ fontSize: 13 }}>{r.message}</div>
                <div style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 4 }}>
                  {r.status} · {r.dueUtc}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

const inputStyle: React.CSSProperties = {
  width: "100%",
  padding: "8px 10px",
  borderRadius: 10,
  background: "rgba(255,255,255,0.06)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  fontSize: 13,
};

const primaryBtnStyle: React.CSSProperties = {
  height: 36,
  borderRadius: 10,
  border: "none",
  background: "var(--accent-primary)",
  color: "#08040C",
  fontWeight: 600,
  fontSize: 13,
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  gap: 6,
  cursor: "pointer",
};

const sectionHeading: React.CSSProperties = {
  margin: "0 0 8px",
  fontSize: 12,
  textTransform: "uppercase",
  letterSpacing: "0.08em",
  color: "var(--text-muted)",
};

const mutedText: React.CSSProperties = {
  margin: 0,
  fontSize: 12.5,
  color: "var(--text-muted)",
};

const cardStyle: React.CSSProperties = {
  padding: 10,
  borderRadius: 12,
  background: "rgba(255,255,255,0.04)",
  border: "1px solid var(--border-subtle)",
};

const dangerMiniBtn: React.CSSProperties = {
  padding: "3px 8px",
  borderRadius: 6,
  background: "rgba(239, 68, 68, 0.25)",
  border: "1px solid rgba(239, 68, 68, 0.6)",
  color: "#fecaca",
  fontSize: 11,
  cursor: "pointer",
};

const neutralMiniBtn: React.CSSProperties = {
  padding: "3px 8px",
  borderRadius: 6,
  background: "rgba(255,255,255,0.06)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-secondary)",
  fontSize: 11,
  cursor: "pointer",
};
