import type { ReactNode } from "react";

import { sourceUrl } from "./model";

interface SourceLinkProps {
  gitSha: string;
  path: string;
  /** Git ref to link at; defaults to the summary's git_sha. */
  at?: string;
  children: ReactNode;
  className?: string;
}

export function SourceLink({
  gitSha,
  path,
  at,
  children,
  className = "",
}: SourceLinkProps) {
  return (
    <a
      href={sourceUrl(at ?? gitSha, path)}
      title={path}
      target="_blank"
      rel="noreferrer"
      className={`underline decoration-dotted underline-offset-2 hover:text-text ${className}`}
    >
      {children}
    </a>
  );
}

export function MeasureTag({
  kind,
}: {
  kind: "measured" | "estimated";
}) {
  return (
    <span className="rounded border border-rule px-1.5 py-0.5 text-caption tracking-wide text-muted uppercase">
      {kind}
    </span>
  );
}
