import { useRef, useEffect, useMemo, useState } from "react";
import { useForceGraph } from "../../hooks/useForceGraph";
import { getLangColor } from "../../utils/lang";
import { shortestPath, transitiveImporters } from "../../utils/graph";

export default function GraphView({
  nodes,
  edges,
  selectedNode,
  onSelectNode,
  onOpenDetail,
  onOpenAsList,
  highlightSet,
  initialSimulation,
  onSimulationChange,
  toolbarActions,
  toolbarToast,
}) {
  const canvasRef = useRef(null);
  const [hiddenLanguages, setHiddenLanguages] = useState(() => new Set());
  const [search, setSearch] = useState("");
  const [neighborhoodOnly, setNeighborhoodOnly] = useState(false);
  const [blastRadiusEnabled, setBlastRadiusEnabled] = useState(false);
  const [pathTargetState, setPathTargetState] = useState({ source: null, value: "" });
  const [pathResultState, setPathResultState] = useState(null);
  const [pathMessageState, setPathMessageState] = useState(null);
  const [colorBy, setColorBy] = useState("language");
  const pathTarget = pathTargetState.source === selectedNode?.path
    ? pathTargetState.value
    : "";
  const pathResult = pathResultState && pathResultState.source === selectedNode?.path
    ? pathResultState.path
    : null;
  const pathMessage = pathMessageState && pathMessageState.source === selectedNode?.path
    ? pathMessageState.message
    : "";
  const pathNodeSet = useMemo(
    () => pathResult ? new Set(pathResult) : null,
    [pathResult],
  );
  const pathEdgeSet = useMemo(() => {
    if (!pathResult || pathResult.length < 2) return null;
    const edgeKeys = new Set();
    for (let index = 1; index < pathResult.length; index += 1) {
      const previous = pathResult[index - 1];
      const current = pathResult[index];
      edges.forEach(({ source, target }) => {
        if (
          (source === previous && target === current)
          || (source === current && target === previous)
        ) {
          edgeKeys.add(`${source}\u0000${target}`);
        }
      });
    }
    return edgeKeys;
  }, [edges, pathResult]);
  const blastRadiusPaths = useMemo(
    () => selectedNode
      ? new Set([selectedNode.path, ...transitiveImporters(edges, selectedNode.path)])
      : null,
    [edges, selectedNode],
  );
  const activeBlastRadius = blastRadiusEnabled ? blastRadiusPaths : null;
  const langs = useMemo(
    () => [...new Set(nodes.map((node) => node.language || "Unknown"))].sort(),
    [nodes],
  );
  const matchingPaths = useMemo(
    () => nodes
      .filter((node) => node.path.toLowerCase().includes(search.trim().toLowerCase()))
      .map((node) => node.path),
    [nodes, search],
  );
  const visiblePaths = useMemo(
    () => new Set(
      nodes
        .filter((node) => !hiddenLanguages.has(node.language || "Unknown"))
        .map((node) => node.path),
    ),
    [nodes, hiddenLanguages],
  );
  const pathSuggestions = useMemo(
    () => nodes
      .filter((node) =>
        visiblePaths.has(node.path)
        && node.path.toLowerCase().includes(pathTarget.trim().toLowerCase())
      )
      .slice(0, 50),
    [nodes, pathTarget, visiblePaths],
  );
  const {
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
  } = useForceGraph(
    nodes,
    edges,
    canvasRef,
    selectedNode,
    onSelectNode,
    {
      visiblePaths,
      searchQuery: search,
      neighborhoodOnly,
      highlightSet,
      blastRadiusSet: activeBlastRadius,
      pathNodeSet,
      pathEdgeSet,
      colorBy,
    },
    initialSimulation,
  );

  const simulationGetterRef = useRef(getSimulation);
  useEffect(() => {
    simulationGetterRef.current = getSimulation;
  }, [getSimulation]);

  useEffect(
    () => () => onSimulationChange(simulationGetterRef.current()),
    [onSimulationChange],
  );

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const resize = () => {
      const { width, height } = canvas.getBoundingClientRect();
      const dpr = window.devicePixelRatio || 1;
      const pixelWidth = Math.round(width * dpr);
      const pixelHeight = Math.round(height * dpr);
      if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
      if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
      canvas.getContext("2d").setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);
    window.addEventListener("resize", resize);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", resize);
    };
  }, [draw]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return undefined;
    canvas.addEventListener("wheel", onWheel, { passive: false });
    return () => canvas.removeEventListener("wheel", onWheel);
  }, [onWheel]);

  const handleSearchKeyDown = (event) => {
    if (event.key !== "Enter") return;
    const firstMatch = matchingPaths.find((path) => visiblePaths.has(path));
    if (!firstMatch) return;
    const node = nodes.find((item) => item.path === firstMatch);
    if (node) {
      onSelectNode(node);
      centerNode(firstMatch);
    }
  };

  const handleFindPath = () => {
    const destination = pathTarget.trim();
    if (!selectedNode || !visiblePaths.has(destination)) {
      setPathResultState({ source: selectedNode?.path, path: null });
      setPathMessageState({
        source: selectedNode?.path,
        message: "Choose a visible file path from the suggestions.",
      });
      return;
    }

    const directedPath = shortestPath(edges, selectedNode.path, destination);
    const path = directedPath || shortestPath(edges, selectedNode.path, destination, true);
    setPathResultState({ source: selectedNode.path, path });
    setPathMessageState({
      source: selectedNode.path,
      message: path
        ? directedPath
          ? `Path found (${path.length - 1} steps).`
          : `Path found (${path.length - 1} steps, undirected).`
        : "No path found.",
    });
  };

  const handlePathTargetChange = (event) => {
    setPathTargetState({ source: selectedNode?.path, value: event.target.value });
    setPathResultState(null);
    setPathMessageState(null);
  };

  const toggleLanguage = (language) => {
    setHiddenLanguages((hidden) => {
      const next = new Set(hidden);
      if (next.has(language)) next.delete(language);
      else next.add(language);
      return next;
    });
  };

  const handleCanvasKeyDown = (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      onSelectNode(null);
      return;
    }

    if (event.key === "Enter") {
      if (!selectedNode) return;
      event.preventDefault();
      onOpenDetail(selectedNode);
      return;
    }

    if (!["ArrowDown", "ArrowLeft", "ArrowRight", "ArrowUp"].includes(event.key)) {
      return;
    }
    event.preventDefault();

    const forward = event.key === "ArrowDown" || event.key === "ArrowRight";
    let paths;
    if (!selectedNode) {
      paths = [...visiblePaths].sort();
    } else {
      const currentPath = selectedNode.path;
      const neighbors = new Set();
      edges.forEach(({ source, target }) => {
        if (forward && source === currentPath) neighbors.add(target);
        if (!forward && target === currentPath) neighbors.add(source);
      });

      if (!neighbors.size) {
        edges.forEach(({ source, target }) => {
          if (source === currentPath) neighbors.add(target);
          if (target === currentPath) neighbors.add(source);
        });
      }
      paths = [...neighbors]
        .filter((path) => path !== currentPath && visiblePaths.has(path))
        .sort();
    }

    const nextPath = forward ? paths[0] : paths[paths.length - 1];
    const nextNode = nodes.find((node) => node.path === nextPath);
    if (!nextNode) return;
    onSelectNode(nextNode, { openDetails: false });
    centerNode(nextNode.path);
  };

  const selectedInCount = selectedNode
    ? edges.filter((edge) => edge.target === selectedNode.path).length
    : 0;
  const selectedOutCount = selectedNode
    ? edges.filter((edge) => edge.source === selectedNode.path).length
    : 0;

  return (
    <div className="dashboard-graph-canvas" style={{ flex: 1, position: "relative", overflow: "hidden", minWidth: 0 }}>
      <div style={{ position: "absolute", zIndex: 2, top: 12, left: 12, display: "flex", flexDirection: "column", gap: 8, width: "min(360px, calc(100% - 24px))" }}>
        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          onKeyDown={handleSearchKeyDown}
          placeholder="Search files by path…"
          aria-label="Search files by path"
          style={{ width: "100%", padding: "9px 12px", border: "1px solid var(--border)", borderRadius: 8, background: "var(--surface)", color: "var(--fg)", fontFamily: "'DM Sans', sans-serif", fontSize: 13, boxShadow: "var(--shadow-md)" }}
        />
        {selectedNode && (
          <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", gap: 6 }}>
              <input
                type="search"
                list="graph-path-suggestions"
                value={pathTarget}
                onChange={handlePathTargetChange}
                onKeyDown={(event) => {
                  if (event.key === "Enter") handleFindPath();
                }}
                placeholder="Path to…"
                aria-label="Path to file"
                style={{ minWidth: 0, flex: 1, padding: "7px 10px", border: "1px solid var(--border)", borderRadius: 7, background: "var(--surface)", color: "var(--fg)", fontFamily: "'DM Sans', sans-serif", fontSize: 12, boxShadow: "var(--shadow-md)" }}
              />
              <datalist id="graph-path-suggestions">
                {pathSuggestions.map((node) => (
                  <option key={node.path} value={node.path} />
                ))}
              </datalist>
              <button
                type="button"
                onClick={handleFindPath}
                style={{ padding: "6px 9px", border: "1px solid var(--border)", borderRadius: 7, background: "var(--surface)", color: "var(--fg)", fontFamily: "'DM Sans', sans-serif", fontSize: 12, boxShadow: "var(--shadow-md)", cursor: "pointer" }}
              >
                Find path
              </button>
            </div>
            {pathMessage && (
              <span role="status" style={{ color: pathResult ? "var(--fg-dim)" : "var(--danger, #b42318)", fontFamily: "'DM Sans', sans-serif", fontSize: 12 }}>
                {pathMessage}
              </span>
            )}
          </div>
        )}
        {selectedNode && (
          <>
            <label style={{ alignSelf: "flex-start", display: "flex", alignItems: "center", gap: 7, padding: "6px 9px", border: "1px solid var(--border)", borderRadius: 7, background: "var(--surface)", color: "var(--fg-dim)", fontFamily: "'DM Sans', sans-serif", fontSize: 12 }}>
              <input
                type="checkbox"
                aria-label="Show selected file and direct neighbors only"
                checked={neighborhoodOnly}
                onChange={(event) => setNeighborhoodOnly(event.target.checked)}
              />
              Neighborhood only
            </label>
            <label style={{ alignSelf: "flex-start", display: "flex", alignItems: "center", gap: 7, padding: "6px 9px", border: "1px solid var(--border)", borderRadius: 7, background: "var(--surface)", color: "var(--fg-dim)", fontFamily: "'DM Sans', sans-serif", fontSize: 12 }}>
              <input
                type="checkbox"
                aria-label="Show blast radius"
                checked={blastRadiusEnabled}
                onChange={(event) => setBlastRadiusEnabled(event.target.checked)}
              />
              Blast radius ({Math.max(0, (blastRadiusPaths?.size || 1) - 1)})
            </label>
          </>
        )}
      </div>
      <canvas
        ref={canvasRef}
        id="dependency-graph-canvas"
        role="img"
        aria-label={`Dependency graph: ${nodes.length} files; ${edges.length} links`}
        aria-keyshortcuts="ArrowDown ArrowLeft ArrowRight ArrowUp Enter Escape"
        tabIndex={0}
        style={{ width: "100%", height: "100%", cursor: "grab", display: "block", touchAction: "none" }}
        onKeyDown={handleCanvasKeyDown}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onClick={onClick}
        onDoubleClick={onDoubleClick}
      />

      <div
        className={`graph-controls-panel${selectedNode ? " has-selection" : ""}`}
        style={{
          position: "absolute",
          zIndex: 5,
          top: 12,
          right: 12,
          display: "flex",
          flexDirection: "column",
          alignItems: "flex-end",
          gap: 6,
          maxWidth: "calc(100% - 24px)",
        }}
      >
        <div
          className="graph-controls-row"
          style={{
            display: "flex",
            flexWrap: "wrap",
            justifyContent: "flex-end",
            gap: 6,
            maxWidth: "100%",
          }}
        >
          <select
            aria-label="Color nodes by"
            value={colorBy}
            onChange={(event) => setColorBy(event.target.value)}
            style={{
              padding: "6px 8px",
              border: "1px solid var(--border)",
              borderRadius: 7,
              background: "var(--surface)",
              color: "var(--fg)",
              fontFamily: "'DM Sans', sans-serif",
              fontSize: 12,
              boxShadow: "var(--shadow-md)",
            }}
          >
            <option value="language">Language</option>
            <option value="folder">Folder</option>
          </select>
          {[
            { label: "Zoom in", text: "+", onClick: () => zoomBy(1.2) },
            { label: "Zoom out", text: "-", onClick: () => zoomBy(1 / 1.2) },
            { label: "Fit graph to view", text: "Fit", onClick: fit },
            { label: "Reset layout", text: "Reset", onClick: resetLayout },
          ].map((control) => (
            <button
              key={control.label}
              type="button"
              aria-label={control.label}
              onClick={control.onClick}
              style={{
                padding: "6px 9px",
                border: "1px solid var(--border)",
                borderRadius: 7,
                background: "var(--surface)",
                color: "var(--fg)",
                fontFamily: "'DM Sans', sans-serif",
                fontSize: 12,
                boxShadow: "var(--shadow-md)",
                cursor: "pointer",
              }}
            >
              {control.text}
            </button>
          ))}
          <button
            type="button"
            onClick={onOpenAsList}
            style={{
              padding: "6px 9px",
              border: "1px solid var(--border)",
              borderRadius: 7,
              background: "var(--surface)",
              color: "var(--fg)",
              fontFamily: "'DM Sans', sans-serif",
              fontSize: 12,
              boxShadow: "var(--shadow-md)",
              cursor: "pointer",
            }}
          >
            Open as list
          </button>
          {toolbarActions}
        </div>
        {toolbarToast}
      </div>

      <div
        aria-atomic="true"
        aria-live="polite"
        style={{
          position: "absolute",
          width: 1,
          height: 1,
          padding: 0,
          margin: -1,
          overflow: "hidden",
          clip: "rect(0, 0, 0, 0)",
          whiteSpace: "nowrap",
          border: 0,
        }}
      >
        {selectedNode
          ? `${selectedNode.path}, ${selectedInCount} incoming and ${selectedOutCount} outgoing links`
          : "No file selected"}
      </div>

      {/* Language visibility */}
      <div
        style={{
          position: "absolute",
          left: 12,
          bottom: 14,
          background: "var(--surface)",
          border: "1px solid var(--border)",
          borderRadius: 8,
          padding: "8px 12px",
          display: "flex",
          flexDirection: "column",
          gap: 6,
          boxShadow: "var(--shadow-md)",
        }}
      >
        <p
          style={{
            fontFamily: "'DM Sans', sans-serif",
            fontSize: 10,
            color: "var(--muted)",
            margin: 0,
            letterSpacing: "0.06em",
          }}
        >
          VISIBLE LANGUAGES
        </p>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "4px 8px", maxWidth: 240 }}>
          {langs.map((l) => {
            const visible = !hiddenLanguages.has(l);
            return (
            <button
              key={l}
              type="button"
              aria-pressed={visible}
              onClick={() => toggleLanguage(l)}
              style={{
                background: visible ? "var(--fg)" : "transparent",
                color: visible ? "var(--surface)" : "var(--muted)",
                border: `1px solid ${visible ? "var(--fg)" : "var(--border)"}`,
                borderRadius: 5,
                padding: "2px 7px",
                fontFamily: "'DM Sans', sans-serif",
                fontSize: 11,
                cursor: "pointer",
                display: "flex",
                alignItems: "center",
                gap: 4,
              }}
            >
              <span style={{ width: 5, height: 5, borderRadius: "50%", background: visible ? "var(--surface)" : getLangColor(l) }} />
              {l}
            </button>
            );
          })}
        </div>
      </div>

      {/* Hint */}
      <p
        className="graph-hint"
        style={{
          position: "absolute",
          right: 14,
          bottom: 14,
          fontFamily: "'DM Sans', sans-serif",
          fontSize: 11,
          color: "var(--muted)",
          background: "var(--surface)",
          opacity: 0.85,
          border: "1px solid var(--border)",
          borderRadius: 6,
          padding: "4px 8px",
          pointerEvents: "none",
          margin: 0,
        }}
      >
        scroll zoom | drag pan | double-click pin
      </p>

      {/* Selected node overlay */}
      {selectedNode && (
        <div
          className="graph-selected-node"
          style={{
            position: "absolute",
            top: 100,
            left: "50%",
            transform: "translateX(-50%)",
            background: "var(--surface)",
            border: "1px solid var(--border)",
            borderRadius: 8,
            padding: "6px 14px",
            display: "flex",
            alignItems: "center",
            gap: 8,
            boxShadow: "var(--shadow-lg)",
          }}
        >
          <span
            style={{
              width: 7,
              height: 7,
              borderRadius: "50%",
              background: getLangColor(selectedNode.language),
            }}
          />
          <span
            style={{
              fontFamily: "'DM Mono', monospace",
              fontSize: 12,
              color: "var(--fg)",
            }}
          >
            {selectedNode.path.split("/").pop()}
          </span>
          <button
            type="button"
            aria-label={`Clear selection for ${selectedNode.path}`}
            onClick={() => onSelectNode(null)}
            style={{
              background: "none",
              border: "none",
              cursor: "pointer",
              color: "var(--muted)",
              fontSize: 14,
              padding: "0 0 0 4px",
              lineHeight: 1,
            }}
          >
            ×
          </button>
        </div>
      )}
    </div>
  );
}
