"""Tests for the CLI input modes and the §III selector."""

import sys

import pytest

from radial_layout import assign_layers
from radial_layout import main as radial_main


def test_coffman_graham_uses_capacity_that_grows_outward():
    nodes = tuple(range(4))
    edges = ((0, 1), (0, 2), (0, 3))
    assert assign_layers(nodes, edges, method="longest-path") == {
        0: 0,
        1: 1,
        2: 1,
        3: 1,
    }
    # Number the three indistinguishable sinks in input order. With W=1,
    # layer 2 holds two sinks, and layer 3 holds the remaining sink.
    assert assign_layers(nodes, edges, method="coffman-graham", width=1) == {
        0: 0,
        3: 1,
        2: 1,
        1: 2,
    }


def test_coffman_graham_keeps_original_edges_valid_after_transitive_reduction():
    nodes = tuple(range(6))
    edges = ((0, 1), (1, 2), (2, 3), (1, 5), (0, 4))
    reduced = assign_layers(nodes, edges, method="coffman-graham", width=1)
    original_edges = edges + ((0, 2), (0, 3), (0, 5), (1, 3))
    assert (
        assign_layers(nodes, original_edges, method="coffman-graham", width=1)
        == reduced
    )
    assert all(reduced[u] < reduced[v] for u, v in original_edges)
    assert all(list(reduced.values()).count(i) <= i + 1 for i in set(reduced.values()))


def test_coffman_graham_compares_successor_numbers_largest_first():
    nodes = ("s0", "s1", "s2", "p", "q", "r")
    edges = (("p", "s0"), ("p", "s2"), ("q", "s1"), ("q", "s2"), ("r", "s0"))
    # Sinks receive 0, 1, 2. The next keys are (0), (2, 0), and (2, 1).
    assert assign_layers(nodes, edges, method="coffman-graham", width=1) == {
        "q": 0,
        "p": 1,
        "r": 1,
        "s2": 2,
        "s1": 2,
        "s0": 2,
    }


def test_network_simplex_minimizes_total_edge_span_deterministically():
    # Longest-path pushes leaves (b, c, d) to the outermost rank (4), forcing
    # their single predecessor (a) to rank 3 (r -> a spans 3). Network simplex
    # pulls (a, b, c, d) inward to ranks (1, 2), saving two dummy nodes.
    nodes = ("r", "p1", "p2", "p3", "p4", "a", "b", "c", "d")
    edges = (
        ("r", "p1"),
        ("p1", "p2"),
        ("p2", "p3"),
        ("p3", "p4"),
        ("r", "a"),
        ("a", "b"),
        ("a", "c"),
        ("a", "d"),
    )
    lp = assign_layers(nodes, edges, method="longest-path")
    ns = assign_layers(nodes, edges, method="network-simplex")
    assert all(ns[u] < ns[v] for u, v in edges)
    assert min(ns.values()) == 0
    lp_span = sum(lp[v] - lp[u] for u, v in edges)
    ns_span = sum(ns[v] - ns[u] for u, v in edges)
    assert lp_span == 10
    assert ns_span == 8
    assert ns == assign_layers(nodes, edges, method="network-simplex")


def test_network_simplex_handles_empty_isolated_and_disconnected_graphs():
    assert assign_layers((), (), method="network-simplex") == {}
    assert assign_layers((0, 1), (), method="network-simplex") == {0: 0, 1: 0}
    ranks = assign_layers((0, 1, 2, 3), ((0, 1), (1, 2)), method="network-simplex")
    assert ranks[0] < ranks[1] < ranks[2]
    assert ranks[3] == max(ranks.values())


@pytest.mark.parametrize(
    "method", ["network-simplex", "longest-path", "coffman-graham"]
)
def test_cli_generates_a_dag_and_selects_layering(method, monkeypatch):
    calls = {}
    nodes, edges = (0, 1, 2), ((0, 1), (0, 2))

    def dag(n, edge_prob, seed):
        calls["generator"] = (n, edge_prob, seed)
        return nodes, edges

    def observe(nodes, edges, *, method, width):
        calls["layering"] = (method, width)
        return assign_layers(nodes, edges, method=method, width=width)

    def draw(nodes, edges, *args, **kwargs):
        calls["draw"] = (tuple(nodes), tuple(edges))

    monkeypatch.setattr(radial_main, "generate_dag", dag)
    monkeypatch.setattr(radial_main, "assign_layers", observe)
    monkeypatch.setattr(radial_main, "draw_radial_graph", draw)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "radial_layout",
            "--size",
            "3",
            "--prob",
            ".4",
            "--seed",
            "7",
            "--layering",
            method,
            "--layer-width",
            "2",
            "--no-show",
        ],
    )
    radial_main.main()
    assert calls == {
        "generator": (3, 0.4, 7),
        "layering": (method, 2),
        "draw": (nodes, edges),
    }


def test_cli_draws_ws_with_original_edge_directions(monkeypatch):
    nodes = (0, 1, 2)
    edges = ((0, 1), (1, 2), (2, 0))
    calls = {}

    def ws(size, seed, *, neighbor_count, rewiring_probability):
        calls["generator"] = (size, seed, neighbor_count, rewiring_probability)
        return nodes, edges

    def draw(
        nodes,
        original_edges,
        positions,
        polar,
        radii,
        chains,
        winding,
        reversed_edges,
        **kwargs,
    ):
        calls["draw"] = (nodes, original_edges, reversed_edges)
        assert chains[0, 2][:: len(chains[0, 2]) - 1] == (0, 2)

    monkeypatch.setattr(radial_main, "generate_watts_strogatz_digraph", ws)
    monkeypatch.setattr(radial_main, "draw_radial_graph", draw)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "radial_layout",
            "--graph",
            "ws",
            "--size",
            "3",
            "--neighbors",
            "2",
            "--seed",
            "7",
            "--prob",
            ".4",
            "--no-show",
        ],
    )
    radial_main.main()
    assert calls == {
        "generator": (3, 7, 2, 0.4),
        "draw": (nodes, edges, frozenset({(2, 0)})),
    }


def test_cli_ws_deduplicates_reciprocal_edges_for_layout(monkeypatch):
    nodes = (0, 1, 2, 3)
    edges = ((0, 1), (1, 0), (1, 2), (2, 3), (3, 0))
    captured = {}

    def ws(size, seed, *, neighbor_count, rewiring_probability):
        return nodes, edges

    def draw(
        nodes,
        original_edges,
        positions,
        polar,
        radii,
        chains,
        winding,
        reversed_edges,
        **kwargs,
    ):
        captured["chains"] = chains
        captured["original_edges"] = original_edges
        captured["reversed_edges"] = reversed_edges

    monkeypatch.setattr(radial_main, "generate_watts_strogatz_digraph", ws)
    monkeypatch.setattr(radial_main, "draw_radial_graph", draw)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "radial_layout",
            "--graph",
            "ws",
            "--size",
            "4",
            "--neighbors",
            "2",
            "--seed",
            "5",
            "--no-show",
        ],
    )
    radial_main.main()
    assert captured["original_edges"] == edges
    assert len(captured["chains"]) == len(
        {e[::-1] if e in captured["reversed_edges"] else e for e in edges}
    )
