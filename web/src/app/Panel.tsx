import type { ReactNode } from "react";

interface PanelProps {
  label: string;
  actions?: ReactNode;
  children?: ReactNode;
  className?: string;
}

export function Panel({ label, actions, children, className = "" }: PanelProps) {
  return (
    <section
      aria-label={label}
      className={`flex flex-col rounded-lg border border-rule bg-panel p-3 ${className}`}
    >
      <div className="flex shrink-0 items-center gap-4">
        <h2 className="text-section font-semibold text-text">{label}</h2>
        {actions}
      </div>
      <div className="mt-2 min-h-0 flex-1 text-ui text-text">{children}</div>
    </section>
  );
}
