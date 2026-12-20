import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { apiFetch, cancelAnalysis } from "./utils/api";

vi.mock("./DashboardPage", () => ({ default: () => null }));
vi.mock("./utils/api", () => ({
  apiFetch: vi.fn(),
  cancelAnalysis: vi.fn(),
}));

describe("App recent repositories", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/");
    window.localStorage.clear();
    cancelAnalysis.mockReset();
    apiFetch.mockImplementation(async (path) => {
      if (path === "/health") {
        return { ok: true, json: async () => ({ ai_enabled: false }) };
      }
      if (path === "/repos/?featured=true&status=ready&limit=6") {
        return {
          ok: true,
          json: async () => [{
            id: 12,
            owner: "octocat",
            repo_name: "demo",
            github_url: "https://github.com/octocat/demo",
          }],
        };
      }
      if (path === "/repos/12") {
        return {
          ok: true,
          json: async () => ({
            id: 12,
            owner: "octocat",
            repo_name: "demo",
            status: "ready",
            nodes: [],
            edges: [],
          }),
        };
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
  });

  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  it("records repositories after opening them successfully", async () => {
    const user = userEvent.setup();
    render(<App />);

    await user.click(await screen.findByRole("button", { name: "octocat/demo" }));

    await vi.waitFor(() => {
      expect(JSON.parse(window.localStorage.getItem("codebase-visualizer:recent-repos")))
        .toEqual([{ owner: "octocat", repo: "demo" }]);
    });
  });

  it.each([
    ["/r/octocat/demo", "/repos/by-name/octocat/demo"],
    [
      "/r/octocat/demo/tree/feature%2Fbranch/src/components",
      "/repos/by-key?owner=octocat&repo=demo&ref=feature%2Fbranch&path=src%2Fcomponents",
    ],
  ])("loads a repository route through its matching lookup (%s)", async (route, lookupPath) => {
    window.history.replaceState(null, "", route);
    apiFetch.mockImplementation(async (path) => {
      if (path === "/health") {
        return { ok: true, json: async () => ({ ai_enabled: false }) };
      }
      if (path === "/repos/?featured=true&status=ready&limit=6") {
        return { ok: true, json: async () => [] };
      }
      if (path === lookupPath) {
        return {
          ok: true,
          json: async () => ({
            id: 21,
            owner: "octocat",
            repo_name: "demo",
            status: "ready",
            ref: "feature/branch",
            path: "src/components",
            nodes: [],
            edges: [],
          }),
        };
      }
      throw new Error(`Unexpected API request: ${path}`);
    });

    render(<App />);

    await vi.waitFor(() => {
      expect(apiFetch).toHaveBeenCalledWith(lookupPath);
    });
  });

  it("pushes the scoped dashboard URL after analysis completes", async () => {
    const user = userEvent.setup();
    apiFetch.mockImplementation(async (path) => {
      if (path === "/health") {
        return { ok: true, json: async () => ({ ai_enabled: false }) };
      }
      if (path === "/repos/?featured=true&status=ready&limit=6") {
        return { ok: true, json: async () => [] };
      }
      if (path === "/repos/analyze") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ id: 31, status: "ready" }),
        };
      }
      if (path === "/repos/31") {
        return {
          ok: true,
          json: async () => ({
            id: 31,
            owner: "octocat",
            repo_name: "demo",
            status: "ready",
            ref: "feature/branch",
            path: "src/components",
            nodes: [],
            edges: [],
          }),
        };
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    render(<App />);

    await user.type(
      screen.getByRole("textbox", { name: "GitHub repository URL" }),
      "https://github.com/octocat/demo/tree/feature%2Fbranch/src/components",
    );
    await user.click(screen.getByRole("button", { name: "Visualize →" }));

    await vi.waitFor(() => {
      expect(window.location.pathname)
        .toBe("/r/octocat/demo/tree/feature%2Fbranch/src/components");
    });
  });

  it("cancels a running analysis and returns to repository input", async () => {
    const user = userEvent.setup();
    let resolveCancellation;
    apiFetch.mockImplementation(async (path) => {
      if (path === "/health") {
        return { ok: true, json: async () => ({ ai_enabled: false }) };
      }
      if (path === "/repos/?featured=true&status=ready&limit=6") {
        return { ok: true, json: async () => [] };
      }
      if (path === "/repos/analyze") {
        return {
          ok: true,
          status: 200,
          json: async () => ({ id: 42, status: "parsing" }),
        };
      }
      throw new Error(`Unexpected API request: ${path}`);
    });
    cancelAnalysis.mockReturnValue(new Promise((resolve) => {
      resolveCancellation = resolve;
    }));

    render(<App />);
    await user.type(
      screen.getByRole("textbox", { name: "GitHub repository URL" }),
      "https://github.com/octocat/cancel-me",
    );
    await user.click(screen.getByRole("button", { name: "Visualize →" }));

    const cancelButton = await screen.findByRole("button", {
      name: "Cancel repository analysis",
    });
    await user.click(cancelButton);

    expect(cancelAnalysis).toHaveBeenCalledWith(42);
    expect(cancelButton.disabled).toBe(true);
    resolveCancellation({ ok: true });
    expect(
      await screen.findByRole("textbox", { name: "GitHub repository URL" }),
    ).toBeTruthy();
    expect(screen.getByRole("alert").textContent).toBe("Analysis cancelled.");
  });
});
