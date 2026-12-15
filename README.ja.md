# migrate-filemaker

[English](README.md) | 日本語

![migrate-filemaker: from a FileMaker DDR to a verified, documented rebuild plan](assets/banner.png)

![status](https://img.shields.io/badge/status-active%20development-orange)
![tests](https://img.shields.io/badge/tests-255%20passing-brightgreen)
![python](https://img.shields.io/badge/python-3%20%C2%B7%20stdlib%20only-3776AB)
![license](https://img.shields.io/badge/license-MIT-lightgrey)

FileMaker のデータベースデザインレポート (DDR) から移行計画を作る、コーディングエージェント用のスキルです。

FileMaker は DDR を、データベースファイルごとに 1 つの大きな XML ファイルとして書き出します。300 MB の DDR は数千万トークンになり、エージェントのコンテキストには収まりません。そこでこのスキルは、まず DDR をオブジェクトごとのテキストファイルに分解します。スクリプト、テーブル、レイアウト、リレーションシップ、値一覧、カスタム関数、メニュー、アカウント、アクセス権セットのすべてが対象です。エージェントはそのファイルをすべて読み、分類し、その内容から計画を書きます。計画の記述はすべて、根拠となるオブジェクトファイルを示します。

## 移行事例

このスキルを使った移行プロジェクトです。

- [migrate-karbonfm](https://github.com/solutionscay/migrate-karbonfm): オープンソースの FileMaker CRM である KarbonFM を、macOS、Windows、Linux 向けのデスクトップアプリに移行するプロジェクトです。
- [migrate-mortgage-bankers-association](https://github.com/solutionscay/migrate-mortgage-bankers-association): 住宅ローン銀行家協会の 3 ファイル構成の FileMaker バックオフィス（大会、スクール、一括メール送信）のデモ移行計画とデザインページです。データは合成データです。
- [migrate-bad-idea](https://github.com/solutionscay/migrate-bad-idea): 板金工場の FileMaker 案件管理システム（github.com/BluesFan44/BadIdeaSupplyCo で公開されているファイル）を、Avalonia のデスクトップクライアントと、SQLite と SignalR を使う ASP.NET Core サーバーに移行するプロジェクトです。移行計画と最初のインクリメントを進めています。

## 必要なもの

- スキルを読み込めるコーディングエージェント (Claude Code、Codex など)
- Python 3。追加パッケージは不要です。
- DDR XML の完全な書き出し: FileMaker ファイルごとに 1 つの XML ファイル。`Summary.xml` があればそれも含めます。

DDR の元データは git に入れません。分解したオブジェクト (`migration/objects/`) はコミットします。移行リポジトリの設定は `templates/migration.gitignore` にあります。`scripts/leak_scan.py` は、ホームフォルダ、サーバー、メールアドレス、このマシンの名前がコミットに入っていないかを確認します。

## インストール

エージェントのスキルフォルダにこのリポジトリをクローンします。そのあと `$migrate-filemaker` を指定するか、`SKILL.md` を読み込むようエージェントに指示します。

成果物は、ユーザーが使う言語で書かれます。日本語で依頼すれば、計画も日本語になります。テンプレートの見出し、CSV の列名、列挙値 (`fact`、`inference` など) は、スクリプトが照合するため英語のままです。日本語のファイル名やオブジェクト名は、分解後のファイルパスにもそのまま残ります。

## 仕組み

1. 抽出。`explode_ddr.py` が、オブジェクトごとのテキストファイル、その一覧の `index.tsv`、コードを説明する `LEGEND.md`、削除済みや見つからない参照先を並べた `unresolved.tsv` を書き出します。`unresolved.tsv` には `<Field Missing>` のような FileMaker 自身のテキストマーカーも含まれます。コメントアウトされたコードは含みません。テキスト照合によるものなので、ほかに欠落がないことの証明にはなりません。計算式や属性のチェックが 1 つでも失敗すると停止します。
2. 棚卸し。何があるか、ファイル同士がどうつながっているかを数えます。
3. すべてのオブジェクトを読む。9 つのエクスプローラー (スクリプト、テーブル、レイアウト、リレーションシップグラフ、セキュリティ、値一覧、メニュー、カスタム関数、ファイル設定) が、それぞれの種類を読み、オブジェクトごとに CSV を 1 行書きます。`catalog_contract.py verify` が、読み飛ばしがないことを確認します。
4. 質問。DDR からは分からないことを書き出します: 目的、利用者、認証、外部連携、残す動作。
5. 計画。テンプレートから、スキーマ、API、UI、ビジネスロジック、権限、データ移行、切り替えの各文書を書きます。

このスキルは、FileMaker ソリューションが何をしているかを記録します。そのロジックが正しいかどうかは判断しません。

## オブジェクトファイルの例

スクリプトは、スクリプトワークスペースと同じ形で、検索に必要な id 付きで表示されます。`//` は無効化されたステップです。

```
# script 12: Go Home
# file: Orders.fmp12
# folder: Navigation
# steps: 9 (1 disabled)

   3    If [ not IsEmpty ( $$cart_id ) ]
   6    Perform Script [ "Clear Cart" ]
        Script id=40 name="Clear Cart"
   8 // Commit Records/Requests [ No dialog ]
   9    Go to Layout [ "Home" (Customers) ]
        Layout id=2 name=Home
```

計算式ごとに `refs:` 行も付きます。例: `refs: Invoices::total#14, cf:FormatMoney`。あるフィールドが使われている場所をすべて探すには、`grep -rl 'Invoices::total#' objects/` を実行します。

## スクリプト

```bash
python3 scripts/explode_ddr.py RAW_DIR OBJECTS_DIR            # DDR XML -> オブジェクトファイル
python3 scripts/catalog_contract.py snapshot|verify ...       # エクスプローラーの網羅チェック
python3 scripts/prefill.py OBJECTS_DIR --output PREFILL_JSON  # エクスプローラー用の機械的な列の下書き
python3 scripts/parse_ddr.py filemaker-source/ddr migration/specs   # DDR XML -> JSON (任意)
python3 scripts/leak_scan.py --staged                         # コミットの前に、リポジトリのルートで実行
```

`explode_ddr.py` は、パスの中のホームフォルダ名を `<user>` に置き換えます。`file/0-options.txt` の `# host:` 行には、FileMaker のファイル名だけを書きます。`LEGEND.md` にも同じ説明があります。`parse_ddr.py` の JSON でも、同じように `<user>` に置き換えます。この JSON も解析結果なのでコミットできます。出力先には `migration/specs` を指定してください。省略すると、git の管理外にある DDR フォルダの中の `specs` に書きます。

## リポジトリ構成

- `scripts/`: 抽出スクリプト、網羅チェック、エクスプローラー用の下書き、漏えいスキャン
- `workflows/`: エクスプローラーごとのガイド。何を読み、何を記録するか
- `templates/`: 移行文書のテンプレート
- `reference/`: DDR の形式、FileMaker の概念、移行パターン
- `ddr/`: 検証用の実 DDR を置くフォルダ。git の管理外です。

## テスト

```bash
python3 -m unittest discover -s tests
```

## ライセンス

MIT. See [LICENSE](LICENSE).
