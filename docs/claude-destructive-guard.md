# Claude Code 破壊的コマンド検出フック（PreToolUse guard）

対象: `.claude/hooks/guard_destructive.py`（Python 3 標準ライブラリのみ）
設定: `.claude/settings.json` の `PreToolUse` エントリ（matcher: `Bash|PowerShell`）
テスト: `python3 -m unittest tests/host/test_claude_destructive_guard.py`

## 仕様の根拠（Claude Code 公式ドキュメント）

- 参照: https://code.claude.com/docs/en/hooks （`docs.claude.com` から遷移）
- 入力: stdin の JSON。`tool_name`、`tool_input.command`、`cwd` を使う
- 拒否: stdout に `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "..."}}`、終了コード 0
- 許可: 何も出力しない（終了コード 0）。`allow` を返すと権限確認を迂回するため使わない
- `onFailure: "block"`: 公式ドキュメントによれば v2.1.295 以降で有効。フックの起動失敗、終了コード 0/2 以外、タイムアウト、不正な JSON をすべて拒否扱いにする
- 検証した Claude Code のバージョン: 2.1.311（ドキュメントに基づく。セッション内での実ブロックは未検証）

## 拒否するもの

- `rm`: 単一の通常ファイルで、リポジトリ内、かつ `.git` と `.claude` の外のものだけ許可。再帰（`-r`/`-R`/`-d`/`--recursive`）は常に拒否。ワイルドカード、未展開の `$VAR`、`~user`、シンボリックリンクも拒否
- `git clean` のフラグに `f` を含むもの、`git reset --hard`/`--merge`、`git checkout -f`/`--`/`.`、`git restore`（`--staged` のみ除く）、`git switch -f`/`--discard-changes`、`git branch -D`/`-f`、`git stash clear`/`drop`、強制・削除の `git push`、`git worktree prune`
- `git worktree remove`: **常に拒否**。`.claude/worktree-owners.json` に所有者が記録されていても許可しない。`--force` の有無、対象パス、Owner 承認の有無にかかわらず、このフック経由の削除は禁止（所有者登録は削除権限を意味しない）
- ライフサイクル上の補足: `git worktree remove` の常時拒否は意図的であり、作業環境ライフサイクルの `RELEASED` はこのフック経由の自動削除では到達しない。所有者が承認済みシェルで手動実行する手順は `docs/parallel-ops-process-safety.md` の post-merge 節に従う。所有者登録は削除権限を意味しない（既存規則の再確認であり、緩和ではない）
- `find -delete`、`find -exec` 内の拒否対象コマンド
- `xargs`、`sudo`、`env`、`command`、`nohup`、`time`、`timeout`、`nice` などのラッパーを剥がして再判定
- ラッパー自身の書き込みも検査する: GNU `time -o`（指定ファイルへ計測結果を書き込む）は形にかかわらず常に拒否。`flock` のロックファイルは、存在しなければ新規作成されるため、`.claude/` 内と `.git` 内に作る場合は拒否する（リポジトリ外のロックファイルは従来どおり許可。数値のみの場合は開いているファイル記述子で、何も作成しない）。`nohup` はカレントディレクトリが `.claude/` 内の場合、`nohup.out` への追記が起きるため拒否。`flock`・`nohup` の書き込み判定では、存在するカレントディレクトリの symlink を実体パスに解決し、`.claude/`・`.git` への symlink 経由の誤許可を防ぐ
- `bash -c`、`sh -c`、`zsh -c` などの文字列、`eval`・`source`・`.` の引数を再帰的に検査する。ただし、これらに渡すコマンド置換・プロセス置換（`$(...)`、バッククォート、`<(...)`、`>(...)`）は中身を知れないため拒否する。`-c` を伴わないシェルの起動、`cmd`、`powershell -EncodedCommand`、`-File` も拒否
- PowerShell の `iex`、`Invoke-Expression`、文字列または変数を対象とする `&` 呼び出し演算子（`& "x"`、`& $cmd`）は中身を検査できないため拒否。`pwsh -c "$(...)"` も拒否
- `git -c alias.*` と、環境変数（`GIT_CONFIG_*` など）による alias 設定を拒否。`git -C dir` や `--git-dir` の後に続く破壊的なサブコマンドは通常どおり拒否
- `.claude/` への書き込みを拒否: `>` `>|` `>>` の後の書き込み先（クォートと引用符外のバックスラッシュ回避を除いた形と、生の形の両方で判定。例: `.cl\aude/f` は `.claude/f` として拒否）が `.claude` を含む場合、`cd .claude` の後の書き込み、`tee`・`cp`・`mv`・`install`・`rsync`・`touch`・`mkdir`・`ln`・`chmod`・`curl`・`wget`・`tar`・`sed -i`・`dd of=` などの引数に `.claude` を含む場合、`python`・`perl`・`node` 等の引数に `.claude` を含む場合。読み取り（`cat`、`ls`、`git status`）は許可
- 書き込み先が静的に決まらない場合を拒否: 書き込み先に未展開の `$NAME`、`${NAME}`、`$(...)`、バッククォート、glob（`*?[]{}`）を含む場合（例: `echo x > docs/$NAME.md`、`X=.claude; echo x > $X/f`）。書き込み系コマンド（`tee`・`cp`・`touch` など）の引数に `$` やバッククォートを含む場合も拒否する（`sed -i 's/a$/b/'` のような正規表現も拒否される。過剰な拒否である）。`echo $X` のような読み取りは許可
- 64 KB（UTF-8 バイト数）を超えるコマンドは "too large to inspect" として拒否する。正規表現を使わず語の線形走査で判定するため、上限内の入力は処理時間が抑えられる
- `git push` の refspec 削除（`:branch`、`+:branch`）と `--prune` を拒否
- `python -c` で、次の危険語（部分一致の正規表現。`rmtree`、`remove`、`unlink`、`rmdir`、`removedirs`、`system`、`subprocess`、`popen`、`shutil`、`spawn`、`exec`、`eval`、`__import__`、`open(`、`write`、`truncate`、`ctypes`、`socket`、`replace`、`rename`、`chmod`、`chown`、`symlink`、`copy`、`move`、`dump`（単語境界。`dumps` は除く）、`link`、`fileio`、`touch`、`mkdir`、`makedirs`、`mkfifo`、`mknod`、`utime`、`getattr`、`globals`、`locals`、`vars`、`builtins`、`__dict__`）を含むものは拒否する。`open(` は読み取りモードや付随呼び出しの有無によらず拒否する（`main` と同じ契約）。読み取り専用 `open()` の許可は #629 で撤回し、後続 Issue（#684）で扱う。#684 は DENY 固定のみを行い、ALLOW 緩和は行わない。素の `open(` を含む `python -c` は fail-closed で DENY に固定し、#629 の 4 回の binding-track 回避（関数・クラス本体・match・パラメータ・デコレータ・metaclass・属性／添字への再束縛・キーワードコールバック・pickle 経由）と組み合わせた形も DENY に固定する。
  - 部分一致のため、`str.replace`、`copy.deepcopy`、`vars`、`print('touchscreen')` などの正常系も拒否される。これは既知の過剰拒否（fail-closed）であり、危険語の拡張を原則維持する判断に従い、ALLOW 範囲は拡張しない（#629）。
- python の引数が静的に確定しないコマンド: コマンド列に python の語が含まれ、その区間に未展開の glob・`$`・バッククォートなどが含まれる場合、python へ渡る引数を確定できないため拒否する（X1）。既知の過剰拒否（Owner 受容済み、#632 レビュー MEDIUM M2）: `rg` のようなプログラム実行経路（`--pre`）を持つツールは「プログラムを実行しないコマンド」の一覧に入れられないため、`rg python3 *.py` のように python の語がデータ引数でも、展開を含む区間は拒否される。展開を含まない形（`rg python3 README`）と、実行経路を持たないツール（`grep python3 *.py`）は許可される
- PowerShell の `Remove-Item`/`ri`/`del`/`erase` で `-Recurse`/`-Force` の略記（`-r`、`-fo` など）を含むもの（単一ファイルの場合は rm と同じ規則）
- `unlink`、`shred`、`rmdir`、`rd`、`dd`、`mkfs`、`truncate`、`cmd`
- 同一コマンド内の連鎖（chain rule, #636):ファイルシステムを変えるセグメント（`cp`・`mv`・`mkdir`・`touch`・`tee`・`rm`・書き込みリダイレクト・`tar -c`・`sort -o`／`--output`・作業ツリーを書き換える `git`（`checkout`・`reset --keep`・`worktree add`・`worktree move` を含み、index-only の reset と `submodule status` を除く））の後に来る `rm`・書き込み・リダイレクト・`tar -c`・`sort -o` は、判定時の状態を信頼せず拒否する。読み取り専用の前段（`git status`、`git worktree list`、`cd` による起点移動など）は対象外。`ln`・`rmdir` は単体でも拒否、`cd`／`pushd` は追跡中の cwd に反映される。同一セグメント内の複数リダイレクトは incoming taint を共有し、置換は含むセグメントの順序で解析される。cwd と taint のスコープは実行形式に従う:通常の連続・`eval`・`{ ...; }` は呼び出し側シェル（cwd・taint ともに伝播）、`( ... )`・`coproc { ...; }`・`sh -c`・`$(...)`・ラッパーの子プロセス・`find -exec` は cwd を親へ戻し taint のみ伝播する。Bash パイプラインの各段（`|`・`|&`）は subshell で動き、初段開始前の entry から開始し taint のみ伝播する（初段が複合コマンドでも entry は複合の前。`{ ...; }` が初段全体の場合は呼び出し側効果も fork のため破棄する。`|` 直後の改行は pipeline の継続であり境界ではない）。バックグラウンドの `&` は `;`・改行で区切られたリスト全体を subshell で動かし、親はリスト開始前の cwd に即時復帰して後続を通常セグメントとして続ける（リスト内の逐次 `cd` は親に持ち込まない。スコープ内の `&` はそのスコープのリスト開始（スコープ内 `;` で更新）へ復帰する）。`;`・改行は pipeline と background list を閉じ、終了した pipeline の cwd を entry に戻す。パイプライン段としての `{ ...; }` は entry から fork し、本体内 cwd は閉じ括弧で破棄する（スコープ外への漏れなし）。`||`・`&&` は逐次（同一シェル）でスコープ化しない。`command`・`builtin`・`time` がシェル組み込み（`cd`・`pushd`・`eval` など）に到達する場合は同一シェルとして cwd・taint ともに伝播し（`command --`・`builtin --` の終端子を消費して判定する）、それ以外（`sudo`・`env` 等の子プロセス、外部コマンド）は taint のみ伝播する。`exec` は後続を実行しないため伝播対象外、`command -v` は実行を伴わないため対象外とする。変数・置換を含む `cd` 先と、閉じない subshell・brace・PowerShell グループは推測せず拒否する
- コマンド置換 `$(...)` とバッククォートの中身も同じ規則で検査し、一つでも拒否なら全体を拒否。コマンド位置に置換がある場合も拒否
- 空の引用符の組（`r""m`）は除去してから判定する
- 解析できない入力（不正な JSON、`tool_input` や `command` の欠落、空文字列、未閉じの引用符、`$'...'`、NUL や CR などの制御文字、UTF-8 として復号できない標準入力など）はすべて拒否

## 書き込み（Round A の方針）

通常の開発に必要な書き込みは、すべてのパスがリポジトリ規則（`tar_path_ok`）を満たす場合に許可する。規則: リポジトリ内、リテラル（glob・変数・置換なし）、`..` なし、`.claude/` と `.git/` ではない、リポジトリの外へ出るシンボリックリンクを通らない。

- 許可: `cp`、`mv`、`mkdir`、`touch`、`tee`（`SAFE_WRITE_OPTS` に列挙されたオプションのみ、オペランドは上の規則を満たすこと）、`sort -o`/`--output`、`tar -c`（出力先が上の規則を満たすこと）、リダイレクト `>`・`>>`・`&>`・`>|` の先が上の規則を満たすこと。`2>&1`・`>&2`・`>&-` と `/dev/null` は許可
- 拒否（方針として維持）: `ln`、`rsync`、`scp`（別の場所へのリンクや複写は argv から検査できない）、`sort -T`/`--temporary-directory`、`ssh -E`/`-S`、`ssh -o ControlPath`、`find -fprint`/`-fls`、`git diff --output`・`format-patch -o`・`archive -o`、`git bundle`、`git config` の書き込み、`gzip`、`tar` の読み取り・展開
- 拒否: 規則を満たさない `cp`/`mv` 等（`.claude/`、`.git/`、`../`、絶対パス、glob、未展開の変数）、リダイレクト先が規則を満たさない場合、1 コマンドあたり 64 を超えるリダイレクト（処理時間の上限）
- 残存リスク（TOCTOU）: 検査は実行前の文字列とファイルシステムの状態に対して行う。検査後、実行までの間にパスを差し替えられる（シンボリックリンク、置換）可能性は、フックのみでは防げない。これは残存リスクとして受け入れ、記録する

## fail-closed の動作

- 入力の解析失敗、内部例外は拒否（`run_hook` が捕捉）
- `run_hook` の 5 秒スレッドタイムアウトは best-effort である。Python のバイトコードを実行中の処理は途中で打ち切られて拒否されるが、C 実装の処理（正規表現など）は GIL を保持したまま走り、5 秒を過ぎても打ち切れない（検証: C 側の処理は 42 秒かかり、結果は拒否ではなく完了した判定になった）。したがって時間の上限はこのタイムアウトに頼らない。実際の上限は 64 KB のサイズ上限と線形の走査である
- フック側のタイムアウト（20 秒、`.claude/settings.json`）と起動失敗は `onFailure: "block"` により拒否（Claude Code 側の仕組み。セッション内では未確認）
- 拒否理由には種別と理由のみを表示する。コマンド文字列は出力しない（トークンらしき文字列を含んでいても漏れない）

## 残存リスク（必ず読むこと）

- 文字列ベースの PreToolUse フックは任意のコード実行の安全性を保証できない。`node -e` のような明示的に拒否する形式もある一方、許可された開発ツールや `python3 script.py` などが実行するスクリプト内部はこのフックからは検査できない。未知の外部コマンドも原則として引数がある場合は拒否する
- Make ターゲット（`make clean`）、`source file` や `. file` による通常ファイルの実行、`awk` の `system()`、`.git/config` に定義された alias（`-c` 以外）は検査しない
- `.claude/` への書き込み拒否は完全ではない。既知の書き込みコマンドでは書き込み先の実体パスや経由するシンボリックリンクを検査するが、検査後の置換（TOCTOU）、ジャンクション等のプラットフォーム固有の経路、許可されたツール内部で行われる間接的な書き込みまでは保証できない。未展開の変数等を拒否しても、網羅的な保護にはならない
- 同じく、`python`・`perl`・`node` などで組み立てたパスへの書き込みは、引数に `.claude` が現れない限り検出できない
- `python -c` の検査は危険語の一致（部分一致）と `open(` の検出であり、Python コード全体の AST allowlist ではない。次の回避経路が残る。いずれも `main` でも ALLOW であり、既存の未解決事項として #630 で管理し、Owner が暫定受容している。
  - 反射による書き込み。例: `python3 -c "import operator, io; operator.attrgetter('op'+'en')(io)('a.txt','w')"`。
  - `open(` を含まない形で危険語リストにない API。例: `os.fork()`、`zipfile.ZipFile(p,'w')`、`sqlite3.connect(...)`。
  - pickle の class / match による束縛経由（`open(` を含まない形）。例: `import pickle` と、`def __class_getitem__(cls, x, json=pickle): return json.loads(b'')` を持つ `class A:` を定義して `A[1]` で呼ぶ形（判定のみで ALLOW を確認）。同じ形でも `open(` を含むものは拒否される（#684 で DENY 固定。素の `open(` と #629 の 4 回の binding-track 回避を組み合わせた形も fail-closed で DENY）。
  - 未列挙のファイル操作・間接呼び出しには残余リスクがある。OS レベルの保護（読み取り専用マウントなど）を併用すること。
- `.claude/worktree-owners.json` は暗号や署名で守られていない。書き込みの拒否規則だけで守られており、この規則を回避する書き方があれば所有者の記録は改ざんされうる
- `.claude/` 配下は同じリポジトリ内のエージェントが編集できる。フック定義そのものを変更されると保護は外れる。そのため、ユーザー側の設定（`~/.claude/settings.json`）で同じフックを有効化するのは、リポジトリ所有者が行うこと
- 追加の対策として、OS レベルの保護を推奨する: 読み取り専用マウント、別の OS アカウントでの実行、コンテナ内での実行
- Windows では shell 形式のフックに Git Bash が必要。見つからない場合は `onFailure` により拒否される
- セッション内で実際にブロックされることは未確認。これは所有者が確認すること（検証では破壊的コマンドを実行しない）
- TOCTOU: 上記「書き込み」の節のとおり。完全な防止は保証しない
- PowerShell の括弧と Bash の subshell は区別する:PowerShell の `(...)` は同一 runspace の grouping であり cwd を伝播する（Bash 式の復元を適用しない）。`{ ... }` グループ（`if`・`while`・`foreach` 本体、scriptblock、hashtable）は呼び出し側スコープとして cwd を伝播する（Bash の brace group と同じ扱い）。条件分岐の成否は静的に判定できないため、本体が cwd を動かした場合は後続の相対パス判定を拒否する（cwd-uncertain。`if ($c) { Set-Location sub }; Remove-Item ../file.txt` は DENY。ブロック前の改行も許す。`& { ... }` の形は子スコープかつ不確定のため拒否する（pwsh/Windows 実機での実行確認は NOT_RUN）。Bash の `lastpipe`（最終段が現行シェルになる opt-in 設定）は既定 off を前提とし、残存リスクとして記録する。`try` 本体・`&` 呼び出し経由の移動など条件外の不確定移動は残存リスクとする
- 連鎖の境界: chain rule はテキスト順（`;`・`&&`・`||`・改行・`|` で後に現れるセグメント）に適用する。パイプで並行に動く `rm A | <変更>` の形（変更がテキスト順で後）は対象外の残存リスクとする。ビルド・テストツール（`make` 等）や `git` フックが起こす変更は中身を検査できないため、連鎖の汚染源としない（残存リスクとして記録）。`eval` 文字列の中身は呼び出し側シェルとして再帰的に検査し、中のファイルシステム変更は汚染源になる（中の `cd` は後続の判定基準も動かす）。`source`・`.` による通常ファイルの実行は検査しない。subshell・子プロセスの中の cwd 変更は親の判定に持ち込まないが、中のファイルシステム変更は親から見える変更として汚染を伝播する。書き込み後の追記（`echo a > f && echo b >> f`）のような benign な連鎖も拒否される。分割して実行すること
- 条件分岐・ループ後の cwd は不確定として扱う（run-12）:Bash の `if`・`while`・`until`・`for`・`case`・`select` 本体、PowerShell の条件・ループ本体が cwd を動かした場合、その後の相対パス判定は拒否する（cwd-uncertain）。`then if` のような入れ子は内側のスコープとして数える。パイプライン段・バックグラウンドとして実行される条件複合文も subshell として扱い、本体の `cd` を親に漏らさない。`if true` のような確定条件でも区別せず拒否する（摩擦。絶対パスへの `cd` で確実性は回復する）。`time`・`!`・`command` 接頭辞付きの条件、`try` 本体、ループ変数の展開などは対象外の残存リスクとする
- 条件分岐の各 arm は分岐点から判定する（run-12 OQww/P7k3、run-13 M3）:`else`・`elif` 以降は分岐点の cwd・確実性・taint から判定し直し、taint は出口で結合する。前 arm の絶対 `cd` が確実性を消しても else arm の起点には引き継がない（不確定な起点は不確定のまま）。条件部自体は必ず実行されるため条件の汚染は保持し（`then` 終了時・PowerShell block 開始時に snapshot）、前段 arm の汚染は落として出口で結合する。スコープ内で一度でも cwd が動けば不確定とする（最終的に戻っても確定に戻さない。スキップされた本体の可能性を含む）。`then if` のような入れ子は内側のスコープとして数える。PowerShell では then 本体の閉じで entry が pop されるため、直前の条件の snapshot（cwd・確実性・taint）を保持し `else`・`elseif` arm の起点とする。then arm の移動・taint は次 arm の entry に引き継ぎ出口で結合するため、後続の判定は全 arm を保守的に結合したものになる
- `&&`・`||` はパイプラインを終える（run-12 OQwd）:`;` と同じく直前のパイプラインを閉じて外側の cwd に戻すが、新しいバックグラウンドリストは始めない（`&` の起点は `;` 境界のまま）
- 子スコープの出入口では cwd と確実性を対で戻す（run-12 OQwj、run-13 M1/M2）:subshell・coproc・パイプライン段・バックグラウンド・brace 段の出入口では cwd と cwd_fuzzy を同時に保存・復元する。子の中で絶対 `cd` が確実性を消しても、親の不確定は保たれる。パイプライン entry は snapshot 自身の (cwd, 確実性) ペアを保ち、直前段の確実性で上書きしない（時点の異なる確実性を古い cwd に付与しない）。条件の閉じで run 開始点を更新するため、pipe 直前の不確定は段と閉じ境界を越えて残る。subshell・coproc は run 開始点（run_start・bg_start）もスコープローカルに保存・更新・復帰し、内側の `cd`・`;`・`&&` が外側の run を汚さない（外側は閉じで復帰する）。`eval`・同一シェル呼び出し（`command`・`builtin`・`time` 経由の組み込み到達時）が確実な cwd を確立した場合は親にも publish する（assign）。taint は共有のまま
- 存在しないディレクトリへの `cd` は失敗として扱う（run-12 OQwR）:同一コマンド内で先行変更がなく（taint なし）、フック時点で存在しないディレクトリへの `cd` はシェルが古い cwd を保つ。`./x` のような明示パスは CDPATH の影響を受けないため確定的に古い cwd を保つ。素名（`cd missing`）は CDPATH 経由で成功しうるため、cwd は保つが結果は不確定とする。`eval 'cd missing'; cd ..` のような形でリポジトリ外の削除が許可されることはない。taint がある場合（`mkdir d && cd d`）は従来どおり字句更新する
- brace の開閉は単独語を要求する（run-12）:`{` は空白・文末の直前でのみグループを開き、`}` は空白・文末・`;`・`&`・`|`・`(`・`)`・`<`・`>` の直前でのみ最も内側のスコープを閉じる（Bash の動作を確認）。`{echo`・`}echo`・`}#c` は結合語として扱い、未知コマンドは拒否する。`coproc { ...; }` の複合本体は subshell スコープとし、入れ子（`{ coproc { ...; }; ...; }`）ではスコープ種別のスタックで対応を取る
- パイプラインは空行・コメントを越えて継続する（run-12）:`|` の後に改行・空行・コメントだけが続く場合、パイプラインは継続し次の行は新しいコマンドではない（Bash の動作を確認）。`cd` が段 subshell 内で実行されるため、後続の相対 rm はリポジトリ外として拒否される
- 未解決のミューテーション: `tests/host/test_claude_destructive_guard.py` の `KNOWN_UNRESOLVED_MUTANTS`（21 件）。各項目は到達不能・同値と判断したもの、または既存の fail-closed 規則により判定が変わらないものであり、同値だとは証明していない。検出されない変異の一覧と理由は同ファイルに記録する。`MutationRegisterTests` が件数を固定している
- ビルド・テストツール（所有者の判断, Round A 選択肢 4）: `make`、`npm`、`pytest`、`dotnet`、`node`、`cargo`、`rustc`、`gcc`、`clang`、`cmake`、`ninja`、`python` は信頼済みリポジトリでの利用に限り許可する。引数はリポジトリ内に限る（絶対パス、ドライブ相対、`~`、`..`、保護された名前、未展開の変数は拒否）。ツールごとに、コードを実行するオプション（`node -e`、`cmake -E`、`pytest -p`、`npm -g` など）と、リポジトリ外へ書く・公開するサブコマンド（`npm exec`、`npm publish`、`cargo install` など）を拒否する
- ビルド・テストツールの限界: これらは Makefile のレシピ、npm スクリプト、テストコード、ビルドスクリプトなど、プロジェクトのコードを実行する。フックはその中身を検査できず、ツールが内部で起こす操作には適用されない。OS レベルの隔離は後続の課題とする
- 名前にパスを含むプログラム（`./x`、`C:\...\x.exe`）は、引数の有無にかかわらず検査できないため拒否する
- git の長いオプションは、一意な接頭辞（`--forc`、`--del`）も同じ扱いで拒否する。`git -c` は色や出力形式のキーに限る。`git worktree remove` は拒否する
