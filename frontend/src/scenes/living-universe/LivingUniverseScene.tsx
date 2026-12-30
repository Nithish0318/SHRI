import React, { useEffect, useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import * as THREE from "three";
import type { AssistantStateName } from "../../bridge/contracts";
import { damp, type QualityBudget } from "../shared/qualityBudget";

interface SceneProps {
  budget: QualityBudget;
  assistantState: AssistantStateName;
  micMuted: boolean;
  inputLevel: number;
  outputLevel: number;
  motionSpeed: number;
  reducedMotion: boolean;
  pointerRef: React.MutableRefObject<{ x: number; y: number }>;
}

const PLANET_VERTEX = `
  varying vec3 vNormal;
  varying vec3 vViewPos;
  void main() {
    vec4 mvPos = modelViewMatrix * vec4(position, 1.0);
    vViewPos = -mvPos.xyz;
    vNormal = normalize(normalMatrix * normal);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const PLANET_FRAGMENT = `
  uniform float uRimBoost;
  varying vec3 vNormal;
  varying vec3 vViewPos;
  void main() {
    vec3 n = normalize(vNormal);
    vec3 v = normalize(vViewPos);
    float fresnel = pow(1.0 - max(dot(n, v), 0.0), 3.1);
    vec3 obsidian = vec3(0.02, 0.04, 0.05);
    vec3 emerald = vec3(0.282, 0.953, 0.757);
    vec3 col = mix(obsidian, emerald, fresnel * (0.95 + uRimBoost * 0.6));
    gl_FragColor = vec4(col, 1.0);
  }
`;

const HORIZON_VERTEX = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const HORIZON_FRAGMENT = `
  uniform float uTime;
  varying vec2 vUv;
  void main() {
    vec2 p = vUv;
    float sunX = exp(-pow((p.x - 0.5) * 3.4, 2.0));
    float sunY = exp(-pow((p.y - 0.54) * 5.2, 2.0));
    float horizon = sunX * sunY;
    float shimmer = 0.85 + 0.15 * sin(p.x * 40.0 + uTime * 1.4) * sin(p.y * 55.0 - uTime * 1.1);
    float water = smoothstep(0.55, 0.05, p.y) * sunX * shimmer * 0.55;
    vec3 amber = vec3(0.96, 0.65, 0.14);
    vec3 teal = vec3(0.03, 0.11, 0.14);
    vec3 col = mix(teal, amber, clamp(horizon * 1.2 + water, 0.0, 1.0));
    float alpha = clamp(horizon * 0.9 + water + smoothstep(0.58, 0.0, p.y) * 0.35, 0.0, 0.92);
    gl_FragColor = vec4(col, alpha);
  }
`;

export const LivingUniverseScene: React.FC<SceneProps> = ({
  budget,
  assistantState,
  micMuted,
  inputLevel,
  outputLevel,
  motionSpeed,
  reducedMotion,
  pointerRef,
}) => {
  const skyGroupRef = useRef<THREE.Group>(null);
  const planetGroupRef = useRef<THREE.Group>(null);
  const ringRef = useRef<THREE.Points>(null);
  const audioSmooth = useRef(0);

  const planetUniforms = useMemo(() => ({ uRimBoost: { value: 0 } }), []);
  const horizonUniforms = useMemo(() => ({ uTime: { value: 0 } }), []);

  // Starfield
  const { starGeo, starMat } = useMemo(() => {
    const count = budget.quality === "low" ? 300 : 750;
    const pos = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      pos[i * 3] = (((i * 97) % 1000) / 1000 - 0.5) * 14;
      pos[i * 3 + 1] = (((i * 53) % 1000) / 1000 - 0.2) * 7;
      pos[i * 3 + 2] = -4 - ((i * 31) % 100) / 25;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    const mat = new THREE.PointsMaterial({
      size: 0.025,
      color: "#c8f8eb",
      transparent: true,
      opacity: 0.65,
    });
    return { starGeo: geo, starMat: mat };
  }, [budget.quality]);

  // Subtle constellation lines
  const constellationGeo = useMemo(() => {
    const pts = [
      // Left constellation
      -3.4, 1.4, -3.5, -2.9, 1.7, -3.5,
      -2.9, 1.7, -3.5, -2.4, 1.35, -3.5,
      -2.4, 1.35, -3.5, -2.7, 1.0, -3.5,
      -2.7, 1.0, -3.5, -3.4, 1.4, -3.5,
      // Right constellation
      2.6, 1.5, -3.5, 3.1, 1.8, -3.5,
      3.1, 1.8, -3.5, 3.6, 1.3, -3.5,
    ];
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    return geo;
  }, []);

  // Tilted planetary dust ring with front/rear occlusion
  const { ringGeo, ringMat } = useMemo(() => {
    const count = Math.min(budget.particleBudget, 5500);
    const pos = new Float32Array(count * 3);
    const col = new Float32Array(count * 3);
    const emerald = new THREE.Color("#48F3C1");
    const pale = new THREE.Color("#d9fff5");

    for (let i = 0; i < count; i++) {
      const band = i % 3;
      const baseR = band === 0 ? 1.45 : band === 1 ? 1.82 : 2.22;
      const spread = (((i * 29) % 100) / 100 - 0.5) * 0.24;
      const r = baseR + spread;
      const theta = ((i * 137.5) % 360) * (Math.PI / 180);
      pos[i * 3] = Math.cos(theta) * r;
      pos[i * 3 + 1] = (((i * 17) % 100) / 100 - 0.5) * 0.025;
      pos[i * 3 + 2] = Math.sin(theta) * r;

      const c = emerald.clone().lerp(pale, ((i * 43) % 100) / 180);
      col[i * 3] = c.r;
      col[i * 3 + 1] = c.g;
      col[i * 3 + 2] = c.b;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const mat = new THREE.PointsMaterial({
      size: budget.quality === "low" ? 0.028 : 0.022,
      vertexColors: true,
      transparent: true,
      opacity: 0.92,
      sizeAttenuation: true,
      depthWrite: false,
      depthTest: true,
      blending: THREE.AdditiveBlending,
    });
    return { ringGeo: geo, ringMat: mat };
  }, [budget.particleBudget, budget.quality]);

  useEffect(() => {
    return () => {
      starGeo.dispose();
      starMat.dispose();
      constellationGeo.dispose();
      ringGeo.dispose();
      ringMat.dispose();
    };
  }, [starGeo, starMat, constellationGeo, ringGeo, ringMat]);

  useFrame((state, delta) => {
    const dt = Math.min(delta, 0.05);
    const speed = reducedMotion ? 0 : motionSpeed;
    const rawLevel =
      assistantState === "SPEAKING"
        ? outputLevel
        : assistantState === "LISTENING" && !micMuted
          ? inputLevel
          : 0;

    audioSmooth.current = damp(audioSmooth.current, rawLevel, 8, dt);
    const t = state.clock.elapsedTime * speed;
    horizonUniforms.uTime.value = t;

    const listenBoost = assistantState === "LISTENING" && !micMuted ? 0.45 : 0;
    planetUniforms.uRimBoost.value = damp(
      planetUniforms.uRimBoost.value,
      listenBoost + audioSmooth.current * 0.65,
      6,
      dt
    );

    if (skyGroupRef.current && !reducedMotion) {
      skyGroupRef.current.position.x = damp(skyGroupRef.current.position.x, -pointerRef.current.x * 0.08, 4, dt);
      skyGroupRef.current.position.y = damp(skyGroupRef.current.position.y, -pointerRef.current.y * 0.05, 4, dt);
    }

    if (planetGroupRef.current) {
      const px = reducedMotion ? 0 : pointerRef.current.x * 0.14;
      const py = reducedMotion ? 0 : pointerRef.current.y * 0.08;
      planetGroupRef.current.position.x = damp(planetGroupRef.current.position.x, px, 4, dt);
      planetGroupRef.current.position.y = damp(planetGroupRef.current.position.y, 0.68 + py, 4, dt);
    }

    if (ringRef.current && !reducedMotion) {
      const ringSpin = assistantState === "PROCESSING" ? 0.18 : 0.04;
      ringRef.current.rotation.y += dt * ringSpin * speed;
      const pulse = 1 + (assistantState === "SPEAKING" ? audioSmooth.current * 0.05 : 0);
      ringRef.current.scale.setScalar(damp(ringRef.current.scale.x, pulse, 8, dt));
    }
  });

  return (
    <>
      <color attach="background" args={["#040d11"]} />

      <group ref={skyGroupRef}>
        <points geometry={starGeo} material={starMat} />
        <lineSegments geometry={constellationGeo}>
          <lineBasicMaterial color="#48F3C1" transparent opacity={0.28} />
        </lineSegments>
      </group>

      {/* Rim-lit obsidian planet + tilted dust ring */}
      <group ref={planetGroupRef} position={[0, 0.68, 0]}>
        <mesh>
          <sphereGeometry args={[0.98, 48, 48]} />
          <shaderMaterial
            vertexShader={PLANET_VERTEX}
            fragmentShader={PLANET_FRAGMENT}
            uniforms={planetUniforms}
          />
        </mesh>

        <group rotation={[0.28, 0.1, -0.24]}>
          <points ref={ringRef} geometry={ringGeo} material={ringMat} />
        </group>
      </group>

      {/* Warm amber horizon & ocean shimmer above composer */}
      <mesh position={[0, -1.25, -1.2]}>
        <planeGeometry args={[12, 2.8]} />
        <shaderMaterial
          vertexShader={HORIZON_VERTEX}
          fragmentShader={HORIZON_FRAGMENT}
          uniforms={horizonUniforms}
          transparent
          depthWrite={false}
        />
      </mesh>
    </>
  );
};
