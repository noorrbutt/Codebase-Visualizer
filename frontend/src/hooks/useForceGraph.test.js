import { describe, expect, it } from "vitest";

import { createInitialNodePositions } from "./useForceGraph";

describe("createInitialNodePositions", () => {
  it("places sorted paths in a deterministic two-dimensional spiral", () => {
    const paths = Array.from({ length: 100 }, (_, index) => `src/file-${index}.js`);
    const positions = createInitialNodePositions(paths, 1200, 900);
    const reversedPositions = createInitialNodePositions([...paths].reverse(), 1200, 900);
    const points = [...positions.values()];
    const meanX = points.reduce((sum, point) => sum + point.x, 0) / points.length;
    const meanY = points.reduce((sum, point) => sum + point.y, 0) / points.length;
    const varianceX = points.reduce((sum, point) => sum + (point.x - meanX) ** 2, 0);
    const varianceY = points.reduce((sum, point) => sum + (point.y - meanY) ** 2, 0);
    const covariance = points.reduce(
      (sum, point) => sum + (point.x - meanX) * (point.y - meanY),
      0,
    );

    expect([...positions]).toEqual([...reversedPositions]);
    expect(varianceX).toBeGreaterThan(1000);
    expect(varianceY).toBeGreaterThan(1000);
    expect(varianceX * varianceY - covariance ** 2).toBeGreaterThan(1_000_000);
  });
});
