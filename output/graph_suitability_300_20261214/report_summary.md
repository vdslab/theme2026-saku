# Graph Suitability Experiment Summary (n <= 300)

- Total cases: 714
- Torus completed (`status == ok`): 709/714
- Torus solver-proven optimal: 597/714

## Family Comparison vs Graphviz dot (`all_ok`)

| Family | Pairs | Layer Ratio (T/D) | Pitch Length Ratio (T/D) | CV Ratio (T/D) | Bends Ratio (T/D) | Crossings Ratio (T/D) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| cyclic_multi | 46 | 0.5195 | 1.0582 | 0.8637 | 0.2891 | 1.3233 |
| dag | 46 | 1.0000 | 2.2173 | 1.0240 | 0.2414 | 1.0000 |
| feedback_layered | 46 | 0.5848 | 1.6289 | 0.9367 | 0.2748 | 1.0960 |
| general_random | 47 | 0.7111 | 1.7491 | 0.9499 | 0.2878 | 1.3712 |
| long_cycle_chords | 49 | 0.8125 | 1.1382 | 0.8082 | 0.5122 | 2.5833 |
| long_cycle_sparse | 46 | 0.5371 | 1.0587 | 0.8012 | 0.2795 | 1.4773 |
| mixed_cycle_dag | 46 | 1.0000 | 0.7882 | 0.7834 | 0.3890 | 0.7708 |
| parallel_cycles | 48 | 0.5497 | 1.1444 | 0.8506 | 0.2843 | 1.2813 |
| real_att | 10 | 1.0000 | 1.4004 | 1.0837 | 0.4248 | 0.9259 |
| real_tfl | 1 | 0.7500 | 0.6615 | 0.0280 | 0.0000 |  |
| scc_chain_equal | 48 | 0.4677 | 1.4460 | 0.7772 | 0.3507 | 2.0501 |
| scc_chain_mixed | 46 | 0.6189 | 1.3781 | 0.8734 | 0.3297 | 1.4494 |
| sweep_chain_count | 27 | 0.4722 | 1.2718 | 0.6599 | 0.3412 | 3.3664 |
| sweep_fold_feedback | 28 | 0.3583 | 0.9670 | 0.3930 | 0.6667 |  |
| sweep_period_mismatch | 32 | 0.5398 | 1.1113 | 0.7328 | 0.3871 | 2.0000 |
| torus_grid | 46 | 0.2609 | 0.2717 | 0.4180 | 0.0189 | 0.5373 |
| ws_random | 47 | 0.5000 | 1.8000 | 0.8412 | 0.4015 | 2.6466 |
| ws_ring | 47 | 1.0000 | 0.6303 | 0.9130 | 0.2818 | 0.3642 |
