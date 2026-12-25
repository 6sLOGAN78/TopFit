/**
 * After Structure Flow from ThreeUI (https://github.com/MengTo/threeui), (c) 2026 Meng To, MIT.
 * The dome and camera are from there. Changed here: one point per job, points that move
 * between shapes, and frames drawn only when something changes.
 */
import gsap from "gsap";
import {
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  PerspectiveCamera,
  Points,
  PointsMaterial,
  Scene,
  WebGLRenderer,
} from "three";

export interface DotScene {
  /** 0 is a loose cloud, 1 is the dome. */
  gather(progress: number): void;
  /** Lift `count` dots into a block above the dome. All of them means none. */
  show(count: number, animate: boolean): void;
  dispose(): void;
}

const RADIUS = 25;
const REST = new Color("#8f9bc4");
const CHOSEN = new Color("#f9e79f");

/** The same numbers on every visit. */
function seeded(seed: number) {
  return () => {
    seed = (seed * 16807) % 2147483647;
    return seed / 2147483647;
  };
}

function roundDot() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 64;
  const pen = canvas.getContext("2d")!;
  pen.fillStyle = "#fff";
  pen.arc(32, 32, 30, 0, Math.PI * 2);
  pen.fill();
  return new CanvasTexture(canvas);
}

export function createDotScene(
  canvas: HTMLCanvasElement,
  total: number,
): DotScene {
  const renderer = new WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  const scene = new Scene();
  const camera = new PerspectiveCamera(60, 1, 0.1, 1000);
  camera.position.set(0, -2, 36);

  const random = seeded(20261225);
  const cloud = new Float32Array(total * 3);
  const dome = new Float32Array(total * 3);
  for (let i = 0; i < total; i++) {
    const theta = random() * 2 * Math.PI;
    const phi = Math.acos(random() * 0.8 + 0.2);
    dome[i * 3] = RADIUS * Math.sin(phi) * Math.cos(theta);
    dome[i * 3 + 1] = RADIUS * Math.cos(phi) - 20;
    dome[i * 3 + 2] = RADIUS * Math.sin(phi) * Math.sin(theta);
    cloud[i * 3] = (random() - 0.5) * 60;
    cloud[i * 3 + 1] = (random() - 0.5) * 34 + 5;
    cloud[i * 3 + 2] = (random() - 0.5) * 30 - 6;
  }

  const at = new Float32Array(total * 3);
  const colors = new Float32Array(total * 3);
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(at, 3));
  geometry.setAttribute("color", new BufferAttribute(colors, 3));
  const texture = roundDot();
  const material = new PointsMaterial({
    size: 0.6,
    map: texture,
    alphaTest: 0.4,
    vertexColors: true,
  });
  const points = new Points(geometry, material);
  points.frustumCulled = false;
  scene.add(points);

  // Each dot's distance from its place in the dome (0) to its place in the block (1).
  const lift = new Float32Array(total);
  const block = new Float32Array(total * 3);
  const state = { gather: 0, move: 1, turn: 0, eye: -2 };
  let from = new Float32Array(total);
  let to = new Float32Array(total);
  let queued = 0;
  let tween: gsap.core.Tween | undefined;

  function draw() {
    queued = 0;
    const sin = Math.sin(state.turn);
    const cos = Math.cos(state.turn);
    const mixed = new Color();
    for (let i = 0; i < total; i++) {
      const [x, y, z] = [i * 3, i * 3 + 1, i * 3 + 2];
      const up = (lift[i] = from[i] + (to[i] - from[i]) * state.move);
      const dx = dome[x] * cos + dome[z] * sin;
      const dz = dome[z] * cos - dome[x] * sin;
      const g = state.gather;
      const px = cloud[x] + (dx - cloud[x]) * g;
      const py = cloud[y] + (dome[y] - cloud[y]) * g;
      const pz = cloud[z] + (dz - cloud[z]) * g;
      at[x] = px + (block[x] - px) * up;
      at[y] = py + (block[y] - py) * up;
      at[z] = pz + (block[z] - pz) * up;
      mixed.lerpColors(REST, CHOSEN, up).toArray(colors, x);
    }
    geometry.attributes.position.needsUpdate = true;
    geometry.attributes.color.needsUpdate = true;
    camera.position.y = state.eye;
    renderer.render(scene, camera);
  }
  function redraw() {
    queued ||= requestAnimationFrame(draw);
  }

  const resizer = new ResizeObserver(() => {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    redraw();
  });
  resizer.observe(canvas);

  return {
    gather(progress) {
      state.gather = progress;
      redraw();
    },
    show(count, animate) {
      const all = count >= total;
      from = lift.slice();
      to = new Float32Array(total);
      if (!all) {
        // Every filter picks its own dots, spread over the whole dome.
        const pick = seeded(count);
        const order = Array.from({ length: total }, (_, i) => i);
        for (let i = 0; i < count; i++) {
          const j = i + Math.floor(pick() * (total - i));
          [order[i], order[j]] = [order[j], order[i]];
        }
        const columns = Math.ceil(Math.sqrt(count * 2.4));
        const gap = Math.min(1.1, 28 / columns);
        const rows = Math.ceil(count / columns);
        order.slice(0, count).forEach((dot, i) => {
          to[dot] = 1;
          block[dot * 3] = ((i % columns) - (columns - 1) / 2) * gap;
          block[dot * 3 + 1] =
            13 + ((rows - 1) / 2 - Math.floor(i / columns)) * gap;
          block[dot * 3 + 2] = 0;
        });
      }
      // Look higher while a block floats above the dome.
      const eye = all ? -2 : 5;
      tween?.kill();
      if (!animate) {
        state.eye = eye;
        state.move = 1;
        redraw();
        return;
      }
      state.move = 0;
      tween = gsap.to(state, {
        move: 1,
        eye,
        turn: state.turn + 0.35,
        duration: 1.1,
        ease: "power3.inOut",
        onUpdate: redraw,
      });
    },
    dispose() {
      tween?.kill();
      cancelAnimationFrame(queued);
      resizer.disconnect();
      geometry.dispose();
      material.dispose();
      texture.dispose();
      renderer.dispose();
    },
  };
}
