"""Tests for the non-DAG comparison gallery generator."""

from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import networkx as nx
import pytest

from experiments import generate_comparison_gallery as gallery


def test_generate_100_non_dag_cases() -> None:
    cases = gallery.generate_cases(count=100, seed=42)
    assert len(cases) == 100
    assert {c.pattern for c in cases} == set(gallery.PATTERNS)

    for case in cases:
        n = len(case.graph.nodes)
        assert 12 <= n <= 35
        edges = case.graph.edges
        assert len(edges) <= int(n * 3.0)
        if case.pattern in ("watts_strogatz", "ws_random"):
            assert len(edges) <= (3 * n if n <= 20 else 2 * n)
        assert len(edges) == len(set(edges))
        assert all(u != v for u, v in edges)

        dg = nx.DiGraph()
        dg.add_nodes_from(case.graph.nodes)
        dg.add_edges_from(edges)
        assert not nx.is_directed_acyclic_graph(dg)

    cases_again = gallery.generate_cases(count=100, seed=42)
    assert cases == cases_again


def test_end_to_end_small_gallery(tmp_path: Path) -> None:
    if shutil.which("dot") is None:
        pytest.skip("Graphviz dot executable is not installed")

    output_dir = tmp_path / "gallery"
    html_path = gallery.run_gallery(
        count=2,
        min_nodes=6,
        max_nodes=8,
        seed=7,
        patterns=("cyclic", "planted_cycle"),
        output_dir=output_dir,
        dpi=100,
        local_license=True,
    )
    assert html_path == output_dir / "index.html"
    assert html_path.is_file()
    manifest_path = output_dir / "manifest.json"
    assert manifest_path.is_file()

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["cases"]) == 2
    html_text = html_path.read_text(encoding="utf-8")

    for entry in manifest["cases"]:
        for method in gallery.METHODS:
            res = entry["results"][method]
            assert res["status"] == "ok", f"{entry['id']} {method} failed: {res}"
            assert isinstance(res["seconds"], (int, float))
            metrics = res["metrics"]
            for key in (
                "layers",
                "width",
                "height",
                "crossings",
                "total_edge_length",
                "reverse_direction_edges",
                "bends",
            ):
                assert key in metrics, f"{entry['id']} {method} missing {key}"
                assert metrics[key] is not None
            assert metrics["height"] > 0
            assert metrics["width"] > 0
            assert metrics["total_edge_length_unit"] == "in"
            rel_img = res["image"]
            assert rel_img is not None
            img_file = output_dir / rel_img
            assert img_file.is_file()
            assert img_file.stat().st_size > 0
            assert rel_img in html_text
        dot_len = entry["results"]["dot"]["metrics"]["total_edge_length"]
        torus_len = entry["results"]["torus"]["metrics"]["total_edge_length"]
        assert dot_len < torus_len * 10
        assert torus_len < dot_len * 10

    for label in (
        "階層数",
        "高さ",
        "幅",
        "交差数",
        "総エッジ長",
        "逆向き辺",
        "折れ数",
        "実行時間",
    ):
        assert label in html_text
    assert 'id="sortKey"' in html_text
    assert 'id="sortOrder"' in html_text
    assert 'class="save-btn"' in html_text
    assert 'id="caseSpecs"' in html_text
    assert 'id="connectSavedBtn"' not in html_text
    assert 'id="downloadSavedBtn"' not in html_text
    assert "showSaveFilePicker" not in html_text
    assert "/api/saved" in html_text
    assert "metric-best" in html_text
    assert 'class="param-pill"' in html_text
    assert "num_cycles=" in html_text
    saved_init = json.loads((output_dir / "saved.json").read_text(encoding="utf-8"))
    assert saved_init == {"saved": []}


def test_random_seed_default_and_resume_reuse(tmp_path: Path) -> None:
    if shutil.which("dot") is None:
        pytest.skip("Graphviz dot executable is not installed")

    cases_none = gallery.generate_cases(count=3, min_nodes=6, max_nodes=8, seed=None)
    assert len(cases_none) == 3
    for case in cases_none:
        dg = nx.DiGraph()
        dg.add_nodes_from(case.graph.nodes)
        dg.add_edges_from(case.graph.edges)
        assert not nx.is_directed_acyclic_graph(dg)

    output_dir = tmp_path / "resume_gallery"
    stale_file = output_dir / "images" / "stale_dir" / "old.png"
    stale_file.parent.mkdir(parents=True, exist_ok=True)
    stale_file.write_bytes(b"stale")

    gallery.run_gallery(
        count=1,
        min_nodes=6,
        max_nodes=8,
        seed=None,
        patterns=("cyclic",),
        output_dir=output_dir,
        dpi=100,
        local_license=True,
    )
    assert not stale_file.exists()
    manifest_first = json.loads(
        (output_dir / "manifest.json").read_text(encoding="utf-8")
    )
    saved_seed = manifest_first["meta"]["seed"]
    assert isinstance(saved_seed, int)
    first_id = manifest_first["cases"][0]["id"]
    first_img = output_dir / manifest_first["cases"][0]["results"]["torus"]["image"]
    assert first_img.is_file()

    gallery.run_gallery(
        count=1,
        min_nodes=6,
        max_nodes=8,
        seed=None,
        patterns=("cyclic",),
        output_dir=output_dir,
        dpi=100,
        local_license=True,
        resume=True,
    )
    assert first_img.is_file()
    manifest_resumed = json.loads(
        (output_dir / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest_resumed["meta"]["seed"] == saved_seed
    assert manifest_resumed["cases"][0]["id"] == first_id


def test_html_only_rebuild(tmp_path: Path) -> None:
    output_dir = tmp_path / "gallery"
    output_dir.mkdir(parents=True)
    manifest = {
        "meta": {
            "count": 1,
            "min_nodes": 20,
            "max_nodes": 40,
            "seed": 42,
            "updated_at": "2026-12-13T00:00:00+00:00",
        },
        "cases": [
            {
                "id": "001_cyclic_n20_s1",
                "index": 1,
                "pattern": "cyclic",
                "seed": 1,
                "stats": {
                    "nodes": 20,
                    "edges": 35,
                    "scc_count": 2,
                    "largest_scc": 18,
                    "cyclic_node_fraction": 0.9,
                },
                "results": {
                    "dot": {
                        "status": "ok",
                        "image": "images/001_cyclic_n20_s1/dot.png",
                        "seconds": 0.1,
                        "metrics": {
                            "layers": 5,
                            "crossings": 6,
                            "total_edge_length": 1200.0,
                            "length_per_frame_diagonal": 2.5,
                            "reverse_direction_edges": 3,
                            "bends": 10,
                        },
                    },
                    "radial": {
                        "status": "ok",
                        "image": "images/001_cyclic_n20_s1/radial.png",
                        "seconds": 0.2,
                        "metrics": {
                            "layers": 5,
                            "crossings": 4,
                            "total_edge_length": 45.2,
                            "length_per_frame_diagonal": 3.1,
                            "reverse_direction_edges": 3,
                            "bends": 8,
                        },
                    },
                    "torus": {
                        "status": "ok",
                        "image": "images/001_cyclic_n20_s1/torus.png",
                        "seconds": 0.3,
                        "metrics": {
                            "layers": 5,
                            "crossings": 2,
                            "total_edge_length": 38.4,
                            "length_per_frame_diagonal": 2.1,
                            "reverse_direction_edges": 0,
                            "bends": 4,
                        },
                    },
                },
            }
        ],
    }
    (output_dir / "saved.json").write_text(
        '{"saved": [{"id": "keep"}]}', encoding="utf-8"
    )
    (output_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    html_path = gallery.run_gallery(output_dir=output_dir, html_only=True)
    assert html_path.is_file()
    assert json.loads((output_dir / "saved.json").read_text(encoding="utf-8")) == {
        "saved": [{"id": "keep"}]
    }
    content = html_path.read_text(encoding="utf-8")
    assert "001_cyclic_n20_s1" in content
    assert "images/001_cyclic_n20_s1/torus.png" in content
    assert "metric-best" in content

    best = gallery._best_metrics_by_method(manifest["cases"][0]["results"])
    assert "seconds" in best["dot"]
    assert "layers" in best["dot"]
    assert "layers" in best["radial"]
    assert "layers" in best["torus"]
    assert "crossings" in best["torus"]
    assert "total_edge_length" in best["torus"]
    assert "reverse_direction_edges" in best["torus"]
    assert "bends" in best["torus"]


def test_save_and_replay_from_saved(tmp_path: Path) -> None:
    if shutil.which("dot") is None:
        pytest.skip("Graphviz dot executable is not installed")

    original = gallery.generate_cases(
        count=2,
        min_nodes=6,
        max_nodes=8,
        seed=99,
        patterns=("cyclic", "feedback_layered"),
    )
    saved_payload = {
        "saved": [
            {
                "id": case.case_id,
                "pattern": case.pattern,
                "nodes": case.stats["nodes"],
                "seed": case.seed,
                "max_edge_ratio": 3.0,
            }
            for case in original
        ]
    }
    saved_path = tmp_path / "saved.json"
    saved_path.write_text(json.dumps(saved_payload), encoding="utf-8")

    reloaded = gallery.load_saved_cases(saved_path)
    assert len(reloaded) == 2
    for orig, rel in zip(original, reloaded, strict=True):
        assert rel.case_id == orig.case_id
        assert rel.graph == orig.graph

    replay_dir = tmp_path / "replay"
    html_path = gallery.run_gallery(
        output_dir=replay_dir,
        dpi=100,
        local_license=True,
        from_saved=True,
        saved_path=saved_path,
    )
    assert html_path.is_file()
    manifest = json.loads((replay_dir / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["cases"]) == 2
    assert [c["id"] for c in manifest["cases"]] == [c.case_id for c in original]


class _FakeSocket:
    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self.wfile = io.BytesIO()

    def makefile(self, mode: str, *_args: object, **_kwargs: object) -> io.BytesIO:
        if "r" in mode:
            return self._rfile
        return self.wfile

    def sendall(self, data: bytes) -> None:
        self.wfile.write(data)

    def close(self) -> None:
        return


def _dispatch_http(
    output_dir: Path, raw_request: bytes
) -> tuple[int, dict[str, object]]:
    sock = _FakeSocket(raw_request)
    gallery._GalleryHTTPHandler(sock, ("127.0.0.1", 0), None, output_dir=output_dir)
    response = sock.wfile.getvalue()
    header_bytes, body_bytes = response.split(b"\r\n\r\n", 1)
    status_line = header_bytes.splitlines()[0].decode("ascii")
    status_code = int(status_line.split()[1])
    return status_code, json.loads(body_bytes.decode("utf-8"))


def test_serve_api_saved_roundtrip(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>ok</html>", encoding="utf-8")

    status, data = _dispatch_http(
        tmp_path, b"GET /api/saved HTTP/1.1\r\nHost: localhost\r\n\r\n"
    )
    assert status == 200
    assert data == {"saved": []}

    payload = {
        "saved": [
            {
                "id": "001_cyclic_n6_s123",
                "pattern": "cyclic",
                "nodes": 6,
                "seed": 123,
                "max_edge_ratio": 3.0,
            }
        ]
    }
    body = json.dumps(payload).encode("utf-8")
    post_req = (
        f"POST /api/saved HTTP/1.1\r\n"
        f"Host: localhost\r\n"
        f"Content-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode("ascii") + body
    status, data = _dispatch_http(tmp_path, post_req)
    assert status == 200
    assert data == {"ok": True, "count": 1}
    assert (tmp_path / "saved.json").is_file()

    status, data = _dispatch_http(
        tmp_path, b"GET /api/saved HTTP/1.1\r\nHost: localhost\r\n\r\n"
    )
    assert status == 200
    assert data == payload


def test_from_saved_default_path() -> None:
    assert gallery.parse_args([]).from_saved is False
    assert gallery.parse_args(["--from-saved"]).from_saved is True
    assert gallery.parse_args([]).no_serve is False
    assert gallery.parse_args(["--no-serve"]).no_serve is True
    assert (
        gallery.parse_args(["--pattern", "watts_strogatz"]).patterns == "watts_strogatz"
    )
