declare module "vanta/dist/vanta.waves.min" {
  export default function waves(options: {
    el: HTMLElement;
    THREE: unknown;
    mouseControls?: boolean;
    touchControls?: boolean;
    gyroControls?: boolean;
    color?: number;
    shininess?: number;
    waveHeight?: number;
    waveSpeed?: number;
    zoom?: number;
  }): { destroy: () => void; scene: import("three").Scene };
}
