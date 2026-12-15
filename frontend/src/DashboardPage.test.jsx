import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import DashboardPage from "./DashboardPage";
import { formatRelativeTime, parseApiDate } from "./utils/date";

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
  beforeEach(() => {
    window.history.replaceState(null, "", "/");
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it("parses naive API timestamps as UTC", () => {
    vi.stubEnv("TZ", "Asia/Karachi");
    expect(parseApiDate("2026-12-15T17:40:00").getTime()).toBe(
      Date.UTC(2026, 11, 15, 17, 40, 0),
    );
  });

  it("formats naive API timestamps relative to UTC in Karachi", () => {
    const timestamp = Date.UTC(2026, 11, 15, 17, 40, 0);
    vi.stubEnv("TZ", "Asia/Karachi");
    vi.spyOn(Date, "now").mockReturnValue(timestamp + 5 * 60 * 1000);

    expect(formatRelativeTime("2026-12-15T17:40:00")).toBe("5 minutes ago");
  });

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

  it("labels partial metrics and explains orphan uncertainty", () => {
    render(
      <DashboardPage
        data={makeData({
          total_files: 5,
          discovered_files: 10,
          metrics: {
            partial: true,
            cycle_count: 1,
            cycles: [],
            top_fan_in: [],
            top_fan_out: [],
            orphan_count: 2,
            orphans: [],
          },
        })}
      />,
    );

    expect(screen.getAllByText("from 5 of 10 files")).toHaveLength(2);
    expect(screen.getByText("Orphans (2)").getAttribute("title")).toBe(
      "May include files whose importers were not analyzed.",
    );
  });

  it("does not add partial metric labels to complete repositories", () => {
    render(
      <DashboardPage
        data={makeData({
          metrics: {
            partial: false,
            cycle_count: 1,
            cycles: [],
            top_fan_in: [],
            top_fan_out: [],
            orphan_count: 2,
            orphans: [],
          },
        })}
      />,
    );

    expect(screen.queryByText("from 1 of 1 files")).toBeNull();
    expect(screen.getByText("Orphans (2)").getAttribute("title")).toBeNull();
  });

  it("starts analysis for the selected top folder", async () => {
    const user = userEvent.setup();
    const onAnalyzeFolder = vi.fn();
    render(
      <DashboardPage
        data={makeData({
          ref: "feature/login",
          total_files: 2,
          discovered_files: 5,
          nodes: [
            { id: 1, path: "src/components/Button.jsx", line_count: 1 },
            { id: 2, path: "src/components/Card.jsx", line_count: 1 },
            { id: 3, path: "src/index.js", line_count: 1 },
          ],
        })}
        onAnalyzeFolder={onAnalyzeFolder}
      />,
    );

    await user.click(screen.getByRole("button", { name: "src/components (2)" }));

    expect(onAnalyzeFolder).toHaveBeenCalledWith(
      "https://github.com/octocat/demo/tree/feature%2Flogin/src/components",
    );
  });
});
