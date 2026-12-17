import type { ReactNode } from "react";

interface PanelProps {
  label: string;
  children?: ReactNode;
  className?: string;
}

export function Panel({ label, children, className = "" }: PanelProps) {
  return (
    <section
      aria-label={label}
      className={`rounded border border-panel bg-panel/40 p-4 ${className}`}
    >
      <h2 className="text-xs font-medium tracking-wide text-muted uppercase">
        {label}
      </h2>
      <div className="mt-2 text-sm text-muted">{children}</div>
    </section>
  );
}
