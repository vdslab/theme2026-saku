"""FastAPI バックエンド API の単体・統合テスト。"""

import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from web.backend.app import app

client = TestClient(app)


def test_health_endpoint():
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "ok"
    assert data["max_nodes"] == 50
    assert data["max_edges"] == 200


def test_presets_and_layouts():
    presets_res = client.get("/api/graph/presets")
    assert presets_res.status_code == 200
    presets = presets_res.json()["presets"]
    assert len(presets) >= 5

    for preset in presets:
        payload = {"nodes": preset["nodes"], "edges": preset["edges"]}
        torus_res = client.post("/api/layout/torus", json=payload)
        assert torus_res.status_code == 200
        torus = torus_res.json()
        assert torus["metrics"]["reverse_direction_edges"] == 0
        assert torus["solver"]["status"] in ("OPTIMAL", "FEASIBLE")
        assert len(torus["edges"]) == len(preset["edges"])
        for edge in torus["edges"]:
            assert len(edge["segments"]) >= 1

        radial_res = client.post("/api/layout/radial", json=payload)
        assert radial_res.status_code == 200
        radial = radial_res.json()
        assert len(radial["edges"]) == len(preset["edges"])
        assert len(radial["radii"]) >= 1
        assert radial["metrics"]["combinatorial_crossings"] >= 0

        cylinder_res = client.post("/api/layout/cylinder", json=payload)
        assert cylinder_res.status_code == 200
        cylinder = cylinder_res.json()
        assert cylinder["metrics"]["reverse_direction_edges"] == 0
        assert cylinder["metrics"]["vertical_wraps"] == 0
        assert [(edge["source"], edge["target"]) for edge in cylinder["edges"]] == [
            tuple(edge) for edge in preset["edges"]
        ]


def test_cylinder_seam_and_terminal_arrow():
    res = client.post(
        "/api/layout/cylinder",
        json={"nodes": [0, "1"], "edges": [[0, "1"], ["1", 0]]},
    )
    assert res.status_code == 200
    data = res.json()
    bounds = data["bounds"]
    wraps = 0
    for edge in data["edges"]:
        segments = edge["segments"]
        assert [segment["has_arrow"] for segment in segments] == [False] * (
            len(segments) - 1
        ) + [True]
        for segment in segments:
            assert segment["source_pos"]["x"] < segment["target_pos"]["x"]
        for a, b in zip(segments, segments[1:]):
            end, start = a["target_pos"], b["source_pos"]
            if end != start:
                assert end["x"] == pytest.approx(bounds["x_max"])
                assert start["x"] == pytest.approx(bounds["x_min"])
                assert end["y"] == pytest.approx(start["y"])
                wraps += 1
    assert wraps == data["metrics"]["horizontal_wraps"] > 0


@pytest.mark.parametrize(
    "graph_type,extra",
    [
        ("watts_strogatz", {"k": 4, "p": 0.1}),
        ("cyclic", {"num_cycles": 2, "edge_prob": 0.15}),
        ("mixed", {"edge_prob": 0.2, "cycle_prob": 0.3}),
        ("dag", {"edge_prob": 0.25}),
        ("random", {"edge_prob": 0.2}),
    ],
)
def test_generate_all_types(graph_type, extra):
    res = client.post(
        "/api/graph/generate",
        json={"graph_type": graph_type, "n": 10, "seed": 42, **extra},
    )
    assert res.status_code == 200
    data = res.json()
    assert len(data["nodes"]) == 10
    assert data["seed"] == 42
    assert data["graph_type"] == graph_type


def test_validation_rejects_invalid_inputs():
    # 上限超過 (N > 50)
    res = client.post(
        "/api/layout/torus",
        json={"nodes": list(range(51)), "edges": []},
    )
    assert res.status_code == 422

    # 自己ループ
    res = client.post(
        "/api/layout/torus",
        json={"nodes": [0, 1], "edges": [[0, 0]]},
    )
    assert res.status_code == 422

    # 未知頂点
    res = client.post(
        "/api/layout/radial",
        json={"nodes": [0, 1], "edges": [[0, 99]]},
    )
    assert res.status_code == 422

    # 重複頂点
    res = client.post(
        "/api/layout/torus",
        json={"nodes": [0, 0], "edges": []},
    )
    assert res.status_code == 422


def test_backend_runs_without_gurobipy_or_matplotlib():
    root = Path(__file__).resolve().parents[3]
    code = (
        "import sys; "
        "sys.modules['gurobipy'] = None; "
        "sys.modules['matplotlib'] = None; "
        "from fastapi.testclient import TestClient; "
        "from web.backend.app import app; "
        "c = TestClient(app); "
        "r1 = c.post('/api/layout/torus', json={'nodes':[0,1,2], 'edges':[[0,1],[1,2],[2,0]]}); "
        "assert r1.status_code == 200 and r1.json()['solver']['status'] == 'OPTIMAL'; "
        "r2 = c.post('/api/layout/radial', json={'nodes':[0,1,2], 'edges':[[0,1],[1,2],[2,0]]}); "
        "assert r2.status_code == 200; "
        "r3 = c.post('/api/layout/cylinder', json={'nodes':[0,1,2], 'edges':[[0,1],[1,2],[2,0]]}); "
        "assert r3.status_code == 200"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env={"PYTHONPATH": f"{root}:{root / 'src'}"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
