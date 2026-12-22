export type NodeId = number | string;
export type EdgePair = [NodeId, NodeId];
export type GraphType =
  | "watts_strogatz"
  | "cyclic"
  | "mixed"
  | "dag"
  | "random";

export type SolverStatus = "OPTIMAL" | "FEASIBLE" | "INFEASIBLE" | "UNKNOWN";

export type TorusEdgeStyle =
  | "normal"
  | "horizontal_wrap"
  | "positive_wrap"
  | "negative_wrap"
  | "horizontal_positive_wrap"
  | "horizontal_negative_wrap";

export interface Point2D {
  x: number;
  y: number;
}

export interface GraphData {
  nodes: NodeId[];
  edges: EdgePair[];
}

export interface GraphPreset extends GraphData {
  id: string;
  title_en: string;
  title_ja: string;
  description_en: string;
  description_ja: string;
}

export interface TorusNodeItem {
  id: NodeId;
  label: string;
  x: number;
  y: number;
  layer: number;
  is_dummy: boolean;
}

export interface TorusSegmentItem {
  source_pos: Point2D;
  target_pos: Point2D;
  style: TorusEdgeStyle;
  horizontal_wrap: number;
  vertical_winding: number;
  has_arrow: boolean;
}

export interface TorusEdgeItem {
  id: string;
  source: NodeId;
  target: NodeId;
  chain: NodeId[];
  segments: TorusSegmentItem[];
}

export interface PeriodicLayoutResponse {
  bounds: {
    x_min: number;
    x_max: number;
    y_min: number;
    y_max: number;
    width: number;
    height: number;
    layer_count: number;
  };
  nodes: TorusNodeItem[];
  edges: TorusEdgeItem[];
  metrics: {
    crossings: number;
    bends: number;
    reverse_direction_edges: number;
    horizontal_wraps: number;
    vertical_wraps: number;
    layer_count: number;
    dummy_nodes: number;
    total_edge_length: number;
    layout_seconds: number;
  };
}

export interface CylinderLayoutResponse extends PeriodicLayoutResponse {
  layer_method: string;
}

export interface TorusLayoutResponse extends PeriodicLayoutResponse {
  solver: {
    status: SolverStatus;
    search_status: SolverStatus | null;
    balance_status: SolverStatus | null;
    search_seconds: number;
    balance_seconds: number;
    total_seconds: number;
    layer_count: number | null;
    torus_count: number | null;
  };
  seam_method_used: string | null;
}

export interface RadialNodeItem {
  id: NodeId;
  label: string;
  x: number;
  y: number;
  radius: number;
  angle: number;
  layer: number;
  is_dummy: boolean;
}

export interface RadialEdgeItem {
  id: string;
  source: NodeId;
  target: NodeId;
  points: Point2D[];
  is_reversed: boolean;
}

export interface RadialLayoutResponse {
  bounds: {
    x_min: number;
    x_max: number;
    y_min: number;
    y_max: number;
    max_radius: number;
  };
  radii: Record<number, number>;
  nodes: RadialNodeItem[];
  edges: RadialEdgeItem[];
  metrics: {
    crossings: number;
    combinatorial_crossings: number;
    bends: number;
    reverse_direction_edges: number;
    layer_count: number;
    dummy_nodes: number;
    total_edge_length: number;
    layout_seconds: number;
  };
}

export interface DotLayoutResponse {
  bounds: {
    x_min: number;
    x_max: number;
    y_min: number;
    y_max: number;
  };
  nodes: Array<{
    id: NodeId;
    label: string;
    x: number;
    y: number;
  }>;
  edges: Array<{
    id: string;
    source: NodeId;
    target: NodeId;
    points: Point2D[];
    is_reversed: boolean;
  }>;
  metrics: {
    crossings: number;
    bends: number;
    reverse_direction_edges: number;
    same_rank_edges: number;
    total_edge_length: number;
    layout_seconds: number;
  };
}
