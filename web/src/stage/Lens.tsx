import { useEffect, useRef, useState } from "react";

import { useBuildingFacts } from "./layers";
import type { SideName, StageScene } from "./scene";
import type { BuildingState, XY } from "./types";

const STATE_TEXT: Record<BuildingState, string> = {
  neutral: "Dry",
  flooded: "Flooded",
  kept: "Stays dry ✓",
  newly: "Newly flooded +",
  dim: "Not affected",
};
const STATE_CLASS: Record<BuildingState, string> = {
  neutral: "text-mist",
  flooded: "text-flooded",
  kept: "text-kept",
  newly: "text-newly",
  dim: "text-fog",
};

function centroid(scene: StageScene, id: number): XY | null {
  const ring = scene.site.buildings[id]?.polygons[0]?.[0];
  if (!ring || ring.length === 0) return null;
  let x = 0;
  let y = 0;
  for (const p of ring) {
    x += p[0];
    y += p[1];
  }
  return [x / ring.length, y / ring.length];
}

/**
 * Building lens: hover a building to see it, click to pin. Shows the homes it
 * holds, its state in the current layer (both sides when comparing) and any
 * facts the chapter knows (peak depth, when water first reached it).
 */
export function BuildingLens({ scene }: { scene: StageScene }) {
  const [hover, setHover] = useState<{ id: number; side: SideName } | null>(null);
  const [pinned, setPinned] = useState<{ id: number; side: SideName } | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const leader = useRef<SVGLineElement>(null);
  const facts = useBuildingFacts((s) => s.facts);
  const shown = pinned ?? hover;

  useEffect(() => {
    const canvas = scene.canvas;
    let pending: PointerEvent | null = null;
    let raf = 0;
    const pick = () => {
      raf = 0;
      if (!pending) return;
      const id = scene.pickBuilding(pending.clientX, pending.clientY);
      const side = scene.sideAt(pending.clientX);
      setHover((h) => (id === null ? null : h?.id === id && h.side === side ? h : { id, side }));
      canvas.style.cursor = id === null ? "" : "pointer";
    };
    const onMove = (e: PointerEvent) => {
      pending = e;
      if (raf === 0) raf = requestAnimationFrame(pick);
    };
    const onLeave = () => setHover(null);
    // A drag moves the camera; only a still click pins.
    let down: { x: number; y: number } | null = null;
    const onDown = (e: PointerEvent) => {
      down = { x: e.clientX, y: e.clientY };
    };
    const onClick = (e: MouseEvent) => {
      if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) return;
      const id = scene.pickBuilding(e.clientX, e.clientY);
      setPinned(id === null ? null : { id, side: scene.sideAt(e.clientX) });
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setPinned(null);
    canvas.addEventListener("pointerdown", onDown);
    canvas.addEventListener("pointermove", onMove);
    canvas.addEventListener("pointerleave", onLeave);
    canvas.addEventListener("click", onClick);
    window.addEventListener("keydown", onKey);
    return () => {
      cancelAnimationFrame(raf);
      canvas.removeEventListener("pointerdown", onDown);
      canvas.removeEventListener("pointermove", onMove);
      canvas.removeEventListener("pointerleave", onLeave);
      canvas.removeEventListener("click", onClick);
      window.removeEventListener("keydown", onKey);
    };
  }, [scene]);

  useEffect(() => {
    if (shown === null) return;
    const at = centroid(scene, shown.id);
    const b = scene.site.buildings[shown.id];
    if (at === null || b === undefined) return;
    const place = () => {
      const p = scene.project(at, b.groundZ + 9);
      const el = card.current;
      const ln = leader.current;
      if (!el || !ln) return;
      const x = p.x + 60;
      const y = p.y - 110;
      el.style.transform = `translate(${x}px, ${y}px)`;
      el.style.visibility = p.visible ? "visible" : "hidden";
      ln.setAttribute("x1", String(p.x));
      ln.setAttribute("y1", String(p.y));
      ln.setAttribute("x2", String(x));
      ln.setAttribute("y2", String(y + 40));
      ln.style.visibility = p.visible ? "visible" : "hidden";
    };
    place();
    return scene.subscribe(place);
  }, [scene, shown]);

  if (shown === null) return null;
  const b = scene.site.buildings[shown.id];
  if (b === undefined) return null;
  const mode = scene.compareMode();
  const f = facts?.(shown.id) ?? {};
  const states: [string, BuildingState][] =
    mode === null
      ? [["", scene.buildingState(shown.id, "main")]]
      : [
          ["Without", scene.buildingState(shown.id, "left")],
          ["With", scene.buildingState(shown.id, "right")],
        ];
  const depthNow = scene.depthAtBuilding(shown.id, shown.side);
  return (
    <div className="pointer-events-none fixed inset-0 z-20">
      <svg className="absolute inset-0 size-full overflow-visible">
        <line ref={leader} stroke="rgb(190 236 245 / 0.7)" strokeWidth="1.5" />
      </svg>
      <div
        ref={card}
        role="dialog"
        aria-label="Building"
        className={`absolute top-0 left-0 w-64 rounded-[14px] bg-glass-dense px-4 py-3 text-ui shadow-[inset_0_0_0_1px_var(--color-glass-edge),var(--shadow-float)] backdrop-blur-[16px] ${pinned ? "pointer-events-auto" : ""}`}
      >
        <p className="font-semibold">
          {b.units > 0 ? `${b.units} ${b.units === 1 ? "property" : "properties"}` : "Outbuilding, no homes"}
        </p>
        {states.map(([label, s]) =>
          s === "neutral" && depthNow === null ? null : (
            <p key={label} className={STATE_CLASS[s]}>
              {label && <span className="text-mist">{label}: </span>}
              {STATE_TEXT[s]}
            </p>
          ),
        )}
        {f.firstReached && <p className="text-mist">Water reached it by {f.firstReached}</p>}
        {f.peakDepthM != null && <p className="text-mist">Peak depth {f.peakDepthM.toFixed(2)} m</p>}
        {f.peakDepthM == null && depthNow !== null && depthNow > 0 && (
          <p className="text-mist">Water here now {depthNow.toFixed(2)} m</p>
        )}
        {pinned && (
          <button
            type="button"
            className="mt-2 text-label text-lumen"
            onClick={() => setPinned(null)}
          >
            Close
          </button>
        )}
      </div>
    </div>
  );
}
