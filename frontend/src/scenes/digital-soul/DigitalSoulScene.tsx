import React, { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import digitalSoulPortrait from "../../assets/digital_soul.png";
import type { AssistantStateName } from "../../bridge/contracts";
import { damp, type QualityBudget } from "../shared/qualityBudget";

interface DigitalSoulProps {
  budget: QualityBudget;
  assistantState: AssistantStateName;
  micMuted: boolean;
  inputLevel: number;
  outputLevel: number;
  motionSpeed: number;
  reducedMotion: boolean;
  isFirstLaunch: boolean;
  pointerRef: React.MutableRefObject<{ x: number; y: number }>;
}

interface DigitalSoulBackdropProps {
  assistantState: AssistantStateName;
  micMuted: boolean;
  inputLevel: number;
  outputLevel: number;
  reducedMotion: boolean;
  drawerOpen: boolean;
}

/**
 * High-resolution portrait artwork layer with purple-black gradient environment,
 * breathing ambient illumination, and audio-reactive bloom.
 * Preserves the exact facial geometry and aspect ratio of digital_soul.png.
 */
export const DigitalSoulBackdrop: React.FC<DigitalSoulBackdropProps> = ({
  assistantState,
  micMuted,
  inputLevel,
  outputLevel,
  reducedMotion,
  drawerOpen,
}) => {
  const isListening = assistantState === "LISTENING" && !micMuted;
  const isSpeaking = assistantState === "SPEAKING";
  const isProcessing = assistantState === "PROCESSING" || assistantState === "EXECUTING";
  const activeAudio = isSpeaking ? outputLevel : isListening ? inputLevel : 0;

  const glowIntensity = 0.28 + activeAudio * 0.42 + (isProcessing ? 0.14 : 0);
  const shiftX = drawerOpen ? "8%" : "0%";

  return (
    <div
      aria-hidden="true"
      style={{
        position: "absolute",
        inset: 0,
        overflow: "hidden",
        background:
          "radial-gradient(ellipse 75% 65% at 52% 28%, rgba(112, 42, 168, 0.36) 0%, rgba(36, 12, 58, 0.48) 45%, #08040c 85%)",
        zIndex: 0,
      }}
    >
      {/* Subtle moving ambient light behind the portrait */}
      <div
        style={{
          position: "absolute",
          inset: "-10%",
          background:
            "radial-gradient(circle at 52% 32%, rgba(243, 156, 216, 0.24) 0%, rgba(184, 140, 255, 0.18) 28%, transparent 62%)",
          opacity: glowIntensity,
          transform: `translateX(${shiftX})`,
          transition: reducedMotion
            ? "none"
            : "opacity 160ms ease-out, transform 420ms cubic-bezier(0.22, 1, 0.36, 1)",
          animation: reducedMotion ? "none" : "digitalSoulBreathe 7s ease-in-out infinite",
          pointerEvents: "none",
        }}
      />

      {/* Production portrait artwork layer (unwarped, aspect-ratio preserved) */}
      <img
        src={digitalSoulPortrait}
        alt=""
        draggable={false}
        style={{
          position: "absolute",
          inset: 0,
          width: "100%",
          height: "100%",
          objectFit: "cover",
          objectPosition: "50% 0%",
          transform: `translateX(${shiftX})`,
          filter: `brightness(${(1.0 + activeAudio * 0.14).toFixed(3)}) saturate(${(
            1.02 +
            activeAudio * 0.16
          ).toFixed(3)})`,
          transition: reducedMotion
            ? "none"
            : "transform 420ms cubic-bezier(0.22, 1, 0.36, 1), filter 120ms linear",
          animation: reducedMotion ? "none" : "digitalSoulPortraitBreathe 8s ease-in-out infinite",
          pointerEvents: "none",
        }}
      />

      {/* Audio-reactive soft bloom around hair & shoulders */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(ellipse 68% 42% at 50% 34%, rgba(216, 150, 255, 0.22) 0%, rgba(243, 156, 216, 0.1) 38%, transparent 72%)",
          mixBlendMode: "screen",
          opacity: 0.35 + activeAudio * 0.65,
          transform: `translateX(${shiftX})`,
          transition: reducedMotion
            ? "none"
            : "opacity 120ms linear, transform 420ms cubic-bezier(0.22, 1, 0.36, 1)",
          pointerEvents: "none",
        }}
      />
    </div>
  );
};

const OVERLAY_VERTEX = `
  attribute float aSize;
  attribute float aPhase;
  attribute float aKind; // 0 = ambient mote, 1 = left/right hair energy trail
  uniform float uTime;
  uniform float uAudio;
  uniform vec2 uPointer;
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    vColor = color;
    vec3 pos = position;

    if (aKind > 0.5) {
      // Flowing energy trails along the hair waves
      float wave = sin(uTime * 1.45 + aPhase + pos.x * 1.8);
      float drift = cos(uTime * 0.95 + aPhase * 1.3 + pos.x * 1.1);
      pos.y += wave * (0.065 + uAudio * 0.05);
      pos.x += drift * 0.035;
    } else {
      // Floating luminous particles
      pos.y += sin(uTime * 0.7 + aPhase) * 0.09;
      pos.x += cos(uTime * 0.5 + aPhase * 1.7) * 0.06;
    }

    // Mouse-responsive gentle attraction
    vec2 toPointer = uPointer * vec2(2.8, 1.7) - pos.xy;
    float dist = length(toPointer);
    float pull = smoothstep(2.2, 0.0, dist) * 0.22;
    pos.xy += toPointer * pull;

    vec4 mvPos = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = max(1.8, aSize * (920.0 / -mvPos.z) * (1.0 + uAudio * 0.35));
    float twinkle = 0.62 + 0.38 * sin(uTime * 2.1 + aPhase);
    vAlpha = clamp(twinkle * (0.65 + uAudio * 0.35), 0.15, 1.0);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const OVERLAY_FRAGMENT = `
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    float core = smoothstep(0.5, 0.04, d);
    float bloom = pow(core, 1.5);
    gl_FragColor = vec4(vColor * 1.35, bloom * vAlpha);
  }
`;

/**
 * Transparent WebGL particle, hair-trail, and mouse-reactive bloom overlay
 * rendered above the Digital Soul portrait artwork.
 */
export const DigitalSoulScene: React.FC<DigitalSoulProps> = ({
  budget,
  assistantState,
  micMuted,
  inputLevel,
  outputLevel,
  motionSpeed,
  reducedMotion,
  pointerRef,
}) => {
  const groupRef = useRef<THREE.Group>(null);
  const audioSmooth = useRef(0);

  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uAudio: { value: 0 },
      uPointer: { value: new THREE.Vector2(0, 0) },
    }),
    []
  );

  const { geometry, material } = useMemo(() => {
    const total = Math.min(budget.particleBudget, 1800);
    const positions = new Float32Array(total * 3);
    const colors = new Float32Array(total * 3);
    const sizes = new Float32Array(total);
    const phases = new Float32Array(total);
    const kinds = new Float32Array(total);

    const lavender = new THREE.Color("#B88CFF");
    const rose = new THREE.Color("#F39CD8");
    const white = new THREE.Color("#FFF4FC");

    const hash = (n: number) => {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453123;
      return s - Math.floor(s);
    };

    for (let i = 0; i < total; i++) {
      const r1 = hash(i * 4 + 1);
      const r2 = hash(i * 4 + 2);
      const r3 = hash(i * 4 + 3);
      const r4 = hash(i * 4 + 4);

      const isTrail = r1 < 0.58;
      kinds[i] = isTrail ? 1.0 : 0.0;

      if (isTrail) {
        // Place along the sweeping left & right hair bands (avoiding central face oval)
        const side = r2 < 0.5 ? -1 : 1;
        const x = side * (0.65 + r3 * 2.55);
        const y = 0.05 + Math.sin(x * 1.6) * 0.28 + (r4 - 0.5) * 0.65;
        positions[i * 3] = x;
        positions[i * 3 + 1] = y;
        positions[i * 3 + 2] = (r1 - 0.3) * 0.35;
        sizes[i] = 0.032 + r4 * 0.055;
      } else {
        // Floating ambient luminous motes concentrated in the upper portrait/hair space
        positions[i * 3] = (r2 - 0.5) * 6.8;
        positions[i * 3 + 1] = -0.35 + r3 * 2.25;
        positions[i * 3 + 2] = (r4 - 0.5) * 0.6;
        sizes[i] = 0.02 + r4 * 0.04;
      }

      phases[i] = r4 * Math.PI * 2;
      const c = r3 < 0.45 ? lavender : r3 < 0.85 ? rose : white;
      colors[i * 3] = c.r;
      colors[i * 3 + 1] = c.g;
      colors[i * 3 + 2] = c.b;
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geo.setAttribute("aSize", new THREE.BufferAttribute(sizes, 1));
    geo.setAttribute("aPhase", new THREE.BufferAttribute(phases, 1));
    geo.setAttribute("aKind", new THREE.BufferAttribute(kinds, 1));

    const mat = new THREE.ShaderMaterial({
      uniforms,
      vertexShader: OVERLAY_VERTEX,
      fragmentShader: OVERLAY_FRAGMENT,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      vertexColors: true,
    });

    return { geometry: geo, material: mat };
  }, [budget.particleBudget, uniforms]);

  useFrame((state, delta) => {
    const dt = Math.min(delta, 0.05);
    const speed = reducedMotion ? 0 : motionSpeed;
    const isListening = assistantState === "LISTENING" && !micMuted;
    const isSpeaking = assistantState === "SPEAKING";
    const isProcessing = assistantState === "PROCESSING" || assistantState === "EXECUTING";

    const targetAudio = isSpeaking ? outputLevel : isListening ? inputLevel : isProcessing ? 0.22 : 0.04;
    audioSmooth.current = damp(audioSmooth.current, targetAudio, 10, dt);

    uniforms.uTime.value = state.clock.elapsedTime * speed;
    uniforms.uAudio.value = audioSmooth.current;
    uniforms.uPointer.value.set(pointerRef.current.x, pointerRef.current.y);

    if (groupRef.current && !reducedMotion) {
      groupRef.current.position.x = damp(groupRef.current.position.x, pointerRef.current.x * 0.08, 4, dt);
      groupRef.current.position.y = damp(groupRef.current.position.y, pointerRef.current.y * 0.05, 4, dt);
    }
  });

  return (
    <group ref={groupRef}>
      <points geometry={geometry} material={material} />
    </group>
  );
};
