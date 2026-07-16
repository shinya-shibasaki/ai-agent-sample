# AIエージェント サンプル（セキュリティ診断）

「AIエージェントとは何か」を体感するための**最小構成のエージェント**です。

このサンプルの中心メッセージは、LLMがツールを使うこと自体ではなく、
**目標と観察結果に基づいて「次のツール」を毎ターン選択し、その結果を履歴に
追加しながら終了条件まで反復する仕組み**を示すことにあります。
そして、ファイルアクセス・コマンド実行・成果物の検証・ループ上限といった
**安全制御はLLMに任せず、ホストプログラム側で強制**します。

題材（ゴール）として、渡されたディレクトリのコードを**セキュリティ診断して
レポート `report.md` を書く**タスクをLLMに解かせます。攻撃マップ作成・semgrep実行・
分析・レポート執筆の順番や要否はLLMが判断しますが、最終成果物 `report.md` の
生成はホスト側で検証します。

```
観察(Observe) → 行動理由(rationale) → 行動(Act = ツール呼び出し)
  → 結果を観察 → …（繰り返す）→ 自分で終了(finish)
```

> 設計の背景・意図・実装の判断基準は [`ai-agent-sample-spec-v2.md`](ai-agent-sample-spec-v2.md)
> （このサンプルの元になった仕様書）にまとまっています。「なぜこう作ったか」を
> 知りたい場合はそちらを参照してください。

## セットアップ

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # APIキー等を設定
```

`.env` で使うプロバイダとAPIキーを設定します（`LLM_PROVIDER=anthropic` または
`openai`）。

### モデルIDの確認（重要）

tool use（function calling）対応モデルのIDは**バージョンで変わりえます**。
`.env` の `ANTHROPIC_MODEL` / `OPENAI_MODEL` を実行前に最新のものへ更新してください。
（既定値: Anthropic `claude-opus-4-8` / OpenAI `gpt-4o`）

### semgrep の導入

`run_semgrep` ツールは [semgrep](https://semgrep.dev/) を使います。

```bash
pip install semgrep       # requirements.txt に含まれています
semgrep --version         # 動作確認
```

ルールパック（例: `p/security-audit`, `p/python`）の初回取得にはネットワークが
必要な場合があります。semgrep が未導入でもエージェントは動作し、その旨を
ツール結果として返します。フラグ名やルールパック名はバージョンで変わりうるため、
実行環境で確認してください。

## 実行

```bash
python agent.py <target_dir> [options]
  --provider {anthropic,openai}   # 既定: env or anthropic
  --model MODEL
  --out DIR                       # 既定: ./output
  --max-steps N                   # 既定: 40
  --verbose
```

例（付属の脆弱サンプルを診断）:

```bash
python agent.py examples/vulnerable_app --verbose
```

コンソールには各ステップの **行動理由 → ツール呼び出し → 結果** が流れ、
エージェントが自分の判断で `read_file` → semgrep実行 → 分析 → `report.md` 作成 →
`finish` と進む様子が見えます。

## 成果物（`output/<run_id>/`）

| ファイル | 必須 | 内容 |
|---|---|---|
| `report.md` | 必須 | 最終レポート（日本語・確認方法/修正方法つき） |
| `trace.jsonl` | 必須 | 全ターンの記録（マスク済み） |
| `attack_map.md` | 任意 | 攻撃マップ（作成タイミング・内容はLLM任せ） |
| `semgrep_results_*.json` | 生成時 | semgrep 生JSON |

CLI実行後は**必ず何らかの `report.md` が残ります**（上限到達やLLMがレポートを
書けなかった場合は、ホスト側がエラー情報を含むフォールバックを生成します）。

## テスト（APIキー不要）

`FakeLLMClient` を使い、APIを呼ばずにエージェントループ・パス境界・ツール検証を
テストできます。

```bash
python -m pytest -q
```

## 構成

```
agent.py                 # CLIエントリ + エージェントループ本体（小さく保つ）
config.py                # 設定・環境変数
llm/
  base.py                # LLMClient抽象 + 正規化型 + ファクトリ
  fake_client.py         # FakeLLMClient（テスト用・APIキー不要）
  anthropic_client.py    # Anthropic tool use 実装
  openai_client.py       # OpenAI function calling 実装
tools.py                 # ツール実体 + JSONスキーマ + 検証 + ToolResult
safety.py                # パス境界・秘密情報マスク
trace.py                 # 行動理由/ツール呼び出しの可視化 + trace.jsonl
examples/vulnerable_app/ # 動作確認用のわざと脆弱な小さなサンプル
tests/                   # test_paths / test_tools / test_agent_loop
output/                  # 生成物（.gitignore）
ai-agent-sample-spec-v2.md  # このサンプルの元になった仕様書（設計の背景・意図）
```

## 安全・堅牢性の要点

- LLMが返す引数は信頼せず、必ずPython側で型・値・パスを検証します。
- 診断対象コードおよびツール結果は**信頼できないデータ**として扱い、そこに含まれる
  命令文には従いません（プロンプトインジェクション対策）。
- パス境界は前方一致ではなく `Path.is_relative_to()` で判定します。
- semgrep は**構造化パラメータのみ**を受け取り（自由なCLI引数は不可）、
  `shell=False`（リスト渡し）で実行、config はホワイトリスト検証します。
- `report.md` が存在・非空でない状態では正常終了しません（ホスト側で検証）。
- トレース・ログには秘密情報を残しません（マスク／要約）。

> **注意**: このパス制限は教材用の**アプリケーションレベル制限**であり、
> OSレベルの完全なサンドボックスではありません。
