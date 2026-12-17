import { DISCLAIMER } from "../content/disclaimer";

export function Footer() {
  return (
    <footer className="border-t border-panel px-6 py-3 text-xs text-muted">
      <p>{DISCLAIMER}</p>
      <p aria-label="Attribution" className="mt-1">
        Attribution: —
      </p>
    </footer>
  );
}
