"""Japanese descriptions of the node and edge semantics in the layout gallery."""

FAMILIES = {
    "elk_ptolemy": "Eclipse Layout Kernel が描画評価に使う Ptolemy II の平坦化モデル。アクターやモデル構成要素がノード、ポート間の信号接続が有向辺。",
    "elk_ptolemy_scope": "Eclipse Layout Kernel の階層 Ptolemy II モデルから、ひとつの図の階層を抽出したもの。構成要素と使用される境界ポートがノード、同じ階層で定義された接続が辺。",
    "utrecht_north": "ユトレヒト大学の階層描画教材に掲載された North ベンチマークの有向入力。元の DOT に記録された辺の向きを使う。",
    "glados_graphviz": "GLADOS に収録された Graphviz の描画用入力。ノードと辺の意味は入力ごとに異なる。",
    "graphviz_tests": "Graphviz の描画テストに使われる有向入力。元の DOT のトポロジーを使う。",
    "bpmn_layout": "BPMN 自動描画ライブラリの評価用プロセス。活動・イベント・分岐点がノード、処理順を表すシーケンスフローが辺。",
    "bpmn_research": "Camunda の研究用業務プロセス課題の模範図。活動・イベント・分岐点がノード、処理順を表すシーケンスフローが辺。",
    "bpmn_textbook": "Fundamentals of Business Process Management の教科書に付属する BPMN プロセス図。活動・イベント・分岐点がノード、シーケンスフローが辺。",
    "erp_epc": "ERP 参照モデルのイベント駆動プロセスチェーン。イベント・作業・論理分岐がノード、処理の制御フローが辺。",
    "accounting_firm": "会計事務所の職員がノード。辺は回答者が申告した職場での社会的な関係。",
    "ant_dominance": "同じコロニーのアリの個体がノード。辺は観察された個体間の優劣関係。",
    "aquanet": "各水域・湿地の食物網。ノードは生物群や有機物などの区画、辺は摂食や残渣への移行を含む区画間の物質の流れ。",
    "bank_wiring_room": "シカゴのホーソン工場の配線作業室。作業員がノードで、辺は作業上の援助や仕事をめぐる関係。",
    "biogrid": "指定生物種の BioGRID に収録された実験報告由来の相互作用。ノードは遺伝子・タンパク質に対応し、辺は配布データ上の相互作用。",
    "bnlearn": "ベイジアンネットワークの参照モデル。ノードは確率変数で、辺は条件付き分布で参照する親変数から子変数へ向かう。",
    "caviar": "Project Caviar の捜査資料に基づく通信ネットワーク。ノードは関係者、辺は各観測期間に記録された通信。",
    "ciel": "Ciel の関係者間通信。ノードは個人、辺は資料から再構成された通信関係。",
    "cocaine_dealing_nyc": "ニューヨークの組織を対象にした通信研究。ノードは個人、辺は記録から復元された情報伝達。",
    "cptond_china_transit": "中国の各地域の公共交通網。停留所がノードで、路線上で隣り合う停留所間の進行方向が辺。",
    "dining_table": "寄宿施設での食卓相手の選好。ノードは回答者、辺は同席したいと指名した相手へ向かう。",
    "dom": "文献に掲載された動物集団の優劣ネットワーク。ノードは個体、辺は集団内で記録された優劣の関係。",
    "domestic_terror_web": "研究用に収集されたウェブサイト間リンクのデータ。サイトがノード、あるサイトから別のサイトへのリンクが辺。",
    "dutch_classrooms": "オランダの中等学校で調査した情緒的支援。生徒がノード、辺は支援を受ける・与える相手としての指名。名前の w1・w2 は調査時点。",
    "dutch_criticism": "1976年のオランダの作家・批評家がノード。雑誌などで評を述べた人から、評された作品の著者へ辺が向かう。",
    "dutch_school": "オランダの中学校の学級で、複数時点に観測した友人指名。生徒がノード、指名した相手への向きが辺。",
    "foodweb_ulanowicz": "Ulanowicz らがまとめた生態系の炭素フロー。生物群や有機物の区画がノード、区画間の炭素移動が辺。",
    "galesburg_physicians": "米国イリノイ州ゲイルズバーグの医師がノード。辺は個人的な友人または医療について議論する相手としての指名。",
    "heroin_dealing_nyc": "ニューヨークの組織についての通信記録。ノードは個人、辺は配布元で定義された情報伝達。",
    "iscas89_circuits": "ISCAS’89 の逐次論理回路ベンチマーク。ノードは回路の端子や素子、辺は信号の依存方向。",
    "itc99": "ITC’99 のデジタル回路ベンチマーク。ノードは回路要素、辺は信号の依存方向。opt は最適化版、C は組合せ回路版。",
    "kansas_sar": "米国カンザス州の捜索救助に参加した機関がノード。辺は警察・消防・救助隊などの機関間で記録された通信。",
    "kapferer_tailor": "ザンビアの仕立屋で働く人がノード。辺は仕事や援助に関する関わりで、末尾の数字が観測時点。",
    "mangal": "Mangal が文献から集めた生態系の相互作用。生物分類群などがノードで、この有向ネットワークの辺は文献で記録された生物間相互作用。",
    "matpower": "MATPOWER の電力系統モデル。ノードは母線や接続点、辺は送電線・変圧器の配布データ上の from→to 接続。",
    "mcgrew_preschool": "オックスフォードの就学前施設で観察した子どもがノード。玩具をめぐる競争で獲得した子どもから相手へ辺が向かう。",
    "modern_math": "米国ペンシルベニア州の教育行政担当者がノード。辺は新しい数学教育法の普及調査での友人指名。",
    "moreno_sociograms": "Moreno と Jennings による学年別ソシオグラム。児童・生徒がノードで、隣に座りたい相手を指名する辺がある。",
    "moreno_taro": "パプアのオロカイヴァの村で観察された贈答。世帯がノード、タロイモをやり取りする世帯間の関係が辺。配布形式の向きを使用。",
    "mouse_visual_cortex": "マウス一次視覚皮質の電子顕微鏡データの部分集合。ノードは神経細胞や標的の断片。辺はシナプス前の錐体細胞からシナプス後の標的へ向かう。",
    "north": "AT&T／North のグラフ描画ベンチマーク。配布グラフの頂点と有向辺を使用。各ファイルの実世界でのノード・辺の意味は出典に記載がない。",
    "ocds_procurement": "公開調達の契約データ。ノードは発注機関と供給者で、辺は発注機関から契約相手の供給者へ向かう。",
    "openstreetmap": "OpenStreetMap contributors による地図から構成した米国各地の道路網。交差点や道路端点がノード、走行方向付きの道路区間が辺。",
    "parker_asher_classrooms": "小学生の学級で調査した仲間関係。ノードは児童で、辺は回答における相手の指名。",
    "parlnet": "議員がノード。議案を共同提出した議員から、その議案の筆頭提出者へ辺が向かう。",
    "powerplant_bayesian": "石炭火力発電所の異常検知を想定したベイジアンネットワーク。ノードはセンサー計測値を離散化した変数、辺は条件付き依存。",
    "sep_hyperlinks": "Stanford Encyclopedia of Philosophy の過去のスナップショット。記事がノード、別の記事へのリンクが辺。",
    "student_government": "学生自治組織の構成員がノード。辺は質問票で回答者が想起して指名した相手への関係。",
    "tfl": "ロンドン地下鉄 Circle 線と Hammersmith & City 線の outbound 駅順。駅がノード、路線で次に停車する駅への接続が辺。Powered by TfL Open Data。",
    "thurman_office": "職場ネットワークの formal 層。従業員がノードで、辺は職務上の公式な関係。",
    "tntp": "Sioux Falls の交通配分ベンチマーク。交差点などがノード、進行方向を持つ道路接続が辺。",
    "water_distribution_exeter": "水道配管網の参照モデル。ノードは接合点・給水源など、辺は配管や機器のモデル上の接続。",
    "web_of_life": "Web of Life に収録された食物網。生物分類群などがノード、資源と消費者の関係が辺。",
    "wolfe_primates": "霊長類の観察データの kin 層。ノードは個体、辺は配布データでの血縁関係。",
    "world_cup_players": "1998年ワールドカップの選手の所属を集約した国間ネットワーク。選手の代表国から、その選手が契約していたクラブの所在国へ辺が向かう。",
}

GALLERY = {
    "go-package": "Go のパッケージ依存。パッケージがノード、参照先パッケージへの依存が辺。",
    "linux-kernel-diagram": "Linux カーネルのアーキテクチャ図。主要な構成要素と図中の接続を示す。",
    "pprof": "gzip の CPU プロファイル。ノードは関数、辺は計測された呼び出し関係。",
    "profile": "プログラムのプロファイル例。関数がノード、呼び出しが辺。",
    "lion-share": "Lion Share と題された Graphviz Gallery の系譜図。ノードは系譜の項目、矢印は元の図で示された系譜関係。",
    "unix": "Unix 系 OS の系譜。ノードは OS・版、辺は元の系譜図での派生関係。",
    "world": "Graphviz Gallery のシステムモデル図。変数がノード、モデル上の影響関係が辺。",
    "switch": "Graphviz Gallery のスイッチ構成図。ノードは構成要素、辺は図中で定義された接続。",
    "bazel": "Bazel のビルド依存の例。ノードはビルド対象、辺は対象間の依存関係。",
}

BAYES = {
    "asia": "呼吸器疾患・喫煙・渡航歴・検査所見を例にしたモデル。",
    "sachs": "細胞内シグナル伝達を表すモデル。",
    "survey": "交通手段の選択と個人属性に関するモデル。",
    "alarm": "麻酔中の患者の生理状態とモニタリングに関するモデル。",
    "barley": "大麦の栽培と品質に関するモデル。",
    "child": "新生児の先天性心疾患診断モデル。",
    "insurance": "自動車保険リスクのモデル。",
    "mildew": "小麦のうどんこ病に関するモデル。",
    "water": "水処理施設の監視モデル。",
    "hailfinder": "雹を伴う嵐の予測モデル。",
}


MANGAL = {
    "woodwell_1967": "ロングアイランドの河口域における植物と動物",
    "clarke_1967": "砂底の生物群集",
    "macginitie_1935": "カリフォルニア州モントレー湾",
    "zetina_2003": "メキシコのウイサチェ・カイマネロ潟湖",
    "cruz_2007": "メキシコのアルバラード潟湖",
    "yodzis_1998": "アフリカ南西岸のベンゲラ海流域",
    "kremer_1978": "米国ロードアイランド州ナラガンセット湾",
    "rosenthal_1974": "カリフォルニア州デルマー沖のケルプ藻場",
    "knox_1970": "南極海の海洋生態系",
    "hogetsu_1979": "静岡県の駿河湾",
    "saldanha_1980": "ポルトガルのテージョ川河口",
    "smith_2007": "南極ロス海の大陸棚",
    "dunbar_1953": "北極・亜北極の海域",
    "baeta_2011": "ポルトガルのモンデゴ川河口のアマモ場",
    "angelini_2010": "アンゴラ沿岸漁業の漁獲生物",
    "bulman_2001": "オーストラリア南東部の大陸棚に生息する底魚の食性",
    "cornejo-donoso_2008": "南極半島の海洋生態系",
    "dexter_1947": "米国マサチューセッツ州アン岬の塩性湿地",
    "douglas_2011": "米国チェサピーク湾のアマモ場",
    "filgueira_2011": "スペインのビーゴ湾",
    "odum_1975": "河口域のマングローブ",
    "vinogradov_1978": "湧昇域のプランクトン群集",
    "angelini_agostinho_2005": "ブラジルのパラナ川",
    "angelini_et_al_2006": "ブラジルのイタイプ貯水池の食性データ",
    "beaver_1985": "マレー半島のウツボカズラ Nepenthes albomarginata 周辺の生物群集",
    "bird_1930": "北米アスペン・パークランドの草原群集",
    "carlson_1968": "米国アイオワ州キオカクのダム上流のミシシッピ川",
    "cruz_escalona_et_al_2007": "メキシコ湾西部のアルバラード潟湖の Ecopath モデル",
    "fryer_1959": "マラウイ湖の岩礁岸",
    "hildrew_et_al_1985": "英国イングランドの鉄分の多い Broadstone 川",
    "jiron_cartin_1981": "コスタリカの湿潤林で犬の死骸に集まった昆虫",
    "jones_1949": "英国南ウェールズの石灰質の Clydach 川",
    "menge_et_al_1986": "パナマ湾タボギージャ島の岩礁潮間帯",
    "mninshall_1967": "米国ケンタッキー州 Morgan’s Creek の森林小河川",
    "morgan_mclusky_1972": "英国スコットランドのリーヴェン湖",
    "niering_1963": "太平洋のカピンガマランギ環礁",
    "paine": "米国アラスカ州トーチ湾の岩礁潮間帯",
    "savely_1939": "米国ノースカロライナ州デュークの森の腐朽マツ丸太",
    "twomey_1945": "米国イリノイ州のニレ・カエデ林の鳥類群集",
    "valiela_1974": "米国ニューヨーク州イサカの牛糞に集まる昆虫",
    "whittaker_1984": "米国テキサス州のヤドリギ Phoradendron tomentosum の昆虫群集",
    "marshall_1982": "ジンバブエのチベロ湖の主要魚類",
    "briand_1985": "バルバドス西岸の岩礁海岸",
    "koslucher_minshall_1973": "米国アイダホ州・ユタ州境付近の冷涼な乾燥地の Deep Creek",
    "patten_et_al_1975": "米国オクラホマ州テクソマ湖の入り江",
    "hartley_1948": "英国イングランドのケム川の淡水魚群集",
    "brown_1964": "南アフリカのケープ半島の砂浜潮間帯",
    "larsson_et_al_1978": "ノルウェーの亜高山帯にある Øvre Heimdalsvatn 湖",
    "wilbur_1972": "米国ミシガン州の森林池の両生類群集",
    "jones_1950": "英国ウェールズの Rheidol 川",
    "hewatt_1937": "カリフォルニア州モントレー湾の岩礁潮間帯",
    "parker_huryn_2006": "米国アラスカ州の Ivishak 山地の河川",
    "cummins_et_al_1966": "米国ペンシルベニア州 Linesville Creek の森林河川",
    "kuusela_1979": "フィンランドの Lestijoki 川の急流に生息する底生動物",
    "mckinnerney_1978": "米国ニューメキシコ州ホワイトサンズのウサギの死骸の生物群集",
    "hawkins_goeden_1984": "南カリフォルニアの植物の虫こぶに関わる生物群集",
    "schoenly_reid_1983": "米国テキサス州チワワ砂漠のウサギの死骸の生物群集",
    "angelini_et_al_2013": "ブラジルのパンタナール湿原の食性に基づくモデル",
    "richards_1926": "英国イングランドの若いマツの昆虫群集",
    "filgueira_castro_2011": "スペインのサン・シモン湾の潮間帯",
    "thompson_townsend_2004": "ニュージーランドの Catlins 川の伐採後の生物群集",
    "tavares-cromar_williams_1996": "カナダ・オンタリオ州 Duffin Creek の底生無脊椎動物群集",
    "badcock_1949": "英国ウェールズのディー川支流の底生動物群集",
    "stewart_sprules_2011": "カナダのオンタリオ湖の沖合の生物群集",
    "boit_et_al_2012": "中欧のボーデン湖の Ecopath モデル",
}


ERP_TOPICS = {
    "43": "従業員福利厚生制度の設計・運用",
    "48": "従業員ごとの福利厚生の選択と確認",
    "87": "物理棚卸しと在庫差異の記録",
    "88": "倉庫での棚卸し、再計数、差異処理",
    "224": "サービス契約の完了、請求、解約",
    "263": "要員配置と人員変更の計画・管理",
    "266": "人員変更計画の作成と承認",
    "267": "要員計画の承認と従業員への担当通知",
    "286": "人事評価制度の設計と評価の実施",
    "590": "長期インセンティブの付与計画と承認",
}


def describe(case):
    family = case["family"]
    if family == "gallery":
        return GALLERY[case["id"].removeprefix("gallery-")]
    description: str = str(FAMILIES.get(family) or case.get("dataset_title") or family)
    if family == "bnlearn":
        description += BAYES.get(case["name"], "")
    details = case.get("details", {})
    if family == "erp_epc":
        topic = ERP_TOPICS.get(case["name"].split(" — ", 1)[0])
        if topic:
            description = f"対象は{topic}。{description}"
    if family == "mangal":
        site = MANGAL.get(details.get("dataset"))
        if site:
            description = f"対象は{site}。{description}"
    if family == "dom":
        animal = details.get("common_name") or details.get("species")
        if animal:
            description = f"対象種は {animal.replace('_', ' ')}。{description}"
    if family == "galesburg_physicians":
        layer = {"friendship": "友人指名", "discussion": "医療上の議論相手の指名"}
        description += f" この図は{layer.get(case['name'], '該当レイヤー')}。"
    return description
