export function buildAdjacency(edges) {
  const imports = new Map();
  const importedBy = new Map();

  for (const { source, target } of edges) {
    if (!imports.has(source)) imports.set(source, new Set());
    if (!importedBy.has(target)) importedBy.set(target, new Set());
    imports.get(source).add(target);
    importedBy.get(target).add(source);
  }

  return { imports, importedBy };
}

export function transitiveDependents(path, adjacency) {
  const visited = new Set([path]);
  const dependents = new Set();
  const pending = [...(adjacency.importedBy.get(path) || [])];

  while (pending.length) {
    const dependent = pending.pop();
    if (visited.has(dependent)) continue;
    visited.add(dependent);
    dependents.add(dependent);
    for (const importer of adjacency.importedBy.get(dependent) || []) {
      if (!visited.has(importer)) pending.push(importer);
    }
  }

  return [...dependents].sort();
}

export function transitiveImporters(edges, path) {
  const adjacency = buildAdjacency(edges);
  return transitiveDependents(path, adjacency);
}
