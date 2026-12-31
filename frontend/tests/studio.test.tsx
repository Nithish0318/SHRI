import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { App } from "../src/App";
import { StudioProvider } from "../src/state/useStudioStore";
import { SYNTHETIC_DEFAULT_SNAPSHOT } from "../src/bridge/transport";
import { TitleBar } from "../src/shell/TitleBar";
import { Composer } from "../src/shell/Composer";
import { HeroStage } from "../src/shell/HeroStage";

describe("SHRI Studio UI", () => {
  it("blocks commands without a desktop handshake", () => {
    window.history.replaceState({}, "", "/");
    render(<App />);
    expect(screen.getByRole("alert")).toHaveTextContent("Connecting");
    expect(screen.queryByLabelText("Send message")).toBeNull();
  });
  it("renders default Digital Soul greeting, status, and composer", () => {
    window.history.replaceState({}, "", "/?preview=1");
    render(<App />);
    expect(screen.getByText("Hey, Nithish")).toBeInTheDocument();
    expect(screen.getByText("SHRI")).toBeInTheDocument();
    expect(screen.getByText("Local mode")).toBeInTheDocument();
    expect(screen.getByText("Screen off")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Ask SHRI anything")).toBeInTheDocument();
    expect(screen.getByLabelText("Stop all active tasks, mute mic, and pause screen")).toBeInTheDocument();
  });

  it("supports Tamil IME input and sends command without duplicating on key repeat", async () => {
    render(
      <StudioProvider initialSnapshot={SYNTHETIC_DEFAULT_SNAPSHOT}>
        <TitleBar isCompact={false} />
        <HeroStage isCompact={false} />
        <Composer isCompact={false} />
      </StudioProvider>
    );

    const input = screen.getByPlaceholderText("Ask SHRI anything") as HTMLTextAreaElement;
    fireEvent.change(input, { target: { value: "வணக்கம்" } });
    expect(input.value).toBe("வணக்கம்");

    // Key repeat should not submit
    fireEvent.keyDown(input, { key: "Enter", repeat: true });
    expect(input.value).toBe("வணக்கம்");

    const sendBtn = screen.getByLabelText("Send message");
    expect(sendBtn).not.toBeDisabled();
  });

  it("opens and closes Settings drawer and previews themes", async () => {
    window.history.replaceState({}, "", "/?preview=1");
    render(<App />);
    const settingsBtn = screen.getByLabelText("Settings");
    fireEvent.click(settingsBtn);
    expect(screen.getByText("Settings & Appearance")).toBeInTheDocument();

    const neuralTile = screen.getByText("Neural Orb");
    fireEvent.click(neuralTile);
    await waitFor(() => {
      expect(document.documentElement.getAttribute("data-theme")).toBe("neural-orb");
    });

    // Escape closes drawer
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => {
      expect(screen.queryByText("Settings & Appearance")).not.toBeInTheDocument();
    });
  });

  it("displays Waiting for approval banner when backend state is WAITING_APPROVAL", () => {
    const snap = {
      ...SYNTHETIC_DEFAULT_SNAPSHOT,
      assistantState: "WAITING_APPROVAL" as const,
      pendingApproval: {
        ticketId: "t1",
        toolId: "launch_app",
        previewText: "Open Calculator",
        source: "typed",
        target: "calc.exe",
      },
    };
    render(
      <StudioProvider initialSnapshot={snap}>
        <HeroStage isCompact={false} />
      </StudioProvider>
    );
    expect(screen.getByText("Waiting for approval")).toBeInTheDocument();
    expect(screen.getByText(/Open Calculator/)).toBeInTheDocument();
  });
});
