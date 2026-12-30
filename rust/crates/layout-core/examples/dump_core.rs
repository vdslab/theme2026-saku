//! Dump `layout-core` outputs as JSON for Python-to-Rust parity checking.

use std::collections::HashSet;
use std::io::{self, Read};

use layout_core::{
    RawGraphJson, SimpleDigraph, assign_layers_network_simplex, decompose_scc, insert_dummy_nodes,
    remove_cycles,
};
use serde::Serialize;

#[derive(Serialize)]
struct SccDump {
    components: Vec<Vec<usize>>,
    inter_edges: Vec<[usize; 2]>,
}

#[derive(Serialize)]
struct CycleRemovalDump {
    dag_edges: Vec<[usize; 2]>,
    reversed_edges: Vec<[usize; 2]>,
}

#[derive(Serialize)]
struct NetworkSimplexDump {
    ranks: Vec<usize>,
}

#[derive(Serialize)]
struct HierarchyDump {
    layer_count: usize,
    layer_sizes: Vec<usize>,
    dummy_count: usize,
    chain_lengths: Vec<usize>,
    proper_edge_count: usize,
}

#[derive(Serialize)]
struct CoreDump {
    nodes_count: usize,
    edges_count: usize,
    scc: SccDump,
    cycle_removal: CycleRemovalDump,
    dag_unique_edges: Vec<[usize; 2]>,
    network_simplex: NetworkSimplexDump,
    hierarchy: HierarchyDump,
}

fn pairs(edges: &[(usize, usize)]) -> Vec<[usize; 2]> {
    edges.iter().map(|&(u, v)| [u, v]).collect()
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_to_string(&mut input)?;
    let raw: RawGraphJson = serde_json::from_str(&input)?;
    let graph = SimpleDigraph::from_raw(&raw)?;
    let n = graph.node_count();
    let edges = graph.edges();

    let scc = decompose_scc(n, edges);
    let cyc = remove_cycles(n, edges)?;

    let mut dag_unique = Vec::with_capacity(cyc.dag_edges.len());
    let mut seen = HashSet::with_capacity(cyc.dag_edges.len());
    for &e in &cyc.dag_edges {
        if seen.insert(e) {
            dag_unique.push(e);
        }
    }

    let ranks = assign_layers_network_simplex(n, &dag_unique)?;
    let proper = insert_dummy_nodes(n, &dag_unique, &ranks)?;

    let dump = CoreDump {
        nodes_count: n,
        edges_count: edges.len(),
        scc: SccDump {
            components: scc.components,
            inter_edges: pairs(&scc.inter_edges),
        },
        cycle_removal: CycleRemovalDump {
            dag_edges: pairs(&cyc.dag_edges),
            reversed_edges: pairs(&cyc.reversed_edges),
        },
        dag_unique_edges: pairs(&dag_unique),
        network_simplex: NetworkSimplexDump { ranks },
        hierarchy: HierarchyDump {
            layer_count: proper.layers.len(),
            layer_sizes: proper.layers.iter().map(Vec::len).collect(),
            dummy_count: proper.dummy_count(),
            chain_lengths: proper.chains.iter().map(Vec::len).collect(),
            proper_edge_count: proper.edges.len(),
        },
    };

    println!("{}", serde_json::to_string(&dump)?);
    Ok(())
}
