import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useState } from "react";

import GraphView from "./GraphView";
import { useForceGraph } from "../../hooks/useForceGraph";

vi.mock("../../hooks/useForceGraph", () => ({
  useForceGraph: vi.fn(() => ({
    onPointerDown: vi.fn(),
    onPointerMove: vi.fn(),
    onPointerUp: vi.fn(),
    onWheel: vi.fn(),
    onClick: vi.fn(),
    onDoubleClick: vi.fn(),
    centerNode: vi.fn(),
    fit: vi.fn(),
    zoomBy: vi.fn(),
    resetLayout: vi.fn(),
    draw: vi.fn(),
    getSimulation: () => ({ nodes: [], signature: "" }),
  })),
}));

const nodes = [
  { id: 1, path: "src/a.js", language: "JavaScript" },
  { id: 2, path: "src/b.js", language: "JavaScript" },
  { id: 3, path: "src/c.js", language: "JavaScript" },
  { id: 4, path: "src/disconnected.js", language: "JavaScript" },
];
const edges = [
  { source: "src/a.js", target: "src/b.js" },
  { source: "src/b.js", target: "src/c.js" },
  { source: "src/c.js", target: "src/a.js" },
];

function GraphHarness({ onOpenAsList }) {
  const [selectedNode, setSelectedNode] = useState(nodes[0]);
  const [detailNode, setDetailNode] = useState(null);

  const selectNode = (node, { openDetails = true } = {}) => {
    setSelectedNode(node);
    if (openDetails) setDetailNode(node);
  };

  return (
    <>
      <GraphView
        nodes={nodes}
        edges={edges}
        selectedNode={selectedNode}
        onSelectNode={selectNode}
        onOpenDetail={setDetailNode}
        onOpenAsList={onOpenAsList}
        onSimulationChange={vi.fn()}
      />
      {detailNode && (
        <div role="region" aria-label={`${detailNode.path} details`}>
          {detailNode.path}
        </div>
      )}
    </>
  );
}

describe("GraphView keyboard access", () => {
  beforeEach(() => {
    useForceGraph.mockClear();
    vi.stubGlobal("ResizeObserver", class {
      observe() {}
      disconnect() {}
    });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      setTransform: vi.fn(),
    });
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("moves to a connected node with arrows and opens its detail with Enter", async () => {
    const user = userEvent.setup();
    render(<GraphHarness onOpenAsList={vi.fn()} />);
    const canvas = screen.getByRole("img", { name: /Dependency graph/ });

    expect(canvas.tabIndex).toBe(0);
    canvas.focus();
    await user.keyboard("{ArrowRight}");

    expect(screen.queryByText("src/b.js, 1 incoming and 1 outgoing links")).not.toBeNull();
    expect(screen.queryByRole("region", { name: "src/b.js details" })).toBeNull();

    await user.keyboard("{Enter}");
    expect(screen.queryByRole("region", { name: "src/b.js details" })).not.toBeNull();

    await user.keyboard("{Escape}");
    expect(screen.queryByText("No file selected")).not.toBeNull();
  });

  it("opens the files tab from the graph toolbar", async () => {
    const user = userEvent.setup();
    const onOpenAsList = vi.fn();
    render(<GraphHarness onOpenAsList={onOpenAsList} />);

    await user.click(screen.getByRole("button", { name: "Open as list" }));

    expect(onOpenAsList).toHaveBeenCalledOnce();
  });

  it("toggles transitive importers without changing neighborhood-only filtering", async () => {
    const user = userEvent.setup();
    render(<GraphHarness onOpenAsList={vi.fn()} />);

    expect(screen.getByText("Blast radius (2)")).not.toBeNull();
    await user.click(screen.getByRole("checkbox", { name: "Show blast radius" }));

    let options = useForceGraph.mock.calls.slice(-1)[0][5];
    expect(options.blastRadiusSet).toEqual(new Set(["src/a.js", "src/b.js", "src/c.js"]));

    await user.click(screen.getByRole("checkbox", {
      name: "Show selected file and direct neighbors only",
    }));
    options = useForceGraph.mock.calls.slice(-1)[0][5];
    expect(options.neighborhoodOnly).toBe(true);
    expect(options.blastRadiusSet).toEqual(new Set(["src/a.js", "src/b.js", "src/c.js"]));
  });

  it("finds and highlights a directed path to an autocomplete target", async () => {
    const user = userEvent.setup();
    render(<GraphHarness onOpenAsList={vi.fn()} />);

    await user.type(screen.getByLabelText("Path to file"), "src/c.js");
    await user.click(screen.getByRole("button", { name: "Find path" }));

    expect(screen.getByRole("status").textContent).toBe("Path found (2 steps).");
    const options = useForceGraph.mock.calls.slice(-1)[0][5];
    expect(options.pathNodeSet).toEqual(new Set(["src/a.js", "src/b.js", "src/c.js"]));
    expect(options.pathEdgeSet).toEqual(new Set([
      "src/a.js\u0000src/b.js",
      "src/b.js\u0000src/c.js",
    ]));
  });

  it("reports when the target is disconnected", async () => {
    const user = userEvent.setup();
    render(<GraphHarness onOpenAsList={vi.fn()} />);

    await user.type(
      screen.getByLabelText("Path to file"),
      "src/disconnected.js",
    );
    await user.click(screen.getByRole("button", { name: "Find path" }));

    expect(screen.getByRole("status").textContent).toBe("No path found.");
  });
});
