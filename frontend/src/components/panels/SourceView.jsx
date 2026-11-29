import { useEffect, useState } from "react";

const MAX_SOURCE_LINES = 2000;
const SOURCE_LOAD_ERROR = "// Could not load file content.";

function ActionButton({ children, onClick, label }) {
  return (
    <button
      type="button"
      aria-label={label}
      onClick={onClick}
      style={{
        padding: "5px 8px",
        border: "1px solid var(--border)",
        borderRadius: 5,
        background: "var(--surface)",
        color: "var(--fg-dim)",
        cursor: "pointer",
        fontFamily: "'DM Sans', sans-serif",
        fontSize: 11,
        whiteSpace: "nowrap",
      }}
    >
      {children}
    </button>
  );
}

export default function SourceView({
  content,
  loading,
  path,
  repoOwner,
  repoName,
  repoCommitSha,
  repoBranch,
}) {
  const [wrapLines, setWrapLines] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [copyStatus, setCopyStatus] = useState("");

  useEffect(() => {
    if (!expanded) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === "Escape") setExpanded(false);
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [expanded]);

  const isLoadError = content === SOURCE_LOAD_ERROR;
  const sourceText = content || "";
  const visibleLines = sourceText.split(/\r?\n/, MAX_SOURCE_LINES);
  let totalLines = 1;
  for (let index = 0; index < sourceText.length; index++) {
    if (sourceText[index] === "\n") totalLines++;
  }
  const displayedContent = visibleLines.join("\n");
  const revision = repoCommitSha || repoBranch;
  const githubUrl = repoOwner && repoName && revision
    ? `https://github.com/${encodeURIComponent(repoOwner)}/${encodeURIComponent(repoName)}/blob/${revision.split("/").map(encodeURIComponent).join("/")}/${path.split("/").map(encodeURIComponent).join("/")}`
    : null;

  async function copySource() {
    try {
      await navigator.clipboard.writeText(displayedContent);
      setCopyStatus("Copied to clipboard");
    } catch {
      setCopyStatus("Could not copy source");
    }
  }

  function renderContent() {
    if (loading) {
      return (
        <div
          role="status"
          aria-live="polite"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            flex: 1,
            color: "var(--muted)",
            fontFamily: "'DM Sans', sans-serif",
            fontSize: 12,
          }}
        >
          Loading…
        </div>
      );
    }

    return (
      <div style={{ flex: 1, minHeight: 0, overflow: "auto", background: "var(--source-bg)" }}>
        {isLoadError ? (
          <pre
            role="alert"
            style={{
              margin: 0,
              padding: "12px 14px",
              color: "var(--status-error)",
              fontFamily: "'DM Mono', monospace",
              fontSize: 13,
            }}
          >
            {SOURCE_LOAD_ERROR}
          </pre>
        ) : (
          <>
            <pre
              style={{
                margin: 0,
                padding: "12px 14px",
                color: "var(--source-fg)",
                fontFamily: "'DM Mono', monospace",
                fontSize: 13,
                lineHeight: 1.55,
                whiteSpace: wrapLines ? "pre-wrap" : "pre",
              }}
            >
              <code>
                {visibleLines.map((line, index) => (
                  <span
                    key={index}
                    style={{
                      display: "grid",
                      gridTemplateColumns: "4.5em minmax(0, 1fr)",
                    }}
                  >
                    <span
                      aria-hidden="true"
                      style={{
                        paddingRight: 12,
                        color: "var(--muted)",
                        textAlign: "right",
                        userSelect: "none",
                      }}
                    >
                      {index + 1}
                    </span>
                    <span
                      style={{
                        whiteSpace: wrapLines ? "pre-wrap" : "pre",
                        overflowWrap: wrapLines ? "anywhere" : "normal",
                      }}
                    >
                      {line || " "}
                    </span>
                  </span>
                ))}
              </code>
            </pre>
            {totalLines > MAX_SOURCE_LINES && (
              <p
                role="status"
                style={{
                  margin: 0,
                  padding: "10px 14px",
                  borderTop: "1px solid var(--border)",
                  color: "var(--muted)",
                  fontFamily: "'DM Sans', sans-serif",
                  fontSize: 12,
                }}
              >
                Showing the first {MAX_SOURCE_LINES.toLocaleString()} of {totalLines.toLocaleString()} lines.
              </p>
            )}
          </>
        )}
      </div>
    );
  }

  function renderViewer(isDrawer = false) {
    return (
      <>
        <div
          style={{
            minHeight: 42,
            padding: "6px 10px",
            borderBottom: "1px solid var(--border)",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 8,
            background: "var(--surface)",
            flexWrap: "wrap",
          }}
        >
          <span
            title={path}
            style={{
              minWidth: 0,
              flex: "1 1 100px",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
              color: "var(--fg-dim)",
              fontFamily: "'DM Mono', monospace",
              fontSize: 11,
            }}
          >
            {path}
          </span>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "flex-end", gap: 6, flexWrap: "wrap" }}>
            <ActionButton label={wrapLines ? "Disable line wrapping" : "Enable line wrapping"} onClick={() => setWrapLines((value) => !value)}>
              {wrapLines ? "No wrap" : "Wrap"}
            </ActionButton>
            <ActionButton label="Copy source" onClick={copySource}>Copy</ActionButton>
            {githubUrl && (
              <a
                href={githubUrl}
                target="_blank"
                rel="noreferrer"
                style={{
                  color: "var(--status-link)",
                  fontFamily: "'DM Sans', sans-serif",
                  fontSize: 11,
                  whiteSpace: "nowrap",
                }}
              >
                Open on GitHub
              </a>
            )}
            {isDrawer ? (
              <ActionButton label="Close expanded source viewer" onClick={() => setExpanded(false)}>Close</ActionButton>
            ) : (
              <ActionButton label="Expand source viewer" onClick={() => setExpanded(true)}>Expand</ActionButton>
            )}
          </div>
        </div>
        {copyStatus && (
          <span role="status" aria-live="polite" style={{ position: "absolute", width: 1, height: 1, overflow: "hidden", clipPath: "inset(50%)" }}>
            {copyStatus}
          </span>
        )}
        {renderContent()}
      </>
    );
  }

  return (
    <div
      id="file-detail-panel-content"
      role="tabpanel"
      aria-labelledby="file-detail-tab-content"
      tabIndex={0}
      style={{
        flex: 1,
        minHeight: 0,
        display: "flex",
        flexDirection: "column",
        overflow: "hidden",
        background: "var(--source-bg)",
      }}
    >
      {renderViewer()}
      {expanded && (
        <div
          role="presentation"
          onClick={() => setExpanded(false)}
          style={{
            position: "fixed",
            zIndex: 1000,
            inset: 0,
            background: "rgba(0, 0, 0, 0.45)",
          }}
        >
          <style>{`
            .source-view-drawer { width: 60vw; }
            @media (max-width: 800px) {
              .source-view-drawer { width: 100vw; }
            }
          `}</style>
          <section
            className="source-view-drawer"
            role="dialog"
            aria-modal="true"
            aria-label={`Source viewer for ${path}`}
            onClick={(event) => event.stopPropagation()}
            style={{
              position: "absolute",
              top: 0,
              right: 0,
              height: "100dvh",
              display: "flex",
              flexDirection: "column",
              overflow: "hidden",
              background: "var(--surface)",
              boxShadow: "var(--shadow-lg)",
            }}
          >
            {renderViewer(true)}
          </section>
        </div>
      )}
    </div>
  );
}
