import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export const BTN_PRIMARY =
  "inline-flex items-center gap-2 rounded-full bg-lumen px-6 py-3.5 text-[1.0625rem] font-semibold text-abyss shadow-[0_0_32px_rgb(143_243_255/0.35)] transition-[filter] hover:brightness-110";
export const BTN_GHOST =
  "inline-flex items-center gap-2 rounded-full border border-glass-edge bg-glass px-5 py-3 text-ui font-semibold text-paper backdrop-blur-[24px] hover:border-mist/50";

/** J15 empty state: say why, then offer the next real step. */
export function EmptyState({ title, children, actions }: { title: string; children: ReactNode; actions?: { to: string; label: string }[] }) {
  return (
    <div className="pointer-events-none absolute inset-0 grid place-items-center">
      <div className="glass-dense animate-condense pointer-events-auto max-w-lg px-8 py-7">
        <h1 className="font-display text-[2.5rem] leading-tight">{title}</h1>
        <div className="mt-3 text-ui text-mist">{children}</div>
        {actions && actions.length > 0 && (
          <div className="mt-5 flex gap-3">
            {actions.map((a) => (
              <Link key={a.to} to={a.to} className={BTN_GHOST}>
                {a.label}
              </Link>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/** A view from before the Tideglass rebuild, on a dense glass sheet over the receded stage. */
export function Sheet({ children }: { children: ReactNode }) {
  return (
    <div className="glass-dense animate-condense pointer-events-auto absolute inset-x-12 top-6 bottom-2 overflow-auto rounded-[20px]">
      {children}
    </div>
  );
}
