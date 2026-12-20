import { afterEach, describe, expect, it, vi } from "vitest";
import { createFolderMermaid, createMermaidGraph, exportGraphJson } from "./export";

describe("graph exports", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("creates a Mermaid graph with stable ids, escaped quotes, and selected edges", () => {
    const nodes = [
      { path: "src/first.js" },
      { path: 'src/quo"ted.js' },
      { path: "src/isolated.js" },
    ];
    const edges = [
      { source: "src/first.js", target: 'src/quo"ted.js' },
      { source: "src/missing.js", target: "src/isolated.js" },
    ];

    expect(createMermaidGraph(nodes, edges)).toBe([
      "graph LR",
      '  n0["first.js"]',
      '  n1["isolated.js"]',
      '  n2["quo#quot;ted.js"]',
      "  n0 --> n2",
    ].join("\n"));
  });

  it("groups files into depth-limited folders and labels aggregated imports", () => {
    const nodes = [
      { path: "src/a/main.js" },
      { path: "src/a/util.js" },
      { path: "src/b/main.js" },
      { path: "src/b/other.js" },
      { path: "src/c/main.js" },
      { path: "root.js" },
    ];
    const edges = [
      { source: "src/a/main.js", target: "src/b/main.js" },
      { source: "src/a/util.js", target: "src/b/other.js" },
      { source: "src/a/main.js", target: "src/c/main.js" },
      { source: "src/a/main.js", target: "src/a/util.js" },
    ];

    expect(createFolderMermaid(nodes, edges)).toBe([
      "graph LR",
      '  d0["."]',
      '  d1["src/a"]',
      '  d2["src/b"]',
      '  d3["src/c"]',
      "  d1 -->|2 imports| d2",
      "  d1 -->|1 imports| d3",
    ].join("\n"));
  });

  it("caps folder nodes at 30 and prioritizes folders with more files", () => {
    const nodes = Array.from({ length: 31 }, (_, index) => ({
      path: `src/folder-${String(index).padStart(2, "0")}/index.js`,
    }));
    nodes.push(
      { path: "src/zz-heavy/a.js" },
      { path: "src/zz-heavy/b.js" },
      { path: "src/zz-heavy/c.js" },
    );

    const diagram = createFolderMermaid(nodes, []);
    const folderLines = diagram.split("\n").filter((line) => /^\s+d\d+\["/.test(line));

    expect(folderLines).toHaveLength(30);
    expect(diagram).toContain('"src/zz-heavy"');
    expect(diagram).not.toContain('"src/folder-30"');
  });

  it("exports the repository, nodes, and edges as JSON with a safe filename", async () => {
    vi.useFakeTimers();
    const click = vi.fn();
    const revokeObjectURL = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    const createObjectURL = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
    const anchor = { click, download: "", href: "" };
    vi.stubGlobal("document", { createElement: vi.fn().mockReturnValue(anchor) });
    const repo = { id: 2, owner: "owner", name: "repo" };
    const nodes = [{ path: "src/main.js" }];
    const edges = [{ source: "src/main.js", target: "src/util.js" }];

    exportGraphJson(repo, nodes, edges, "owner/repo");

    expect(anchor.download).toBe("owner-repo.json");
    expect(createObjectURL).toHaveBeenCalledOnce();
    const blob = createObjectURL.mock.calls[0][0];
    expect(blob.type).toBe("application/json");
    expect(JSON.parse(await blob.text())).toEqual({ repo, nodes, edges });
    expect(click).toHaveBeenCalledOnce();
    await vi.runOnlyPendingTimersAsync();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:test");
  });
});
