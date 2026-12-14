const STORAGE_KEY = "codebase-visualizer:recent-repos";
const MAX_RECENT_REPOS = 6;

export function readRecentRepos() {
  try {
    const stored = JSON.parse(window.localStorage.getItem(STORAGE_KEY) || "[]");
    if (!Array.isArray(stored)) return [];

    const seen = new Set();
    return stored
      .filter((repo) => (
        repo
        && typeof repo.owner === "string"
        && repo.owner.trim()
        && typeof repo.repo === "string"
        && repo.repo.trim()
      ))
      .filter((repo) => {
        const key = `${repo.owner.toLowerCase()}/${repo.repo.toLowerCase()}`;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .map(({ owner, repo }) => ({ owner, repo }))
      .slice(0, MAX_RECENT_REPOS);
  } catch {
    return [];
  }
}

export function rememberRecentRepo({ owner, repo }) {
  const recentRepos = [
    { owner, repo },
    ...readRecentRepos().filter((item) => (
      item.owner.toLowerCase() !== owner.toLowerCase()
      || item.repo.toLowerCase() !== repo.toLowerCase()
    )),
  ].slice(0, MAX_RECENT_REPOS);

  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(recentRepos));
  } catch (error) {
    console.warn("Could not save recent repository:", error);
  }

  return recentRepos;
}
