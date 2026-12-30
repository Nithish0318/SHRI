import React, { useEffect, useState } from "react";
import type { AssistantStateName } from "../bridge/contracts";

const BAR_COUNT = 33;
const CENTER = Math.floor(BAR_COUNT / 2);

export const Waveform: React.FC<{
  assistantState: AssistantStateName;
  micMuted: boolean;
  inputLevel: number;
  outputLevel: number;
  reducedMotion: boolean;
}> = ({ assistantState, micMuted, inputLevel, outputLevel, reducedMotion }) => {
  const [phase, setPhase] = useState(0);

  const isListening = assistantState === "LISTENING" && !micMuted;
  const isSpeaking = assistantState === "SPEAKING";
  const isThinking = assistantState === "PROCESSING" || assistantState === "EXECUTING";

  useEffect(() => {
    if (reducedMotion || (!isListening && !isSpeaking && !isThinking)) {
      return;
    }
    let raf = 0;
    const start = performance.now();
    const tick = (now: number) => {
      setPhase((now - start) * 0.004);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [isListening, isSpeaking, isThinking, reducedMotion]);

  const activeLevel = isSpeaking ? outputLevel : isListening ? inputLevel : 0;

  return (
    <div
      aria-hidden="true"
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        gap: 5,
        height: 50,
        padding: "0 8px",
      }}
    >
      {Array.from({ length: BAR_COUNT }).map((_, i) => {
        const dist = Math.abs(i - CENTER) / CENTER; // 0 at center, 1 at edges
        const envelope = Math.exp(-dist * dist * 4.2);

        let height = 4;
        if (micMuted && !isSpeaking && !isThinking) {
          height = Math.max(4, 4 + 6 * envelope);
        } else if (isListening || isSpeaking) {
          const base = 24 + activeLevel * 26;
          const wave = reducedMotion ? 0.85 : 0.65 + 0.35 * Math.sin(phase * 1.9 - dist * 4.2);
          height = Math.max(4, Math.min(48, base * envelope * wave + 3));
        } else if (isThinking) {
          const wave = reducedMotion ? 0.55 : 0.5 + 0.5 * Math.sin(phase * 1.5 - i * 0.4);
          height = Math.max(4, 6 + 18 * envelope * wave);
        } else {
          // Idle: subtle quiet silhouette
          height = Math.max(4, 4 + 10 * envelope);
        }

        const t = i / (BAR_COUNT - 1);
        const color =
          t < 0.35
            ? "var(--accent-primary)"
            : t > 0.65
              ? "var(--accent-secondary)"
              : "linear-gradient(180deg, var(--accent-secondary) 0%, var(--accent-primary) 100%)";

        return (
          <span
            key={i}
            style={{
              width: 3.5,
              height,
              borderRadius: 999,
              background: color,
              boxShadow:
                (isListening || isSpeaking) && envelope > 0.35
                  ? "0 0 10px var(--accent-glow)"
                  : "none",
              opacity: micMuted && !isSpeaking && !isThinking ? 0.45 : 0.88 + 0.12 * envelope,
              transition: reducedMotion ? "none" : "height 90ms linear",
            }}
          />
        );
      })}
    </div>
  );
};
