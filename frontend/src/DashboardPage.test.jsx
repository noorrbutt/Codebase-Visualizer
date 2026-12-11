import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "./DashboardPage";

vi.mock("./components/charts/LangDonut", () => ({ default: () => null }));
vi.mock("./components/charts/ComplexityChart", () => ({ default: () => null }));
vi.mock("./components/charts/ConnectionsChart", () => ({ default: () => null }));
vi.mock("./components/charts/TopFiles", () => ({ default: () => null }));
vi.mock("./components/charts/FileRoles", () => ({ default: () => null }));
vi.mock("./components/graph/GraphView", () => ({
  default: () => <div data-testid="dependency-graph" />,
}));
vi.mock("./components/panels/FileListPanel", () => ({ default: () => null }));
vi.mock("./components/panels/NodeDetail", () => ({ default: () => null }));

function makeData(overrides = {}) {
  return {
    id: 17,
    owner: "octocat",
    repo_name: "demo",
    default_branch: "main",
    status: "ready",
    refresh_status: null,
    refresh_error: null,
    updated_at: "2026-12-11T12:00:00Z",
    summary: null,
    total_files: 1,
    discovered_files: 1,
    truncated: false,
    nodes: [{ id: 1, path: "src/app.js", line_count: 1 }],
    edges: [],
    metrics: null,
    ...overrides,
  };
}

describe("DashboardPage refresh state", () => {
  afterEach(() => cleanup());

  it("shows a refresh banner without unmounting the graph", async () => {
    const user = userEvent.setup();
    const { rerender } = render(
      <DashboardPage data={makeData({ refresh_status: "parsing" })} />,
    );

    expect(screen.getByRole("status").textContent).toContain("Refreshing…");
    await user.click(screen.getByRole("tab", { name: "Graph" }));
    const graph = screen.getByTestId("dependency-graph");

    rerender(
      <DashboardPage
        data={makeData({
          refresh_status: "failed",
          refresh_error: "Refresh failed",
        })}
      />,
    );

    expect(screen.getByTestId("dependency-graph")).toBe(graph);
    expect(screen.getByRole("alert").textContent).toContain(
      "Refresh failed, showing data from",
    );
    await user.click(screen.getByRole("button", { name: "Dismiss refresh failure" }));
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
