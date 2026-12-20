import { RouterProvider } from "react-router-dom";

import { StageProvider } from "../stage/StageProvider";
import { router } from "./routes";

export function App() {
  return (
    <StageProvider>
      <RouterProvider router={router} />
    </StageProvider>
  );
}
