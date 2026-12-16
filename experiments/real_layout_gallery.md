# Real Graph Layout Gallery

The gallery renders Graphviz dot, Radial, and Torus on cyclic benchmark inputs
from `output/real_feedback_gallery_20261215/paper-benchmark/input-fingerprints.csv` and screened cyclic public additions.
It excludes DAGs by testing the directed edges of each cleaned graph and
applies a ceiling of three edges per vertex to every gallery input. Open
`output/real-layout-gallery/index.html` directly. The accompanying
`manifest.json` records the inputs, original source links, source checksums for
additions, catalog screening results, layout settings, and rendering statuses.
Gallery metrics are recomputed from the displayed layouts.

With `paper_run` set to your working data directory and `saku_python` to the implementation Python, download the Netzschleuder JSON catalog
and reuse the downloaded real benchmark cache.

```sh
curl --compressed -fSL 'https://networks.skewed.de/api/nets?full=true' \
  -o "$paper_run/netz-catalog.json"
"$saku_python" experiments/fetch_real_gallery_inputs.py \
  --catalog "$paper_run/netz-catalog.json" \
  --cache "$paper_run/netz-gallery-cache" \
  --output "$paper_run/netz-gallery-inputs.json"
MPLBACKEND=Agg OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 \
  "$saku_python" experiments/generate_real_layout_gallery.py \
  --cache "$paper_run/real-inputs" \
  --extra "$paper_run/netz-gallery-inputs.json" --resume --jobs 6 \
  --solve-seconds 10 --case-seconds 175
```

The catalog screen uses public, directed, non-bipartite network entries with
metadata indicating roughly the target component size. Downloads are limited to
raw graphs of at most 80 nodes and 240 edges. OpenStreetMap is sampled by region
to keep one candidate per region. The download pass removes loops and collapses
same-direction parallel edges, keeps the largest weak component, checks for
20–40 vertices, and drops exact duplicates after deterministic relabeling.
Opposite-direction arcs remain distinct. The HTML retains the size filter for previously included benchmark inputs.
All additions have 20–40 vertices.


### Additional Drawing and Process Benchmarks

`fetch_drawing_benchmark_inputs.py --help` lists the local inputs needed to
reproduce the targeted screening. The script reads the GLADOS Graphviz GraphML
archive, the ELK Models Git checkout, and optionally the official Graphviz test
archive, Utrecht North DOT ZIPs, BPMN repositories, and the Fundamentals of BPM
BPMN and EPC archives. Pass its output as `--extra` to the gallery generator.
The catalog input remains available via `--base`. Supply the pre-expansion
gallery manifest via `--existing` to screen against the original benchmark
topologies. The output records the checked ELK revision, source file URLs and
checksums, the selected Ptolemy scope when applicable, and screening counts
for each collection.

The extraction uses the native directed endpoints. In a scoped ELK model,
used boundary ports appear as vertices and child ports map to their owning node.
BPMN graphs use sequence flows within a top-level process. EPC graphs use the
control flows of each individual process. The screening then checks the largest
weak component after removing self-loops and collapsing parallel arcs, applying
the node range, edge ceiling, DAG exclusion and directed isomorphism check.

## Gallery Crossing Search Follow-up

Run these probes from the implementation repository with the implementation
virtual environment and its existing Gurobi WLS configuration. Each output
includes paired measurements, the gallery checksum, and case fingerprints.

```sh
export PYTHONHASHSEED=0 MPLBACKEND=Agg OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
"$saku_python" experiments/measure_gallery_flow_variants.py --output output/real-layout-gallery-studies/gallery-flow-variants
"$saku_python" experiments/measure_gallery_layer_swaps.py --output output/real-layout-gallery-studies/gallery-layer-swaps
"$saku_python" experiments/measure_gallery_flow_variants.py --prescreen-only --output output/real-layout-gallery-studies/gallery-phase-prescreen
"$saku_python" experiments/measure_gallery_flow_variants.py --prescreen-only --all \
  --exclude-settings output/real-layout-gallery-studies/gallery-phase-prescreen/settings.json \
  --exclude-settings output/real-layout-gallery-studies/gallery-layer-swaps/settings.json \
  --output output/real-layout-gallery-studies/gallery-phase-holdout
"$saku_python" experiments/measure_gallery_layer_swaps.py --cyclic-only \
  --selection-settings output/real-layout-gallery-studies/gallery-phase-holdout/settings.json \
  --output output/real-layout-gallery-studies/gallery-phase-budget
```

The phase prescreen evaluates the zero-winding initial crossing count after
projecting each candidate to a common block order. The budget experiment
evaluates finished drawings and reports the best result at each prefix of
one, two, or four extra starts. Its measured extra time includes evaluating
those drawings, while the baseline time measures layout after layering.
The two-layer component exchange leaves every edge directed as supplied and
preserves the layer count and number of horizontal wraps without increasing
the total span. These measurements are exploratory gallery comparisons.
