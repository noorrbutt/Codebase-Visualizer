import { describe, expect, it } from "vitest";
import {
  buildAdjacency,
  shortestPath,
  transitiveDependents,
  transitiveImporters,
} from "./graph";

describe("graph adjacency", () => {
  it("finds direct imports and imported-by paths without duplicate edges", () => {
    const adjacency = buildAdjacency([
      { source: "App.jsx", target: "Button.jsx" },
      { source: "App.jsx", target: "Button.jsx" },
      { source: "App.jsx", target: "theme.css" },
    ]);

    expect([...adjacency.imports.get("App.jsx")]).toEqual(["Button.jsx", "theme.css"]);
    expect([...adjacency.importedBy.get("Button.jsx")]).toEqual(["App.jsx"]);
  });

  it("terminates on cycles and returns unique dependents", () => {
    const adjacency = buildAdjacency([
      { source: "a", target: "b" },
      { source: "b", target: "c" },
      { source: "c", target: "a" },
      { source: "b", target: "a" },
    ]);

    expect(transitiveDependents("a", adjacency)).toEqual(["b", "c"]);
  });

  it("returns each dependent once through a diamond", () => {
    const adjacency = buildAdjacency([
      { source: "left", target: "root" },
      { source: "right", target: "root" },
      { source: "app", target: "left" },
      { source: "app", target: "right" },
      { source: "app", target: "left" },
    ]);

    expect(transitiveDependents("root", adjacency)).toEqual(["app", "left", "right"]);
  });

  it("finds transitive importers through reverse edges and handles cycles", () => {
    const edges = [
      { source: "left", target: "root" },
      { source: "right", target: "root" },
      { source: "app", target: "left" },
      { source: "app", target: "right" },
      { source: "root", target: "app" },
      { source: "unrelated", target: "other" },
    ];

    expect(transitiveImporters(edges, "root")).toEqual(["app", "left", "right"]);
  });

  it("finds the shortest directed path through a cycle", () => {
    const edges = [
      { source: "a", target: "b" },
      { source: "b", target: "c" },
      { source: "c", target: "a" },
      { source: "a", target: "d" },
      { source: "d", target: "c" },
    ];

    expect(shortestPath(edges, "a", "c")).toEqual(["a", "b", "c"]);
  });

  it("returns no directed path, but supports an undirected fallback", () => {
    const edges = [{ source: "a", target: "b" }];

    expect(shortestPath(edges, "b", "a")).toBeNull();
    expect(shortestPath(edges, "b", "a", true)).toEqual(["b", "a"]);
    expect(shortestPath(edges, "a", "missing", true)).toBeNull();
  });
});
