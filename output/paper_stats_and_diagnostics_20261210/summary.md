# 論文用追加統計・トレードオフ・フォールバック・スケーリング解析サマリー

## 1. 主要比較の Wilcoxon 符号順位検定（Holm–Bonferroni 補正）と効果量

| Dataset | Subset | Metric | Left vs Right | n | Left Med (IQR) | Right Med (IQR) | p_raw | p_holm | r | Cliff's delta |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| synthetic | all_main | geometric_crossings | torus vs cylinder | 100 | 176.50 (214.75) | 227.50 (264.75) | 1.371e-16 | 4.112e-16 | -0.831 | -0.175 |
| synthetic | all_main | geometric_crossings | torus vs dot | 100 | 176.50 (214.75) | 133.50 (285.75) | 5.134e-04 | 5.134e-04 | 0.355 | 0.110 |
| synthetic | all_main | geometric_crossings | torus vs radial | 100 | 176.50 (214.75) | 131.00 (232.50) | 3.258e-07 | 6.516e-07 | 0.511 | 0.156 |
| synthetic | all_main | bends | torus vs cylinder | 100 | 79.00 (95.00) | 77.00 (94.75) | 3.837e-01 | 3.837e-01 | 0.090 | -0.002 |
| synthetic | all_main | bends | torus vs dot | 100 | 79.00 (95.00) | 218.00 (269.25) | 3.892e-18 | 1.168e-17 | -0.868 | -0.495 |
| synthetic | all_main | bends | torus vs radial | 100 | 79.00 (95.00) | 73.50 (80.75) | 1.255e-01 | 2.510e-01 | 0.156 | 0.037 |
| synthetic | all_main | reverse_direction_edges | torus vs cylinder | 100 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | all_main | reverse_direction_edges | torus vs dot | 100 | 0.00 (0.00) | 12.00 (23.50) | 7.742e-15 | 2.317e-14 | -0.869 | -0.800 |
| synthetic | all_main | reverse_direction_edges | torus vs radial | 100 | 0.00 (0.00) | 11.50 (16.25) | 7.723e-15 | 2.317e-14 | -0.869 | -0.800 |
| synthetic | all_main | y_seam_edges | torus vs cylinder | 100 | 9.00 (9.50) | 0.00 (0.00) | 3.759e-18 | 1.128e-17 | 0.869 | 1.000 |
| synthetic | all_main | y_seam_edges | torus vs dot | 100 | 9.00 (9.50) | 0.00 (0.00) | 3.759e-18 | 1.128e-17 | 0.869 | 1.000 |
| synthetic | all_main | y_seam_edges | torus vs radial | 100 | 9.00 (9.50) | 0.00 (0.00) | 3.759e-18 | 1.128e-17 | 0.869 | 1.000 |
| synthetic | ws_ring | geometric_crossings | torus vs cylinder | 20 | 44.00 (96.25) | 64.50 (135.50) | 1.679e-03 | 1.679e-03 | -0.721 | -0.115 |
| synthetic | ws_ring | geometric_crossings | torus vs dot | 20 | 44.00 (96.25) | 125.00 (343.75) | 1.314e-04 | 3.943e-04 | -0.877 | -0.282 |
| synthetic | ws_ring | geometric_crossings | torus vs radial | 20 | 44.00 (96.25) | 75.00 (200.50) | 2.033e-04 | 4.065e-04 | -0.831 | -0.207 |
| synthetic | ws_ring | bends | torus vs cylinder | 20 | 63.00 (91.00) | 69.00 (92.50) | 6.667e-01 | 6.667e-01 | -0.096 | -0.045 |
| synthetic | ws_ring | bends | torus vs dot | 20 | 63.00 (91.00) | 203.50 (322.00) | 1.907e-06 | 5.722e-06 | -0.877 | -0.588 |
| synthetic | ws_ring | bends | torus vs radial | 20 | 63.00 (91.00) | 78.00 (88.50) | 8.770e-05 | 1.754e-04 | -0.877 | -0.235 |
| synthetic | ws_ring | reverse_direction_edges | torus vs cylinder | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | ws_ring | reverse_direction_edges | torus vs dot | 20 | 0.00 (0.00) | 23.00 (29.50) | 8.782e-05 | 2.635e-04 | -0.877 | -1.000 |
| synthetic | ws_ring | reverse_direction_edges | torus vs radial | 20 | 0.00 (0.00) | 14.50 (22.25) | 8.832e-05 | 2.635e-04 | -0.877 | -1.000 |
| synthetic | ws_ring | y_seam_edges | torus vs cylinder | 20 | 8.50 (11.25) | 0.00 (0.00) | 8.695e-05 | 2.609e-04 | 0.878 | 1.000 |
| synthetic | ws_ring | y_seam_edges | torus vs dot | 20 | 8.50 (11.25) | 0.00 (0.00) | 8.695e-05 | 2.609e-04 | 0.878 | 1.000 |
| synthetic | ws_ring | y_seam_edges | torus vs radial | 20 | 8.50 (11.25) | 0.00 (0.00) | 8.695e-05 | 2.609e-04 | 0.878 | 1.000 |
| synthetic | ws_random | geometric_crossings | torus vs cylinder | 20 | 163.50 (347.50) | 232.00 (392.75) | 2.928e-04 | 8.784e-04 | -0.810 | -0.217 |
| synthetic | ws_random | geometric_crossings | torus vs dot | 20 | 163.50 (347.50) | 104.50 (224.75) | 3.755e-03 | 3.755e-03 | 0.665 | 0.217 |
| synthetic | ws_random | geometric_crossings | torus vs radial | 20 | 163.50 (347.50) | 109.00 (192.75) | 3.381e-04 | 8.784e-04 | 0.801 | 0.245 |
| synthetic | ws_random | bends | torus vs cylinder | 20 | 77.50 (85.00) | 79.00 (80.25) | 8.265e-01 | 1.000e+00 | -0.052 | 0.007 |
| synthetic | ws_random | bends | torus vs dot | 20 | 77.50 (85.00) | 194.00 (253.75) | 8.845e-05 | 2.653e-04 | -0.877 | -0.425 |
| synthetic | ws_random | bends | torus vs radial | 20 | 77.50 (85.00) | 77.50 (82.00) | 6.866e-01 | 1.000e+00 | -0.093 | -0.030 |
| synthetic | ws_random | reverse_direction_edges | torus vs cylinder | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | ws_random | reverse_direction_edges | torus vs dot | 20 | 0.00 (0.00) | 21.00 (34.75) | 8.820e-05 | 2.635e-04 | -0.877 | -1.000 |
| synthetic | ws_random | reverse_direction_edges | torus vs radial | 20 | 0.00 (0.00) | 14.00 (16.75) | 8.782e-05 | 2.635e-04 | -0.877 | -1.000 |
| synthetic | ws_random | y_seam_edges | torus vs cylinder | 20 | 7.50 (5.00) | 0.00 (0.00) | 8.708e-05 | 2.612e-04 | 0.877 | 1.000 |
| synthetic | ws_random | y_seam_edges | torus vs dot | 20 | 7.50 (5.00) | 0.00 (0.00) | 8.708e-05 | 2.612e-04 | 0.877 | 1.000 |
| synthetic | ws_random | y_seam_edges | torus vs radial | 20 | 7.50 (5.00) | 0.00 (0.00) | 8.708e-05 | 2.612e-04 | 0.877 | 1.000 |
| synthetic | scc_chain | geometric_crossings | torus vs cylinder | 20 | 188.00 (374.50) | 247.50 (412.75) | 8.845e-05 | 2.642e-04 | -0.877 | -0.318 |
| synthetic | scc_chain | geometric_crossings | torus vs dot | 20 | 188.00 (374.50) | 107.00 (275.75) | 8.807e-05 | 2.642e-04 | 0.877 | 0.360 |
| synthetic | scc_chain | geometric_crossings | torus vs radial | 20 | 188.00 (374.50) | 132.50 (327.75) | 1.678e-04 | 2.642e-04 | 0.768 | 0.310 |
| synthetic | scc_chain | bends | torus vs cylinder | 20 | 81.50 (75.50) | 81.00 (73.25) | 6.151e-01 | 6.151e-01 | 0.118 | 0.003 |
| synthetic | scc_chain | bends | torus vs dot | 20 | 81.50 (75.50) | 201.00 (207.50) | 8.832e-05 | 2.650e-04 | -0.877 | -0.393 |
| synthetic | scc_chain | bends | torus vs radial | 20 | 81.50 (75.50) | 75.00 (75.50) | 3.256e-03 | 6.513e-03 | 0.694 | 0.135 |
| synthetic | scc_chain | reverse_direction_edges | torus vs cylinder | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | scc_chain | reverse_direction_edges | torus vs dot | 20 | 0.00 (0.00) | 12.00 (5.25) | 8.487e-05 | 2.546e-04 | -0.879 | -1.000 |
| synthetic | scc_chain | reverse_direction_edges | torus vs radial | 20 | 0.00 (0.00) | 13.00 (6.25) | 8.733e-05 | 2.546e-04 | -0.877 | -1.000 |
| synthetic | scc_chain | y_seam_edges | torus vs cylinder | 20 | 8.00 (11.25) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | scc_chain | y_seam_edges | torus vs dot | 20 | 8.00 (11.25) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | scc_chain | y_seam_edges | torus vs radial | 20 | 8.00 (11.25) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | random | geometric_crossings | torus vs cylinder | 20 | 195.50 (371.75) | 262.50 (499.75) | 1.111e-04 | 3.096e-04 | -0.864 | -0.242 |
| synthetic | random | geometric_crossings | torus vs dot | 20 | 195.50 (371.75) | 137.00 (313.25) | 1.674e-04 | 3.096e-04 | 0.863 | 0.333 |
| synthetic | random | geometric_crossings | torus vs radial | 20 | 195.50 (371.75) | 146.00 (341.75) | 1.032e-04 | 3.096e-04 | 0.868 | 0.338 |
| synthetic | random | bends | torus vs cylinder | 20 | 85.00 (75.50) | 85.00 (73.75) | 3.968e-01 | 3.968e-01 | 0.194 | 0.013 |
| synthetic | random | bends | torus vs dot | 20 | 85.00 (75.50) | 237.50 (227.00) | 8.845e-05 | 2.653e-04 | -0.877 | -0.465 |
| synthetic | random | bends | torus vs radial | 20 | 85.00 (75.50) | 76.00 (76.00) | 1.091e-02 | 2.181e-02 | 0.569 | 0.150 |
| synthetic | random | reverse_direction_edges | torus vs cylinder | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | random | reverse_direction_edges | torus vs dot | 20 | 0.00 (0.00) | 27.50 (31.25) | 8.820e-05 | 2.631e-04 | -0.877 | -1.000 |
| synthetic | random | reverse_direction_edges | torus vs radial | 20 | 0.00 (0.00) | 14.50 (22.00) | 8.770e-05 | 2.631e-04 | -0.877 | -1.000 |
| synthetic | random | y_seam_edges | torus vs cylinder | 20 | 11.50 (12.50) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | random | y_seam_edges | torus vs dot | 20 | 11.50 (12.50) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | random | y_seam_edges | torus vs radial | 20 | 11.50 (12.50) | 0.00 (0.00) | 8.733e-05 | 2.620e-04 | 0.877 | 1.000 |
| synthetic | dag | geometric_crossings | torus vs cylinder | 20 | 182.00 (421.00) | 220.50 (408.50) | 1.335e-05 | 4.005e-05 | -0.843 | -0.250 |
| synthetic | dag | geometric_crossings | torus vs dot | 20 | 182.00 (421.00) | 184.00 (423.75) | 2.046e-01 | 2.046e-01 | 0.291 | 0.043 |
| synthetic | dag | geometric_crossings | torus vs radial | 20 | 182.00 (421.00) | 154.00 (348.75) | 2.533e-04 | 5.066e-04 | 0.818 | 0.255 |
| synthetic | dag | bends | torus vs cylinder | 20 | 74.50 (80.75) | 75.50 (78.00) | 3.230e-01 | 3.230e-01 | 0.227 | 0.028 |
| synthetic | dag | bends | torus vs dot | 20 | 74.50 (80.75) | 223.50 (196.50) | 8.820e-05 | 2.646e-04 | -0.877 | -0.507 |
| synthetic | dag | bends | torus vs radial | 20 | 74.50 (80.75) | 70.00 (74.00) | 4.743e-04 | 9.486e-04 | 0.781 | 0.135 |
| synthetic | dag | reverse_direction_edges | torus vs cylinder | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | dag | reverse_direction_edges | torus vs dot | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | dag | reverse_direction_edges | torus vs radial | 20 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| synthetic | dag | y_seam_edges | torus vs cylinder | 20 | 10.50 (11.50) | 0.00 (0.00) | 8.782e-05 | 2.635e-04 | 0.877 | 1.000 |
| synthetic | dag | y_seam_edges | torus vs dot | 20 | 10.50 (11.50) | 0.00 (0.00) | 8.782e-05 | 2.635e-04 | 0.877 | 1.000 |
| synthetic | dag | y_seam_edges | torus vs radial | 20 | 10.50 (11.50) | 0.00 (0.00) | 8.782e-05 | 2.635e-04 | 0.877 | 1.000 |
| real | all | geometric_crossings | torus vs cylinder | 83 | 30.00 (79.00) | 47.00 (113.00) | 1.071e-10 | 3.214e-10 | -0.795 | -0.132 |
| real | all | geometric_crossings | torus vs dot | 83 | 30.00 (79.00) | 15.00 (42.50) | 3.021e-04 | 3.021e-04 | 0.432 | 0.172 |
| real | all | geometric_crossings | torus vs radial | 83 | 30.00 (79.00) | 19.00 (44.50) | 1.506e-08 | 3.013e-08 | 0.719 | 0.193 |
| real | all | bends | torus vs cylinder | 83 | 24.00 (28.50) | 25.00 (29.50) | 4.081e-02 | 4.081e-02 | -0.273 | -0.013 |
| real | all | bends | torus vs dot | 83 | 24.00 (28.50) | 84.00 (103.00) | 3.659e-15 | 1.098e-14 | -0.869 | -0.621 |
| real | all | bends | torus vs radial | 83 | 24.00 (28.50) | 18.00 (23.50) | 2.516e-09 | 5.032e-09 | 0.718 | 0.147 |
| real | all | reverse_direction_edges | torus vs cylinder | 83 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| real | all | reverse_direction_edges | torus vs dot | 83 | 0.00 (0.00) | 1.00 (10.00) | 7.353e-09 | 2.206e-08 | -0.872 | -0.530 |
| real | all | reverse_direction_edges | torus vs radial | 83 | 0.00 (0.00) | 1.00 (8.50) | 7.381e-09 | 2.206e-08 | -0.872 | -0.530 |
| real | all | y_seam_edges | torus vs cylinder | 83 | 3.00 (3.00) | 0.00 (0.00) | 4.435e-13 | 1.330e-12 | 0.872 | 0.831 |
| real | all | y_seam_edges | torus vs dot | 83 | 3.00 (3.00) | 0.00 (0.00) | 4.435e-13 | 1.330e-12 | 0.872 | 0.831 |
| real | all | y_seam_edges | torus vs radial | 83 | 3.00 (3.00) | 0.00 (0.00) | 4.435e-13 | 1.330e-12 | 0.872 | 0.831 |
| real | cyclic | geometric_crossings | torus vs cylinder | 44 | 64.50 (97.00) | 77.50 (175.25) | 1.470e-06 | 2.940e-06 | -0.781 | -0.185 |
| real | cyclic | geometric_crossings | torus vs dot | 44 | 64.50 (97.00) | 20.00 (48.75) | 7.357e-06 | 7.357e-06 | 0.692 | 0.362 |
| real | cyclic | geometric_crossings | torus vs radial | 44 | 64.50 (97.00) | 24.00 (51.75) | 2.581e-07 | 7.744e-07 | 0.805 | 0.355 |
| real | cyclic | bends | torus vs cylinder | 44 | 36.50 (29.25) | 35.50 (26.25) | 1.553e-01 | 1.553e-01 | -0.255 | -0.013 |
| real | cyclic | bends | torus vs dot | 44 | 36.50 (29.25) | 113.50 (103.75) | 7.609e-09 | 2.283e-08 | -0.871 | -0.733 |
| real | cyclic | bends | torus vs radial | 44 | 36.50 (29.25) | 21.50 (24.75) | 5.610e-07 | 1.122e-06 | 0.782 | 0.257 |
| real | cyclic | reverse_direction_edges | torus vs cylinder | 44 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| real | cyclic | reverse_direction_edges | torus vs dot | 44 | 0.00 (0.00) | 10.00 (11.75) | 7.353e-09 | 2.206e-08 | -0.872 | -1.000 |
| real | cyclic | reverse_direction_edges | torus vs radial | 44 | 0.00 (0.00) | 8.00 (11.50) | 7.381e-09 | 2.206e-08 | -0.872 | -1.000 |
| real | cyclic | y_seam_edges | torus vs cylinder | 44 | 3.00 (4.00) | 0.00 (0.00) | 2.339e-07 | 7.016e-07 | 0.874 | 0.795 |
| real | cyclic | y_seam_edges | torus vs dot | 44 | 3.00 (4.00) | 0.00 (0.00) | 2.339e-07 | 7.016e-07 | 0.874 | 0.795 |
| real | cyclic | y_seam_edges | torus vs radial | 44 | 3.00 (4.00) | 0.00 (0.00) | 2.339e-07 | 7.016e-07 | 0.874 | 0.795 |
| real | dag | geometric_crossings | torus vs cylinder | 39 | 9.00 (35.50) | 15.00 (45.50) | 3.708e-06 | 1.112e-05 | -0.874 | -0.107 |
| real | dag | geometric_crossings | torus vs dot | 39 | 9.00 (35.50) | 8.00 (40.00) | 2.771e-01 | 2.771e-01 | -0.205 | -0.016 |
| real | dag | geometric_crossings | torus vs radial | 39 | 9.00 (35.50) | 7.00 (30.00) | 4.139e-02 | 8.277e-02 | 0.445 | 0.039 |
| real | dag | bends | torus vs cylinder | 39 | 12.00 (23.50) | 12.00 (23.50) | 1.714e-01 | 1.714e-01 | -0.274 | -0.030 |
| real | dag | bends | torus vs dot | 39 | 12.00 (23.50) | 46.00 (70.00) | 7.728e-08 | 2.318e-07 | -0.872 | -0.612 |
| real | dag | bends | torus vs radial | 39 | 12.00 (23.50) | 10.00 (19.00) | 1.334e-03 | 2.667e-03 | 0.606 | 0.053 |
| real | dag | reverse_direction_edges | torus vs cylinder | 39 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| real | dag | reverse_direction_edges | torus vs dot | 39 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| real | dag | reverse_direction_edges | torus vs radial | 39 | 0.00 (0.00) | 0.00 (0.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| real | dag | y_seam_edges | torus vs cylinder | 39 | 2.00 (3.00) | 0.00 (0.00) | 3.256e-07 | 9.768e-07 | 0.876 | 0.872 |
| real | dag | y_seam_edges | torus vs dot | 39 | 2.00 (3.00) | 0.00 (0.00) | 3.256e-07 | 9.768e-07 | 0.876 | 0.872 |
| real | dag | y_seam_edges | torus vs radial | 39 | 2.00 (3.00) | 0.00 (0.00) | 3.256e-07 | 9.768e-07 | 0.876 | 0.872 |
| ablation | all | geometric_crossings | full vs fixed_layers | 40 | 28.50 (144.00) | 54.50 (141.50) | 1.093e-02 | 5.465e-02 | -0.450 | -0.113 |
| ablation | all | geometric_crossings | full vs no_balance | 40 | 28.50 (144.00) | 34.00 (168.75) | 5.794e-05 | 3.476e-04 | -0.711 | -0.200 |
| ablation | all | geometric_crossings | full vs diff_square | 40 | 28.50 (144.00) | 31.00 (142.25) | 1.078e-01 | 4.314e-01 | -0.289 | -0.049 |
| ablation | all | geometric_crossings | full vs no_warm_start | 40 | 28.50 (144.00) | 28.50 (146.25) | 1.270e-01 | 4.314e-01 | -0.382 | -0.034 |
| ablation | all | geometric_crossings | full vs no_sifting | 40 | 28.50 (144.00) | 147.00 (533.50) | 3.563e-08 | 2.494e-07 | -0.871 | -0.527 |
| ablation | all | geometric_crossings | full vs no_dp | 40 | 28.50 (144.00) | 28.50 (144.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| ablation | all | geometric_crossings | full vs standard_bk | 40 | 28.50 (144.00) | 28.50 (144.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| ablation | all | y_seam_edges | full vs fixed_layers | 40 | 5.00 (5.00) | 5.50 (6.25) | 3.642e-01 | 1.000e+00 | -0.175 | -0.073 |
| ablation | all | y_seam_edges | full vs no_balance | 40 | 5.00 (5.00) | 4.50 (5.25) | 9.917e-01 | 1.000e+00 | 0.002 | -0.004 |
| ablation | all | y_seam_edges | full vs diff_square | 40 | 5.00 (5.00) | 4.50 (5.00) | 7.024e-01 | 1.000e+00 | 0.076 | -0.001 |
| ablation | all | y_seam_edges | full vs no_warm_start | 40 | 5.00 (5.00) | 5.00 (5.25) | 8.564e-01 | 1.000e+00 | -0.055 | -0.006 |
| ablation | all | y_seam_edges | full vs no_sifting | 40 | 5.00 (5.00) | 0.00 (0.00) | 3.339e-08 | 2.337e-07 | 0.873 | 1.000 |
| ablation | all | y_seam_edges | full vs no_dp | 40 | 5.00 (5.00) | 19.00 (13.00) | 3.524e-08 | 2.337e-07 | -0.872 | -0.916 |
| ablation | all | y_seam_edges | full vs standard_bk | 40 | 5.00 (5.00) | 5.00 (5.00) | 1.000e+00 | 1.000e+00 | 0.000 | 0.000 |
| ablation | all | bends | full vs fixed_layers | 40 | 32.00 (41.50) | 39.50 (41.25) | 1.322e-01 | 2.644e-01 | 0.284 | 0.062 |
| ablation | all | bends | full vs no_balance | 40 | 32.00 (41.50) | 37.50 (48.50) | 5.601e-07 | 2.801e-06 | -0.858 | -0.240 |
| ablation | all | bends | full vs diff_square | 40 | 32.00 (41.50) | 33.00 (46.50) | 6.655e-06 | 1.996e-05 | -0.809 | -0.171 |
| ablation | all | bends | full vs no_warm_start | 40 | 32.00 (41.50) | 32.00 (44.00) | 7.033e-01 | 7.033e-01 | 0.092 | -0.013 |
| ablation | all | bends | full vs no_sifting | 40 | 32.00 (41.50) | 37.50 (47.25) | 1.778e-07 | 1.067e-06 | -0.847 | -0.209 |
| ablation | all | bends | full vs no_dp | 40 | 32.00 (41.50) | 33.00 (45.00) | 7.999e-07 | 3.200e-06 | -0.801 | -0.104 |
| ablation | all | bends | full vs standard_bk | 40 | 32.00 (41.50) | 48.00 (69.50) | 8.306e-08 | 5.814e-07 | -0.858 | -0.300 |

## 2. 逆行辺排除 vs 境界通過の直接トレードオフ

| Dataset | Subset | n_pos_rev | Rev(dot) Med | X+Y Seam Med | X/Rev Med (IQR) | Y/Rev Med (IQR) | (X+Y)/Rev Med (IQR) | Pooled (X+Y)/Rev |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| synthetic | all_main | 80/100 | 16.0 | 20.0 | 0.50 (0.32) | 0.43 (0.44) | 0.97 (0.60) | 0.836 |
| synthetic | ws_ring | 20/20 | 23.0 | 16.5 | 0.30 (0.16) | 0.27 (0.35) | 0.68 (0.37) | 0.561 |
| synthetic | ws_random | 20/20 | 21.0 | 19.5 | 0.47 (0.11) | 0.31 (0.20) | 0.77 (0.34) | 0.688 |
| synthetic | scc_chain | 20/20 | 12.0 | 18.5 | 0.76 (0.12) | 0.66 (0.43) | 1.44 (0.42) | 1.643 |
| synthetic | random | 20/20 | 27.5 | 24.0 | 0.51 (0.16) | 0.48 (0.34) | 0.97 (0.46) | 0.904 |
| synthetic | dag | 0/20 | nan | nan | nan (nan) | nan (nan) | nan (nan) | nan |
| synthetic | all_cycle_control | 32/32 | 24.5 | 21.0 | 0.46 (0.24) | 0.39 (0.21) | 0.80 (0.38) | 0.705 |
| synthetic | cycle_ring | 16/16 | 15.5 | 14.0 | 0.34 (0.21) | 0.43 (0.33) | 0.82 (0.63) | 0.639 |
| synthetic | cycle_random | 16/16 | 26.0 | 24.5 | 0.55 (0.19) | 0.27 (0.15) | 0.79 (0.26) | 0.749 |
| real | all | 44/83 | 10.0 | 12.0 | 0.86 (0.50) | 0.17 (0.47) | 1.00 (0.24) | 1.000 |
| real | cyclic | 44/44 | 10.0 | 12.0 | 0.86 (0.50) | 0.17 (0.47) | 1.00 (0.24) | 1.000 |
| real | dag | 0/39 | nan | nan | nan (nan) | nan (nan) | nan (nan) | nan |

## 3. 全データでの joint -> legacy フォールバック率

| Dataset | Subset | Completed | Legacy Fallback | Rate (%) |
| --- | --- | ---: | ---: | ---: |
| synthetic | all_synthetic_132 | 132 | 5 | 3.79% |
| synthetic | main_100 | 100 | 4 | 4.00% |
| synthetic | cycle_control_32 | 32 | 1 | 3.12% |
| synthetic | family_cycle_random | 16 | 1 | 6.25% |
| synthetic | family_cycle_ring | 16 | 0 | 0.00% |
| synthetic | family_dag | 20 | 0 | 0.00% |
| synthetic | family_random | 20 | 1 | 5.00% |
| synthetic | family_scc_chain | 20 | 1 | 5.00% |
| synthetic | family_ws_random | 20 | 1 | 5.00% |
| synthetic | family_ws_ring | 20 | 1 | 5.00% |
| real | all_real_83 | 83 | 1 | 1.20% |
| real | category_cyclic | 44 | 1 | 2.27% |
| real | category_dag | 39 | 0 | 0.00% |
| ablation | ablation_full_40 | 40 | 3 | 7.50% |
| ablation | variant_diff_square | 40 | 1 | 2.50% |
| ablation | variant_fixed_layers | 40 | 4 | 10.00% |
| ablation | variant_no_balance | 40 | 2 | 5.00% |
| ablation | variant_no_dp | 40 | 0 | 0.00% |
| ablation | variant_no_sifting | 40 | 0 | 0.00% |
| ablation | variant_no_warm_start | 40 | 3 | 7.50% |
| ablation | variant_standard_bk | 40 | 0 | 0.00% |
| balance_supplement | diff_40 | 40 | 3 | 7.50% |
| coords_supplement | unsplit_bbk_40 | 40 | 3 | 7.50% |
| scaling_merged | scaling_merged_ok | 87 | 1 | 1.15% |
| scaling_sparse | scaling_sparse_ok | 24 | 2 | 8.33% |

### フォールバック発生ケース一覧

- `synthetic` / `random-20-2-1003` (V=20, E=40): seam=legacy, cross=21, X=3, Y=7
- `synthetic` / `cycle_random-20-2-2002` (V=20, E=40): seam=legacy, cross=23, X=7, Y=5
- `synthetic` / `ws_ring-20-4-1002` (V=20, E=80): seam=legacy, cross=74, X=11, Y=26
- `synthetic` / `scc_chain-50-2-1003` (V=50, E=100): seam=legacy, cross=151, X=10, Y=16
- `synthetic` / `ws_random-50-2-1004` (V=50, E=100): seam=legacy, cross=105, X=11, Y=15
- `real` / `dutch_classrooms-school22-w1` (V=39, E=75): seam=legacy, cross=163, X=14, Y=23
- `ablation` / `random-20-2-1003` (V=20, E=40): seam=legacy, cross=21, X=3, Y=7
- `ablation` / `scc_chain-50-2-1003` (V=50, E=100): seam=legacy, cross=151, X=10, Y=16
- `ablation` / `ws_random-50-2-1004` (V=50, E=100): seam=legacy, cross=105, X=11, Y=15
- `scaling_merged` / `ws_ring-80-2-4001` (V=80, E=160): seam=legacy, cross=, X=, Y=
- `scaling_sparse` / `ws_ring_p015-150-2-5001` (V=150, E=300): seam=legacy, cross=, X=, Y=
- `scaling_sparse` / `ws_ring_p015-150-2-5002` (V=150, E=300): seam=legacy, cross=, X=, Y=

## 4. 合成 132 件の最適未確定 1/132 件診断

- 該当グラフ: `random-50-4-1003` (V=50, E=200, L=20, T=35)
- Step 1 (`find_minimum_configuration`): CSV 上 `step1_optimal=True`（採用解 `L=20, T=35` は最適確定；二分探索の途中プローブ 7 回の中に 10s 到達あり、最大 10.000s）
- Step 2 (`Torus_Balance_Diff`, 10s 上限): CSV 上 `step2_optimal=False`。status=TIME_LIMIT, runtime=10.000s, ObjVal=1114.00, ObjBound=873.00, MIPGap=21.63%, nodes=2082
- Step 2 (参考 60s 上限): status=OPTIMAL, runtime=11.484s, ObjVal=1114.00, ObjBound=1114.00, MIPGap=0.00%, nodes=3284（10s 時点で既に最適目的値 1114 に到達済み）

## 5. |V ∪ B| 対 Global Sifting 計算時間のスケーリング

| Subset | n | |V ∪ B| range | Sifting (s) range | Share Med (IQR) | Pearson r | Spearman rho | alpha (95% CI) | R^2 (|V∪B|) | R^2 (|V∪B|*seg) |
| --- | ---: | --- | --- | --- | ---: | ---: | --- | ---: | ---: |
| merged_all | 87 | 45..992 | 0.0101..64.67 | 0.889 (0.316) | 0.657 | 0.790 | 2.13 [1.80, 2.45] | 0.663 | 0.675 |
| merged_ws_ring | 24 | 56..925 | 0.0101..20.51 | 0.348 (0.376) | 0.891 | 0.935 | 2.50 [2.17, 2.83] | 0.919 | 0.929 |
| merged_scc_chain | 21 | 77..989 | 0.2095..64.67 | 0.892 (0.213) | 0.941 | 0.943 | 2.53 [2.13, 2.93] | 0.902 | 0.915 |
| merged_random | 21 | 45..992 | 0.2121..56.27 | 0.915 (0.085) | 0.945 | 0.975 | 2.03 [1.84, 2.23] | 0.962 | 0.967 |
| merged_dag | 21 | 55..498 | 0.2500..46.99 | 0.980 (0.049) | 0.907 | 0.943 | 2.64 [2.37, 2.91] | 0.956 | 0.962 |
| sparse_large_all | 24 | 200..3493 | 0.0077..82.63 | 0.211 (0.403) | 0.887 | 0.900 | 3.47 [2.59, 4.34] | 0.755 | 0.703 |
| sparse_ws_ring_p000 | 10 | 200..1000 | 0.0077..0.08 | 0.000 (0.000) | 0.992 | 0.985 | 1.45 [1.40, 1.50] | 0.998 | 0.998 |
| sparse_ws_ring_p005 | 8 | 281..3493 | 0.0603..69.95 | 0.386 (0.121) | 0.920 | 0.976 | 2.62 [2.16, 3.09] | 0.969 | 0.966 |
| sparse_ws_ring_p015 | 6 | 504..2728 | 1.4470..82.63 | 0.483 (0.337) | 0.990 | 0.943 | 2.30 [1.60, 3.01] | 0.954 | 0.953 |
| combined_all | 111 | 45..3493 | 0.0077..82.63 | 0.723 (0.593) | 0.617 | 0.576 | 1.48 [1.04, 1.93] | 0.284 | 0.261 |
