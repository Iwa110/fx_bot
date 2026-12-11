# FX日次分析プロンプト（軽量ゲート版）

**使い方**: 自動ルーティン（平日 07:30 JST scheduled）/ 手動ともに本手順を実行する。
source of truth は `CLAUDE.md` Top of mind。flags 判定ロジックと「いま稼働中の戦略」一覧は
`optimizer/daily_gate.py`（`STRATEGIES` / `LIVE_ALLOWED`）に集約。

---

## STEP 0: ゲート実行（必須・これだけで終わるのが通常日）

```bash
git pull origin main
python3.13 optimizer/daily_gate.py
```

出力 JSON: `{"date", "flags": [{"type","detail"}...], "summary", "context"}`

- **flags が空** → `summary` をそのまま PushNotification で通知して**終了**。追加分析・ファイル読込はしない。
- **flags がある** → 下記「flag別の分析」のうち**該当 type の項目だけ**実施し、通知する。

データは VPS が毎日 19:50 JST に push する分まで（朝の時点で前夜 19:50 以降の取引は未反映）。
集計窓は前回 sync から遡って 24h（月曜朝は 72h）。`context.window_jst` に表示される。

`summary` の読み方（例）:
`FX 12-12 実24h+0円(0) | MR_AC:A段 n1 累+6,368 DD0.0% | SHK:n0 累+0 DD0.0/8万 | demo7d CC-3.0万(1) GN+0(0) NC+0(0) GTB+0(0) | HB 18/18 | 異常なし・監視継続`
- 実24h: 実弾口座(oanda_live)の窓内損益(決済数)
- MR_AC / SHK: 実弾の段階・決済数・live開始以降の累計・現在の実現DD（SHK は 8万円で新規停止）
- demo7d: demo(axiory)の直近7日 損益(決済数)。CC=CADCHF, GN=GBPNZD, NC=NZDCAD, GTB=五十日
- HB: 稼働中戦略の daemon のうち sync 時点で動いていた数 / 監視数

---

## flag別の分析（該当 type のみ）

| type | 条件 | やること |
|------|------|----------|
| `script_error` | mr_forward_review / daily_step1 の異常終了、history.csv/snapshot/heartbeat 解析失敗 | `detail` のエラーを確認し原因（CSV破損・列追加・依存）を特定。直せる場合は修正案を示す |
| `unexpected_trade` | LIVE で MR_AC(20260050 AUDCAD) / SHK_UJ(20260060 USDJPY) / 停止前 Grid の決済 以外の取引（既知手動取引は除外済） | 取引内容を提示し、手動か bot 誤作動か要確認とユーザーに問う。demo 専用戦略の magic が LIVE に出ていれば daemon の broker 指定ミスを疑い停止推奨 |
| `live_lot_mismatch` | SHK_UJ LIVE の lot が `vps/shock_monitor.py` LIVE_LOT_PER_PAIR と不一致 | 起動ログの lot / contract_size を確認するよう促す |
| `margin` | LIVE ストップアウト `[so ...]` / `account_snapshot.csv` 維持率<150% | 発生時刻・建玉状況を確認し、ロット/入金の具体策を提示 |
| `fs_slippage` | 停止中 LIVE Grid の残建玉で FS 実損 > 設定×1.3 | 当該バスケットのレッグを history.csv で確認、ギャップ/週明け起因か執行不整合かを判定 |
| `grid_live_new_entry` | LIVE_ENTRY_STOPPED 後に Grid magic の建玉を検出（逸脱） | Grid daemon の LIVE_ENTRY_STOPPED が誤って False になっていないか VPS ログで確認し、原因特定まで当該 daemon を停止提案 |
| `heartbeat_stale` | 稼働中戦略の daemon が **sync 時点で** 閾値を超えて heartbeat 未更新（`[実弾]` 付きは実口座） | `detail` の daemon を VPS で確認するよう促す（`restart_watcher.bat <family>` で再起動）。`[実弾]` を冒頭に置く。CLAUDE.md に意図的停止の記載があればそれと照合 |
| `heartbeat_missing` | 稼働中戦略の heartbeat キーが無い | daemon 未起動か、`process_watcher` の対象漏れ。`register_strategy_watchers.bat` / `restart_watcher.bat` の実行状況を確認するよう促す |
| `sync_stale` | 最新 heartbeat が 26h より古い | VPS のタスク `FX_Sync_History`(19:50) が止まっている。全判定が古いデータに基づく旨を通知し、VPS で `python vps/sync_history.py` を促す |
| `mr_kill` | MR_AC / MR_CC 12moPF<1.0 or 実現maxDD>MC95、または BASKET | `python3.13 optimizer/mr_forward_review.py --pair <PAIR>` で詳細確認 → 停止&前提再検証を推奨（MR_CC は demo のみ＝実資金リスクなし） |
| `mr_ac_state_missing` | state file 未同期 | VPS で `python sync_history.py` → `git pull origin main` を促す。解消まで DD 系フラグはスキップ |
| `mr_ac_hard_stop` | MR_AC 実現DD がステージ閾値(A:10%/B:20%/C:28%)に到達 | daemon は CLOSE_ONLY 移行済みの可能性が高い。VPS ログで `hard_stop_active=True` を確認。再開は state JSON の `hard_stop_active` を `false` に手動書き換え → daemon 再起動（提案のみ） |
| `mr_ac_dd_warn` | 同閾値の 80% に到達 | 連続損失中かトレンドか判断。段階降格を提案（提案のみ） |
| `mr_ac_pf_low` | n≥30 以降 live PF<1.0 | `mr_ac_weekly_report.py` で週次詳細を確認。段階降格または一時停止を提案（提案のみ） |
| `mr_ac_demo_ratio` | n≥30 以降 live 平均 < demo 平均×50% | `mr_ac_weekly_report.py --weeks 12` で推移を確認。段階降格を提案（提案のみ） |
| `mr_ac_8w_pnl` | 直近8週損益合計 < 0 | 週次内訳を確認し損失の集中時期を特定。段階降格を提案（提案のみ） |
| `mr_ac_promote_ready` | 昇格条件（A→B / B→C）達成 | `vps/mr_monitor.py` の lot を次段階へ手動更新 → VPS で `git pull` → daemon 再起動を提案（提案のみ） |
| `shk_hard_stop` | SHK_UJ 実現DD ≥ 80,000円、または state の hard_stop_active=true | daemon は新規エントリー停止済みのはず。再開は state JSON の `hard_stop_active` を `false` に手動書き換え（提案のみ、実行はユーザー判断） |
| `shk_dd_warn` | SHK_UJ 実現DD ≥ 64,000円(80%) | 直近の決済を history.csv で確認し、続行か lot 縮小かの判断材料を提示（提案のみ） |

詳細が必要な時のみ `python3.13 optimizer/daily_gate.py --verbose`（補助スクリプトの生出力を同梱）を使う。
戦略別の数字は `context.strategies`、MR キルスイッチの元数字は `context.mr_kill_review`。

**原則**: 損失/大DD時期は予測不能。新戦略提案はしない。demo 戦略の成績は情報として扱い、flag 以外で停止を勧めない。

---

## 通知（PushNotification, 200字以内）

- flags 空: `summary` をそのまま送る。
- flags あり: `summary` の末尾を「最重要点1行」（例: `SHK_UJ 実現DD6.5万/8万に接近`）に置き換えて送る。LIVE リスク逸脱を冒頭に置く。

---

## 参照（変更時のみ更新）

- 稼働中戦略と heartbeat キー: `daily_gate.py` STRATEGIES（戦略を足す/止めたら更新）
- LIVE で許容する magic/symbol: `daily_gate.py` LIVE_ALLOWED（+ 停止前 Grid 4本の決済）
- 既知手動取引の除外リスト: `daily_gate.py` KNOWN_MANUAL（CLAUDE.md「既知の手動取引」と同期）
- 維持率: `optimizer/account_snapshot.csv`（`date_jst,broker,balance,equity,margin_level`）。margin_level 空欄はノーポジ
- SHK_UJ の state(`vps/shock_monitor_state_USDJPY_oanda_live.json`)は sync_history.py が同期（VPS 側の pull 後から）。未同期でも DD は history.csv から判定する
