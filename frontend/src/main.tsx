import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { AuthProvider } from "./auth";
import { RunProvider } from "./runContext";
import "./index.css";

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter>
      <RunProvider>
        <AuthProvider>
          <App />
        </AuthProvider>
      </RunProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
