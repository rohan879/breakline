/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_MODE?: "live" | "replay";
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
