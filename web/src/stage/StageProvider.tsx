import { createContext, useContext, useState, type ReactNode } from "react";

import type { Stage } from "./types";

interface StageSlot {
  stage: Stage | null;
  setStage: (stage: Stage | null) => void;
}

const StageContext = createContext<StageSlot>({ stage: null, setStage: () => {} });

/** Holds the one persistent stage; the stage canvas registers itself through useSetStage once mounted. */
export function StageProvider({ children }: { children: ReactNode }) {
  const [stage, setStage] = useState<Stage | null>(null);
  return <StageContext.Provider value={{ stage, setStage }}>{children}</StageContext.Provider>;
}

/** The mounted stage, or null until it has loaded. */
export function useStage(): Stage | null {
  return useContext(StageContext).stage;
}

export function useSetStage(): (stage: Stage | null) => void {
  return useContext(StageContext).setStage;
}
