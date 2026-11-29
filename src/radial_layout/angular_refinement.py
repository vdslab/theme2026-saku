"""Angular refinement anchored by the ring with the most vertices."""

from collections import Counter
from math import tau

import networkx as nx
import numpy as np


def refine_angles(layers, edges, dummies, angles):
    """Spread the densest ring and relax its neighbors without reordering."""
    anchor_ring = max(layers.values(), key=len, default=())
    if not anchor_ring:
        return angles

    # Interior pieces of a long edge must have one common angle so that the
    # relaxation cannot introduce extra bends.
    blocks = nx.utils.UnionFind(angles)
    for u, v in edges:
        if u in dummies and v in dummies:
            blocks.union(u, v)

    degrees = Counter(node for edge in edges for node in edge)
    adjacency = nx.Graph()
    block_angles = {blocks[node]: angle for node, angle in angles.items()}
    adjacency.add_nodes_from(block_angles)
    for u, v in edges:
        a, b = blocks[u], blocks[v]
        if a != b:
            # Prefer short angular spans on edges incident to busy vertices.
            weight = degrees[u] * degrees[v]
            adjacency.add_edge(a, b, weight=weight + adjacency.get_edge_data(a, b, {}).get("weight", 0))

    fixed = {blocks[node]: tau * (i + 0.5) / len(anchor_ring) for i, node in enumerate(anchor_ring)}
    for component in nx.connected_components(adjacency):
        if component.isdisjoint(fixed):
            continue
        free = [block for block in block_angles if block in component and block not in fixed]
        positions = {block: i for i, block in enumerate(free)}
        matrix = np.zeros((len(free), len(free)))
        rhs = np.zeros(len(free))
        for i, block in enumerate(free):
            for neighbor, data in adjacency[block].items():
                weight = data["weight"]
                matrix[i, i] += weight
                if neighbor in fixed:
                    rhs[i] += weight * fixed[neighbor]
                else:
                    matrix[i, positions[neighbor]] -= weight
        block_angles.update(zip(free, np.linalg.solve(matrix, rhs)))
    block_angles.update(fixed)
    refined = {node: float(block_angles[blocks[node]]) for node in angles}
    for ring in layers.values():
        if any(refined[v] - refined[u] <= 1e-12 for u, v in zip(ring, ring[1:])):
            return angles
    if all(0 <= angle < tau for angle in refined.values()):
        return refined
    return angles
