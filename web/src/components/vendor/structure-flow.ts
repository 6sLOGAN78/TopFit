/**
 * After Structure Flow from ThreeUI (https://github.com/MengTo/threeui), (c) 2026 Meng To, MIT.
 * The idea of a shape made of points is from there. Changed here: a whole globe that always
 * fits, one point per job, lit points, dragging, and frames drawn only when something changes.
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
  /** 0 is a loose ball of dots, 1 is the globe. */
  gather(progress: number): void;
  /** Light up `count` dots and dim the others. All of them means none. */
  show(count: number, animate: boolean): void;
  dispose(): void;
}

const RADIUS = 25;
const TILT = 0.4;
const FIELD_OF_VIEW = 35;
/** Lit dots stand this far out from the globe. */
const RAISED = 1.05;
const REST = new Color("#aab6e0");
const CHOSEN = new Color("#f9e79f");
const NAVY = new Color("#0a1530");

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
  const camera = new PerspectiveCamera(FIELD_OF_VIEW, 1, 0.1, 1000);

  // Even spacing over the whole globe: each dot is one golden angle on from the last.
  const random = seeded(20261225);
  const globe = new Float32Array(total * 3);
  const loose = new Float32Array(total);
  const golden = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < total; i++) {
    const height = 1 - (2 * i + 1) / total;
    const ring = Math.sqrt(1 - height * height);
    globe[i * 3] = RADIUS * ring * Math.cos(golden * i);
    globe[i * 3 + 1] = RADIUS * height;
    globe[i * 3 + 2] = RADIUS * ring * Math.sin(golden * i);
    // Loose dots start inside the globe, so nothing is ever cut off at the edges.
    loose[i] = Math.cbrt(random());
  }

  const at = new Float32Array(total * 3);
  const colors = new Float32Array(total * 3);
  const geometry = new BufferGeometry();
  geometry.setAttribute("position", new BufferAttribute(at, 3));
  geometry.setAttribute("color", new BufferAttribute(colors, 3));
  const texture = roundDot();
  const material = new PointsMaterial({
    // Three.js leaves the field of view out of point sizes, so it is divided out here.
    size: 0.78 / Math.tan((FIELD_OF_VIEW * Math.PI) / 360),
    map: texture,
    alphaTest: 0.4,
    vertexColors: true,
  });
  // Lit dots are also larger, so the picture does not depend on color alone.
  material.onBeforeCompile = (shader) => {
    shader.vertexShader = shader.vertexShader
      .replace("void main() {", "attribute float lit;\nvoid main() {")
      .replace(
        "gl_PointSize = size;",
        "gl_PointSize = size * (1.0 + 0.7 * lit);",
      );
  };
  const points = new Points(geometry, material);
  points.frustumCulled = false;
  scene.add(points);

  // How far each dot is lit, 0 to 1. `dim` is how far the others have faded.
  const lit = new Float32Array(total);
  geometry.setAttribute("lit", new BufferAttribute(lit, 1));
  const state = { gather: 0, move: 1, dim: 0 };
  const spin = { turn: 0 };
  let from = new Float32Array(total);
  let to = new Float32Array(total);
  let queued = 0;
  let change: gsap.core.Tween | undefined;
  let turning: gsap.core.Tween | undefined;
  const mixed = new Color();
  const tiltSin = Math.sin(TILT);
  const tiltCos = Math.cos(TILT);

  function draw() {
    queued = 0;
    // It also turns a little while the dots spread out.
    const turn = spin.turn + state.gather * 1.4;
    const sin = Math.sin(turn);
    const cos = Math.cos(turn);
    for (let i = 0; i < total; i++) {
      const [x, y, z] = [i * 3, i * 3 + 1, i * 3 + 2];
      const on = (lit[i] = from[i] + (to[i] - from[i]) * state.move);
      const reach =
        (loose[i] + (1 - loose[i]) * state.gather) * (1 + (RAISED - 1) * on);
      const px = (globe[x] * cos + globe[z] * sin) * reach;
      const flat = (globe[z] * cos - globe[x] * sin) * reach;
      const up = globe[y] * reach;
      const pz = flat * tiltCos + up * tiltSin;
      at[x] = px;
      at[y] = up * tiltCos - flat * tiltSin;
      at[z] = pz;
      // Dots on the far side fade into the background, which makes it read as round.
      const near = (pz / RADIUS + 1) / 2;
      const plain = (0.12 + 0.88 * near) * (1 - 0.62 * state.dim);
      const bright = 0.3 + 0.7 * near;
      mixed
        .lerpColors(REST, CHOSEN, on)
        .lerp(NAVY, 1 - Math.min(1, plain + (bright - plain) * on))
        .toArray(colors, x);
    }
    geometry.attributes.position.needsUpdate = true;
    geometry.attributes.color.needsUpdate = true;
    geometry.attributes.lit.needsUpdate = true;
    renderer.render(scene, camera);
  }
  function redraw() {
    queued ||= requestAnimationFrame(draw);
  }

  const resizer = new ResizeObserver(() => {
    const { clientWidth: width, clientHeight: height } = canvas;
    if (!width || !height) return;
    camera.aspect = width / height;
    // Step back until the whole globe fits the shorter side, with a margin.
    const half = Math.tan((FIELD_OF_VIEW * Math.PI) / 360);
    const angle = Math.atan(half * Math.min(1, camera.aspect));
    camera.position.z = (RADIUS * RAISED * 1.06) / Math.sin(angle);
    camera.updateProjectionMatrix();
    renderer.setSize(width, height, false);
    redraw();
  });
  resizer.observe(canvas);

  function turnTo(turn: number, duration: number, ease: string) {
    turning?.kill();
    turning = gsap.to(spin, { turn, duration, ease, onUpdate: redraw });
  }

  // Drag sideways to spin it. Up and down still scrolls the page on a phone.
  let held: { x: number; time: number; speed: number } | undefined;
  function grab(event: PointerEvent) {
    if (event.button !== 0) return;
    turning?.kill();
    canvas.setPointerCapture(event.pointerId);
    held = { x: event.clientX, time: event.timeStamp, speed: 0 };
  }
  function drag(event: PointerEvent) {
    if (!held) return;
    const by = (event.clientX - held.x) * 0.006;
    const time = Math.max(1, event.timeStamp - held.time);
    held = { x: event.clientX, time: event.timeStamp, speed: by / time };
    spin.turn += by;
    redraw();
  }
  function release(event: PointerEvent) {
    if (!held) return;
    const { speed, time } = held;
    held = undefined;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // Let go while moving and it coasts to a stop.
    if (still || event.timeStamp - time > 80) return;
    const coast = Math.max(-3, Math.min(3, speed * 500));
    turnTo(spin.turn + coast, 1.6, "power3.out");
  }
  canvas.addEventListener("pointerdown", grab);
  canvas.addEventListener("pointermove", drag);
  canvas.addEventListener("pointerup", release);
  canvas.addEventListener("pointercancel", release);

  return {
    gather(progress) {
      state.gather = progress;
      redraw();
    },
    show(count, animate) {
      const all = count >= total;
      from = lit.slice();
      to = new Float32Array(total);
      if (!all) {
        // Every filter picks its own dots, spread over the whole globe.
        const pick = seeded(count);
        const order = Array.from({ length: total }, (_, i) => i);
        for (let i = 0; i < count; i++) {
          const j = i + Math.floor(pick() * (total - i));
          [order[i], order[j]] = [order[j], order[i]];
          to[order[i]] = 1;
        }
      }
      const dim = all ? 0 : 1;
      change?.kill();
      if (!animate) {
        state.dim = dim;
        state.move = 1;
        redraw();
        return;
      }
      state.move = 0;
      change = gsap.to(state, {
        move: 1,
        dim,
        duration: 0.9,
        ease: "power2.out",
        onUpdate: redraw,
      });
      turnTo(spin.turn + 0.9, 1.4, "power3.out");
    },
    dispose() {
      change?.kill();
      turning?.kill();
      cancelAnimationFrame(queued);
      resizer.disconnect();
      canvas.removeEventListener("pointerdown", grab);
      canvas.removeEventListener("pointermove", drag);
      canvas.removeEventListener("pointerup", release);
      canvas.removeEventListener("pointercancel", release);
      geometry.dispose();
      material.dispose();
      texture.dispose();
      renderer.dispose();
    },
  };
}
