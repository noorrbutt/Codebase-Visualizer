import { describe, expect, it } from "vitest";
import {
  errorMessage,
  getTopDirectoriesByFileCount,
  normalizeRepoInput,
} from "./repoInput";

describe("getTopDirectoriesByFileCount", () => {
  it("ranks directories by descendant file count and returns at most five", () => {
    const nodes = [
      "src/index.js",
      "src/components/Button.jsx",
      "src/components/Card.jsx",
      "src/utils/a.js",
      "src/utils/nested/x.js",
      "public/logo.svg",
      "docs/readme.md",
    ].map((path) => ({ path }));

    expect(getTopDirectoriesByFileCount(nodes)).toEqual([
      { path: "src", count: 5 },
      { path: "src/components", count: 2 },
      { path: "src/utils", count: 2 },
      { path: "docs", count: 1 },
      { path: "public", count: 1 },
    ]);
  });

  it("ignores duplicate and invalid file paths", () => {
    expect(getTopDirectoriesByFileCount([
      { path: "src/app.js" },
      { path: "src/app.js" },
      { path: "" },
      {},
    ])).toEqual([{ path: "src", count: 1 }]);
  });
});

describe("normalizeRepoInput", () => {
  it.each([
    ["owner/repo", "https://github.com/owner/repo"],
    ["https://github.com/owner/repo", "https://github.com/owner/repo"],
    ["http://github.com/owner/repo", "https://github.com/owner/repo"],
    ["www.github.com/owner/repo", "https://github.com/owner/repo"],
    ["https://www.github.com/owner/repo", "https://github.com/owner/repo"],
    ["github.com/owner/repo", "https://github.com/owner/repo"],
    ["https://github.com/owner/repo/tree/main", "https://github.com/owner/repo/tree/main"],
    ["owner/repo/tree/main/src", "https://github.com/owner/repo/tree/main/src"],
    ["owner/repo.git", "https://github.com/owner/repo"],
    ["https://github.com/owner/repo.git/tree/main", "https://github.com/owner/repo/tree/main"],
    [
      "https://github.com/owner/repo/tree/release%2F1.0/src%20files",
      "https://github.com/owner/repo/tree/release%2F1.0/src%20files",
    ],
  ])("normalizes %s", (input, url) => {
    expect(normalizeRepoInput(input)).toEqual({ url });
  });

  it.each([
    ["", "Paste a GitHub repository URL or owner/repo to get started."],
    ["https://example.com/owner/repo", "Repository must be hosted on github.com."],
    ["https://github.com/owner", "Enter a GitHub repository as owner/repo."],
    ["https://github.com/owner/repo/tree", "Tree URL must include a ref."],
    ["owner/.repo", "Enter a valid GitHub repository as owner/repo."],
  ])("rejects %s", (input, error) => {
    expect(normalizeRepoInput(input)).toEqual({ error });
  });
});

describe("errorMessage", () => {
  it("returns a string detail directly", () => {
    expect(errorMessage({ detail: "Repository not found" })).toBe("Repository not found");
  });

  it("joins validation error messages from an array detail", () => {
    expect(errorMessage({
      detail: [
        { loc: ["body", "github_url"], msg: "Invalid URL" },
        { loc: ["body", "force"], msg: "Not a valid boolean" },
      ],
    })).toBe("Invalid URL; Not a valid boolean");
  });
});
