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

const ORB_VERTEX = `
  uniform float uTime;
  uniform float uAudio;
  varying vec3 vNormal;
  varying vec3 vViewPos;
  varying vec2 vUv;

  void main() {
    vUv = uv;
    vec3 pos = position;
    float wave = sin(pos.x * 3.2 + uTime * 1.4) * cos(pos.y * 3.0 - uTime * 1.1) * sin(pos.z * 2.8 + uTime * 0.9);
    float disp = wave * (0.02 + min(0.08, uAudio * 0.09));
    pos += normal * disp;
    vec4 mvPos = modelViewMatrix * vec4(pos, 1.0);
    vViewPos = -mvPos.xyz;
    vNormal = normalize(normalMatrix * normal);
    gl_Position = projectionMatrix * mvPos;
  }
`;

const ORB_FRAGMENT = `
  uniform float uTime;
  uniform float uAudio;
  varying vec3 vNormal;
  varying vec3 vViewPos;
  varying vec2 vUv;

  void main() {
    vec3 normal = normalize(vNormal);
    vec3 viewDir = normalize(vViewPos);
    float fresnel = pow(1.0 - max(dot(normal, viewDir), 0.0), 2.4);
    float mixFactor = 0.5 + 0.5 * sin(vUv.x * 6.2831 + uTime * 0.6 + normal.y * 2.0);
    vec3 cyan = vec3(0.133, 0.906, 1.0);
    vec3 violet = vec3(0.533, 0.329, 1.0);
    vec3 col = mix(cyan, violet, mixFactor);
    float glow = fresnel * (0.95 + uAudio * 0.55);
    float alpha = clamp(0.12 + fresnel * 0.85, 0.0, 0.95);
    gl_FragColor = vec4(col * glow + col * 0.12, alpha);
  }
`;

const POOL_FRAGMENT = `
  uniform float uTime;
  uniform float uAudio;
  varying vec2 vUv;

  void main() {
    vec2 p = (vUv - 0.5) * 2.0;
    float r = length(p);
    float ring = exp(-r * r * 3.2) * (0.45 + 0.25 * sin(r * 10.0 - uTime * 2.2));
    vec3 cyan = vec3(0.133, 0.906, 1.0);
    vec3 violet = vec3(0.533, 0.329, 1.0);
    vec3 col = mix(cyan, violet, smoothstep(-0.6, 0.6, p.x));
    float alpha = clamp(ring * (0.48 + uAudio * 0.35), 0.0, 0.7);
    gl_FragColor = vec4(col, alpha);
  }
`;

const POOL_VERTEX = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

export const NeuralOrbScene: React.FC<SceneProps> = ({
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
  const pointsRef = useRef<THREE.Points>(null);
  const dropletsRef = useRef<THREE.InstancedMesh>(null);
  const audioSmooth = useRef(0);
  const dummy = useMemo(() => new THREE.Object3D(), []);

  const orbUniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uAudio: { value: 0 },
    }),
    []
  );

  const poolUniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uAudio: { value: 0 },
    }),
    []
  );

  // Curved internal particle mesh ribbon
  const { particleGeo, particleMat } = useMemo(() => {
    const count = Math.min(budget.particleBudget, 4200);
    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);
    const cyan = new THREE.Color("#22E7FF");
    const violet = new THREE.Color("#8854FF");

    for (let i = 0; i < count; i++) {
      const u = (i / count) * Math.PI * 2;
      const v = ((i * 73) % 100) / 100 - 0.5;
      const r = 0.86 * (0.78 + 0.2 * Math.cos(u * 2.0));
      const x = Math.sin(u) * r;
      const y = Math.sin(u * 2.0) * 0.36 * Math.cos(u * 0.5) + v * 0.22;
      const z = Math.cos(u) * r * 0.78 + v * 0.18;
      positions[i * 3] = x;
      positions[i * 3 + 1] = y;
      positions[i * 3 + 2] = z;

      const c = cyan.clone().lerp(violet, 0.5 + 0.5 * Math.sin(u));
      colors[i * 3] = c.r;
      colors[i * 3 + 1] = c.g;
      colors[i * 3 + 2] = c.b;
    }

    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    const mat = new THREE.PointsMaterial({
      size: budget.quality === "low" ? 0.025 : 0.018,
      vertexColors: true,
      transparent: true,
      opacity: 0.9,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    });
    return { particleGeo: geo, particleMat: mat };
  }, [budget.particleBudget, budget.quality]);

  const dropletSeeds = useMemo(
    () =>
      Array.from({ length: 18 }, (_, i) => ({
        angle: (i / 18) * Math.PI * 2,
        radius: 1.38 + (i % 4) * 0.16,
        yOffset: ((i % 5) - 2) * 0.26,
        speed: 0.22 + (i % 3) * 0.12,
        scale: 0.018 + (i % 3) * 0.012,
      })),
    []
  );

  useEffect(() => {
    return () => {
      particleGeo.dispose();
      particleMat.dispose();
    };
  }, [particleGeo, particleMat]);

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
    const t = state.clock.elapsedTime * speed;

    orbUniforms.uTime.value = t;
    orbUniforms.uAudio.value = audioSmooth.current;
    poolUniforms.uTime.value = t;
    poolUniforms.uAudio.value = audioSmooth.current;

    if (groupRef.current) {
      const targetRotY = reducedMotion ? 0 : pointerRef.current.x * 0.105; // ~6 deg
      const targetRotX = reducedMotion ? 0 : -pointerRef.current.y * 0.105;
      groupRef.current.rotation.y = damp(groupRef.current.rotation.y, targetRotY, 5, dt);
      groupRef.current.rotation.x = damp(groupRef.current.rotation.x, targetRotX, 5, dt);

      const scaleBase =
        assistantState === "LISTENING" && !micMuted
          ? 1.04
          : assistantState === "SPEAKING"
            ? 1.02 + audioSmooth.current * 0.08
            : 1.0 + Math.sin(t * 0.9) * 0.015;
      groupRef.current.scale.setScalar(damp(groupRef.current.scale.x, scaleBase, 6, dt));
    }

    if (pointsRef.current && !reducedMotion) {
      const spin = assistantState === "PROCESSING" || assistantState === "EXECUTING" ? 0.9 : 0.25;
      pointsRef.current.rotation.y += dt * spin * speed;
      pointsRef.current.rotation.z = Math.sin(t * 0.4) * 0.15;
    }

    if (dropletsRef.current) {
      dropletSeeds.forEach((d, idx) => {
        const a = d.angle + t * d.speed;
        dummy.position.set(
          Math.cos(a) * d.radius,
          d.yOffset + Math.sin(t * 1.1 + idx) * 0.06,
          Math.sin(a) * d.radius * 0.7
        );
        dummy.scale.setScalar(d.scale * (1 + audioSmooth.current * 0.4));
        dummy.updateMatrix();
        dropletsRef.current!.setMatrixAt(idx, dummy.matrix);
      });
      dropletsRef.current.instanceMatrix.needsUpdate = true;
    }
  });

  return (
    <>
      <color attach="background" args={["#030508"]} />
      <ambientLight intensity={0.4} />
      <pointLight position={[2.5, 2.5, 3]} intensity={2.2} color="#22E7FF" />
      <pointLight position={[-2.5, -1.5, 2]} intensity={1.8} color="#8854FF" />

      <group ref={groupRef} position={[0, 0.46, 0]}>
        {/* Outer refractive liquid sphere */}
        <mesh>
          <sphereGeometry args={[1.15, budget.quality === "low" ? 32 : 64, budget.quality === "low" ? 32 : 64]} />
          <shaderMaterial
            vertexShader={ORB_VERTEX}
            fragmentShader={ORB_FRAGMENT}
            uniforms={orbUniforms}
            transparent
            depthWrite={false}
            blending={THREE.AdditiveBlending}
          />
        </mesh>

        {/* Internal curved point mesh */}
        <points ref={pointsRef} geometry={particleGeo} material={particleMat} />

        {/* Thin refractive ribbons */}
        {budget.enableRibbons && (
          <>
            <mesh rotation={[0.55, 0.3, 0.2]}>
              <torusGeometry args={[1.08, 0.014, 12, 96]} />
              <meshBasicMaterial color="#22E7FF" transparent opacity={0.5} blending={THREE.AdditiveBlending} />
            </mesh>
            <mesh rotation={[-0.65, -0.4, 0.8]}>
              <torusGeometry args={[1.04, 0.012, 12, 96]} />
              <meshBasicMaterial color="#8854FF" transparent opacity={0.55} blending={THREE.AdditiveBlending} />
            </mesh>
          </>
        )}

        {/* Orbiting liquid droplets */}
        <instancedMesh ref={dropletsRef} args={[undefined, undefined, dropletSeeds.length]}>
          <sphereGeometry args={[1, 12, 12]} />
          <meshStandardMaterial color="#7ef3ff" emissive="#22E7FF" emissiveIntensity={0.8} roughness={0.1} metalness={0.8} />
        </instancedMesh>
      </group>

      {/* Reflected pool beneath the orb */}
      <mesh position={[0, -0.82, 0]} rotation={[-Math.PI / 2.2, 0, 0]}>
        <planeGeometry args={[4.4, 1.8]} />
        <shaderMaterial
          vertexShader={POOL_VERTEX}
          fragmentShader={POOL_FRAGMENT}
          uniforms={poolUniforms}
          transparent
          depthWrite={false}
          blending={THREE.AdditiveBlending}
        />
      </mesh>
    </>
  );
};
