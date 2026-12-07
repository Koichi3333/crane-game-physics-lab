# Crane Physics Lab（日本語）

[English](README.md) | **日本語**

[![Status: experimental](https://img.shields.io/badge/status-experimental-orange)](docs/PROGRESS.md)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)
[![Physics: MuJoCo](https://img.shields.io/badge/physics-MuJoCo%203.3-2E7D32)](https://github.com/google-deepmind/mujoco)
[![Contributors wanted](https://img.shields.io/badge/contributors-wanted-ff69b4)](CONTRIBUTING.md)

> この文書は [README.md](README.md) の日本語版です。内容が食い違う場合は英語版が正です。

**物理演算だけで景品が取れるかどうかが決まる**クレーンゲームのシミュレーターです。
接触・摩擦・重力・関節の動きは MuJoCo が計算します。景品が落ちるのは、3本爪が
押したり、回したり、引きずったり、持ち上げたりした結果だけです。確率による当選、
景品の吸着、瞬間移動はありません。

ゲームは仮想コイン1枚で1プレイです。コインを入れて狙いを定め、下降ボタンを押すと、
あとは機械が自動で動き、次のコインを待つ状態に戻ります。

**現状:** ブラウザで遊べます。フェーズ1〜3（物理の検証、Blender アセット、
仮想コイン付きの Web ゲーム）は完了してテスト済みです。フェーズ4（実験ツール）では
パラメータ調整、接触点と力の表示、重心の表示、一時停止・1ステップ実行・スロー再生が
使えます。詳しくは [docs/PROGRESS.md](docs/PROGRESS.md)（英語）を参照してください。

![plush ステージでの1プレイ: 爪がクマを持ち上げて取り出し口に落とす](docs/figures/play_plush.gif)

<sub>plush ステージでコイン1枚を使ったプレイを、ブラウザのクライアントで表示したものです。
狙いの位置はスクリプトで決めています。下降ボタンを押したあとはすべて MuJoCo の計算です。
クマの中心から 5 mm 以内で試した 9 点のうち、取れたのは 3 点で、これはその1つです。
`scripts/make_demo_gif.sh` で作り直せます。</sub>

| 文書 | 内容 |
|---|---|
| [docs/specification.md](docs/specification.md) | 開発仕様書 v0.3（設計の基準） |
| [docs/decisions.md](docs/decisions.md) | 設計上の判断と、その根拠になった実験 |
| [docs/PROGRESS.md](docs/PROGRESS.md) | 計画、テスト結果、既知の問題、次の作業 |
| [docs/references/](docs/references/) | フェーズ2の Blender モデルの参考画像 |
| [CLAUDE.md](CLAUDE.md) / [AGENTS.md](AGENTS.md) | コーディングエージェント向けのルール |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 不具合や物理の気づきの報告方法、貢献の仕方（英語） |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | 第三者ソフトウェアと、AI で生成した参考画像について（英語） |

文書とコードはすべて英語で書かれています（この README だけが例外です）。

## 遊び方

[uv](https://docs.astral.sh/uv/)（Python 3.12 と固定バージョンの依存関係を
入れてくれます）と Node.js 20 以上が必要です。

```bash
uv sync
(cd frontend && npm ci && npm run build)
uv run python -m crane_backend          # http://127.0.0.1:8000 を開く
```

| 操作 | キー / ボタン |
|---|---|
| コインを入れる | **C** または「Insert coin」ボタン |
| 狙う（アームを動かす） | 矢印キー または **WASD**、画面の方向ボタン |
| 下降 | **Space** または「Drop」ボタン |

- コインを入れると狙う時間（AIM）が始まり、画面右上に**残り時間**が出ます。
  残り5秒で表示がピンクに変わり、0秒になると自動で下降します。
- 下降・爪を閉じる・巻き上げ・戻る・離す・判定は自動です。景品は、物理演算で
  取り出し口に落ちて静止したときだけ獲得になります。
- ページを再読み込みしても同じプレイに戻ります。コインは追加で消費されません。
- 物理演算が破綻してプレイが中断した場合は、コインが1枚返却されます。

### 実験モード

画面右の「Experiment mode / stage / settings」を開き、「Experiment (free)」を選ぶと
実験モードになります。コインは不要で、ゲームの獲得数とは別に数えます。

- **一時停止 / 1ステップ / スロー再生:** Pause（**P**）で物理時間を止め、
  Step（**N**）で 20 ms（制御1周期）だけ進めます。速度は 1x / 0.5x / 0.25x / 0.1x。
- **接触点と力:** 赤い点が接触点、黄色い矢印がその物体にかかる接触力（1 N あたり 4 cm）、
  青い点が景品の重心です。
- **パラメータ:** 摩擦（景品とバー・爪・床）、景品の質量、重心のずれ、爪のトルク上限、
  移動速度、バーの間隔。「Apply and reset」でステージを作り直して反映します
  （プレイ中には変わりません）。「Defaults」で初期値に戻ります。
- 当たり判定の形状表示、ステージの切り替え、リセットも同じ場所にあります。

### ぬいぐるみを入れる

「Experiment mode / stage / settings」の「Drop in a plush」で、機械が待機中のときに
ぬいぐるみを筐体に放り込めます（ゲームモードでも実験モードでも使えます。コインは使いません）。

- 種類（Bear / Bunny / Panda）を選び、「Random spot」でランダムな位置に、「Pick a spot」を押してから
  3D画面をクリックするとその位置に落とします（真上からの Top 表示が狙いやすいです）。
- 「Pick a spot」は「Done picking」を押すまで続きます。同じ場所を何度もクリックすると、
  ぬいぐるみを積み上げて山にできます。
- ぬいぐるみは物理演算で落ちて、下にある物（台や他のぬいぐるみ）の上に乗ります。
  取り出し口の真上には落とせません。
- 景品は最大20個までです。「Reset stage」で元の中身に戻ります。

フロントエンドを開発するときは、バックエンドを起動したうえで `frontend/` で
`npm run dev` を実行します（http://127.0.0.1:5173 がバックエンドへ中継します）。

## テストとツール

```bash
uv run pytest                          # 物理、ゲームのルール、アセット、バックエンド（約50秒）
uv run pytest -m "not slow"            # 短時間のセット（約15秒）
(cd frontend && npm test)              # 単体テスト（座標変換、補間、入力、表示）
(cd frontend && npm run e2e)           # 実ブラウザ: コイン→プレイ→結果→再開、実験モード（数分）

# ブリッジステージで1プレイを自動実行し、イベントを JSON で表示
uv run python -m crane_sim demo
uv run python -m crane_sim demo --scenario scenarios/flat_grasp.yaml

# 先読みする自動プレイヤーがブリッジを取るまでに何プレイかかるか
uv run python scripts/bridge_difficulty.py --max-plays 10

# 狙いを合わせた1プレイで、ぬいぐるみの種類ごとに何%取れるか
uv run python scripts/plush_difficulty.py --yaw 0 --yaw 90

# README の GIF を作り直す: 取れる1プレイをブラウザのクライアントで描画（約10分）
scripts/make_demo_gif.sh

# plush ステージの最初の山を作り直す（scenarios/plush.yaml に書き込みます）
uv run python scripts/make_pile.py

# シナリオや生成コードを変えたら models/*.xml を作り直す
uv run python -m crane_sim build-models

# 任意: PNG のスナップショット（画面のない Linux では libosmesa6 が必要）
MUJOCO_GL=osmesa uv run python -m crane_sim render --out snapshot.png

# Blender のシーンと出力アセットを作り直す（Blender 4.2 LTS）
BLENDER=/path/to/blender scripts/build_assets.sh --preview
```

## 仕組み

```text
scenarios/*.yaml ──> Scenario ──> model_builder ──> MJCF ──> PhysicsWorld (MuJoCo, 2 ms 刻み)
                                                                 │
     クライアントのメッセージ ──> Game（コイン、入力検証）──> ClawController（50 Hz の状態機械）
                                      │                          │
                                      └──── AcquisitionJudge <───┘ （物理状態だけを読む）
```

- **アーム:** X/Y のガントリーと巻き上げ（スライド関節）が、0°/120°/240° に
  ヒンジでつながった3本爪のハブを運びます。爪はそれぞれ独立した位置アクチュエーターで、
  トルクは 0.15 N·m までです。そのため何かに触れた爪は、その角度で止まります。
  巻き上げは引くことしかできず、アームが何かに乗るとケーブルがたるみます。
- **ステージ:** `bridge`（2本のバーに箱が渡してあり、下が景品の穴）、
  `plush`（台の上にクマ・ウサギ・パンダの山。左手前に取り出し口）、
  `flat_grasp`（同じ台の上のボール。つかみの試験用）。
- **ぬいぐるみ:** 球とカプセルを組み合わせた1つの剛体で、質量を部位ごとに配分しています。
  **クマ**は重心が低めです。**ウサギ**は頭が重く生地が滑りやすいので、頭でっかちで滑りやすい方です。
  **パンダ**は一番大きくて重いです。どれも爪の有限トルクに対して重く、持ち上がってから
  自分の重さで爪から抜け落ちることがよくあります。狙いを正確に合わせた場合の獲得率は、
  クマが約18%、ウサギが約16%、パンダが約19%です（`scripts/plush_difficulty.py`）。
- **山積み:** ぬいぐるみの生地は転がりにくく、ぬいぐるみ同士はよく引っかかります
  （転がり摩擦、生地どうしの摩擦 1.0）。そのため上に重ねて置けます。plush ステージは
  右奥の角に積んだ山から始まります。この山は MuJoCo の中でぬいぐるみを落として作ったもの
  （`scripts/make_pile.py`）で、接触と摩擦だけで支えられています。
- **獲得判定:** 景品のすべての点が境界より下で取り出し口の中にあり、静止していること。
  各景品は1回だけ数えます。
- **セッション:** `coin_insert` には `request_id` が付き、同じ要求で二重に
  課金されることはありません。入力には増加する `seq` が付き、AIM 中だけ受け付けます。
  再接続しても課金されずにセッションが戻ります。実験モードは無料で、カウンターも別です。
- **アセット:** 物理モデルからレイアウトを書き出し、Blender がその周りに場面を
  組み立てます（白い筐体、ピンクの照明、クロームの爪）。出力は `scene.glb`、
  `collision.glb`、`manifest.json` です。テストで GLB を読み戻し、すべての姿勢と
  当たり判定のサイズが MuJoCo と一致することを確認します。
- **Web:** FastAPI が WebSocket で状態を 30 Hz で送ります。Three.js のクライアントは
  MuJoCo の Z-up の姿勢を glTF の Y-up に変換し、補間して描画するだけです。

WebSocket のメッセージ例:

```json
{"type": "coin_insert", "request_id": "c-001"}
{"type": "input", "seq": 17, "move": [1, 0], "action": "aim"}
{"type": "input", "seq": 18, "move": [0, 0], "action": "drop"}
{"type": "event", "event": "prize_acquired", "id": "prize_001", "play_id": 3}
{"type": "sim_control", "pause": true}
{"type": "reset", "params": {"bars.gap": 0.15, "prizes.0.mass": 0.5}}
{"type": "add_prize", "kind": "panda", "pos": [0.05, 0.10]}
```

## リポジトリの構成

```text
src/crane_sim/   物理の中核、状態機械、コインのセッション（Python パッケージ）
backend/         FastAPI + WebSocket サーバー（crane_backend）
frontend/        TypeScript + Three.js + Vite のクライアント、単体テストと E2E テスト
blender/         シーンの組み立て、出力、プレビュー描画（Blender の中で実行）
assets/          ステージごとの GLB とマニフェスト（生成物、コミット対象）
scenarios/       ステージ定義（YAML）: bridge.yaml, plush.yaml, flat_grasp.yaml
models/          生成した MJCF（手で編集しない）
scripts/         アセットのビルド、実験、調整用のツール
tests/           Python のテスト（受け入れ試験 P01〜P08、C01〜C06、バックエンド）
docs/            仕様書、設計判断、進捗、図、参考画像
```

予定: `learning/`（フェーズ5）。

## 大きなファイル

`docs/references/` の参考画像は 1600 px の JPEG で、1枚あたり約 150 KB です。
出力した GLB（1ステージあたり 0.9〜1.5 MB）は、Blender なしでゲームを動かせるように
コミットしています。README の GIF（`docs/figures/play_plush.gif`、約 0.8 MB）は
`scripts/make_demo_gif.sh` で生成しています。`.blend` は `build/` に生成され、追跡しません。手作業で作った
`.blend` や動画は Git LFS で管理してください。生成物はすべて、ここに書いた
コマンドで作り直せます。

## ライセンスと第三者の素材

このリポジトリ独自のソースコードと文書は、特に断りがない限り **Apache-2.0**
（[`LICENSE`](LICENSE)）で提供します。

第三者のソフトウェアと、`docs/references/` にある AI で生成した参考画像には、
別の条件が適用される場合があります。再配布する前に
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) を確認してください。
貢献は同じライセンスで受け付けます。[`CONTRIBUTING.md`](CONTRIBUTING.md) を参照してください。
