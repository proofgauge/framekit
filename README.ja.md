# framekit

CPU だけで動く、コード駆動の映像制作と手続き的な画像処理ツールです。

`framekit` は JSON / YAML のタイムラインを再現可能な FFmpeg グラフへコンパイルし、必要なら CPU だけで美術史に着想を得たルックと画面上の天候効果を適用します。Python 3.11 以降と FFmpeg が入った一般的な Linux / macOS / Windows を対象とし、自動CIはLinuxで実行します。GPU、Remotion、有償ランタイムは不要です。

ブランド: **proofgauge** · ライセンス: **MIT**

English: [README.md](README.md)

## 必要環境

- Python 3.11 以降
- `PATH` 上の FFmpeg と ffprobe（libx264、AAC、libass、freetype）
- 日本語タイトル用に Noto Sans JP / Noto Sans CJK があるとより確実です

音声素材を使って `normalize: false` で書き出すときは、`ffmpeg -h filter=alimiter` で
`latency` が使えることを確認してください。リミッターの先読みで効果音が遅れたり、
音声の末尾が欠けたりする問題を防ぎます。

## インストール

```bash
git clone https://github.com/proofgauge/framekit.git framekit
cd framekit
python -m pip install -e .
framekit --version
```

## クイックスタート

```bash
python examples/generate_assets.py
framekit validate examples/slideshow.json
framekit preview examples/slideshow.json -o preview.mp4
framekit render examples/slideshow.json -o out.mp4
framekit render examples/slideshow.json -o out.mp4 --dry-run
framekit probe out.mp4
framekit look examples/assets/photo_a.png --look ukiyoe -o ukiyoe.png
framekit look-sheet examples/assets/photo_a.png -o looks.png
framekit render examples/looks_rain.yaml --look oil-baroque -o baroque-rain.mp4
```

`--dry-run` は、コンパイル済み `filter_complex` を含む**実行計画**を表示します。
素材・字幕を読み、必要に応じて ffprobe で尺を確認しますが、出力先の作成、ASS ファイルの生成、
FFmpeg レンダー・ラウドネス測定、ルック／天候処理は行いません。
計画中の一時パスは実行ごとに変わります。ASS ファイルは未生成で、二段階ラウドネスの測定値も未確定です。
表示されたコマンドはそのまま実行するスクリプトではありません。

実際の `render` と `preview` は、指定した出力先の親フォルダ内に毎回固有の一時領域を作り、
その回に生成したタイトル・字幕のみを使用します。ラウドネス測定は最終コンポジションと同じ尺・音声ミックスを使い、
音声素材だけを処理します。映像素材限定の入力や字幕の描画は測定しません。
出力区間内に音声クリップがなければ測定を省き、従来どおりステレオの無音トラックを出力します。
最終コンポジションではその回に生成した ASS を再利用します。
各処理が成功を報告し空でない出力を確認した場合のみ、既存の納品ファイルを置き換えます。
置き換えに成功する前に検出した失敗では既存の納品を保持しますが、置き換え後の一時領域の片付けに失敗することもあります。
映像のルック／天候処理では、完全な RGB フレーム、1 フレーム以上の処理、エンコーダーへの全フレーム書込、
両プロセスの正常終了も確認します。途中で切れたフレーム、異常終了、処理失敗は納品しません。
映像に直接 `look` を実行する場合も同じ一時領域と入力保護を使用します。
入力素材・プロジェクト自身やシンボリックリンク、フォルダへの出力は拒否します。

映像ルックは添付カバー画像を除いた先頭の映像ストリームを、その取得解像度で明示的にデコードします。
別の高解像度ストリームへ自動で切り替えません。恒等変換ではない、または判定不能な表示変換はデコード前に拒否します。
その場合は映像素材の向きを画素に反映してからルックを適用してください。音声コピーの動作は従来どおりです。
参考: [FFmpeg のストリーム選択と自動回転](https://ffmpeg.org/ffmpeg.html)。
この確認は処理・フレームの完全性を対象とし、期待される尺、元の時刻情報、別ストリームの意図した選択や映像品質を保証するものではありません。
デコーダーが期待より少ない完全フレームを出して正常終了する場合は検出できません。
映像ルックは取得したメタデータをもとに一定フレームレートへ変換するため、可変フレームレート素材・厳密な映像音声同期は別途検証が必要です。
静止画への `look`、`look-sheet`、連番画像から単一映像へ変換する `look` も、宣言されたすべての入力素材を保護し、
納品先と同じファイルシステムに出力を一時保存します。連番は入力順に完全な RGB フレームを1枚ずつ書き込み、
エンコーダーが正常終了した場合に納品します。読込・処理・エンコード・保存に失敗した場合は既存の納品を置き換えません。
出力形式を決める拡張子は維持します。連番は単一映像ファイルの作成を対象とし、画像パターンやセグメント付きプレイリストのような
複数出力をまとめて原子的に置き換えることはできません。一時領域に付随ファイルが生成された場合は一部のみ納品せず失敗とします。

字幕・タイトルの焼き付けがないポスト処理では、映像を丸ごとメモリへ読み込んだり再エンコードしたりせず、1 MiBずつコピーして一時保存後に納品します。
ライブラリの `burn_text_overlays` を焼き付けなしで直接呼び出す場合、出力先が入力と同じ通常ファイルを指すなら書き換えません。
別ファイルを指す出力シンボリックリンクは拒否し、別の出力先へのコピーでは入力が未存在・空の場合も失敗とします。
これはバイト単位のコピーであり、映像自体の有効性を確認するものではありません。

`render_project` の戻り値はコンポジションの記録です。`work_dir`、`args`、`command` や ASS のパスは、
正常終了後に消える一時領域を指すので、そのまま再実行はできません。
実体のあるコンパイル資料を保持する場合は `compile_project` に作業フォルダを指定してください。
従来どおり ASS ファイルを生成し、レンダーパイプライン全体は実行しません。

ルックの一覧画像は低解像度の試作です。歴史的な構図・照明・絵具の層・版画技法を再現したものではありません。[美術資料の観察](docs/look-reference-notes.md)、[ステンドグラス資料とCPU処理](docs/stained-glass-quality.md)、[実画質の検証基準](docs/visual-quality-reference.md)を参照してください。

## オフラインの時間配置・グレード確認

取得したレポジトリから [previewer.html](src/framekit/web/previewer.html) をブラウザでローカルに開き、
プロジェクト JSON と必要なら静止画を選びます。JSON を編集したら欄から離れると表示が更新されます。
5つのグレードスライダーで簡易確認し、**Use shown grade values in JSON** ボタンを押すとその数値を
JSON 編集欄に反映します。ファイルには自動保存しません。編集した JSON をご自身でコピー・保存してから
`framekit validate`、`framekit preview` や `render` を実行してください。HTML は固定サイズの簡易表示で、
FFmpeg とはグレードの計算が異なり、実レンダー映像ではありません。[詳細](docs/previewer.md)。

素材がまだないレシピは `framekit validate project.json --no-assets` でスキーマと名目時間を確認できます。
メディアの尺を取得しないため、映像・音声クリップには明示的な `duration` が必要です。本番レンダーには素材が必要です。

## 最小プロジェクト

```json
{
  "name": "hello",
  "aspect": "16:9",
  "fps": 30,
  "grade": { "preset": "clean_photo" },
  "tracks": [
    {
      "id": "picture",
      "type": "video",
      "clips": [
        {
          "type": "image",
          "src": "assets/photo_a.png",
          "duration": 3,
          "camera": {
            "type": "kenburns",
            "from": { "x": 0.5, "y": 0.5, "zoom": 1.0 },
            "to": { "x": 0.54, "y": 0.46, "zoom": 1.14 },
            "easing": "ease-in-out"
          }
        }
      ]
    },
    {
      "id": "titles",
      "type": "text",
      "clips": [
        { "type": "title", "text": "こんにちは framekit", "start": 0.3, "duration": 2.0 }
      ]
    },
    {
      "id": "music",
      "type": "audio",
      "clips": [
        { "type": "audio", "src": "assets/bgm.wav", "duration": 3, "role": "bgm", "fade_in": 0.3, "fade_out": 0.5 }
      ]
    }
  ]
}
```

```bash
framekit render hello.json -o hello.mp4
```

## 機能

- マルチトラックのタイムライン（映像、静止画、カラー、テキスト、オーバーレイ、音声）
- カットと `xfade` トランジション
- `linear` / `ease-in-out` / `cubic` の Ken Burns、パン、ズーム
- 露出、コントラスト、彩度、ガンマ、ビネット、フィルムグレイン、`.cube` LUT
- 組み込みルック: `cinematic`、`warm_film`、`teal_orange`、`clean_photo`、`monochrome_noir`
- ASS / libass によるタイトルとローワーサード（日本語フォント対応）
- SRT / VTT / ASS の読み込み、タイミングシフト、焼き付け
- EBU R128 ラウドネス（既定 −14 LUFS）、BGM ダッキング、フェード、同期オフセット（符号付きで既存素材・フェードを移動。負の開始は先頭を切り、正のオフセットは自動尺に反映。[詳細](docs/parameters.md#audio-clips)）
- アスペクト比プリセット: 16:9、9:16、1:1、4:5
- 低解像度の高速 `preview`
- オフライン HTML [レシピの名目時間と静止画・グレードの簡易確認](docs/previewer.md): `src/framekit/web/previewer.html`（実レンダー再生・フレーム単位の検証ではありません）
- 美術史に着想を得た手続き的ルック（`--look` / `look:`）: バロック油彩、教会フレスコ／ステンドグラス、サンギーヌ、木炭、浮世絵など
- CPU による雨・風・濡れ表現

映像とオーバーレイの単一画像のPNG・JPEGは、画面に合わせた画像を指定コマ数だけ保持します。
カメラ移動、クリップ単位の色調整、複数フレームの画像には従来の入力ループを使います。
例えば先頭を0番として、2番から6コマの素材は7番まで表示され、8番で次の素材や下のトラックが見えます。
書き出し後に動画と音声を復号して尺やコマ数を検査する場合は、`render` または `preview` に
`--verify` を付けてください。検査に失敗すると、同名の既存ファイルを残して停止します。

透過素材は `overlay` トラックに置きます。例えば
`{"type": "image", "src": "label.png", "duration": 2, "opacity": 0.5}`
では、2秒間だけ各画素の元の不透明度を半分にして重ねます。
透過付き VP9 WebM には `libvpx-vp9` で復号できる FFmpeg が必要です。
[透過の条件と検証方法](docs/parameters.md#overlay-transparency)も参照してください。

## CLI

| コマンド | 用途 |
| --- | --- |
| `framekit validate project.json` | スキーマ、モデル、素材の検証 |
| `framekit preview project.json -o preview.mp4` | 低解像度ドラフト |
| `framekit render project.json -o out.mp4` | 本番 CPU レンダー |
| `framekit render project.json --dry-run` | 実行せずレンダー計画を表示 |
| `framekit probe out.mp4` | 尺、解像度、ストリーム確認 |
| `framekit presets` | グレード、ルック、アスペクト、テンプレート一覧 |
| `framekit look clip.mp4 --look ukiyoe -o out.mp4` | 映像や静止画へルックを適用 |
| `framekit look-sheet plate.png -o looks.png` | 全ルックのコンタクトシート |

## テンプレートとドキュメント

組み込みテンプレートは `src/framekit/templates/` にあります。

- `slideshow.json`
- `quote_short.json`
- `product_showcase.json`
- `photoreal_grade.json`

詳細:

- [docs/parameters.md](docs/parameters.md)
- [docs/grading.md](docs/grading.md)
- [docs/presets.md](docs/presets.md)
- [docs/looks.md](docs/looks.md)
- [docs/weather.md](docs/weather.md)
- [examples/](examples/)

## テスト

```bash
python -m pip install -e ".[dev]"
pytest
ruff check src tests examples
```

テストは `filter_complex` のコンパイルに加え、実際の FFmpeg CPU レンダーで MP4 を生成し、ffprobe で解像度・尺・音声ストリームを検証します。

## ライセンス

MIT © proofgauge
