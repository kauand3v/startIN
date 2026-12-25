import * as THREE from "three";
import { ConvexGeometry } from "three/examples/jsm/geometries/ConvexGeometry.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import { HUE_HEX, identityOf, type Shape } from "@/design/identity";

/**
 * The agents' bodies, each about 2 units wide. Built from code, so there is
 * no model to download. A shape is built once and shared.
 */
type Built = { object: THREE.Group; dispose: () => void };

const v = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);

const glass = (color: string, opacity: number, side: THREE.Side = THREE.FrontSide) =>
  new THREE.MeshPhysicalMaterial({
    color,
    transparent: true,
    opacity,
    side,
    roughness: 0.08,
    metalness: 0.05,
    clearcoat: 1,
    clearcoatRoughness: 0.05,
    envMapIntensity: 1.5,
    flatShading: true,
    depthWrite: false,
  });

const stone = (color: string, roughness = 0.75) =>
  new THREE.MeshStandardMaterial({ color, roughness, metalness: 0, envMapIntensity: 0.55, flatShading: true });

const gloss = (color: string) =>
  new THREE.MeshPhysicalMaterial({
    color,
    roughness: 0.24,
    metalness: 0.08,
    clearcoat: 0.9,
    clearcoatRoughness: 0.18,
    envMapIntensity: 0.9,
  });

/** Gives every flat face its own depth of colour, as cut glass has. */
function cut(source: THREE.BufferGeometry): THREE.BufferGeometry {
  const geometry = source.index ? source.toNonIndexed() : source;
  const normal = geometry.getAttribute("normal");
  const shades = new Map<string, number>();
  const colors = new Float32Array(normal.count * 3);
  for (let i = 0; i < normal.count; i += 1) {
    const key = [normal.getX(i), normal.getY(i), normal.getZ(i)].map((n) => n.toFixed(2)).join();
    let shade = shades.get(key);
    if (shade === undefined) {
      shade = 0.16 + ((shades.size * 0.618) % 1) * 1.05;
      shades.set(key, shade);
    }
    colors.fill(shade, i * 3, i * 3 + 3);
  }
  geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));
  return geometry;
}

/** Faceted glass: the far faces seen through the near ones, with lit edges. */
function faceted(source: THREE.BufferGeometry, color: string, edge: string, opacity = 0.5): THREE.Object3D[] {
  const geometry = cut(source);
  const back = new THREE.Mesh(geometry, glass(color, 0.62, THREE.BackSide));
  back.renderOrder = 1;
  const front = new THREE.Mesh(geometry, glass(color, opacity));
  back.material.vertexColors = front.material.vertexColors = true;
  front.renderOrder = 2;
  const lines = new THREE.LineSegments(
    new THREE.EdgesGeometry(geometry, 8),
    new THREE.LineBasicMaterial({ color: edge, transparent: true, opacity: 0.75 }),
  );
  lines.renderOrder = 3;
  return [back, front, lines];
}

/** Dark and pale veins, bent by a few waves. */
function marble(): THREE.CanvasTexture {
  const size = 512;
  const canvas = document.createElement("canvas");
  canvas.width = size;
  canvas.height = size / 2;
  const context = canvas.getContext("2d")!;
  const image = context.createImageData(size, size / 2);
  for (let y = 0; y < size / 2; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const u = (x / size) * Math.PI * 2;
      const w = (y / (size / 2)) * Math.PI;
      const bend = Math.sin(u * 2 + w * 3) * 0.8 + Math.sin(u + w * 5 + 1.7) * 0.45 + Math.sin(u * 5 - w * 2) * 0.16;
      const vein = Math.sin(w * 3.4 + u * 2 + bend * 1.6);
      const t = THREE.MathUtils.smoothstep(vein, -0.15, 0.2);
      const thread = Math.abs(vein - 0.55) < 0.035 ? 0.4 : 1;
      const shade = (0.055 + t * 0.78) * thread;
      const i = (y * size + x) * 4;
      image.data[i] = shade * 240;
      image.data[i + 1] = shade * 231;
      image.data[i + 2] = shade * 220;
      image.data[i + 3] = 255;
    }
  }
  context.putImageData(image, 0, 0);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = THREE.RepeatWrapping;
  return texture;
}

const BUILDERS: Record<Shape, (color: string) => THREE.Object3D[]> = {
  crystal: (color) =>
    faceted(
      new ConvexGeometry([
        v(-0.02, 1.25, 0.05),
        v(-0.98, -0.3, 0.12),
        v(-0.42, -0.98, 0.3),
        v(0.86, -0.92, 0.12),
        v(1.0, 0.4, 0),
        v(0.05, 0.12, 0.86),
        v(-0.2, -0.2, -0.85),
        v(0.52, -0.5, -0.66),
      ]),
      color,
      "#f3ffc9",
    ),

  sphere: () => {
    const ball = new THREE.Mesh(
      new THREE.SphereGeometry(0.98, 48, 32),
      new THREE.MeshPhysicalMaterial({
        map: marble(),
        roughness: 0.16,
        clearcoat: 1,
        clearcoatRoughness: 0.04,
        envMapIntensity: 1.1,
      }),
    );
    ball.rotation.set(0.35, 0.4, 0.5);
    return [ball];
  },

  cubes: (color) => {
    const box = new RoundedBoxGeometry(0.6, 0.6, 0.6, 2, 0.035);
    const lit = gloss(color);
    const dark = gloss("#1a1715");
    // x, y, z, lit: a stack with corners taken out.
    const cells: [number, number, number, boolean][] = [
      [-1, 0, 1, true], [0, 0, 1, false], [1, 0, 1, true],
      [-1, -1, 1, false], [0, -1, 1, true],
      [-1, 1, 0, true], [0, 1, 0, false], [1, 1, 0, false],
      [-1, 0, 0, false], [0, 0, 0, false], [1, 0, 0, true],
      [0, -1, 0, false], [1, -1, 0, false],
      [0, 1, -1, true], [1, 0, -1, false], [0, 0, -1, false],
    ];
    return cells.map(([x, y, z, on]) => {
      const cube = new THREE.Mesh(box, on ? lit : dark);
      cube.position.set(x * 0.62, y * 0.62, z * 0.62);
      return cube;
    });
  },

  rings: (color) =>
    (
      [
        [0.5, 0.2, 0.9, "#cfcadc", 0.3],
        [-0.6, 0.9, -0.7, color, 0.62],
        [1.2, -0.5, 0.2, "#a8a2bb", 0.26],
      ] as const
    ).map(([x, y, z, tone, opacity], i) => {
      const material = glass(tone, opacity, THREE.DoubleSide);
      material.flatShading = false;
      const ring = new THREE.Mesh(new THREE.TorusGeometry(0.78, 0.27, 24, 72), material);
      ring.scale.set(1.12, 0.86, 0.72);
      ring.rotation.set(x, y, z);
      ring.renderOrder = i;
      return ring;
    }),

  star: (color) => {
    const core = new THREE.IcosahedronGeometry(0.56, 0); // Not indexed: three points per face.
    const position = core.getAttribute("position");
    const points: number[] = [];
    for (let i = 0; i < position.count; i += 3) {
      const [a, b, c] = [0, 1, 2].map((k) => new THREE.Vector3().fromBufferAttribute(position, i + k)) as [
        THREE.Vector3,
        THREE.Vector3,
        THREE.Vector3,
      ];
      const reach = 1.02 + ((i / 3) % 3) * 0.16;
      const tip = a.clone().add(b).add(c).divideScalar(3).normalize().multiplyScalar(reach);
      for (const [p, q] of [[a, b], [b, c], [c, a]] as const) {
        points.push(...p.toArray(), ...q.toArray(), ...tip.toArray());
      }
    }
    core.dispose();
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    geometry.computeVertexNormals();
    return [new THREE.Mesh(geometry, stone(color))];
  },

  discs: (color) => {
    const profile = (
      [
        [0.42, -0.1], [0.94, -0.1], [1, -0.05], [1, 0.05], [0.94, 0.1], [0.42, 0.1], [0.42, -0.1],
      ] as const
    ).map(([x, y]) => new THREE.Vector2(x, y));
    const geometry = new THREE.LatheGeometry(profile, 64);
    return [0.62, 0.21, -0.2, -0.61].map((y, i) => {
      const disc = new THREE.Mesh(geometry, gloss(i === 1 ? "#241c19" : color));
      disc.position.set(i % 2 ? 0.05 : -0.03, y, 0);
      disc.rotation.z = i % 2 ? 0.05 : -0.03;
      return disc;
    });
  },

  shield: (color) => {
    const outline: [number, number][] = [
      [0, 1.12], [0.82, 0.8], [0.84, -0.05], [0.62, -0.58], [0, -1.14], [-0.62, -0.58], [-0.84, -0.05], [-0.82, 0.8],
    ];
    const outer = new ConvexGeometry(
      outline.flatMap(([x, y]) => [v(x, y, 0.1), v(x * 0.94, y * 0.94, -0.28), v(x * 0.66, y * 0.66, 0.42)]),
    );
    const inner = new ConvexGeometry(outline.flatMap(([x, y]) => [v(x * 0.46, y * 0.46, 0.5), v(x * 0.4, y * 0.4, 0)]));
    return [...faceted(outer, color, "#f3ffc9", 0.36), ...faceted(inner, color, "#f3ffc9", 0.5)];
  },

  frame: (color) => {
    const box = new THREE.BoxGeometry(1.25, 1.25, 1.25);
    const core = new THREE.Mesh(new THREE.IcosahedronGeometry(0.42, 0), stone(color, 0.5));
    return [core, ...faceted(box, "#6a645c", color, 0.18)];
  },
};

/** How each shape is turned towards the viewer when at rest. */
export const POSE: Record<Shape, [number, number, number]> = {
  crystal: [0.12, 0.3, 0],
  sphere: [0, 0, 0],
  cubes: [0.42, 0.62, 0],
  rings: [0, 0, 0],
  star: [0.25, 0.35, 0.1],
  discs: [0.36, 0, 0.02],
  shield: [0.04, -0.34, 0],
  frame: [0.45, 0.65, 0],
};

export function buildAgent(name: string): Built {
  const { hue, shape } = identityOf(name);
  const object = new THREE.Group();
  object.add(...BUILDERS[shape](HUE_HEX[hue]));
  object.rotation.set(...POSE[shape]);
  return { object, dispose: () => disposeOf(object) };
}

export function disposeOf(root: THREE.Object3D): void {
  root.traverse((item) => {
    const mesh = item as THREE.Mesh;
    mesh.geometry?.dispose();
    const materials = Array.isArray(mesh.material) ? mesh.material : mesh.material ? [mesh.material] : [];
    for (const material of materials) {
      (material as THREE.MeshStandardMaterial).map?.dispose();
      material.dispose();
    }
  });
}
