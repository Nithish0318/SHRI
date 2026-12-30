import React, { useEffect, useState } from "react";
import { StudioProvider, useStudio } from "./state/useStudioStore";
import { SceneHost } from "./scenes/shared/SceneHost";
import { TitleBar } from "./shell/TitleBar";
import { NavigationRail } from "./shell/NavigationRail";
import { HeroStage } from "./shell/HeroStage";
import { Composer } from "./shell/Composer";
import { DrawerContainer } from "./panels/DrawerContainer";
import { ConversationPanel } from "./panels/ConversationPanel";
import { MemoryPanel } from "./panels/MemoryPanel";
import { UsagePanel } from "./panels/UsagePanel";
import { PrivacyPanel } from "./panels/PrivacyPanel";
import { SettingsPanel } from "./panels/SettingsPanel";

const StudioShell: React.FC = () => {
  const { activeTab, isThemeFading, statusBanner, clearStatusBanner } = useStudio();
  const [isCompact, setIsCompact] = useState<boolean>(() =>
    typeof window !== "undefined" ? window.innerWidth < 900 : false
  );

  useEffect(() => {
    const onResize = () => setIsCompact(window.innerWidth < 900);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  const drawerOpen = !isCompact && activeTab !== "home";

  return (
    <div className="studio-root">
      <SceneHost isCompact={isCompact} />
      <div className="studio-backdrop-scrim" />

      {/* Theme transition fade overlay */}
      <div
        className="studio-theme-fade"
        style={{ opacity: isThemeFading ? 1 : 0 }}
        aria-hidden="true"
      />

      <div
        style={{
          position: "relative",
          zIndex: 5,
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
        }}
      >
        <TitleBar isCompact={isCompact} />

        {statusBanner && (
          <div
            role="alert"
            className="glass-panel"
            style={{
              alignSelf: "center",
              marginTop: 6,
              padding: "6px 14px",
              borderRadius: 999,
              fontSize: 12.5,
              color: "#fecaca",
              borderColor: "rgba(239, 68, 68, 0.5)",
              display: "flex",
              alignItems: "center",
              gap: 10,
              zIndex: 30,
            }}
          >
            <span>{statusBanner}</span>
            <button
              type="button"
              onClick={clearStatusBanner}
              style={{
                background: "transparent",
                border: "none",
                color: "#fff",
                cursor: "pointer",
                fontWeight: 600,
              }}
            >
              ×
            </button>
          </div>
        )}

        {!isCompact && <NavigationRail isCompact={false} />}

        {/* Main stage shifts smoothly when right drawer is open on desktop */}
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            paddingRight: drawerOpen ? "calc(var(--drawer-width) + 24px)" : 0,
            transition: "padding-right 220ms ease",
          }}
        >
          <HeroStage isCompact={isCompact} />
          {isCompact && <NavigationRail isCompact={true} />}
          <Composer isCompact={isCompact} />
        </div>

        <DrawerContainer isCompact={isCompact}>
          {activeTab === "chat" && <ConversationPanel />}
          {activeTab === "memory" && <MemoryPanel />}
          {activeTab === "usage" && <UsagePanel />}
          {activeTab === "privacy" && <PrivacyPanel />}
          {activeTab === "settings" && <SettingsPanel />}
        </DrawerContainer>
      </div>
    </div>
  );
};

export const App: React.FC = () => (
  <StudioProvider>
    <StudioShell />
  </StudioProvider>
);

export default App;
