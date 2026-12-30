import React, { useEffect, useMemo, useRef, useState } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import type { ThemeId } from "../../bridge/contracts";
import { useStudio } from "../../state/useStudioStore";
import { resolveQualityBudget } from "./qualityBudget";
import { NeuralOrbScene } from "../neural-orb/NeuralOrbScene";
import { LivingUniverseScene } from "../living-universe/LivingUniverseScene";
import { DigitalSoulBackdrop, DigitalSoulScene } from "../digital-soul/DigitalSoulScene";

const AdaptiveCameraAndFps: React.FC<{
  drawerOpen: boolean;
  onDowngrade: () => void;
}> = ({ drawerOpen, onDowngrade }) => {
  const slowFrames = useRef(0);
  const totalFrames = useRef(0);

  useFrame((state, delta) => {
    const targetX = drawerOpen ? 0.85 : 0;
    state.camera.position.x += (targetX - state.camera.position.x) * Math.min(1, delta * 5);
    state.camera.lookAt(targetX * 0.35, 0, 0);

    totalFrames.current += 1;
    if (delta > 0.036) {
      slowFrames.current += 1;
    }
    if (totalFrames.current >= 90) {
      if (slowFrames.current > 30) {
        onDowngrade();
      }
      totalFrames.current = 0;
      slowFrames.current = 0;
    }
  });

  return null;
};

const StaticFallbackArt: React.FC<{ theme: ThemeId }> = ({ theme }) => {
  const gradients: Record<ThemeId, string> = {
    "digital-soul":
      "radial-gradient(circle at 50% 38%, rgba(184,140,255,0.34) 0%, rgba(243,156,216,0.16) 28%, #08040C 70%)",
    "neural-orb":
      "radial-gradient(circle at 50% 38%, rgba(34,231,255,0.32) 0%, rgba(136,84,255,0.2) 30%, #030508 72%)",
    "living-universe":
      "radial-gradient(circle at 50% 34%, rgba(72,243,193,0.28) 0%, rgba(4,16,20,0.9) 45%, rgba(245,166,35,0.24) 85%, #040d11 100%)",
  };
  return (
    <div
      aria-hidden="true"
      style={{
        position: "absolute",
        inset: 0,
        background: gradients[theme],
        zIndex: 0,
      }}
    />
  );
};

export const SceneHost: React.FC<{ isCompact: boolean }> = ({ isCompact }) => {
  const {
    snapshot,
    activeTheme,
    activeTab,
    audioLevels,
    effectiveReducedMotion,
    isFirstLaunch,
  } = useStudio();

  const [contextLost, setContextLost] = useState(false);
  const [autoDowngraded, setAutoDowngraded] = useState(false);
  const pointerRef = useRef({ x: 0, y: 0 });

  useEffect(() => {
    if (effectiveReducedMotion) return;
    const onMove = (e: PointerEvent) => {
      const nx = (e.clientX / Math.max(1, window.innerWidth)) * 2 - 1;
      const ny = -((e.clientY / Math.max(1, window.innerHeight)) * 2 - 1);
      pointerRef.current.x = nx;
      pointerRef.current.y = ny;
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => window.removeEventListener("pointermove", onMove);
  }, [effectiveReducedMotion]);

  const effectiveQuality =
    autoDowngraded && snapshot.appearance.quality === "auto"
      ? "low"
      : snapshot.appearance.quality;

  const budget = useMemo(() => resolveQualityBudget(effectiveQuality), [effectiveQuality]);
  const drawerOpen = !isCompact && activeTab !== "home";

  if (contextLost) {
    return activeTheme === "digital-soul" ? (
      <DigitalSoulBackdrop
        assistantState={snapshot.assistantState}
        micMuted={snapshot.permissions.microphoneMuted}
        inputLevel={audioLevels.inputLevel}
        outputLevel={audioLevels.outputLevel}
        reducedMotion={effectiveReducedMotion}
        drawerOpen={drawerOpen}
      />
    ) : (
      <StaticFallbackArt theme={activeTheme} />
    );
  }

  return (
    <div
      aria-hidden="true"
      style={{
        position: "absolute",
        inset: 0,
        zIndex: 0,
        pointerEvents: "none",
      }}
    >
      {activeTheme === "digital-soul" && (
        <DigitalSoulBackdrop
          assistantState={snapshot.assistantState}
          micMuted={snapshot.permissions.microphoneMuted}
          inputLevel={audioLevels.inputLevel}
          outputLevel={audioLevels.outputLevel}
          reducedMotion={effectiveReducedMotion}
          drawerOpen={drawerOpen}
        />
      )}
      <Canvas
        dpr={budget.dpr}
        camera={{ position: [0, 0, 5.2], fov: 42, near: 0.1, far: 100 }}
        frameloop={effectiveReducedMotion ? "demand" : "always"}
        style={{ position: "relative", zIndex: 1, background: "transparent" }}
        gl={{
          antialias: budget.quality !== "low",
          alpha: activeTheme === "digital-soul",
          powerPreference: "high-performance",
        }}
        onCreated={({ gl }) => {
          const canvas = gl.domElement;
          const onLost = (ev: Event) => {
            ev.preventDefault();
            setContextLost(true);
          };
          const onRestored = () => setContextLost(false);
          canvas.addEventListener("webglcontextlost", onLost);
          canvas.addEventListener("webglcontextrestored", onRestored);
        }}
      >
        <AdaptiveCameraAndFps
          drawerOpen={drawerOpen}
          onDowngrade={() => {
            if (snapshot.appearance.quality === "auto") {
              setAutoDowngraded(true);
            }
          }}
        />
        {activeTheme === "neural-orb" && (
          <NeuralOrbScene
            budget={budget}
            assistantState={snapshot.assistantState}
            micMuted={snapshot.permissions.microphoneMuted}
            inputLevel={audioLevels.inputLevel}
            outputLevel={audioLevels.outputLevel}
            motionSpeed={snapshot.appearance.motion_speed}
            reducedMotion={effectiveReducedMotion}
            pointerRef={pointerRef}
          />
        )}
        {activeTheme === "living-universe" && (
          <LivingUniverseScene
            budget={budget}
            assistantState={snapshot.assistantState}
            micMuted={snapshot.permissions.microphoneMuted}
            inputLevel={audioLevels.inputLevel}
            outputLevel={audioLevels.outputLevel}
            motionSpeed={snapshot.appearance.motion_speed}
            reducedMotion={effectiveReducedMotion}
            pointerRef={pointerRef}
          />
        )}
        {activeTheme === "digital-soul" && (
          <DigitalSoulScene
            budget={budget}
            assistantState={snapshot.assistantState}
            micMuted={snapshot.permissions.microphoneMuted}
            inputLevel={audioLevels.inputLevel}
            outputLevel={audioLevels.outputLevel}
            motionSpeed={snapshot.appearance.motion_speed}
            reducedMotion={effectiveReducedMotion}
            isFirstLaunch={isFirstLaunch}
            pointerRef={pointerRef}
          />
        )}
      </Canvas>
    </div>
  );
};
