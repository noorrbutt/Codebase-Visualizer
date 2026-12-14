import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import App from "./App";
import { apiFetch } from "./utils/api";

vi.mock("./DashboardPage", () => ({ default: () => null }));
vi.mock("./utils/api", () => ({ apiFetch: vi.fn() }));

describe("App recent repositories", () => {
  beforeEach(() => {
    window.history.replaceState(null, "", "/");
    window.localStorage.clear();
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
});
