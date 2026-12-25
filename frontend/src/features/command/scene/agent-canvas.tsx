"use client";

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { RoomEnvironment } from "three/examples/jsm/environments/RoomEnvironment.js";
import type { AgentPhase } from "@/lib/execution";
import { identityOf } from "@/design/identity";
import type { Placement, StageLayout } from "./layout";
import { buildAgent, disposeOf, POSE } from "./shapes";

type Props = {
  layout: StageLayout;
  phases: Record<string, AgentPhase>;
  /** The agent under the pointer, focused or selected. */
  highlighted: string | null;
  /** Share of the run's tasks that are over, 0 to 1. Null: no run, or no plan yet. */
  progress: number | null;
  /** Still pictures only. */
  still: boolean;
};

/**
 * The agents as objects. An object turns while its agent has a step in
 * progress and rests otherwise. When none does, nothing is drawn again until
 * something changes.
 */
export default function AgentCanvas({ layout, phases, highlighted, progress, still }: Props) {
  const busy = !still && Object.values(phases).includes("working");
  return (
    <Canvas
      orthographic
      flat
      dpr={[1, 2]}
      camera={{ position: [0, 0, 1000], near: 1, far: 2000, zoom: 1 }}
      frameloop={busy ? "always" : "demand"}
      gl={{ antialias: true, alpha: true, powerPreference: "low-power" }}
      style={{ pointerEvents: "none" }}
      aria-hidden="true"
    >
      <Light />
      <Hub {...layout.hub} progress={progress} busy={busy} />
      {layout.agents.map((agent) => (
        <Agent
          key={agent.name}
          place={agent}
          phase={phases[agent.name] ?? "idle"}
          highlighted={highlighted === agent.name}
          still={still}
        />
      ))}
    </Canvas>
  );
}

/** Stage pixels to scene units: the camera shows one unit per pixel, from the middle. */
function useStagePosition(x: number, y: number): [number, number, number] {
  const size = useThree((state) => state.size);
  return [x - size.width / 2, size.height / 2 - y, 0];
}

function Light() {
  const gl = useThree((state) => state.gl);
  const scene = useThree((state) => state.scene);
  const invalidate = useThree((state) => state.invalidate);
  useEffect(() => {
    const generator = new THREE.PMREMGenerator(gl);
    const room = new RoomEnvironment();
    const target = generator.fromScene(room, 0.04);
    // The scene belongs to three.js: setting its environment is how it is lit.
    // eslint-disable-next-line react-hooks/immutability
    scene.environment = target.texture;
    scene.environmentIntensity = 0.42;
    invalidate();
    return () => {
      scene.environment = null;
      target.dispose();
      generator.dispose();
      disposeOf(room);
    };
  }, [gl, scene, invalidate]);
  return (
    <>
      <directionalLight position={[-600, 700, 700]} intensity={1.9} color="#fff6e8" />
      <directionalLight position={[500, -300, 300]} intensity={0.3} color="#ffe9cf" />
    </>
  );
}

function Agent({
  place,
  phase,
  highlighted,
  still,
}: {
  place: Placement;
  phase: AgentPhase;
  highlighted: boolean;
  still: boolean;
}) {
  const group = useRef<THREE.Group>(null);
  const built = useMemo(() => buildAgent(place.name), [place.name]);
  const invalidate = useThree((state) => state.invalidate);
  const position = useStagePosition(place.x, place.y);
  useEffect(() => () => built.dispose(), [built]);
  useEffect(() => invalidate(), [invalidate, phase, highlighted, place]);

  const working = phase === "working" && !still;
  const scale = (place.size / 2) * (highlighted ? 1.12 : phase === "working" ? 1.06 : 1);
  const rest = POSE[identityOf(place.name).shape];

  useFrame((state, delta) => {
    const g = group.current;
    if (!g) return;
    const step = Math.min(delta, 0.05);
    const next = still ? scale : THREE.MathUtils.damp(g.scale.x || scale, scale, 9, step);
    g.scale.setScalar(next);
    if (working) {
      g.rotation.y += step * 0.75;
      g.rotation.x = Math.sin(state.clock.elapsedTime * 0.9) * 0.12;
    } else {
      // Back to rest the short way round.
      const turn = Math.PI * 2;
      const home = Math.round(g.rotation.y / turn) * turn;
      g.rotation.y = still ? 0 : THREE.MathUtils.damp(g.rotation.y, home, 4, step);
      g.rotation.x = still ? 0 : THREE.MathUtils.damp(g.rotation.x, 0, 4, step);
      const settled =
        Math.abs(next - scale) < 0.05 && Math.abs(g.rotation.y - home) < 0.002 && Math.abs(g.rotation.x) < 0.002;
      if (!settled) state.invalidate();
    }
  });

  return (
    <group ref={group} position={position}>
      <primitive object={built.object} rotation={rest} />
    </group>
  );
}

const TILT: [number, number, number] = [-1.05, -0.26, 0.3];

/** The middle: fine orbits, and a lime arc that closes as the run's tasks end. */
function Hub({ x, y, size, progress, busy }: StageLayout["hub"] & { progress: number | null; busy: boolean }) {
  const position = useStagePosition(x, y);
  const arc = useRef<THREE.Mesh>(null);
  const invalidate = useThree((state) => state.invalidate);

  const orbits = useMemo(() => {
    const group = new THREE.Group();
    for (let i = 0; i < 16; i += 1) {
      const points = Array.from({ length: 97 }, (_, k) => {
        const a = (k / 96) * Math.PI * 2;
        const r = 1 + Math.sin(a * 2 + i * 0.16) * 0.045 * (i / 15) - i * 0.0085;
        return new THREE.Vector3(Math.cos(a) * r, Math.sin(a) * r * 0.985, Math.sin(a + i * 0.2) * 0.02 * i * 0.5);
      });
      group.add(
        new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(points),
          new THREE.LineBasicMaterial({ color: "#e4f7ae", transparent: true, opacity: i === 0 ? 0.75 : 0.26 }),
        ),
      );
    }
    return group;
  }, []);
  useEffect(() => () => disposeOf(orbits), [orbits]);

  const share = progress === null ? 0 : Math.min(1, Math.max(0, progress));
  const tube = useMemo(() => {
    if (share === 0) return null;
    return new THREE.TorusGeometry(1.0, 0.026, 10, Math.max(12, Math.round(share * 128)), share * Math.PI * 2);
  }, [share]);
  useEffect(() => {
    invalidate();
    return () => tube?.dispose();
  }, [tube, invalidate, busy]);

  const star = useMemo(() => {
    const shape = new THREE.Shape();
    const tips = 4;
    shape.moveTo(0, 1);
    for (let i = 1; i <= tips; i += 1) {
      const a = Math.PI / 2 - (i / tips) * Math.PI * 2;
      shape.quadraticCurveTo(0, 0, Math.cos(a), Math.sin(a));
    }
    return new THREE.ShapeGeometry(shape, 16);
  }, []);
  useEffect(() => () => star.dispose(), [star]);

  return (
    <group position={[position[0], position[1], -200]}>
      <group rotation={TILT} scale={size / 2}>
        <primitive object={orbits} />
        {tube && (
          <mesh ref={arc} geometry={tube} rotation={[0, 0, Math.PI / 2]}>
            <meshBasicMaterial color="#c8f250" toneMapped={false} />
          </mesh>
        )}
      </group>
      <mesh geometry={star} scale={size * 0.055} position={[0, 0, 150]}>
        <meshBasicMaterial color="#faf5ed" toneMapped={false} />
      </mesh>
    </group>
  );
}
