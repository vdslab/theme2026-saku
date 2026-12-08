"""Compare BK variants on shared toroidal embeddings."""

from math import atan2, degrees, dist, fsum, hypot
from statistics import median
from time import perf_counter

from torus_layout import constants
from torus_layout.coordinates import assign_coordinates
from torus_layout.coordinates.blocks import UnsplitBlockOrderError
from torus_layout.crossing import api
from torus_layout.crossing.seam import seam_score
from torus_layout.models import Graph, LayerAssignmentResult
from torus_layout.subdivision import insert_dummy_nodes

from .framework import completed_metrics
from .geometry import crossing_metrics, torus_routes
from .stages import assignment_metrics, coordinate_metrics, subdivision_metrics

METHODS = {
    "bk": "brandes_koepf",
    "block": "brandes_koepf_blocks_unsplit",
    "split": "brandes_koepf_blocks",
}
TIMING_REPEATS = 5


def restore(case):
    saved = case["assignment"]
    graph = Graph(
        tuple(case["graph"]["nodes"]), tuple(map(tuple, case["graph"]["edges"]))
    )
    wraps = set(map(tuple, saved["wrap_edges"]))
    assignment = LayerAssignmentResult(
        dict(saved["ranks"]), {e: e in wraps for e in graph.edges}, 0
    )
    stats = assignment_metrics(graph, assignment, saved["layers"], len(wraps))
    if stats["assignment_violations"]:
        raise ValueError("saved assignment violates torus layer constraints")
    return graph, assignment, stats


def turn_metrics(routes):
    long_edges = 0
    straight = 0
    cumulative = []
    peaks = []
    stretch = []
    near_end, inside = [], []
    sharp = 0
    for route in routes:
        if len(route.points) < 3:
            continue
        long_edges += 1
        segments = [
            (b[0] - a[0], b[1] - a[1]) for a, b in zip(route.points, route.points[1:])
        ]
        slopes = [degrees(atan2(y, x)) for x, y in segments]
        turns = [abs(b - a) for a, b in zip(slopes, slopes[1:])]
        cumulative.append(fsum(turns))
        peaks.append(max(turns))
        sharp += sum(a >= 45 for a in turns)
        straight += max(turns) <= 1
        for index, angle in enumerate(turns):
            (near_end if index in (0, len(turns) - 1) else inside).append(angle)
        chord = dist(route.points[0], route.points[-1])
        stretch.append(max(1.0, fsum(hypot(*segment) for segment in segments) / chord))
    return {
        "long_edges": long_edges,
        "straight_long_edges": straight,
        "sharp_bends": sharp,
        "mean_long_edge_turn_deg": fsum(cumulative) / long_edges
        if long_edges
        else None,
        "p90_long_edge_peak_deg": sorted(peaks)[round((long_edges - 1) * 0.9)]
        if long_edges
        else None,
        "mean_long_edge_stretch": fsum(stretch) / long_edges if long_edges else None,
        "max_long_edge_peak_deg": max(peaks, default=None),
        "endpoint_turn_deg": fsum(near_end),
        "internal_turn_deg": fsum(inside),
    }


def evaluate(sub, paths, embedding, method, common, emit, *, timings=TIMING_REPEATS):
    name = f"{common['embedding']}_{method}"
    try:
        samples = []
        coordinates = None
        for _ in range(timings):
            started = perf_counter()
            placed = assign_coordinates(sub, embedding, method=METHODS[method])
            samples.append(perf_counter() - started)
            if coordinates is None:
                coordinates = placed
            elif coordinates != placed:
                raise ValueError("repeated coordinate assignment disagreed")
    except UnsplitBlockOrderError:
        emit(name, {**common, "status": "block_order_cycle"})
        return None
    except Exception as error:
        emit(
            name,
            {**common, "status": "coordinate_error", "error": type(error).__name__},
        )
        return None
    geometry = coordinate_metrics(sub, embedding, coordinates)
    if any(value for field, value in geometry.items() if field.endswith("_violations")):
        emit(name, {**common, **geometry, "status": "invalid_coordinates"})
        return None
    try:
        routes, bounds = torus_routes(paths, sub, embedding, coordinates)
        if any(
            b[0] <= a[0]
            for route in routes
            for a, b in zip(route.points, route.points[1:])
        ):
            raise ValueError("an edge does not advance in the layer direction")
        metrics = completed_metrics(routes, bounds, geometry=False)
        metrics.update(
            turn_metrics(routes),
            coordinate_seconds=median(samples),
            timing_seconds=samples,
            mean_edge_length_frame=metrics["length_per_frame_diagonal"] / len(routes),
        )
        partial = {**common, **geometry, **metrics}
        emit(name, {**partial, "status": "geometry_started"})
        emit(name, {**partial, **crossing_metrics(routes, bounds), "status": "ok"})
        return coordinates
    except Exception as error:
        emit(
            name, {**common, "status": "geometry_error", "error": type(error).__name__}
        )
        return None


def postprocess(sub, raw, method):
    start = perf_counter()
    embedding = api._process_boundaries(
        sub,
        raw,
        constants.DEFAULT_UNWIND_LEVELS,
        constants.DEFAULT_OPTIMIZE_SEAMS,
        True,
        seam_method=method,
    )
    return embedding, perf_counter() - start


def study(case, emit, *, timings=TIMING_REPEATS):
    graph, assignment, stats = restore(case)
    sub = insert_dummy_nodes(graph, assignment)
    paths, subdivision = subdivision_metrics(graph, sub)
    if subdivision["unit_span_violations"]:
        raise ValueError("invalid unit subdivision")
    max_chain = max(map(len, paths.values())) - 2
    started = perf_counter()
    raw = api.reduce_crossings(sub, unwind=False, optimize_seams=False)
    shared = {
        **stats,
        **subdivision,
        "max_dummy_chain": max_chain,
        "sifting_seconds": perf_counter() - started,
    }
    selected = {}
    for method in ("joint", "legacy"):
        embedding, seconds = postprocess(sub, raw, method)
        common = {
            **shared,
            "embedding": method,
            "boundary_seconds": seconds,
            "embedding_crossings": api.count_crossings(sub, embedding),
            "internal_seam_segments": seam_score(sub, embedding, True)[0],
        }
        if method == "legacy" and common["internal_seam_segments"] != 0:
            emit("legacy_block", {**common, "status": "fallback_internal_seams"})
            break
        states = {}

        def record(condition, values):
            states[condition] = values["status"]
            emit(condition, values)

        # Swap the order between input seeds to mitigate first-call effects.
        order = ("block", "bk") if case["seed"] % 2 else ("bk", "block")
        for variant in order:
            placed = evaluate(
                sub, paths, embedding, variant, common, record, timings=timings
            )
            if placed is not None:
                selected[method, variant] = (sub, embedding, placed)
        if method != "joint" or states["joint_block"] != "block_order_cycle":
            break
        evaluate(sub, paths, embedding, "split", common, record, timings=timings)
    return selected
