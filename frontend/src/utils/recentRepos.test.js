import { afterEach, describe, expect, it } from "vitest";

import { readRecentRepos, rememberRecentRepo } from "./recentRepos";

describe("recent repositories", () => {
  afterEach(() => window.localStorage.clear());

  it("keeps the most recently opened six repositories", () => {
    for (let index = 0; index < 7; index += 1) {
      rememberRecentRepo({ owner: "owner", repo: `repo-${index}` });
    }

    expect(readRecentRepos()).toEqual([
      { owner: "owner", repo: "repo-6" },
      { owner: "owner", repo: "repo-5" },
      { owner: "owner", repo: "repo-4" },
      { owner: "owner", repo: "repo-3" },
      { owner: "owner", repo: "repo-2" },
      { owner: "owner", repo: "repo-1" },
    ]);
  });

  it("moves an already-opened repository to the front without duplicates", () => {
    rememberRecentRepo({ owner: "Owner", repo: "Repo" });
    rememberRecentRepo({ owner: "other", repo: "project" });
    rememberRecentRepo({ owner: "owner", repo: "repo" });

    expect(readRecentRepos()).toEqual([
      { owner: "owner", repo: "repo" },
      { owner: "other", repo: "project" },
    ]);
  });

  it("ignores malformed local storage data", () => {
    window.localStorage.setItem("codebase-visualizer:recent-repos", "{bad");
    expect(readRecentRepos()).toEqual([]);
  });
});
