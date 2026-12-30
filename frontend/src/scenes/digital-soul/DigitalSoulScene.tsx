import React, { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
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

const PARTICLE_VERTEX = `
  attribute float aSize;
  attribute float aPhase;
  attribute vec3 aScatter;
  uniform float uAssemble;
  uniform float uTime;
  uniform float uAudio;
  uniform float uBlink;
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    vColor = color;
    vec3 targetPos = position;

    // Gentle breathing on lower neck/shoulders
    float lowerMask = smoothstep(-0.15, -0.95, targetPos.y);
    targetPos.y += sin(uTime * 1.4) * 0.018 * lowerMask;

    // Subtle amplitude-driven jaw/lip glow displacement (approximate)
    float mouthMask = exp(-pow((targetPos.x) * 5.0, 2.0)) * exp(-pow((targetPos.y + 0.16) * 8.0, 2.0));
    targetPos.y -= mouthMask * uAudio * 0.045;

    // Subtle hair ribbon flow
    float hairMask = smoothstep(0.32, 1.45, abs(targetPos.x));
    targetPos.y += sin(uTime * 1.3 + aPhase + abs(targetPos.x) * 2.2) * 0.045 * hairMask;
    targetPos.z += cos(uTime * 1.1 + aPhase) * 0.03 * hairMask;

    vec3 pos = mix(aScatter, targetPos, uAssemble);
    vec4 mvPos = modelViewMatrix * vec4(pos, 1.0);
    gl_PointSize = max(2.2, aSize * (960.0 / -mvPos.z) * (1.0 + uAudio * 0.22));
    vAlpha = clamp(0.78 + 0.22 * sin(uTime * 1.8 + aPhase) - uBlink * 0.45, 0.35, 1.0);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const PARTICLE_FRAGMENT = `
  varying vec3 vColor;
  varying float vAlpha;

  void main() {
    vec2 c = gl_PointCoord - 0.5;
    float d = length(c);
    if (d > 0.5) discard;
    float core = smoothstep(0.5, 0.05, d);
    float glow = pow(core, 1.35);
    gl_FragColor = vec4(vColor * 1.45, glow * vAlpha);
  }
`;

/**
 * Procedural 3D holographic portrait point-cloud + sweeping hair ribbons.
 * Note: No external rigged head mesh is bundled; facial silhouette and
 * amplitude-driven jaw motion are procedurally sampled and approximate.
 */
export const DigitalSoulScene: React.FC<DigitalSoulProps> = ({
  budget,
  assistantState,
  micMuted,
  inputLevel,
  outputLevel,
  motionSpeed,
  reducedMotion,
  isFirstLaunch,
  pointerRef,
}) => {
  const headGroupRef = useRef<THREE.Group>(null);
  const assembleRef = useRef(isFirstLaunch && !reducedMotion ? 0 : 1);
  const audioSmooth = useRef(0);

  const uniforms = useMemo(
    () => ({
      uAssemble: { value: isFirstLaunch && !reducedMotion ? 0 : 1 },
      uTime: { value: 0 },
      uAudio: { value: 0 },
      uBlink: { value: 0 },
    }),
    [isFirstLaunch, reducedMotion]
  );

  const { geometry, material } = useMemo(() => {
    const total = Math.min(budget.particleBudget, 8500);
    const positions = new Float32Array(total * 3);
    const scatter = new Float32Array(total * 3);
    const colors = new Float32Array(total * 3);
    const sizes = new Float32Array(total);
    const phases = new Float32Array(total);

    const lavender = new THREE.Color("#B88CFF");
    const rose = new THREE.Color("#F39CD8");
    const white = new THREE.Color("#FFF2FA");

    // Deterministic pseudo-random helper
    const hash = (n: number) => {
      const s = Math.sin(n * 127.1 + 311.7) * 43758.5453123;
      return s - Math.floor(s);
    };

    for (let i = 0; i < total; i++) {
      const r1 = hash(i * 3 + 1);
      const r2 = hash(i * 3 + 2);
      const r3 = hash(i * 3 + 3);

      let x = 0;
      let y = 0;
      let z = 0;
      let size = 0.022;
      let col = lavender.clone();

      const section = r1;
      if (section < 0.42) {
        // Sculpted head & face surface
        const u = (r2 - 0.5) * Math.PI * 0.92; // -pi/2..pi/2 front hemisphere
        const v = (r3 - 0.5) * Math.PI * 0.95;
        const jawTaper = v < 0 ? 1.0 + v * 0.24 : 1.0;
        x = Math.sin(u) * Math.cos(v) * 0.44 * jawTaper;
        y = Math.sin(v) * 0.56 + 0.14;
        z = Math.cos(u) * Math.cos(v) * 0.42;

        // Emphasize eyes, brows, nose bridge & gentle smile
        const isEye =
          Math.abs(y - 0.22) < 0.048 &&
          (Math.abs(x - 0.15) < 0.068 || Math.abs(x + 0.15) < 0.068) &&
          z > 0.16;
        const isBrow =
          Math.abs(y - 0.31) < 0.024 &&
          (Math.abs(x - 0.15) < 0.085 || Math.abs(x + 0.15) < 0.085) &&
          z > 0.16;
        const isNose = Math.abs(x) < 0.032 && y > 0.02 && y < 0.22 && z > 0.28;
        const isSmile =
          Math.abs(y - (-0.06 + x * x * 1.4)) < 0.028 && Math.abs(x) < 0.14 && z > 0.2;

        if (isEye || isSmile || isBrow || isNose) {
          col = white.clone();
          size = 0.032;
        } else {
          col = lavender.clone().lerp(rose, 0.35 + 0.35 * Math.sin(u * 2));
          size = 0.024;
        }
      } else if (section < 0.58) {
        // Neck & dissolving shoulders
        const t = r2;
        const angle = (r3 - 0.5) * Math.PI * 1.2;
        if (t < 0.45) {
          // Neck
          x = Math.sin(angle) * 0.17;
          y = -0.35 - t * 0.65;
          z = Math.cos(angle) * 0.16;
        } else {
          // Dissolving shoulders
          const side = r3 > 0.5 ? 1 : -1;
          const spread = (t - 0.45) * 2.1;
          x = side * (0.18 + spread * 0.95);
          y = -0.62 - spread * 0.35 + (hash(i + 9) - 0.5) * 0.18;
          z = (hash(i + 15) - 0.5) * 0.28;
        }
        col = lavender.clone().lerp(rose, t * 0.6);
        size = 0.018 * (1.1 - t * 0.4);
      } else {
        // Sweeping luminous hair strands & particle ribbons on both sides
        const side = i % 2 === 0 ? 1 : -1;
        const t = r2; // 0..1 along ribbon
        const strand = Math.floor(r3 * 6);
        const startY = 0.62 - strand * 0.11;
        x = side * (0.28 + t * 1.75);
        y =
          startY -
          t * 0.55 +
          Math.sin(t * 4.2 + strand) * 0.22 +
          (hash(i + 21) - 0.5) * 0.08;
        z = -0.15 - t * 0.25 + Math.cos(t * 3.0 + strand) * 0.14;
        col = rose.clone().lerp(lavender, t);
        if (r3 > 0.85) col.lerp(white, 0.5);
        size = 0.022 * (1.15 - t * 0.45);
      }

      positions[i * 3] = x;
      positions[i * 3 + 1] = y;
      positions[i * 3 + 2] = z;

      scatter[i * 3] = (hash(i * 5 + 1) - 0.5) * 4.5;
      scatter[i * 3 + 1] = (hash(i * 5 + 2) - 0.5) * 3.2;
      scatter[i * 3 + 2] = (hash(i * 5 + 3) - 0.5) * 2.5;

      colors[i * 3] = col.r;
      colors[i * 3 + 1] = col.g;
      colors[i * 3 + 2] = col.b;
      sizes[i] = size;
      phases[i] = r3 * Math.PI * 2;
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geo.setAttribute("aScatter", new THREE.BufferAttribute(scatter, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    geo.setAttribute("aSize", new THREE.BufferAttribute(sizes, 1));
    geo.setAttribute("aPhase", new THREE.BufferAttribute(phases, 1));

    const mat = new THREE.ShaderMaterial({
      vertexShader: PARTICLE_VERTEX,
      fragmentShader: PARTICLE_FRAGMENT,
      uniforms,
      vertexColors: true,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
    });

    return { geometry: geo, material: mat };
  }, [budget.particleBudget, uniforms]);

  useEffect(() => {
    return () => {
      geometry.dispose();
      material.dispose();
    };
  }, [geometry, material]);

  useFrame((state, delta) => {
    const dt = Math.min(delta, 0.05);
    const speed = reducedMotion ? 0 : motionSpeed;
    const rawLevel =
      assistantState === "SPEAKING"
        ? outputLevel
        : assistantState === "LISTENING" && !micMuted
          ? inputLevel
          : 0;

    audioSmooth.current = damp(audioSmooth.current, rawLevel, 10, dt);

    if (assembleRef.current < 1) {
      assembleRef.current = Math.min(1, assembleRef.current + dt / 1.2);
      const eased = 1 - Math.pow(1 - assembleRef.current, 3);
      uniforms.uAssemble.value = eased;
    }

    const t = state.clock.elapsedTime * speed;
    uniforms.uTime.value = t;
    uniforms.uAudio.value = audioSmooth.current;

    // Periodic subtle blink every ~4.5s
    const blinkCycle = t % 4.5;
    uniforms.uBlink.value = !reducedMotion && blinkCycle > 4.32 ? 1.0 : 0.0;

    if (headGroupRef.current) {
      const targetY = reducedMotion ? 0 : pointerRef.current.x * 0.14;
      const targetX = reducedMotion ? 0 : -pointerRef.current.y * 0.09;
      headGroupRef.current.rotation.y = damp(headGroupRef.current.rotation.y, targetY, 4.5, dt);
      headGroupRef.current.rotation.x = damp(headGroupRef.current.rotation.x, targetX, 4.5, dt);
    }
  });

  return (
    <>
      <color attach="background" args={["#08040C"]} />
      <group ref={headGroupRef} position={[0, 0.45, 0]}>
        <points geometry={geometry} material={material} />
      </group>
    </>
  );
};
