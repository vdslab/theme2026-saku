# 論文用図 候補49枚の目視審査記録（2026-12-09）

生成した全49枚の PNG（`output/paper_figures_20261209/png/`）を直接開いて目視審査し、**39枚を採用（Tier 1: 26枚、Tier 2: 13枚）**、**10枚を不採用** とした。

## 審査中に発見・修正した描画課題
1. `cylinder` 条件で上下巻き数 0 固定が効いていなかった問題を修正（`global_sifting._strip_score` をパッチし、`Y-seam = 0` を厳密に再現）。
2. 横長グラフ（`TfL`, `ws_ring` 20/50頂点）が1行4列で潰れる問題を、2×2 / 縦積みレイアウト自動切替で解消。
3. 縦長・過密グラフ（`AquaNet Arctic Seas` 等）でのノード重なりを、最大次元に応じたノード半径自動縮小で軽減。
4. `teaser_student_gov`・`diag_pipeline_*` のサブタイトル重なりを2行化・簡潔表記で解消。
5. `chart_scaling_comprehensive` 右パネルの凡例と折れ線の重なりを右下配置で解消。

## 採否一覧

### A. 概念図・Teaser・手法解説図（採用 9 / 11）
| ID | 判定 | 推奨幅 | 目視所見 |
| --- | --- | --- | --- |
| `diag_flat_torus_concept` | Tier 1 | 2col | `dot` の赤破線（逆行辺）が基本領域と 3x3 展開で一方向に繋がる様子が極めて明快。 |
| `teaser_tfl` | Tier 1 | 2col | 実データ（TfL 47駅）で `dot` の逆行1本が Torus で直線化し 3x3 で綺麗に繋がる。 |
| `teaser_ws_ring_20` | Tier 1 | 2col | 交差 3→1・折れ 42→12・逆行 6→0 の対比と 3x3 展開が美しい。 |
| `teaser_student_gov` | Tier 2 | 2col | 小規模実グラフでの Teaser 候補。`dot` の逆行8本が消え交差も 15→10 に減る。 |
| `diag_pipeline_ws_ring` | Tier 1 | 2col | 4工程の進行が横一列で追いやすい。Step 3 で Y-seam 8→5、Step 4 で Bends 13→12。 |
| `diag_pipeline_scc` | Tier 1 | 2col | Step 2 で交差 58→28、Step 3 で Y-seam 14→4、Step 4 で Bends 33→29 と全工程の効果が出る。 |
| `diag_seam_greedy_counterexample` | Tier 1 | 1col | 6頂点7辺の反例 `(000)` vs `(111)` で `Y-seam: 1→0` が一目で分かる。 |
| `diag_coord_comparison_random` | Tier 1 | 2col | Standard BK (B=43) 対 Unsplit Block BK (B=25) の長辺水平化が鮮明。 |
| `diag_coord_comparison_ws` | Tier 1 | 2col | `ws_ring` 上で LP (bend=1) が B=4 を達成する対比も興味深い。 |
| `teaser_aquanet` | 不採用 | — | 3x3 パネルが縦長で窮屈。4手法比較版 (`real_4m_aquanet_arctic`) の方が優れる。 |
| `diag_pipeline_s27` | 不採用 | — | `s27` は Step 3 と Step 4 が同図になるため、`ws_ring`/`scc` に譲る。 |

### B. 実グラフ事例（採用 12 / 18）
| ID | 判定 | 推奨幅 | 目視所見 |
| --- | --- | --- | --- |
| `real_4m_s27` | Tier 1 | 2col | ISCAS'89 `s27`。Torus (C=3, B=3, R=0) と Cylinder・dot・Radial の差が極めて明瞭。 |
| `real_4m_tfl` | Tier 1 | 2col | TfL 地下鉄。2×2 配置により47駅すべて重なりなく明瞭。 |
| `real_4m_student_gov` | Tier 1 | 2col | `Torus C=10` が `dot C=15`・`Cylinder C=10` に対し最小折れ・逆行0を示す好例。 |
| `real_4m_aquanet_arctic` | Tier 1 | 2col | 単一 SCC 網で `Torus C=26` が `dot C=38` を大きく下回る代表例。ノード自動縮小で可読性確保。 |
| `real_4m_mcgrew` | Tier 1 | 2col | 霊長類/幼児競争網。`B=17` 対 `dot B=57` の見やすさが際立つ。 |
| `real_single_tfl` | Tier 1 | 2col | TfL 単体図。分岐と循環の接続がそのまま論文の導入・ケーススタディに使える。 |
| `real_single_s27` | Tier 1 | 1col | `s27` 単体図。左右境界3本による循環と周辺タイルが最も読みやすい。 |
| `real_4m_north_g20_45` | Tier 1 | 2col | DAG 対照例。逆行0同士でも Y-seam を用いて折れ 63→15 へ削減。 |
| `real_4m_bank_wiring` | Tier 2 | 2col | `B=12` 対 `dot B=34` の小規模社会網。 |
| `real_4m_dutch13_w1` | Tier 2 | 2col | 新規発掘例。`Torus C=3, B=7` vs `dot C=3, B=40`（同交差数で折れ激減）。 |
| `real_4m_gallery_pprof` | Tier 2 | 2col | DAG 対照（gzip）。`Torus C=2, B=9` 対 `dot C=3, B=27`。 |
| `real_limit_dutch9_w2` | Tier 2 | 2col | **限界例**：高密度・少層数では Torus (C=212) が縦長過密になり `dot` (C=58) に劣る。 |
| `real_4m_dutch4_w2` | 不採用 | — | `dutch13_w1` と類似の縦長形状。 |
| `real_4m_aquanet_maspalomas` | 不採用 | — | `aquanet_arctic` の方が Torus 優位幅が大きく見栄えも良い。 |
| `real_4m_itc99_b02_opt` | 不採用 | — | 縦長過密で `s27` や `aquanet_arctic` より読みにくい。 |
| `real_limit_aquanet_salt` | 不採用 | — | 限界例として `real_limit_dutch9_w2` と役割重複。 |
| `real_3x3_student_gov` | 不採用 | — | 縦長 3x3 タイルは余白が大きく単体帯表示の方が実用的。 |
| `real_3x3_aquanet_arctic` | 不採用 | — | 同上、縦長過密で 3x3 展開には不向き。 |

### C. 合成グラフ事例・限界例（採用 8 / 10）
| ID | 判定 | 推奨幅 | 目視所見 |
| --- | --- | --- | --- |
| `synth_4m_ws_ring_20` | Tier 1 | 2col | 円環方向 WS 20頂点。`Torus C=1, B=12` が4手法で圧倒的に綺麗。 |
| `synth_4m_ws_ring_50` | Tier 1 | 2col | 円環方向 WS 50頂点。中規模でも整然とした流れを保ち `dot` より交差・折れが少ない。 |
| `synth_4m_cycle_ring_20` | Tier 1 | 2col | ハミルトン閉路固定＋円環弦。`Torus C=0`（平面無交差）を達成。 |
| `synth_cyl_vs_torus_ws_ring` | Tier 1 | 2col | Cylinder (`Y=0, C=5, B=17`) vs Torus (`Y=5, C=1, B=12`) で第2周期の効用が明確。 |
| `synth_orient_ws_pair` | Tier 1 | 2col | 同一無向 WS 骨格で向きだけ変えた対比。適性条件の視覚的根拠として強力。 |
| `synth_limit_scc_chain_20` | Tier 1 | 2col | **限界例**：`scc_chain` では Cylinder (C=28) よりは良いが `dot` (C=12) より交差増。 |
| `synth_cyl_vs_torus_ws_random` | Tier 2 | 2col | `ws_random` でも第2周期により `C: 21→17` に削減。 |
| `synth_orient_cycle_pair` | Tier 2 | 2col | 閉路固定対照の視覚例（`C=0` 対 `C=19`）。 |
| `synth_3x3_ws_ring_20` | 不採用 | — | `teaser_ws_ring_20` のパネル (c) と重複。 |
| `synth_limit_random_20` | 不採用 | — | 限界例として `synth_limit_scc_chain_20` の方が構造的説明がしやすい。 |

### D. 定量評価チャート（採用 10 / 10）
- `chart_synthetic_4methods` (Tier 1, 2col)
- `chart_cycle_control_slope` (Tier 1, 1col)
- `chart_real_graphs_4methods` (Tier 1, 2col)
- `chart_pipeline_ablation` (Tier 1, 2col)
- `chart_sifting_convergence` (Tier 1, 1col)
- `chart_coordinates_7methods` (Tier 1, 2col)
- `chart_scaling_comprehensive` (Tier 1, 2col)
- `chart_layer_balance_5methods` (Tier 2, 2col)
- `chart_layer_count_tradeoff` (Tier 2, 2col)
- `chart_postproc_decomposition` (Tier 2, 1col)
