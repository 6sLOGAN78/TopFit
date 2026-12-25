"use client";

import { Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";

type Effect = ReturnType<typeof import("vanta/dist/vanta.waves.min").default>;

/**
 * Slow navy waves behind the hero, from Vanta.js (https://www.vantajs.com), MIT.
 * Only on large screens with motion allowed, and it can be paused.
 */
export function HeroWaves() {
  const box = useRef<HTMLDivElement>(null);
  const [allowed, setAllowed] = useState(false);
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    const media = window.matchMedia(
      "(min-width: 1024px) and (prefers-reduced-motion: no-preference)",
    );
    const update = () => setAllowed(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);

  useEffect(() => {
    if (!allowed || paused) return;
    let effect: Effect | undefined;
    let gone = false;
    // After the first paint, so the search box is never kept waiting.
    const timer = setTimeout(() => {
      void Promise.all([import("three"), import("vanta/dist/vanta.waves.min")])
        .then(([THREE, { default: waves }]) => {
          if (gone || !box.current) return;
          effect = waves({
            el: box.current,
            THREE,
            mouseControls: false,
            touchControls: false,
            gyroControls: false,
            color: 0x14296b,
            shininess: 24,
            waveHeight: 16,
            waveSpeed: 0.45,
            zoom: 0.9,
          });
          // Vanta expects lights that do not fade with distance, as in older Three.js.
          effect.scene.traverse((part) => {
            if (part instanceof THREE.PointLight) {
              part.decay = 0;
              part.intensity = 2.2;
            }
          });
        })
        .catch(() => undefined);
    }, 600);
    return () => {
      gone = true;
      clearTimeout(timer);
      effect?.destroy();
    };
  }, [allowed, paused]);

  return (
    <>
      <div ref={box} aria-hidden="true" className="absolute inset-0" />
      {allowed ? (
        <Button
          type="button"
          variant="ghost"
          onClick={() => setPaused(!paused)}
          className="absolute right-4 bottom-28 z-10 h-11 px-3 text-on-dark hover:bg-on-dark/10 hover:text-on-dark dark:hover:bg-on-dark/10"
        >
          {paused ? <Play aria-hidden="true" /> : <Pause aria-hidden="true" />}
          {paused ? "Play background" : "Pause background"}
        </Button>
      ) : null}
    </>
  );
}
