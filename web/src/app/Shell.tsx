import { Outlet } from "react-router-dom";

import { Footer } from "./Footer";

export function Shell() {
  return (
    <div className="flex h-screen flex-col">
      <main className="flex min-h-0 flex-1 flex-col overflow-auto">
        <Outlet />
      </main>
      <Footer />
    </div>
  );
}
