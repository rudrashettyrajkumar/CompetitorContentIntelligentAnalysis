// @vitest-environment happy-dom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import App from "./App";
import { AuthProvider } from "./auth";
import { RunProvider } from "./runContext";

const PAGES = ["/overview", "/formats-topics", "/campaigns", "/competitors", "/opportunities", "/calendar"];
const RUN = { id: 7, status: "completed", period_days: 30, stage: null };

let requested: string[];
let answerRuns: (runs: unknown[]) => void;
let root: Root;

beforeEach(() => {
  vi.stubGlobal("IS_REACT_ACT_ENVIRONMENT", true);
  requested = [];
  const runs = new Promise<unknown[]>((resolve) => (answerRuns = resolve));
  vi.stubGlobal("fetch", (url: string) => {
    requested.push(url);
    if (url === "/api/runs") return runs.then((r) => Response.json(r));
    if (url === "/api/auth/me") {
      return Promise.resolve(Response.json({ signed_in: false, sign_in_available: false }));
    }
    return new Promise(() => {}); // what the pages draw is not under test
  });
  const container = document.createElement("div");
  root = createRoot(container);
});

afterEach(async () => {
  await act(async () => root.unmount());
  vi.unstubAllGlobals();
});

const open = (path: string) =>
  act(async () =>
    root.render(
      <MemoryRouter initialEntries={[path]}>
        <RunProvider>
          <AuthProvider>
            <App />
          </AuthProvider>
        </RunProvider>
      </MemoryRouter>,
    ),
  );

const results = () => requested.filter((url) => url.startsWith("/api/results/"));

test.each(PAGES)("%s asks for results only once it knows the run", async (path) => {
  await open(path);
  expect(results()).toEqual([]);

  await act(async () => answerRuns([RUN]));
  expect(results().length).toBeGreaterThan(0);
  expect(results().every((url) => url.startsWith("/api/results/7/"))).toBe(true);
});

test("no results are requested when there are no runs", async () => {
  await open("/overview");
  await act(async () => answerRuns([]));
  expect(results()).toEqual([]);
});
