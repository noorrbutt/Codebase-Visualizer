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

export function shortestPath(edges, start, destination, undirected = false) {
  if (start === destination) return [start];

  const adjacency = new Map();
  edges.forEach(({ source, target }) => {
    if (!adjacency.has(source)) adjacency.set(source, new Set());
    adjacency.get(source).add(target);
    if (undirected) {
      if (!adjacency.has(target)) adjacency.set(target, new Set());
      adjacency.get(target).add(source);
    }
  });

  const pending = [start];
  const previous = new Map([[start, null]]);
  for (let index = 0; index < pending.length; index += 1) {
    const current = pending[index];
    for (const neighbor of adjacency.get(current) || []) {
      if (previous.has(neighbor)) continue;
      previous.set(neighbor, current);
      if (neighbor === destination) {
        const path = [destination];
        let step = current;
        while (step !== null) {
          path.push(step);
          step = previous.get(step);
        }
        return path.reverse();
      }
      pending.push(neighbor);
    }
  }

  return null;
}
