import React, { useEffect } from "react";
import { ArrowLeft, X } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { DrawerTab } from "../bridge/contracts";
import { useStudio } from "../state/useStudioStore";

const TAB_TITLES: Record<Exclude<DrawerTab, "home">, string> = {
  chat: "Conversation",
  memory: "Memory & Reminders",
  usage: "Usage & Budget",
  privacy: "Privacy & Credentials",
  settings: "Settings & Appearance",
};

export const DrawerContainer: React.FC<{
  isCompact: boolean;
  children: React.ReactNode;
}> = ({ isCompact, children }) => {
  const { activeTab, setActiveTab, effectiveReducedMotion } = useStudio();
  const isOpen = activeTab !== "home";

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setActiveTab("home");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isOpen, setActiveTab]);

  return (
    <AnimatePresence>
      {isOpen && (
        <motion.aside
          key="studio-drawer"
          role="region"
          aria-label={TAB_TITLES[activeTab]}
          initial={effectiveReducedMotion ? { opacity: 1 } : { opacity: 0, x: isCompact ? 0 : 28 }}
          animate={{ opacity: 1, x: 0 }}
          exit={effectiveReducedMotion ? { opacity: 0 } : { opacity: 0, x: isCompact ? 0 : 28 }}
          transition={{ duration: effectiveReducedMotion ? 0 : 0.18, ease: "easeOut" }}
          className="glass-panel"
          style={
            isCompact
              ? {
                  position: "absolute",
                  inset: "52px 0 0 0",
                  zIndex: 25,
                  display: "flex",
                  flexDirection: "column",
                  borderRadius: 0,
                }
              : {
                  position: "absolute",
                  top: 60,
                  right: 18,
                  bottom: 94,
                  width: "var(--drawer-width)",
                  zIndex: 22,
                  borderRadius: 20,
                  display: "flex",
                  flexDirection: "column",
                  overflow: "hidden",
                }
          }
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "14px 16px",
              borderBottom: "1px solid var(--border-subtle)",
              flexShrink: 0,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              {isCompact && (
                <button
                  type="button"
                  onClick={() => setActiveTab("home")}
                  aria-label="Back to stage"
                  style={iconBtnStyle}
                >
                  <ArrowLeft size={16} />
                </button>
              )}
              <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>
                {TAB_TITLES[activeTab]}
              </h2>
            </div>
            <button
              type="button"
              onClick={() => setActiveTab("home")}
              aria-label="Close panel"
              style={iconBtnStyle}
            >
              <X size={16} />
            </button>
          </div>
          <div style={{ flex: 1, overflowY: "auto", padding: 16 }}>{children}</div>
        </motion.aside>
      )}
    </AnimatePresence>
  );
};

const iconBtnStyle: React.CSSProperties = {
  width: 32,
  height: 32,
  borderRadius: 8,
  background: "rgba(255,255,255,0.06)",
  border: "1px solid var(--border-subtle)",
  color: "var(--text-primary)",
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  cursor: "pointer",
};
