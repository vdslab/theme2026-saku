"""平坦トーラス階層描画 Web デモ用 FastAPI アプリケーション。"""

import os
from pathlib import Path
import sys

SRC_ROOT = Path(__file__).resolve().parents[2] / "src"
if str(SRC_ROOT) not in sys.path:
    sys.path.insert(0, str(SRC_ROOT))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from .schemas import (
    CylinderLayoutRequest,
    CylinderLayoutResponse,
    DEFAULT_WORKERS,
    GenerateGraphRequest,
    GenerateGraphResponse,
    HealthResponse,
    MAX_EDGES,
    MAX_NODES,
    MAX_TIME_LIMIT_SECONDS,
    PresetsResponse,
    RadialLayoutRequest,
    RadialLayoutResponse,
    TorusLayoutRequest,
    TorusLayoutResponse,
)
from .services.cylinder_service import compute_cylinder_layout
from .services.graph_service import create_generated_graph, list_presets
from .services.radial_service import compute_radial_layout
from .services.torus_service import compute_torus_layout


def _allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "")
    if raw.strip():
        return [origin.strip() for origin in raw.split(",") if origin.strip()]
    return ["*"]


app = FastAPI(
    title="Torus Sugiyama Layout Demo API",
    version="0.1.0",
    description="Flat-torus, cylindrical and radial Sugiyama layouts.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(
        status="ok",
        max_nodes=MAX_NODES,
        max_edges=MAX_EDGES,
        max_time_limit_seconds=MAX_TIME_LIMIT_SECONDS,
        default_workers=DEFAULT_WORKERS,
    )


@app.get("/api/graph/presets", response_model=PresetsResponse)
def get_presets() -> PresetsResponse:
    return PresetsResponse(presets=list_presets())


@app.post("/api/graph/generate", response_model=GenerateGraphResponse)
def generate_graph_endpoint(request: GenerateGraphRequest) -> GenerateGraphResponse:
    try:
        return create_generated_graph(request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/layout/torus", response_model=TorusLayoutResponse)
def layout_torus_endpoint(request: TorusLayoutRequest) -> TorusLayoutResponse:
    try:
        return compute_torus_layout(request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except RuntimeError as error:
        raise HTTPException(status_code=500, detail=str(error)) from error


@app.post("/api/layout/radial", response_model=RadialLayoutResponse)
def layout_radial_endpoint(request: RadialLayoutRequest) -> RadialLayoutResponse:
    try:
        return compute_radial_layout(request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.post("/api/layout/cylinder", response_model=CylinderLayoutResponse)
def layout_cylinder_endpoint(request: CylinderLayoutRequest) -> CylinderLayoutResponse:
    try:
        return compute_cylinder_layout(request)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
