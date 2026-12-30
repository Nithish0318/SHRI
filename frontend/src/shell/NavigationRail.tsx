import React from "react";
import { AudioLines, Layers, MessageCircle, Settings, Shield } from "lucide-react";
import type { DrawerTab } from "../bridge/contracts";
import { useStudio } from "../state/useStudioStore";

interface NavItem {
  id: Exclude<DrawerTab, "usage">;
  label: string;
  icon: React.ReactNode;
}

const NAV_ITEMS: NavItem[] = [
  { id: "home", label: "Home", icon: <AudioLines size={18} /> },
  { id: "chat", label: "Chat", icon: <MessageCircle size={18} /> },
  { id: "memory", label: "Memory", icon: <Layers size={18} /> },
  { id: "privacy", label: "Privacy", icon: <Shield size={18} /> },
  { id: "settings", label: "Settings", icon: <Settings size={18} /> },
];

export const NavigationRail: React.FC<{ isCompact: boolean }> = ({ isCompact }) => {
  const { activeTab, setActiveTab } = useStudio();

  const handleSelect = (id: Exclude<DrawerTab, "usage">) => {
    if (id === "home") {
      setActiveTab("home");
    } else if (activeTab === id) {
      setActiveTab("home");
    } else {
      setActiveTab(id);
    }
  };

  if (isCompact) {
    return (
      <nav
        aria-label="Primary navigation"
        className="glass-pill"
        style={{
          position: "relative",
          zIndex: 18,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 6,
          padding: "5px 10px",
          borderRadius: 999,
          margin: "0 auto 8px",
        }}
      >
        {NAV_ITEMS.map((item) => {
          const active = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => handleSelect(item.id)}
              aria-label={item.label}
              aria-current={active ? "page" : undefined}
              title={item.label}
              style={{
                width: 40,
                height: 36,
                borderRadius: 12,
                border: active ? "1.5px solid var(--accent-primary)" : "1px solid transparent",
                background: active ? "rgba(255, 255, 255, 0.08)" : "transparent",
                boxShadow: active ? "0 0 14px var(--accent-glow)" : "none",
                color: active ? "#FFFFFF" : "var(--text-secondary)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                cursor: "pointer",
              }}
            >
              {item.icon}
            </button>
          );
        })}
      </nav>
    );
  }

  return (
    <nav
      aria-label="Primary navigation"
      className="glass-pill"
      style={{
        position: "absolute",
        left: 20,
        top: "50%",
        transform: "translateY(-50%)",
        zIndex: 18,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        gap: 10,
        padding: "12px 8px",
        borderRadius: 999,
      }}
    >
      {NAV_ITEMS.map((item) => {
        const active = activeTab === item.id;
        return (
          <button
            key={item.id}
            type="button"
            onClick={() => handleSelect(item.id)}
            aria-label={item.label}
            aria-current={active ? "page" : undefined}
            title={item.label}
            style={{
              width: 40,
              height: 40,
              borderRadius: 13,
              border: active ? "1.5px solid var(--accent-primary)" : "1px solid transparent",
              background: active ? "rgba(255, 255, 255, 0.08)" : "transparent",
              boxShadow: active ? "0 0 16px var(--accent-glow)" : "none",
              color: active ? "#FFFFFF" : "var(--text-secondary)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              cursor: "pointer",
              transition: "border-color 160ms ease, background 160ms ease, color 160ms ease",
            }}
          >
            {item.icon}
          </button>
        );
      })}
    </nav>
  );
};
