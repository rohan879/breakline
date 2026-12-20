import { useEffect, useRef, type ReactNode } from "react";

import type { Stage, XY } from "../stage/types";

const DEFAULT_OFFSET: [number, number] = [56, 72];

/**
 * A lens anchored to a point on the stage: follows the camera every rendered
 * frame (positioned through the DOM, not React state) and hides when the
 * point is off screen. A 1.5 px leader joins the card to the point.
 */
export function Anchored({
  stage,
  xy,
  children,
  offset = DEFAULT_OFFSET,
}: {
  stage: Stage | null;
  xy: XY | null;
  children: ReactNode;
  offset?: [number, number];
}) {
  const card = useRef<HTMLDivElement>(null);
  const leader = useRef<SVGLineElement>(null);
  const dot = useRef<SVGCircleElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  useEffect(() => {
    if (stage === null || xy === null) return;
    const place = () => {
      const p = stage.project(xy);
      const visible = p.visible;
      for (const el of [card.current, svg.current]) {
        if (el) el.style.visibility = visible ? "visible" : "hidden";
      }
      if (!visible) return;
      const cx = p.x + offset[0];
      const cy = p.y + offset[1];
      if (card.current) card.current.style.transform = `translate(${cx}px, ${cy}px)`;
      leader.current?.setAttribute("x1", String(p.x));
      leader.current?.setAttribute("y1", String(p.y));
      leader.current?.setAttribute("x2", String(cx));
      leader.current?.setAttribute("y2", String(cy));
      dot.current?.setAttribute("cx", String(p.x));
      dot.current?.setAttribute("cy", String(p.y));
    };
    place();
    return stage.subscribe(place);
  }, [stage, xy, offset]);
  if (stage === null || xy === null) return null;
  return (
    <>
      <svg ref={svg} className="pointer-events-none fixed inset-0 h-full w-full" aria-hidden>
        <line ref={leader} stroke="var(--color-defence)" strokeWidth={1.5} />
        <circle ref={dot} r={6} fill="none" stroke="var(--color-defence)" strokeWidth={2} />
      </svg>
      <div ref={card} className="pointer-events-none fixed top-0 left-0 animate-condense">
        {children}
      </div>
    </>
  );
}
