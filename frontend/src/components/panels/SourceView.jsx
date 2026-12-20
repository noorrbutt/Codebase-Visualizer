import { useEffect, useState } from "react";

const MAX_SOURCE_LINES = 2000;
const SOURCE_LOAD_ERROR = "// Could not load file content.";
const LANGUAGE_BY_EXTENSION = {
  bash: "bash",
  c: "c",
  cc: "cpp",
  cjs: "javascript",
  cpp: "cpp",
  cs: "csharp",
  css: "css",
  go: "go",
  h: "c",
  hpp: "cpp",
  html: "xml",
  java: "java",
  js: "javascript",
  json: "json",
  jsx: "javascript",
  kt: "kotlin",
  kts: "kotlin",
  md: "markdown",
  mjs: "javascript",
  mts: "typescript",
  py: "python",
  rb: "ruby",
  rs: "rust",
  sh: "bash",
  sql: "sql",
  svg: "xml",
  ts: "typescript",
  tsx: "typescript",
  txt: null,
  xml: "xml",
  yaml: "yaml",
  yml: "yaml",
};
const LANGUAGE_LOADERS = {
  bash: () => import("highlight.js/lib/languages/bash"),
  c: () => import("highlight.js/lib/languages/c"),
  cpp: () => import("highlight.js/lib/languages/cpp"),
  csharp: () => import("highlight.js/lib/languages/csharp"),
  css: () => import("highlight.js/lib/languages/css"),
  go: () => import("highlight.js/lib/languages/go"),
  java: () => import("highlight.js/lib/languages/java"),
  javascript: () => import("highlight.js/lib/languages/javascript"),
  json: () => import("highlight.js/lib/languages/json"),
  kotlin: () => import("highlight.js/lib/languages/kotlin"),
  markdown: () => import("highlight.js/lib/languages/markdown"),
  python: () => import("highlight.js/lib/languages/python"),
  ruby: () => import("highlight.js/lib/languages/ruby"),
  rust: () => import("highlight.js/lib/languages/rust"),
  sql: () => import("highlight.js/lib/languages/sql"),
  typescript: () => import("highlight.js/lib/languages/typescript"),
  xml: () => import("highlight.js/lib/languages/xml"),
  yaml: () => import("highlight.js/lib/languages/yaml"),
};

function splitHighlightedLines(markup) {
  const lines = [];
  const openTags = [];
  let line = "";

  for (let index = 0; index < markup.length;) {
    if (markup[index] === "\n") {
      line += openTags.slice().reverse().map(() => "</span>").join("");
      lines.push(line);
      line = openTags.join("");
      index += 1;
      continue;
    }

    if (markup[index] === "<") {
      const end = markup.indexOf(">", index);
      if (end !== -1) {
        const tag = markup.slice(index, end + 1);
        line += tag;
        if (tag.startsWith("</span")) openTags.pop();
        else if (tag.startsWith("<span")) openTags.push(tag);
        index = end + 1;
        continue;
      }
    }

    line += markup[index];
    index += 1;
  }

  line += openTags.slice().reverse().map(() => "</span>").join("");
  lines.push(line);
  return lines;
}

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
  const [highlightedCode, setHighlightedCode] = useState(null);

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
  const extension = path.split(".").pop()?.toLowerCase();
  const language = LANGUAGE_BY_EXTENSION[extension];
  const highlightedLines = highlightedCode?.path === path
    && highlightedCode.source === displayedContent
    && highlightedCode.language === language
    ? highlightedCode.lines
    : null;
  const revision = repoCommitSha || repoBranch;
  const githubUrl = repoOwner && repoName && revision
    ? `https://github.com/${encodeURIComponent(repoOwner)}/${encodeURIComponent(repoName)}/blob/${revision.split("/").map(encodeURIComponent).join("/")}/${path.split("/").map(encodeURIComponent).join("/")}`
    : null;

  useEffect(() => {
    const loadLanguage = LANGUAGE_LOADERS[language];
    if (loading || isLoadError || !displayedContent || !loadLanguage) return undefined;

    let cancelled = false;
    (async () => {
      try {
        const [coreModule, languageModule] = await Promise.all([
          import("highlight.js/lib/core"),
          loadLanguage(),
        ]);
        const highlighter = coreModule.default;
        if (!highlighter.getLanguage(language)) {
          highlighter.registerLanguage(language, languageModule.default);
        }
        const markup = highlighter.highlight(
          displayedContent,
          { language, ignoreIllegals: true },
        ).value;
        const lines = splitHighlightedLines(markup).map((line) => line || " ");
        if (!cancelled) {
          setHighlightedCode({ path, source: displayedContent, language, lines });
        }
      } catch {
        if (!cancelled) {
          setHighlightedCode({ path, source: displayedContent, language, lines: null });
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [displayedContent, isLoadError, language, loading, path]);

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
              <code className="source-highlight">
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
                    {highlightedLines ? (
                      <span
                        style={{
                          whiteSpace: wrapLines ? "pre-wrap" : "pre",
                          overflowWrap: wrapLines ? "anywhere" : "normal",
                        }}
                        dangerouslySetInnerHTML={{ __html: highlightedLines[index] }}
                      />
                    ) : (
                      <span
                        style={{
                          whiteSpace: wrapLines ? "pre-wrap" : "pre",
                          overflowWrap: wrapLines ? "anywhere" : "normal",
                        }}
                      >
                        {line || " "}
                      </span>
                    )}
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
      <style>{`
        .source-highlight .hljs-comment,
        .source-highlight .hljs-quote,
        .source-highlight .hljs-doctag { color: #6a737d; }
        .source-highlight .hljs-keyword,
        .source-highlight .hljs-selector-tag,
        .source-highlight .hljs-literal { color: #d73a49; }
        .source-highlight .hljs-title,
        .source-highlight .hljs-title.function_,
        .source-highlight .hljs-section { color: #6f42c1; }
        .source-highlight .hljs-string,
        .source-highlight .hljs-regexp,
        .source-highlight .hljs-template-tag { color: #032f62; }
        .source-highlight .hljs-number,
        .source-highlight .hljs-attr,
        .source-highlight .hljs-attribute,
        .source-highlight .hljs-variable,
        .source-highlight .hljs-symbol { color: #005cc5; }
        .source-highlight .hljs-built_in,
        .source-highlight .hljs-type,
        .source-highlight .hljs-class .hljs-title { color: #e36209; }
        @media (prefers-color-scheme: dark) {
          .source-highlight .hljs-comment,
          .source-highlight .hljs-quote,
          .source-highlight .hljs-doctag { color: #8b949e; }
          .source-highlight .hljs-keyword,
          .source-highlight .hljs-selector-tag,
          .source-highlight .hljs-literal { color: #ff7b72; }
          .source-highlight .hljs-title,
          .source-highlight .hljs-title.function_,
          .source-highlight .hljs-section { color: #d2a8ff; }
          .source-highlight .hljs-string,
          .source-highlight .hljs-regexp,
          .source-highlight .hljs-template-tag { color: #a5d6ff; }
          .source-highlight .hljs-number,
          .source-highlight .hljs-attr,
          .source-highlight .hljs-attribute,
          .source-highlight .hljs-variable,
          .source-highlight .hljs-symbol { color: #79c0ff; }
          .source-highlight .hljs-built_in,
          .source-highlight .hljs-type,
          .source-highlight .hljs-class .hljs-title { color: #ffa657; }
        }
      `}</style>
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
