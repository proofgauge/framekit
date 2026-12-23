# framekit

CPU だけで動く、コード駆動の映像制作とフォトリアルなポスト処理ツールです。

`framekit` は JSON / YAML のタイムラインを再現可能な FFmpeg グラフへコンパイルし、必要なら CPU だけで美術史ルックと天候パスをかけます。Python 3.11 以降と FFmpeg が入った一般的な Linux / macOS / Windows で動作します。GPU、Remotion、有償ランタイムは不要です。

ブランド: **proofgauge** · ライセンス: **MIT**

English: [README.md](README.md)

## 必要環境

- Python 3.11 以降
- `PATH` 上の FFmpeg と ffprobe（libx264、AAC、libass、freetype）
- 日本語タイトル用に Noto Sans JP / Noto Sans CJK があるとより確実です

## インストール

```bash
git clone <this-repo> framekit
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
framekit look-sheet examples/assets/photo_a.png -o looks.png
framekit render examples/looks_rain.yaml --look oil-baroque -o baroque-rain.mp4
```

`--dry-run` は、コンパイル済み `filter_complex` を含む実際の FFmpeg コマンドを表示します。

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
- EBU R128 ラウドネス（既定 −14 LUFS）、BGM ダッキング、フェード、同期オフセット
- アスペクト比プリセット: 16:9、9:16、1:1、4:5
- 低解像度の高速 `preview`
- オフライン HTML プレビューア: `src/framekit/web/previewer.html`
- 美術史ルック（`--look` / `look:`）: バロック油彩、教会フレスコ／ステンドグラス、サンギーヌ、木炭、浮世絵など
- CPU による雨・風・濡れ表現

## CLI

| コマンド | 用途 |
| --- | --- |
| `framekit validate project.json` | スキーマ、モデル、素材の検証 |
| `framekit preview project.json -o preview.mp4` | 低解像度ドラフト |
| `framekit render project.json -o out.mp4` | 本番 CPU レンダー |
| `framekit render project.json --dry-run` | FFmpeg コマンドの表示 |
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
