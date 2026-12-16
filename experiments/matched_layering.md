# Matched layer-assignment experiments

Use 100 graphs, with five seeds in each combination of four existing generators
and 12, 14, 16, 18, or 20 vertices. Each graph has twice as many arcs as vertices.
The run records the full input and feeds each graph to both comparisons.

1. Compare the binary search against a fixed layer count of ceil(sqrt(2n)).
   Compare attained wrap counts, distinguishing certified search solutions and
   fixed-layer optimal solutions from time-limited incumbents.
2. Compare the selected Step 1 assignment against the warm-started linear
   total-span model at the same layer count and wrap budget. Run the same
   downstream pipeline on both assignments. Report paired dummy and geometric
   crossing differences, plus the number of complete pairs and solver status.

Use one solver thread, seed zero, and a three-second cap per solve. Wall time
for each downstream drawing and its evaluation is capped at 30 seconds.
Inspect drawings for the largest crossing decrease and increase. The
settings record SHA-256 fingerprints of the source files before execution
and verify that they are unchanged at completion.

From the repository root, smoke-test before the full run:

    PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_matched_layering.py output/matched_layering_smoke --smoke
    PYTHONPATH=src ./theme2026-saku/bin/python experiments/run_matched_layering.py output/matched_layering_20261215
