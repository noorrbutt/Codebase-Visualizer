import { useEffect, useMemo, useRef, useCallback } from "react";
import { LANG_COLOR } from "../utils/lang";

function nodeRadius(fanIn) {
  return Math.max(5, Math.min(14, 5 + fanIn * 1.4));
}

function positionsAreNearCollinear(nodes) {
  if (!nodes || nodes.length < 3) return false;

  const meanX = nodes.reduce((sum, node) => sum + node.x, 0) / nodes.length;
  const meanY = nodes.reduce((sum, node) => sum + node.y, 0) / nodes.length;
  let varianceX = 0;
  let varianceY = 0;
  let covariance = 0;
  nodes.forEach((node) => {
    const dx = node.x - meanX;
    const dy = node.y - meanY;
    varianceX += dx * dx;
    varianceY += dy * dy;
    covariance += dx * dy;
  });
  varianceX /= nodes.length;
  varianceY /= nodes.length;
  covariance /= nodes.length;

  const trace = varianceX + varianceY;
  const discriminant = Math.sqrt(
    (varianceX - varianceY) ** 2 + 4 * covariance ** 2,
  );
  const largestVariance = (trace + discriminant) / 2;
  const smallestVariance = (trace - discriminant) / 2;
  return largestVariance === 0 || smallestVariance / largestVariance < 0.01;
}

export function createInitialNodePositions(paths, width, height) {
  const positions = new Map();
  [...paths].sort().forEach((path, index) => {
    let jitterHash = 0x9e3779b9;
    for (let charIndex = 0; charIndex < path.length; charIndex++) {
      jitterHash = Math.imul(jitterHash ^ path.charCodeAt(charIndex), 0x85ebca6b);
    }
    jitterHash >>>= 0;
    const jitterX = ((jitterHash & 0xffff) / 0xffff - 0.5) * 4;
    const jitterY = (((jitterHash >>> 16) / 0xffff) - 0.5) * 4;
    const angle = index * 2.399963;
    const radius = 24 * Math.sqrt(index + 1);
    positions.set(path, {
      x: width / 2 + Math.cos(angle) * radius + jitterX,
      y: height / 2 + Math.sin(angle) * radius + jitterY,
    });
  });
  return positions;
}

function folderColor(path) {
  const folder = path.split("/")[0];
  let hash = 2166136261;
  for (let index = 0; index < folder.length; index++) {
    hash ^= folder.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return `hsl(${(hash >>> 0) % 360}, 65%, 55%)`;
}

export function useForceGraph(
  nodes,
  edges,
  canvasRef,
  selectedNode,
  onSelectNode,
  {
    visiblePaths,
    searchQuery,
    neighborhoodOnly,
    highlightSet,
    blastRadiusSet,
    pathNodeSet,
    pathEdgeSet,
    colorBy,
  },
  initialSimulation,
) {
  const discardRestoredSimulation = positionsAreNearCollinear(initialSimulation?.nodes);
  const simRef = useRef(
    discardRestoredSimulation ? null : initialSimulation?.nodes || null,
  );
  const simulationSignature = useMemo(
    () => JSON.stringify({
      nodes: nodes.map((node) => [node.id, node.path, node.import_count]),
      edges: edges.map((edge) => [edge.source, edge.target]),
    }),
    [edges, nodes],
  );
  const previousSimulationSignatureRef = useRef(
    discardRestoredSimulation ? null : initialSimulation?.signature || null,
  );
  const animRef = useRef(null);
  const alphaRef = useRef(0);
  const reducedMotionRef = useRef(false);
  const restartSimulationRef = useRef(null);
  const hasAutoFittedRef = useRef(false);
  const filterSignatureRef = useRef(null);
  const themeColorsRef = useRef({});
  const transformRef = useRef({ x: 0, y: 0, scale: 1 });
  const isDraggingRef = useRef(false);
  const dragStartRef = useRef(null);
  const dragNodeRef = useRef(null);
  const hoveredRef = useRef(null);
  const activePointersRef = useRef(new Map());
  const pinchRef = useRef(null);
  const hadPinchRef = useRef(false);
  const suppressClickRef = useRef(false);
  const degreeByPath = useMemo(() => {
    const fanIn = new Map();
    const fanOut = new Map();
    edges.forEach(({ source, target }) => {
      fanOut.set(source, (fanOut.get(source) || 0) + 1);
      fanIn.set(target, (fanIn.get(target) || 0) + 1);
    });
    return { fanIn, fanOut };
  }, [edges]);
  const allowedPaths = useMemo(() => {
    const allowed = new Set(visiblePaths);
    if (!neighborhoodOnly || !selectedNode) return allowed;
    allowed.clear();
    if (visiblePaths.has(selectedNode.path)) allowed.add(selectedNode.path);
    edges.forEach((edge) => {
      if (edge.source === selectedNode.path && visiblePaths.has(edge.target)) {
        allowed.add(edge.target);
      }
      if (edge.target === selectedNode.path && visiblePaths.has(edge.source)) {
        allowed.add(edge.source);
      }
    });
    pathNodeSet?.forEach((path) => {
      if (visiblePaths.has(path)) allowed.add(path);
    });
    return allowed;
  }, [edges, neighborhoodOnly, pathNodeSet, selectedNode, visiblePaths]);
  const viewRef = useRef({
    edges,
    selectedNode,
    allowedPaths,
    searchQuery,
    highlightSet,
    blastRadiusSet: null,
    pathNodeSet: null,
    pathEdgeSet: null,
    colorBy,
  });
  useEffect(() => {
    viewRef.current = {
      edges,
      selectedNode,
      allowedPaths,
      searchQuery,
      highlightSet,
      blastRadiusSet,
      pathNodeSet,
      pathEdgeSet,
      colorBy,
    };
  }, [
    edges,
    selectedNode,
    allowedPaths,
    searchQuery,
    highlightSet,
    blastRadiusSet,
    pathNodeSet,
    pathEdgeSet,
    colorBy,
  ]);

  const isNodeVisible = useCallback((path) => {
    return viewRef.current.allowedPaths.has(path);
  }, []);

  const getSimulation = useCallback(
    () => ({ nodes: simRef.current, signature: simulationSignature }),
    [simulationSignature],
  );

  const draw = useCallback(() => {
    const canvas = canvasRef.current;
    if (!canvas || !simRef.current) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const { x, y, scale } = transformRef.current;
    const w = canvas.clientWidth;
    const h = canvas.clientHeight;
    const themeColor = (name) => themeColorsRef.current[name];
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(scale, scale);

    const nodeMap = {};
    simRef.current.forEach((n) => { nodeMap[n.path] = n; });

    const view = viewRef.current;
    const highlightedNodeIds = new Set();
    const selectedNeighborPaths = new Set();
    if (view.selectedNode) {
      highlightedNodeIds.add(view.selectedNode.path);
      view.edges.forEach((e) => {
        if (e.source === view.selectedNode.path) {
          highlightedNodeIds.add(e.target);
          selectedNeighborPaths.add(e.target);
        }
        if (e.target === view.selectedNode.path) {
          highlightedNodeIds.add(e.source);
          selectedNeighborPaths.add(e.source);
        }
      });
    }
    view.highlightSet?.forEach((path) => highlightedNodeIds.add(path));
    const isVisible = (path) => view.allowedPaths.has(path);
    const query = view.searchQuery.trim().toLowerCase();
    const degree = (path) =>
      (degreeByPath.fanIn.get(path) || 0) + (degreeByPath.fanOut.get(path) || 0);
    const topDegreePaths = new Set(
      [...simRef.current]
        .filter((node) => isVisible(node.path))
        .sort((a, b) => degree(b.path) - degree(a.path) || a.path.localeCompare(b.path))
        .slice(0, 15)
        .map((node) => node.path),
    );

    // Draw edges
    view.edges.forEach((e) => {
      if (!isVisible(e.source) || !isVisible(e.target)) return;
      const s = nodeMap[e.source];
      const t = nodeMap[e.target];
      if (!s || !t) return;
      const isHighlighted =
        view.pathEdgeSet?.has(`${e.source}\u0000${e.target}`)
          ? true
          : view.blastRadiusSet
          ? view.blastRadiusSet.has(e.source) && view.blastRadiusSet.has(e.target)
          : view.selectedNode
            && (e.source === view.selectedNode.path || e.target === view.selectedNode.path);
      const dx = t.x - s.x;
      const dy = t.y - s.y;
      const distance = Math.hypot(dx, dy) || 1;
      const directionX = dx / distance;
      const directionY = dy / distance;
      const targetRadius = Math.min(
        nodeRadius(degreeByPath.fanIn.get(e.target) || 0) / scale,
        distance * 0.45,
      );
      const tipX = t.x - directionX * targetRadius;
      const tipY = t.y - directionY * targetRadius;
      const arrowSize = scale > 0.5 ? Math.min(7 / scale, distance * 0.3) : 0;
      ctx.beginPath();
      ctx.moveTo(s.x, s.y);
      ctx.lineTo(tipX - directionX * arrowSize, tipY - directionY * arrowSize);
      const isSearchMatch =
        !query || e.source.toLowerCase().includes(query) || e.target.toLowerCase().includes(query);
      ctx.strokeStyle = isHighlighted
        ? themeColor("--canvas-edge-highlight")
        : isSearchMatch ? themeColor("--canvas-edge") : themeColor("--canvas-edge-muted");
      ctx.lineWidth = isHighlighted ? 1.5 / scale : 0.8 / scale;
      ctx.stroke();
      if (arrowSize) {
        const halfWidth = arrowSize * 0.55;
        const baseX = tipX - directionX * arrowSize;
        const baseY = tipY - directionY * arrowSize;
        ctx.beginPath();
        ctx.moveTo(tipX, tipY);
        ctx.lineTo(baseX - directionY * halfWidth, baseY + directionX * halfWidth);
        ctx.lineTo(baseX + directionY * halfWidth, baseY - directionX * halfWidth);
        ctx.closePath();
        ctx.fillStyle = ctx.strokeStyle;
        ctx.fill();
      }
    });

    // Draw nodes
    simRef.current.forEach((n) => {
      if (!isVisible(n.path)) return;
      const isSelected = view.selectedNode?.path === n.path;
      const isHovered = hoveredRef.current === n.path;
      const isInBlastRadius = view.blastRadiusSet?.has(n.path);
      const isInPath = view.pathNodeSet?.has(n.path);
      const isConnected = view.blastRadiusSet
        ? isInBlastRadius || isInPath
        : highlightedNodeIds.has(n.path);
      const isSearchMatch = !query || n.path.toLowerCase().includes(query);
      const isDimmed = view.blastRadiusSet
        ? !(isInBlastRadius || isInPath) || !isSearchMatch
        : (view.selectedNode && !isSelected && !isConnected && !isInPath) || !isSearchMatch;
      const r = nodeRadius(degreeByPath.fanIn.get(n.path) || 0);

      ctx.beginPath();
      ctx.arc(n.x, n.y, r / scale, 0, Math.PI * 2);
      const languageVariable = LANG_COLOR[n.language?.toLowerCase()] || LANG_COLOR.default;
      const nodeColor = view.colorBy === "folder"
        ? folderColor(n.path)
        : themeColor(languageVariable);
      ctx.fillStyle = nodeColor;
      ctx.globalAlpha = isDimmed ? 0.12 : isSelected ? 1 : isHovered ? 0.95 : 0.72;
      ctx.fill();
      ctx.globalAlpha = 1;

      if (isSelected || isHovered) {
        ctx.beginPath();
        ctx.arc(n.x, n.y, (r + 4) / scale, 0, Math.PI * 2);
        ctx.strokeStyle = nodeColor;
        ctx.lineWidth = 2 / scale;
        ctx.globalAlpha = isSelected ? 1 : 0.5;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

    });

    const labelCandidates = simRef.current
      .filter((node) => {
        if (!isVisible(node.path)) return false;
        if (scale > 1.5) return true;
        return (
          view.selectedNode?.path === node.path
          || hoveredRef.current === node.path
          || selectedNeighborPaths.has(node.path)
          || topDegreePaths.has(node.path)
        );
      })
      .sort((a, b) => {
        const priority = (node) => {
          if (view.selectedNode?.path === node.path) return 0;
          if (hoveredRef.current === node.path) return 1;
          if (selectedNeighborPaths.has(node.path)) return 2;
          return 3;
        };
        return priority(a) - priority(b) || degree(b.path) - degree(a.path)
          || a.path.localeCompare(b.path);
      });
    const labelBoxes = [];
    labelCandidates.forEach((node) => {
      const isSelected = view.selectedNode?.path === node.path;
      const isConnected = selectedNeighborPaths.has(node.path);
      const isSearchMatch = !query || node.path.toLowerCase().includes(query);
      if (!isSearchMatch && !isSelected && hoveredRef.current !== node.path) return;

      const radius = nodeRadius(degreeByPath.fanIn.get(node.path) || 0);
      const label = node.path.split("/").pop();
      const fontSize = 11 / scale;
      const labelX = node.x + (radius + 4) / scale;
      const labelY = node.y + 4 / scale;
      ctx.font = `${isSelected ? "500 " : ""}${fontSize}px 'DM Mono', monospace`;
      const labelWidth = ctx.measureText(label).width;
      const padding = 2 / scale;
      const labelBox = {
        left: labelX - padding,
        right: labelX + labelWidth + padding,
        top: labelY - fontSize - padding,
        bottom: labelY + fontSize * 0.25 + padding,
      };
      if (labelBoxes.some((box) =>
        labelBox.left < box.right
        && labelBox.right > box.left
        && labelBox.top < box.bottom
        && labelBox.bottom > box.top
      )) return;

      labelBoxes.push(labelBox);
      ctx.strokeStyle = themeColor("--surface");
      ctx.lineWidth = 3 / scale;
      ctx.lineJoin = "round";
      ctx.strokeText(label, labelX, labelY);
      ctx.fillStyle = isSelected
        ? themeColor("--fg")
        : isConnected ? themeColor("--fg-dim") : themeColor("--subtle");
      ctx.fillText(label, labelX, labelY);
    });

    ctx.restore();

    const hoveredNode = simRef.current.find((node) => node.path === hoveredRef.current);
    if (hoveredNode && isVisible(hoveredNode.path)) {
      const path = hoveredNode.path;
      const maxWidth = Math.max(1, w - 16);
      ctx.save();
      ctx.font = "12px 'DM Mono', monospace";
      const textWidth = Math.max(1, maxWidth - 20);
      const pathLines = [];
      let line = "";
      for (const character of path) {
        if (line && ctx.measureText(line + character).width > textWidth) {
          pathLines.push(line);
          line = character;
        } else {
          line += character;
        }
      }
      if (line) pathLines.push(line);

      const tooltipWidth = Math.min(
        maxWidth,
        Math.max(180, ...pathLines.map((pathLine) => ctx.measureText(pathLine).width + 20)),
      );
      const tooltipHeight = 41 + pathLines.length * 15;
      const screenX = x + hoveredNode.x * scale;
      const screenY = y + hoveredNode.y * scale;
      const tooltipX = Math.max(8, Math.min(screenX + 12, w - tooltipWidth - 8));
      const preferredY = screenY + 12 + tooltipHeight <= h - 8
        ? screenY + 12
        : screenY - tooltipHeight - 12;
      const tooltipY = Math.max(8, Math.min(preferredY, h - tooltipHeight - 8));

      ctx.fillStyle = themeColor("--surface");
      ctx.fillRect(tooltipX, tooltipY, tooltipWidth, tooltipHeight);
      ctx.strokeStyle = themeColor("--border");
      ctx.lineWidth = 1;
      ctx.strokeRect(tooltipX, tooltipY, tooltipWidth, tooltipHeight);
      ctx.fillStyle = themeColor("--fg");
      ctx.font = "12px 'DM Mono', monospace";
      pathLines.forEach((pathLine, index) => {
        ctx.fillText(pathLine, tooltipX + 10, tooltipY + 16 + index * 15);
      });
      ctx.fillStyle = themeColor("--fg-dim");
      ctx.font = "11px 'DM Sans', sans-serif";
      const statsY = tooltipY + 23 + pathLines.length * 15;
      ctx.fillText(
        `Fan-in: ${degreeByPath.fanIn.get(path) || 0}  Fan-out: ${degreeByPath.fanOut.get(path) || 0}`,
        tooltipX + 10,
        statsY,
      );
      ctx.restore();
    }
  }, [canvasRef, degreeByPath]);

  const fit = useCallback(() => {
    const canvas = canvasRef.current;
    const visibleNodes = simRef.current?.filter((node) => isNodeVisible(node.path)) || [];
    if (!canvas || !visibleNodes.length) return false;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return false;

    const bounds = visibleNodes.reduce((result, node) => ({
      minX: Math.min(result.minX, node.x),
      maxX: Math.max(result.maxX, node.x),
      minY: Math.min(result.minY, node.y),
      maxY: Math.max(result.maxY, node.y),
    }), {
      minX: Infinity,
      maxX: -Infinity,
      minY: Infinity,
      maxY: -Infinity,
    });
    const padding = 40;
    const scale = Math.max(
      0.1,
      Math.min(
        4,
        Math.max(width - padding * 2, 1) / Math.max(bounds.maxX - bounds.minX, 1),
        Math.max(height - padding * 2, 1) / Math.max(bounds.maxY - bounds.minY, 1),
      ),
    );
    transformRef.current = {
      x: width / 2 - ((bounds.minX + bounds.maxX) / 2) * scale,
      y: height / 2 - ((bounds.minY + bounds.maxY) / 2) * scale,
      scale,
    };
    hasAutoFittedRef.current = true;
    draw();
    return true;
  }, [canvasRef, draw, isNodeVisible]);

  const zoomBy = useCallback((factor) => {
    const canvas = canvasRef.current;
    if (!canvas || !Number.isFinite(factor) || factor <= 0) return;
    const { x, y, scale } = transformRef.current;
    const newScale = Math.max(0.1, Math.min(4, scale * factor));
    const centerX = canvas.clientWidth / 2;
    const centerY = canvas.clientHeight / 2;
    transformRef.current = {
      x: centerX - (centerX - x) * (newScale / scale),
      y: centerY - (centerY - y) * (newScale / scale),
      scale: newScale,
    };
    draw();
  }, [canvasRef, draw]);

  const resetLayout = useCallback(() => {
    simRef.current?.forEach((node) => {
      node.fixed = false;
      node.vx = 0;
      node.vy = 0;
    });
    draw();
    restartSimulationRef.current?.();
  }, [draw]);

  useEffect(() => {
    const motionPreference = window.matchMedia?.("(prefers-reduced-motion: reduce)");
    if (!motionPreference) return undefined;

    const updateMotionPreference = () => {
      reducedMotionRef.current = motionPreference.matches;
      if (motionPreference.matches) {
        if (animRef.current !== null) cancelAnimationFrame(animRef.current);
        animRef.current = null;
        alphaRef.current = 0;
        draw();
        if (!hasAutoFittedRef.current) fit();
      } else {
        restartSimulationRef.current?.();
      }
    };

    updateMotionPreference();
    motionPreference.addEventListener("change", updateMotionPreference);
    return () => motionPreference.removeEventListener("change", updateMotionPreference);
  }, [draw, fit]);

  useEffect(() => {
    const refreshThemeColors = () => {
      const styles = getComputedStyle(document.documentElement);
      const variables = new Set([
        "--canvas-edge-highlight",
        "--canvas-edge",
        "--canvas-edge-muted",
        "--fg",
        "--fg-dim",
        "--subtle",
        "--surface",
        "--border",
        ...Object.values(LANG_COLOR),
      ]);
      themeColorsRef.current = Object.fromEntries(
        [...variables].map((name) => [name, styles.getPropertyValue(name).trim()]),
      );
      draw();
    };

    refreshThemeColors();
    const colorScheme = window.matchMedia("(prefers-color-scheme: dark)");
    colorScheme.addEventListener("change", refreshThemeColors);
    return () => colorScheme.removeEventListener("change", refreshThemeColors);
  }, [draw]);

  useEffect(() => {
    if (!nodes.length) {
      if (animRef.current !== null) cancelAnimationFrame(animRef.current);
      animRef.current = null;
      simRef.current = [];
      previousSimulationSignatureRef.current = simulationSignature;
      return;
    }
    const sameSimulation = previousSimulationSignatureRef.current === simulationSignature;
    previousSimulationSignatureRef.current = simulationSignature;
    if (!sameSimulation) hasAutoFittedRef.current = false;
    const W = 1200;
    const H = 900;
    const existingNodes = new Map((simRef.current || []).map((node) => [node.path, node]));
    const initialPositions = createInitialNodePositions(
      nodes.map((node) => node.path),
      W,
      H,
    );
    const sim = nodes.map((node) => {
      const existing = existingNodes.get(node.path);
      if (existing) return Object.assign(existing, node);

      const position = initialPositions.get(node.path);
      return {
        ...node,
        x: position.x,
        y: position.y,
        vx: 0,
        vy: 0,
      };
    });
    simRef.current = sim;
    const nodeMap = {};
    sim.forEach((n) => { nodeMap[n.path] = n; });
    const directoryByPath = new Map(
      sim.map((node) => [node.path, node.path.includes("/") ? node.path.split("/")[0] : "(root)"]),
    );

    const cancelFrame = () => {
      if (animRef.current !== null) {
        cancelAnimationFrame(animRef.current);
        animRef.current = null;
      }
    };
    const step = () => {
      const alpha = alphaRef.current;
      if (alpha < 0.005) {
        animRef.current = null;
        if (!hasAutoFittedRef.current) fit();
        return;
      }
      const cx = W / 2;
      const cy = H / 2;

      sim.forEach((a) => {
        a.vx += (cx - a.x) * 0.0008 * alpha;
        a.vy += (cy - a.y) * 0.0008 * alpha;
        sim.forEach((b) => {
          if (a.id === b.id) return;
          const dx = a.x - b.x;
          const dy = a.y - b.y;
          const distance = Math.sqrt(dx * dx + dy * dy);
          const d = distance || 1;
          const rep = 700 / (d * d);
          a.vx += dx * rep * alpha;
          a.vy += dy * rep * alpha;
          const minDistance = nodeRadius(degreeByPath.fanIn.get(a.path) || 0)
            + nodeRadius(degreeByPath.fanIn.get(b.path) || 0)
            + 6;
          if (distance < minDistance) {
            const directionX = distance ? dx / distance : (a.path < b.path ? 1 : -1);
            const directionY = distance ? dy / distance : 0;
            const push = (minDistance - distance) * 0.05 * alpha;
            a.vx += directionX * push;
            a.vy += directionY * push;
          }
        });
      });

      edges.forEach((e) => {
        const s = nodeMap[e.source];
        const t = nodeMap[e.target];
        if (!s || !t) return;
        const dx = t.x - s.x;
        const dy = t.y - s.y;
        const d = Math.sqrt(dx * dx + dy * dy) || 1;
        const f = (d - 80) * 0.025 * alpha;
        s.vx += (dx / d) * f;
        s.vy += (dy / d) * f;
        t.vx -= (dx / d) * f;
        t.vy -= (dy / d) * f;
      });

      const directoryCenters = new Map();
      sim.forEach((node) => {
        const directory = directoryByPath.get(node.path);
        const center = directoryCenters.get(directory) || { x: 0, y: 0, count: 0 };
        center.x += node.x;
        center.y += node.y;
        center.count += 1;
        directoryCenters.set(directory, center);
      });
      directoryCenters.forEach((center) => {
        center.x /= center.count;
        center.y /= center.count;
      });
      sim.forEach((node) => {
        const center = directoryCenters.get(directoryByPath.get(node.path));
        node.vx += (center.x - node.x) * 0.0015 * alpha;
        node.vy += (center.y - node.y) * 0.0015 * alpha;
      });

      sim.forEach((n) => {
        if (n.fixed) return;
        n.vx *= 0.72;
        n.vy *= 0.72;
        n.x += n.vx;
        n.y += n.vy;
      });

      draw();
      alphaRef.current *= 0.994;
      if (alphaRef.current >= 0.005) {
        animRef.current = requestAnimationFrame(step);
      } else {
        animRef.current = null;
      }
    };

    const restart = () => {
      cancelFrame();
      if (reducedMotionRef.current) {
        alphaRef.current = 0;
        draw();
        if (!hasAutoFittedRef.current) fit();
        return;
      }
      alphaRef.current = 0.3;
      animRef.current = requestAnimationFrame(step);
    };
    restartSimulationRef.current = restart;
    if (sameSimulation) {
      draw();
      if (!hasAutoFittedRef.current) fit();
    } else {
      restart();
    }
    return () => {
      cancelFrame();
      restartSimulationRef.current = null;
    };
  }, [nodes, edges, draw, fit, simulationSignature, degreeByPath.fanIn]);

  useEffect(() => {
    draw();
    const signature = JSON.stringify([
      searchQuery,
      neighborhoodOnly,
      [...allowedPaths].sort(),
    ]);
    if (filterSignatureRef.current !== null && filterSignatureRef.current !== signature) {
      restartSimulationRef.current?.();
    }
    filterSignatureRef.current = signature;
  }, [allowedPaths, colorBy, draw, highlightSet, neighborhoodOnly, searchQuery, selectedNode]);

  useEffect(() => () => {
    if (animRef.current !== null) cancelAnimationFrame(animRef.current);
  }, []);

  const getNode = useCallback((ex, ey) => {
    const canvas = canvasRef.current;
    if (!canvas || !simRef.current) return null;
    const rect = canvas.getBoundingClientRect();
    const { x, y, scale } = transformRef.current;
    const wx = (ex - rect.left - x) / scale;
    const wy = (ey - rect.top - y) / scale;
    return (
      simRef.current.find((n) => {
        if (!isNodeVisible(n.path)) return false;
      const radius = nodeRadius(degreeByPath.fanIn.get(n.path) || 0);
      return Math.hypot(n.x - wx, n.y - wy) <= radius / scale + 4;
      }) || null
    );
  }, [canvasRef, degreeByPath, isNodeVisible]);

  const onPointerDown = useCallback((e) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    suppressClickRef.current = false;
    if (activePointersRef.current.size === 0) hadPinchRef.current = false;
    canvas.setPointerCapture(e.pointerId);
    activePointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });

    if (activePointersRef.current.size >= 2) {
      hadPinchRef.current = true;
      dragNodeRef.current = null;
      isDraggingRef.current = false;
      const points = [...activePointersRef.current.values()];
      const midpoint = {
        x: ((points[0].x + points[1].x) / 2) - canvas.getBoundingClientRect().left,
        y: ((points[0].y + points[1].y) / 2) - canvas.getBoundingClientRect().top,
      };
      const distance = Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y);
      const transform = transformRef.current;
      pinchRef.current = {
        distance,
        scale: transform.scale,
        worldX: (midpoint.x - transform.x) / transform.scale,
        worldY: (midpoint.y - transform.y) / transform.scale,
      };
      suppressClickRef.current = true;
      return;
    }

    const node = getNode(e.clientX, e.clientY);
    if (node) {
      dragNodeRef.current = node;
    } else {
      isDraggingRef.current = true;
      dragStartRef.current = {
        x: e.clientX - transformRef.current.x,
        y: e.clientY - transformRef.current.y,
      };
    }
  }, [canvasRef, getNode]);

  const onPointerMove = useCallback((e) => {
    const canvas = canvasRef.current;
    if (activePointersRef.current.has(e.pointerId)) {
      activePointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }
    if (activePointersRef.current.size >= 2 && pinchRef.current && canvas) {
      const points = [...activePointersRef.current.values()];
      const rect = canvas.getBoundingClientRect();
      const midpoint = {
        x: (points[0].x + points[1].x) / 2 - rect.left,
        y: (points[0].y + points[1].y) / 2 - rect.top,
      };
      const distance = Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y);
      const pinch = pinchRef.current;
      const scale = Math.max(0.1, Math.min(4, pinch.scale * distance / (pinch.distance || 1)));
      transformRef.current = {
        x: midpoint.x - pinch.worldX * scale,
        y: midpoint.y - pinch.worldY * scale,
        scale,
      };
      suppressClickRef.current = true;
      draw();
      return;
    }
    if (dragNodeRef.current) {
      const rect = canvas?.getBoundingClientRect();
      if (!rect) return;
      const { x, y, scale } = transformRef.current;
      dragNodeRef.current.fixed = true;
      dragNodeRef.current.x = (e.clientX - rect.left - x) / scale;
      dragNodeRef.current.y = (e.clientY - rect.top - y) / scale;
      draw();
    } else if (isDraggingRef.current) {
      if (activePointersRef.current.has(e.pointerId)) suppressClickRef.current = true;
      transformRef.current.x = e.clientX - dragStartRef.current.x;
      transformRef.current.y = e.clientY - dragStartRef.current.y;
      draw();
    } else {
      const node = getNode(e.clientX, e.clientY);
      if (canvas) canvas.style.cursor = node ? "pointer" : "grab";
      const prev = hoveredRef.current;
      hoveredRef.current = node?.path || null;
      if (prev !== hoveredRef.current) draw();
    }
  }, [canvasRef, draw, getNode]);

  const onPointerUp = useCallback((e) => {
    activePointersRef.current.delete(e.pointerId);
    if (hadPinchRef.current) suppressClickRef.current = true;
    const releasedNode = Boolean(dragNodeRef.current);
    if (dragNodeRef.current) {
      dragNodeRef.current = null;
    }
    isDraggingRef.current = false;
    dragStartRef.current = null;
    if (activePointersRef.current.size < 2) pinchRef.current = null;
    if (activePointersRef.current.size === 1) {
      const remaining = [...activePointersRef.current.values()][0];
      isDraggingRef.current = true;
      dragStartRef.current = {
        x: remaining.x - transformRef.current.x,
        y: remaining.y - transformRef.current.y,
      };
    }
    if (activePointersRef.current.size === 0) hadPinchRef.current = false;
    if (releasedNode) restartSimulationRef.current?.();
  }, []);

  const onWheel = useCallback((e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.1 : 0.9;
    const canvas = canvasRef.current;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const { x, y, scale } = transformRef.current;
    const newScale = Math.max(0.1, Math.min(4, scale * factor));
    transformRef.current = {
      x: mx - (mx - x) * (newScale / scale),
      y: my - (my - y) * (newScale / scale),
      scale: newScale,
    };
    draw();
  }, [canvasRef, draw]);

  const onClick = useCallback((e) => {
    if (suppressClickRef.current) {
      suppressClickRef.current = false;
      return;
    }
    const node = getNode(e.clientX, e.clientY);
    onSelectNode(node);
  }, [getNode, onSelectNode]);

  const onDoubleClick = useCallback((e) => {
    const node = getNode(e.clientX, e.clientY);
    if (!node) return;
    node.fixed = !node.fixed;
    draw();
    restartSimulationRef.current?.();
  }, [draw, getNode]);

  const centerNode = useCallback((path) => {
    const node = simRef.current?.find((item) => item.path === path);
    const canvas = canvasRef.current;
    if (!node || !canvas) return;

    const scale = Math.max(0.65, Math.min(1.5, transformRef.current.scale));
    transformRef.current = {
      x: canvas.clientWidth / 2 - node.x * scale,
      y: canvas.clientHeight / 2 - node.y * scale,
      scale,
    };
    draw();
  }, [canvasRef, draw]);

  return {
    onPointerDown,
    onPointerMove,
    onPointerUp,
    onWheel,
    onClick,
    onDoubleClick,
    centerNode,
    fit,
    zoomBy,
    resetLayout,
    draw,
    getSimulation,
  };
}
