# Real feedback graph review

## Goal and protocol

Find diagram candidates with visibly different feedback routing across Graphviz dot, Radial, and Torus. This is a visual case-finding study, separate from the pre-existing paper benchmark. Do not use a selected visual slate to estimate or test a population-level crossing effect.

- Inputs are the previous annotated gallery, ELK Ptolemy models, the Camunda BPMN research collection, BPMN MIWG interoperability models, ERP reference EPCs, and PolyBench/C kernel control-flow graphs. Research, interoperability, and compiler benchmark inputs are labeled by source. The new scan includes all BPMN files in the pinned trees and extends the visible graph size range beyond the previous 20–40 window.
- For new inputs use top-level BPMN sequence flows within a process, flattened ELK actor connections, or EPC flow arcs. For the additional CFG family, compile the pinned PolyBench/C kernels to LLVM IR at `-O0` and extract directed basic-block edges with `opt -passes=dot-cfg`. No benchmark code is executed. Remove self-loops, collapse parallel arcs and retain the largest weak component with a deterministic tie break. The archived graph is integer-labeled with sorted edges. Screen 14–65 vertices, up to three arcs per vertex, and at least one directed cycle. Reject graph-isomorphic duplicates after WL hash bucketing.
- Require at least four backward arcs in at least one of dot or Radial. Record both counts so a dot-only example is visible. These are method-specific, not an exact minimum feedback arc set. Draw stage retains all statuses and never introduces a low-backward graph into the comparison PDF.
- To investigate mixed loop lengths, enumerate simple cycles of at most four arcs and find long cycle witnesses from DFS trees rooted at each vertex of cyclic SCCs. Mark a graph when at least two distinct short cycles touch a stored witness of at least eight arcs. Touching means sharing a vertex, not geometric nesting or a proof of the longest cycle. Count reciprocal arcs separately and use the witness to inspect layer span and wrap burden. Reserve up to two thirds of the slate for newly screened inputs, alternating source and witness groups. Keep eligible named cases first.
- In replay use default Torus, benchmark dot, and benchmark Radial. Record the graph fingerprint, exact settings, tool versions, status and quality metrics. Export a PDF comparison slate with one input per row. Cycle marks denote a real witness in the input; their presence is not a claim of readability or of causation.

## Replay

Use the recorded upstream commit in `screening.json` when recreating source checkouts. The source manifest, screen results, and normalized input topology are sufficient to rerun visual comparisons without fetching XML files again.

```sh
PYTHONPATH=src ./theme2026-saku/bin/python experiments/screen_real_feedback.py \
  --existing output/real_feedback_gallery_20261215/prior-inputs.json \
  --camunda /path/to/camunda --miwg /path/to/miwg --elk /path/to/elk \
  --erp /path/to/EPC-EPML-Reference-Model.zip \
  --polybench /path/to/polybench --llvm-bin /path/to/llvm/bin \
  --output output/real_feedback_gallery_screen_replay
PYTHONHASHSEED=0 PYTHONPATH=src ./theme2026-saku/bin/python experiments/render_real_feedback.py \
  output/real_feedback_gallery_20261215/screening.json output/real_feedback_gallery_render_replay
```

Each upstream checkout must be at the revision listed in the saved `source_revisions`. The render phase uses the existing Gurobi license configuration, one solver thread, a 10-second per-ILP limit and a 60-second per-method cap.

## Browser review

Open [the shortlist](../output/real_feedback_gallery_20261215/index.html)
or [the original 167 cases](../output/real-layout-gallery/index.html) directly
in a browser. Search and filters work from local files. The previews are
raster exports of the comparison panels, and each image links to its vector PDF.

To rebuild the page from the saved outputs, run the following from the
repository root with PyMuPDF installed in the project environment.

```sh
./theme2026-saku/bin/python experiments/build_feedback_gallery.py \
  output/real_feedback_gallery_20261215
```

Pass the new render directory to the same command after a replay. The original
gallery and its exploratory follow-up are described in
[the original gallery guide](real_layout_gallery.md).
