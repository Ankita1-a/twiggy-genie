import "@fontsource/baloo-2/600.css";
import "@fontsource/baloo-2/700.css";
import "@fontsource/mukta/400.css";
import "@fontsource/mukta/500.css";
import "@fontsource/mukta/700.css";
import "./styles.css";

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import { GroupPage } from "./components/GroupPage";

const group = location.pathname.match(/^\/g\/([\w-]+)$/);

createRoot(document.getElementById("root")!).render(
  <StrictMode>{group ? <GroupPage groupId={group[1]} /> : <App />}</StrictMode>,
);
