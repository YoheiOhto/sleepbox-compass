# Notion 連携セットアップ手順

`business-card-importer` と同じ方式（macOS キーチェーンにトークン保存 ＋ `config/notion.local.json` でDB指定）で、Sleepbox Compass のボックス個体を Notion データベースに同期できます。

---

## 1. Notion インテグレーションを作ってトークンを取得する

1. [Notion Integrations](https://www.notion.so/profile/integrations) を開く
2. **「新しいインテグレーション」** を作成（名前は `Sleepbox Compass` など）
3. 機能（Capabilities）で **コンテンツの読み取り・更新・挿入** がオンになっていることを確認
4. 表示された **内部インテグレーションシークレット（`ntn_...`）** をコピー

---

## 2. トークンを macOS キーチェーンに登録する

ターミナルで次を実行し、コピーしたトークンを貼り付けます（リポジトリ内にトークンを保存しないため安全です）：

```bash
security add-generic-password -U -a "$USER" -s sleepbox-compass-notion -w
```

（※環境変数 `NOTION_TOKEN` でも動作します）

---

## 3. Notion データベースを作成する

Notion で新しいデータベースを作成し、以下の列（プロパティ）を用意します。
**必須は「名前」「個体ID」の 2 列だけ**で、他の列は必要なものだけ作れば自動で同期されます。

| 列名（既定） | Notion の種類 | 内容 |
|---|---|---|
| **名前**（必須） | タイトル（Title） | ニックネームまたは種族名 |
| **個体ID**（必須） | テキスト（Text） | 重複更新を防ぐための識別子（`uid`） |
| 種族 | セレクト / テキスト | ポケモンの種族名 |
| 状態 | セレクト / テキスト | `手持ち` / `要確認` / `送った` |
| 判定 | セレクト / テキスト | `育成` / `整理` / `保護` / `送った` |
| 判定理由 | テキスト（Text） | 育成・整理の理由メモ |
| 得意な役割 | セレクト / テキスト | `きのみ` / `食材` / `スキル` |
| タネ候補 | テキスト（Text） | サブ／メインスキルのたね使用候補メモ |
| 色違い | チェックボックス（Checkbox） | 色違い個体ならオン（整理候補から自動保護） |
| 育成優先度 | 数値（Number） | 育成タブの優先順位（1位〜） |
| 育成メモ | テキスト（Text） | 例: `Lv60でシアンの砂浜へ：週+12,340` |
| Lv | 数値（Number） | 現在レベル |
| SP | 数値（Number） | SP |
| 総合点 | 数値（Number） | 個体評価の総合点 |
| エナジー点 | 数値（Number） | 好物の島でのエナジー点 |
| 性格 | セレクト / テキスト | 性格（日本語） |
| メインスキル | セレクト / テキスト | メインスキル名 |
| スキルLv | 数値（Number） | メインスキルレベル |
| サブスキル | テキスト（Text） | `Lv10:... / Lv25:...` 形式 |
| 食材 | テキスト（Text） | `Lv1:... / Lv30:... / Lv60:...` 形式 |
| きのみ | セレクト / テキスト | きのみコード |
| BOX番号 | 数値（Number） | 取込順番号 |
| 更新日 | 日付（Date） | 最終同期日 |

### おすすめの Notion ビュー（同じ1つのDB上にタブ追加）
- **育成推奨**: フィルタ `判定 = 育成`、並び替え `育成優先度 昇順`（または `総合点 降順`）
- **整理推奨（送る候補）**: フィルタ `判定 = 整理`、並び替え `総合点 昇順`

### インテグレーションをデータベースに接続する
作成したデータベースの右上 **「…」 → 「接続（Connections）」** から、手順1で作った `Sleepbox Compass` を追加してください。

---

## 4. `config/notion.local.json` を作成する

サンプルをコピーして `data_source_id` を書き換えます（`config/notion.local.json` は `.gitignore` 済みなので公開されません）：

```bash
cp config/notion.example.json config/notion.local.json
```

`data_source_id`（データベースの UUID）を `config/notion.local.json` に入力します。

---

## 5. 接続確認と同期の実行

### CLI から実行
```bash
# 接続と列の確認（書き込みなし）
.venv/bin/pokesleep-box notion-sync --check

# ドライラン（件数確認のみ）
.venv/bin/pokesleep-box notion-sync --dry-run

# 本番同期
.venv/bin/pokesleep-box notion-sync
```

### Web 画面（スマホ / Mac）から実行
**「状態」タブ** の **「Notion に同期」** ボタンを押すと、そのまま同期できます。
