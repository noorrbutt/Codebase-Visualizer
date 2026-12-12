export function getTopDirectoriesByFileCount(nodes) {
  const filePaths = new Set(
    nodes
      .map((node) => node.path)
      .filter((path) => typeof path === "string" && path.length > 0),
  );
  const directoryCounts = new Map();

  for (const filePath of filePaths) {
    const segments = filePath.split("/").filter(Boolean);
    for (let index = 1; index < segments.length; index += 1) {
      const directory = segments.slice(0, index).join("/");
      directoryCounts.set(directory, (directoryCounts.get(directory) || 0) + 1);
    }
  }

  return [...directoryCounts]
    .map(([path, count]) => ({ path, count }))
    .sort((left, right) => right.count - left.count || left.path.localeCompare(right.path))
    .slice(0, 5);
}

export function normalizeRepoInput(input) {
  const value = input.trim();
  if (!value) {
    return { error: "Paste a GitHub repository URL or owner/repo to get started." };
  }

  const hasGitHubHost = /^https?:\/\/(?:www\.)?github\.com(?:\/|$)/i.test(value)
    || /^(?:www\.)?github\.com(?:\/|$)/i.test(value);
  const candidate = /^[a-z][a-z\d+.-]*:\/\//i.test(value)
    ? value
    : hasGitHubHost
      ? `https://${value}`
      : `https://github.com/${value}`;

  let parsed;
  try {
    parsed = new URL(candidate);
  } catch {
    return { error: "Enter a valid GitHub repository URL or owner/repo." };
  }

  if (
    !["http:", "https:"].includes(parsed.protocol)
    || !["github.com", "www.github.com"].includes(parsed.hostname.toLowerCase())
    || parsed.port
    || parsed.username
    || parsed.password
  ) {
    return { error: "Repository must be hosted on github.com." };
  }

  const rawSegments = parsed.pathname.split("/").filter(Boolean);
  let segments;
  try {
    const repositorySegments = rawSegments.slice(0, 2).map(decodeURIComponent);
    const treeSegments = rawSegments[2] === "tree"
      ? rawSegments.slice(2).map(decodeURIComponent)
      : [];
    segments = [...repositorySegments, ...treeSegments];
  } catch {
    return { error: "Enter a valid GitHub repository URL or owner/repo." };
  }

  if (segments.length < 2 || !segments[0] || !segments[1]) {
    return { error: "Enter a GitHub repository as owner/repo." };
  }

  const [owner, rawRepo, ...tail] = segments;
  const repo = rawRepo.replace(/\.git$/i, "");
  if (
    !/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$/.test(owner)
    || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$/.test(repo)
  ) {
    return { error: "Enter a valid GitHub repository as owner/repo." };
  }

  let scope = "";
  if (tail[0] === "tree") {
    if (!tail[1]) {
      return { error: "Tree URL must include a ref." };
    }
    scope = `/tree/${[tail[1], ...tail.slice(2)].map(encodeURIComponent).join("/")}`;
  }

  return { url: `https://github.com/${owner}/${repo}${scope}` };
}

export function errorMessage(body) {
  if (typeof body?.detail === "string") return body.detail;

  if (Array.isArray(body?.detail)) {
    const messages = body.detail
      .map((item) => item?.msg)
      .filter((message) => typeof message === "string" && message.length > 0);
    if (messages.length) return messages.join("; ");
  }

  if (typeof body?.message === "string" && body.message.length > 0) {
    return body.message;
  }

  return "Analysis failed";
}
