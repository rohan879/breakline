import { Outlet } from "react-router-dom";

import { Footer } from "./Footer";

export function Shell() {
  return (
    <div className="flex min-h-screen flex-col">
      <main className="flex-1">
        <Outlet />
      </main>
      <Footer />
    </div>
  );
}
