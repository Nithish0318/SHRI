import type { QualityLevel } from "../../bridge/contracts";

export interface QualityBudget {
  quality: Exclude<QualityLevel, "auto">;
  dpr: number;
  targetFps: number;
  particleBudget: number;
  enableRibbons: boolean;
}

export function resolveQualityBudget(level: QualityLevel): QualityBudget {
  if (level === "low") {
    return {
      quality: "low",
      dpr: 1,
      targetFps: 30,
      particleBudget: 1000,
      enableRibbons: false,
    };
  }
  if (level === "high") {
    return {
      quality: "high",
      dpr: Math.min(window.devicePixelRatio || 1, 1.5),
      targetFps: 60,
      particleBudget: 12000,
      enableRibbons: true,
    };
  }
  // medium or conservative auto start
  return {
    quality: "medium",
    dpr: Math.min(window.devicePixelRatio || 1, 1.25),
    targetFps: 45,
    particleBudget: 5000,
    enableRibbons: true,
  };
}

export function clamp01(v: number): number {
  return Math.max(0, Math.min(1, v));
}

export function damp(current: number, target: number, lambda: number, dt: number): number {
  return current + (target - current) * (1 - Math.exp(-lambda * dt));
}
