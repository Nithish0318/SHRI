import "@testing-library/jest-dom";
import React from "react";
import { vi } from "vitest";

// Mock R3F Canvas in jsdom unit tests so UI component tests run cleanly without WebGL
vi.mock("@react-three/fiber", () => ({
  Canvas: ({ children }: { children?: React.ReactNode }) =>
    React.createElement("div", { "data-testid": "r3f-canvas" }, children),
  useFrame: vi.fn(),
}));
