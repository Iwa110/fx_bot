# FX Bot 戦略仕様書

生成日: 2026-05-28  
対象: `C:\Users\Administrator\fx_bot\vps\` 以下のPythonスクリプト

---

## 目次

1. [BB逆張り戦略](#1-bb逆張り戦略-bb_monitorpy-v23)
2. [MOM モメンタム順張り](#2-mom-モメンタム順張り-daily_tradepy)
3. [CORR 平均回帰](#3-corr-平均回帰-daily_tradepy)
4. [STR 通貨強弱](#4-str-通貨強弱-daily_tradepy)
5. [TRI 三角裁定](#5-tri-三角裁定-daily_tradepy)
6. [SMA Squeeze Play](#6-sma-squeeze-play-sma_squeezepy-v46)
7. [stat_arb 統計的裁定](#7-stat_arb-統計的裁定-stat_arb_monitorpy)
8. [TOD 時間帯別平均回帰](#8-tod-時間帯別平均回帰-tod_monitorpy)
9. [200MA Pinbar](#9-200ma-pinbar-ma200_pin_barpy)
10. [SMC_GBPAUD](#10-smc_gbpaud-trail_monitorpy-管理)
11. [トレーリングストップ共通仕様](#11-トレーリングストップ共通仕様-trail_monitorpy)
12. [共通リスク管理](#12-共通リスク管理-risk_managerpy)
13. [COT極値×日足トレンド](#13-cot極値日足トレンド-cot_monitorpy-v2)
14. [グリッド戦略](#14-グリッド戦略-grid_monitorpy-v8)
16. [相関クロス平均回帰 3段不等分割](#16-相関クロス平均回帰-3段不等分割-mr_monitorpy-v2)

---

## 1. BB逆張り戦略 (bb_monitor.py v29)

### 概要
ボリンジャーバンドの逆張り戦略。5分足でBBタッチを検出し、上位足フィルターを適用。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20250001 |
| 注文コメント | `BB_{PAIR}` (例: `BB_GBPJPY`) |
| 実行間隔 | 5分毎（Task Scheduler） |
| 最大総ポジション | 13 |

### 対象通貨ペア・設定

| ペア | 有効 | JPY系 | σ値 | max_pos | SL倍率(ATR) | TP倍率 | 動的決済 | ペア別フィルター | 時間帯制限(UTC) |
|------|------|-------|-----|---------|-------------|--------|----------|-----------------|----------------|
| GBPJPY | ✅ | ✓ | **2.0** | **2** | **2.5** | SL×1.5 | なし | htf4h_rsi_bw (Buy RSI<60/Sell RSI>55, BBwidth>20avg×1.2) | 制限なし |
| USDJPY | ✅ | ✓ | 2.0 | **2** | **2.5** | SL×1.5 | **T_max=8h + exp TP Decay(τ=8h)** | htf4h_rsi_bw (Buy RSI<55/Sell RSI>45, BBwidth>30avg×0.8) | 制限なし |
| EURJPY | ✅ | ✓ | 1.5 | 1 | 2.5 | SL×1.5 | **T_max=6h 強制決済** | htf4h_only (4h EMA20方向一致のみ) | 9h,17h |
| EURUSD | 停止中 | - | 1.5 | 1.2 | - | なし | - | (データ蓄積中) | 全停止 (v20) |
| GBPUSD | 停止中 | - | 1.5 | 1.2 | - | なし | - | なし | 全停止 (v20) |
| USDCAD | 停止中 | - | 1.5 | 1.5 | - | なし | - | なし | 全停止 |

**停止理由:**
- EURUSD (v20停止): BT全組合せ最高PF=0.681 (N=132)、BB戦略との相性不良
- GBPUSD (v20停止): 実稼働PF=0.397、BT最高PF=0.854 (N=153)、目標未達

**v29 バグ修正・インシデント記録 (2026-06-05〜06-08):**
- **不具合**: `is_in_cooldown` が `DEAL_REASON_SL` のみ対象のため、T_max強制決済（`DEAL_REASON_EXPERT` / `BB_time_stop` コメント）後にクールダウンが発動せず、未反転BBシグナルへ毎分即時再エントリーを反復。
- **被害**: 2026-06-05 NFP時間帯(UTC 11-12時)にEURJPY 71件・-549,300円の異常損失発生。バグポジションは2026-06-08に+1,331,620円で決済（偶発的回収）。
- **修正**: `is_in_cooldown` に `BB_time_stop` コメント判定を追加。SL/T_max 両方で COOLDOWN(15分)を適用。v29実装・push済み。
- **EURJPY Phase1 nリセット**: バグ71件を無効化。**正常サンプル n=9 からリセット（2026-06-08）**。

**EURUSDパラメータ (v23 BT推奨値・稼働再開時参照用):**
- `sl_atr_mult=1.2`, `bb_width_th=0.002`, `rsi_buy_max=35`, `rsi_sell_min=65`
- BT根拠 (eurusd_bb_bt.py, 2026-05-19, 5mデータ3.5ヶ月): rsi=35/65 PF=2.906 n=12
- 注意: rsi_ok は calc_bb_signal 内で未チェック（意図的仕様）→ RSI値はログのみ反映

### エントリー条件（フィルター適用順）

**Step 1: 1時間足レンジフィルター**
- 1h足 BB(period=20, σ=1.5) のσ位置を確認
- |σ| > 1.0 → トレンド判定でスキップ（レンジ外）

**Step 2: 5分足BBタッチ確認**
- BB(period=20, σ=ペア別) の終値比較
- 終値 >= upper → SELL方向
- 終値 <= lower → BUY方向

**Step 3: RSIフィルター (RSI14)**
- BUY方向: RSI ≤ 40 (グローバルデフォルト)
- SELL方向: RSI ≥ 60 (グローバルデフォルト)
- **注意**: rsi_ok は `calc_bb_signal()` 内で**チェックされない**（意図的仕様）
  - RSI値はログ記録のみ。ペア別 rsi_buy_max/rsi_sell_min を設定しても live 動作には影響しない
  - エントリー可否は Step 5 の htf4h_rsi_bw フィルターで管理

**Step 4: ペア別追加フィルター（参照のみ・現行未使用）**
- v20以降: GBPJPY/USDJPY/EURJPY ともに filter_type=None

| フィルター | 内容 |
|-----------|------|
| F1 Momentum | 直近N本の終値モメンタム（BUY→下落中、SELL→上昇中） |
| F2 Divergence | 合成レートとの乖離確認（JPYペアのみ: EURJPY=EURUSD×USDJPY、GBPJPY=GBPUSD×USDJPY） |

**Step 5: 4時間足フィルター（ペア別）**

| ペア | フィルター種別 | Buy条件 | Sell条件 |
|------|--------------|---------|---------|
| GBPJPY | htf4h_rsi_bw | 4h EMA20上方 + RSI<60 + BBwidth>20avg×1.2 | EMA20下方 + RSI>55 + BBwidth |
| USDJPY | htf4h_rsi_bw | 4h EMA20上方 + RSI<55 + BBwidth>30avg×0.8 | EMA20下方 + RSI>45 + BBwidth |
| EURJPY | htf4h_only   | 4h終値 > EMA20 | 4h終値 < EMA20 |

### 決済条件
- **TP**: SL × fixed_tp_rr (ペア別・上表参照)
  - v21以降: Stage2トレーリングSL廃止 → 固定TP採用
- **SL**: ATR(H1 14本) × sl_atr_mult（ペア別、上表参照）
- trail_monitorによるトレーリングストップ管理（→ §11参照）

**動的決済（v26）**
| ペア | T_max | TP Decay | BT根拠 (bb_dynamic_exit_bt.py, IS=60%/OOS=40%) |
|------|-------|----------|------------------------------------------------|
| USDJPY | 8時間超過で強制決済 | 指数減衰 τ=8h: TP(t) = init × (1/3.75 + 2.75/3.75 × exp(-t/8)) | Baseline OOS PF=1.137 → **1.211** (+6.5%) |
| EURJPY | 6時間超過で強制決済 | なし（TP固定） | Baseline OOS PF=1.047 → **1.137** (+8.7%) |
| GBPJPY | なし | なし | T_max追加でOOS PF=1.130→1.079 に劣化のため対象外 |

**v27 GBPJPY bb_sigma 変更（2026-05-28）**
- GBPJPY bb_sigma: 1.5→**2.0**（USDJPYと同じ「より深い逆張り」設計）
- BT根拠 (bb_analysis_bt.py, 5m足全データ): σ=1.5 PF=1.019 → σ=2.0 PF=1.275 (N=268)
- 直近5000本でも PF=1.509→2.190 と改善確認

### ロット計算
- 基本: 残高×1.5% ÷ (SL価格差 × 100,000 × レート) → 0.01単位切り捨て
- 上限: 0.2lot / 下限: 0.01lot
- JPYペア: MAX_JPY_LOT=0.4 超過はスキップ

### その他のリスク管理
- クールダウン: SL後 **および T_max強制決済(BB_time_stop)後** 15分間、同ペアのエントリーをスキップ（COOLDOWN_MINUTES=15）
  - v29(2026-06-05)修正: T_max決済は reason=DEAL_REASON_EXPERT のため旧 is_in_cooldown(reason==SL判定)を素通りし、未反転シグナルへ毎分の即時再エントリー（大量エントリー）を発生させていた。BB_time_stopコメント判定を追加し是正（対象: T_max設定ペアのUSDJPY/EURJPY）
- 同一ペア複数ポジション: GBPJPY/USDJPY は max_pos=2（BBタッチは独立イベント。BT: GBPJPY +0.051, USDJPY +0.127 PF改善確認）
- 日次損失上限: -50,000円 (BB戦略合計) → 超過で当日停止

---

## 2. MOM モメンタム順張り (daily_trade.py)

### 概要
日足のモメンタムを測定し、メインペアとフィルターペアが同方向に動いていればエントリー。

### 基本情報
| 戦略名 | Magic番号 | 注文コメント |
|--------|----------|-------------|
| MOM_JPY | 20240101 | `FXBot_MOM_JPY` |
| MOM_GBJ | 20240102 | `FXBot_MOM_GBJ` |
| MOM_ENZ | 20240105 | `FXBot_MOM_ENZ` |
| MOM_ECA | 20240106 | `FXBot_MOM_ECA` |
| MOM_GBU | 20240107 | `FXBot_MOM_GBU` |
| 実行タイミング | - | 毎朝7時 + 夕方19時 |

### 対象通貨ペア・パラメータ

| 戦略 | メインペア | フィルターペア | period | mom_th | filter_th | EMA200 | 月曜倍率 | BT結果 |
|------|-----------|--------------|--------|--------|-----------|--------|---------|--------|
| MOM_JPY | USDJPY | EURJPY | 10 | 0.015 | 0.005 | なし | ×1.5 | PF=1.571 n=58 |
| MOM_GBJ | GBPJPY | USDJPY | 7 | 0.015 | 0.002 | なし | ×1.5 | PF=1.446 n=45 |
| MOM_ENZ | EURNZD | EURUSD | 14 | 0.007 | 0.005 | なし | ×1.5 | PF=1.150 n=53 |
| MOM_ECA | EURCAD | USDCAD | 7 | 0.015 | 0.002 | あり | ×1.5 | PF=4.109 n=11 |
| MOM_GBU | GBPUSD | EURUSD | 10 | 0.007 | 0.002 | あり | ×1.0 | PF=1.427 n=56 |

### エントリー条件

```
mom  = (現在終値 - period日前終値) / period日前終値  [メインペア]
fmom = (現在終値 - period日前終値) / period日前終値  [フィルターペア]

BUY:  mom > mom_th AND fmom > filter_th
SELL: mom < -mom_th AND fmom < -filter_th

月曜日: mom_th *= monday_th_mult
EMA200フィルター(use_ema200_filter=True の場合):
  BUY:  現在値 > EMA200(D1, 200本) のみ
  SELL: 現在値 < EMA200(D1, 200本) のみ
```

### 決済条件
- **TP/SL**: ATR(D1 14本)ベース、risk_manager.calc_tp_sl() で計算
  - デフォルト乗数は戦略共通 (tp=2.0×ATR, sl=1.5×ATR)
  - trail_monitorがStage2/Stage3でSLを移動（→ §11参照）

### ロット計算
- 残高×1.5%リスク方式（§12参照）

---

## 3. CORR 平均回帰 (daily_trade.py)

### 概要
AUDNZDのローリングZスコアが±2.0を超えたら平均回帰方向にエントリー。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20240103 |
| 注文コメント | `FXBot_CORR` |
| 対象ペア | AUDNZD |
| 時間足 | D1 |
| 実行タイミング | 毎朝7時 + 夕方19時 |

### パラメータ
| パラメータ | 値 |
|-----------|-----|
| corr_window | 60本 |
| z_entry | 2.0 |
| z_exit | 0.0 |
| hold_period | 5日 |

### エントリー条件
```
closes = 直近60本の終値
z = (closes[-1] - mean(closes)) / std(closes)

BUY:  z <= -2.0  (過剰下落 → 平均回帰)
SELL: z >= +2.0  (過剰上昇 → 平均回帰)
```

### 決済条件
以下のいずれか早い方:
1. **Zスコア回帰**: |z| <= 0.0 になったとき
2. **hold_period**: エントリーから5日経過

- **TP/SL**: ATR(D1)ベース、tp=1.5×ATR, sl=2.0×ATR（risk_manager.MULTIPLIERS参照）

### ロット計算
- 残高×1.5%リスク方式（§12参照）

---

## 4. STR 通貨強弱 (daily_trade.py)

### 概要
10通貨ペアのリターンから最強・最弱通貨を特定し、最適ペアでエントリー。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20240104 |
| 注文コメント | `FXBot_STR` |
| 時間足 | D1 |
| 実行タイミング | 毎朝7時 + 夕方19時 |
| hold_period | 5日 |

### 対象通貨ペア（スコア計算用）
EURUSD, GBPUSD, AUDUSD, USDJPY, EURGBP, USDCAD, USDCHF, NZDUSD, EURJPY, GBPJPY

### パラメータ
| パラメータ | 値 |
|-----------|-----|
| lookback | 10日 |
| min_spread | 0.015 |
| BT最優PF | 1.749 (lb=10) |

### エントリー条件
```
各通貨のスコア = 直近lookback日間のリターン合計
  Base通貨 → +ret / Quote通貨 → -ret

strongest = 最高スコア通貨
weakest   = 最低スコア通貨
spread    = strongest - weakest スコア差

条件:
  spread >= 0.015 (min_spread)
  EMA200(D1)フィルター:
    BUY:  現在値 > EMA200
    SELL: 現在値 < EMA200

最適ペア選択: strongest-weakest の組み合わせに最もマッチするペアを選択
```

### 決済条件
- **hold_period**: エントリーから5日経過で強制クローズ
- **TP/SL**: ATR(D1)ベース、tp=2.5×ATR, sl=1.5×ATR

### ロット計算
- 残高×1.5%リスク方式（§12参照）

---

## 5. TRI 三角裁定 (daily_trade.py)

### 概要
EURUSD/GBPUSDの理論値からEURGBPの乖離を検出し、収束方向にエントリー。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20240108 |
| 注文コメント | `FXBot_TRI` |
| 対象ペア | EURGBP |
| 実行タイミング | 毎朝7時 + 夕方19時 |

### パラメータ
| パラメータ | 値 |
|-----------|-----|
| entry_th | 0.0007 |
| tp_ratio | 0.7 |
| sl_th | 0.002 |
| BT結果 | PF=3.272 n=113 |

### エントリー条件
```
theory = EURUSD_mid / GBPUSD_mid
actual = EURGBP_mid
diff   = actual - theory

BUY:  diff <= -0.0007  (実勢が理論値より安すぎる → 収束でBUY)
SELL: diff >= +0.0007  (実勢が理論値より高すぎる → 収束でSELL)
```

### 決済条件
- **TP**: |diff| × 0.7（乖離幅の70%を目標に収束）
- **SL**: 固定 0.002（200pips相当）

### ロット計算
- 残高×1.5%リスク方式（SL=0.002固定で逆算）

---

## 6. SMA Squeeze Play (sma_squeeze.py v4.6)

### 概要
SMA200スロープフィルター + SMA圧縮中の押し目でトレンドフォロー（低WR・高RR型）。v3で日足SMAスロープフィルター追加・COOLDOWN=180分、v4でATR-adaptive trailing stop導入（be_r廃止）、v4.2でtrail_start_multインフラ追加、v4.3でEURJPY停止・T_max=24h追加、v4.4でUSDJPY squeeze_th緩和、**v4.5でATRトレーリング無効化（実稼働WR~0%の真因）・GBPJPY停止**。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20260010 |
| 注文コメント | `SMA_SQ_{PAIR}` (例: `SMA_SQ_USDJPY`) |
| 実行間隔 | 60秒ループ |
| 最大総ポジション | 3（各ペア最大1ポジション） |
| クールダウン | 180分/ペア（**v4.6: 強制決済(TMAX/force-close/slope-exit)時に決済時刻起点で再武装**。エントリー時刻基準のままだと長時間保有後の強制決済で失効済みとなり即再エントリーしうるギャップを是正） |
| ハートビート | 30サイクル毎（約30分）にログ出力 |

### 対象通貨ペア・パラメータ

| ペア | 有効 | TF | SMA短期 | SMA長期 | squeeze_th | slope_period | RR | SL倍率 | atr_trail_mult | trail_start_mult | tmax_hours | daily_sma | daily_sp |
|------|------|-----|--------|--------|-----------|-------------|-----|-------|---------------|-----------------|------------|-----------|----------|
| USDJPY | ✅ | 4h | 25 | 150 | **1.5%** | 5 | 2.5 | 1.5 | **0.0** (無効) | 0.0 | **24h** | 20 | 3 |
| GBPJPY | ❌ | 1h | 25 | 250 | 0.5% | 10 | 2.0 | 1.5 | **0.0** (無効) | 0.0 | **24h** | 20 | 3 |
| EURUSD | ✅ | 4h | 25 | 200 | 2.0% | 10 | 2.5 | 1.0 | **0.0** (無効) | 0.0 | **24h** | 50 | 3 |
| GBPUSD | ❌ | 1h | 15 | 250 | 1.5% | 20 | 2.0 | 1.0 | 1.5 | 0.0 | None | 20 | 5 |
| EURJPY | ❌ | 4h | 15 | 150 | 2.0% | 20 | 2.5 | 1.5 | **0.0** (無効) | 0.0 | None | 20 | 5 |

**GBPUSD停止理由:** live PF<1.0（データ蓄積中だが有効エントリーなし）
**EURJPY停止理由 (v4.3):** 実稼働WR=0%（n=2, -9,900円）。94.6h保有でSL到達。BT PF=3.673だが実稼働と乖離が大きいため一時停止。
**USDJPY squeeze_th変更 (v4.4):** 2.0→1.5。BT PF=1.972 WR=46.2%（現行2.0: PF=1.815）。実稼働直近3M月平均0.94件/月(<1.0閾値)のため緩和。EURUSD は2.0が最適PF=2.670のため維持。

**v4.5 ATRトレーリング無効化（2026-06-02・実稼働WR~0% n=20 -19,285円の真因特定）:**
乖離分析（`optimizer/sma_squeeze_divergence_bt.py`）で、実機の決済スタック（ATRトレール0.5×を60秒毎・tick.bidでイントラバーにラチェット）がSLを~0.5×ATR／建値まで締め上げ、RR=2.0-2.5のTP到達前にストップアウトしていることを特定。本戦略は低WR・高RR型で、数少ない大勝ちを刈ると優位性が消滅する。実トレード指紋: TP到達0件・多数の「pnl≒0 [sl]」(建値トレール後ストップ)。
- 棄却仮説: 次バーopen執行(PF 1.642→1.645、1h/4h足では無影響)、スクイーズ解放トリガー(n=0-1、シグナル消滅→「圧縮中」ゲートは意図的設計)、スプレッド(PF -3〜7%)。
- 対策: atr_trail_mult 0.5→0.0（USDJPY/EURUSD）。トレール無しBT: USDJPY PF 1.34→2.48。
- **GBPJPY停止:** トレール無効でもBT PF=0.999<1.2、かつ実稼働で最大損失。再設計まで停止。
- **注意:** `sma_squeeze_exit_bt.py` のtrail検証(下表)はバー終値ベースのみでイントラバー締め上げを無視→信頼不可（USDJPY/GBPJPYで符号が逆）。

**ATR trail BT結果（exit BT, 415runs, atr_trail_mult=0.5, keep_tp=True）※v4.5で信頼不可と判明:**
| ペア | baseline PF | ATR trail PF | 改善幅 |
|------|------------|-------------|--------|
| USDJPY | 1.815 | ~~4.441~~ | ~~+2.63~~（イントラバー未考慮の誤り） |
| EURUSD | 2.670 | ~~5.193~~ | ~~+2.52~~ |
| GBPJPY | 1.462 | ~~2.883~~ | ~~+1.42~~ |
| EURJPY | 3.673 | 3.673 | ±0（trail無効が最適） |

**乖離分析BT結果（divergence BT, 実機決済スタック移植, 2024-04〜2026-04）:**
| ペア | 素のBT PF | trail込PF | trail無しPF | 判定 |
|------|----------|----------|------------|------|
| USDJPY | 1.642 | 1.337 | **2.475** WR61.5% | ✅ |
| EURUSD | 1.544 | 1.653 | 1.157 | ⚠️ボーダー(要監視) |
| GBPJPY | 1.462 | 0.523 | 0.999 | ❌停止 |

### エントリー条件（確定足 iloc[-2] で判定）

```
1. ADX14 > 20  (トレンド強度フィルター)

2. スクイーズフィルター:
   divergence_rate = |SMA_short - SMA_long| / SMA_long × 100
   divergence_rate <= squeeze_th  (スクイーズ状態)

3. スロープフィルター (1h/4h足):
   SMA_long 直近slope_period本が厳密単調増加 → slope=True(UP)
   SMA_long 直近slope_period本が厳密単調減少 → slope=False(DN)
   どちらでもない → スキップ

4. 日足SMAスロープフィルター (v3 2026-05-16):
   日足close のrolling(daily_sma)SMA の直近daily_slope_period本の傾き
   1h UP かつ 日足DN → スキップ
   1h DN かつ 日足UP → スキップ
   日足不定 → 通過（フィルターなし）
   日足データ: 1h足からresample_1d()で生成

5. 方向別エントリー条件:
   LONG  (slope=True):
     現在終値 > SMA_long
     前足終値 < SMA_short  (スクイーズ内)
     現在終値 > SMA_short  (ブレイクアウト)
     現在足が陽線 (close > open)

   SHORT (slope=False):
     現在終値 < SMA_long
     前足終値 > SMA_short
     現在終値 < SMA_short
     現在足が陰線 (close < open)
```

### 決済条件

| 条件 | 内容 | 優先度 |
|------|------|--------|
| TP | エントリー ± ATR14×sl_atr_mult×rr | 自動（MT5） |
| SL | エントリー ± ATR14×sl_atr_mult（初期値）| 自動（MT5、trail更新あり） |
| 強制決済 (force-close) | SMA_long逆ブレイク (LONG→終値<SMA_long) | 最優先 (manage_positions) |
| T_max強制決済 | tmax_hours超過で成行決済 `[TMAX]` ログ出力 | slope-exitより優先 |
| A-1 slope-exit | SMA_long傾き反転 slope_exit=3本連続 | 次優先 (manage_positions) |
| ATR-adaptive trail | trail_dist=ATR14×atr_trail_mult、SLを有利方向にラチェット | 常時監視 (manage_atr_trail, 60秒毎) |

**ATR trail詳細 (v4 / v4.5で全有効ペア無効化):**
- `trail_dist = ATR14_current × atr_trail_mult`（ボラ拡大時に自動拡幅）
- Long: `new_sl = bid - trail_dist`。`new_sl > p.sl` の時のみSL更新
- Short: `new_sl = ask + trail_dist`。`new_sl < p.sl` の時のみSL更新
- ログ: `[ATR_TRAIL] USDJPY LONG SL 149.50->149.80 locked=+0.30 atr=1.00 mult=0.5 ticket=X`
- **v4.5: 全有効ペアで atr_trail_mult=0.0（無効化）。** 60秒毎のイントラバー締め上げが低WR・高RR戦略の大勝ちを刈り取り実稼働WR~0%の真因だったため。コード機構は将来のペア別調整用に保持。固定TP/SL + SMA_long割れ + slope-exit + T_max で決済。

### ロット計算
- 残高×1.5%リスク方式（§12参照）
- JPYペア: MAX_JPY_LOT=0.4 超過はスキップ

---

## 7. stat_arb 統計的裁定 (stat_arb_monitor.py)

### 概要
ペア間のローリングOLSによるスプレッドZスコアで、統計的裁定取引を行う。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20260001 |
| 注文コメント | `stat_arb` |
| 時間足 | H1 |
| 実行間隔 | 10秒ループ |
| 最大ペア数 | 2 |

### 対象ペア
| Leg-A | Leg-B | 有効 |
|-------|-------|------|
| GBPJPY | USDJPY | ✅ |
| EURUSD | GBPUSD | ✅ |

### モデルパラメータ
| パラメータ | 値 |
|-----------|-----|
| OLS_WINDOW | 500本 |
| ZSCORE_WINDOW | 100本 |
| ENTRY_Z | 2.0 |
| TP_Z | 0.5 |
| SL_Z | 3.5 |
| COOLDOWN | 15分 |

### エントリー条件
```
β = ローリングOLS回帰係数 (window=500)
spread = close_A - β × close_B
z = (spread - mean(spread, 100)) / std(spread, 100)

BUY_A/SELL_B: z >= +2.0  (spread過大 → Aが割高、Bが割安)
SELL_A/BUY_B: z <= -2.0  (spread過小 → Aが割安、Bが割高)

前提条件:
  月次共和分チェック (Engle-Granger ADF, p < 0.05)
```

### 決済条件
```
TP: z回帰 <= 0.5 (方向1) または >= -0.5 (方向-1)
SL: z拡大 >= 3.5 (方向1) または <= -3.5 (方向-1)
片脚状態検出 → 強制クローズ
```

### ロット計算
- Leg-A: LOT_A = 0.01固定
- Leg-B: round(|β| × 0.01, 0.01) → JPYペア上限0.4lot、非JPY上限1.0lot

---

## 8. TOD 時間帯別平均回帰 (tod_monitor.py)

### 概要
過去730日間の時間帯別リターン統計からZスコアが閾値超えで逆張りエントリー。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20250002 |
| 注文コメント | `TOD_{SYMBOL}` |
| 時間足 | H1 |
| 実行タイミング | 毎時0分 (Task Scheduler) |
| 最大総ポジション | 13 (共有) |
| 日次損失上限 | -30,000円 |

### 対象通貨ペア・パラメータ

| ペア | entry_sigma | tp_atr_mult | sl_atr_mult | BT PF | BT WR |
|------|------------|-------------|-------------|-------|-------|
| EURUSD | 2.5 | 1.0 | 1.5 | 1.232 | 62.8% |
| GBPUSD | 2.5 | 1.0 | 2.0 | 1.201 | 70.3% |

### エントリー条件
```
1. 時間帯統計 (23hキャッシュ使用):
   weekday別・JST時間別のclose-to-closeリターン統計（mean, std）
   統計期間: 過去730日間 / 平日のみ

2. 現在のリターン計算:
   ret = (bars[-2].close - bars[-3].close) / bars[-3].close

3. Zスコア:
   z = (ret - mean[hour_jst]) / std[hour_jst]

4. シグナル:
   BUY:  z <= -entry_sigma (過剰下落 → 平均回帰)
   SELL: z >= +entry_sigma (過剰上昇 → 平均回帰)

市場クローズフィルター:
  金曜22:00UTC以降 / 土日 / 月曜06:00UTC以前はスキップ
```

### 決済条件
- **TP**: ATR(H1 EMA14) × tp_atr_mult
- **SL**: ATR(H1 EMA14) × sl_atr_mult
- trail_monitorによるトレーリングSL管理なし（独立TP/SL）

### ロット計算
- 残高×1.5%リスク方式（§12参照）

---

## 9. 200MA Pinbar (ma200_pin_bar.py)

### 概要
200MAへのプルバック + ピンバーパターンで指値エントリー。未稼働（評価中）。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20260003 |
| 注文コメント | `ma200_pinbar` |
| 対象ペア | USDJPY |
| 時間足 | H1 |
| ロット | 0.02固定 |
| RR | 1.5 |

### インジケーター
- **MA**: (SMA200 + EMA200) / 2
- **タッチバンド**: MA ± 0.03% (TOUCH_BAND=0.0003)
- **スロープ閾値**: ±0.0001

### エントリー条件（確定足 sig = iloc[-2] で判定）
```
LONG:
  sig.close > MA (価格がMAより上)
  |sig.low - MA| <= MA × 0.0003 (下ヒゲがMAにタッチ)
  MA slope >= +0.0001 (上昇傾向)
  ピンバー条件:
    下ヒゲ >= レンジの60%
    ボディ <= レンジの30%
  → 発注: sig.high + 1pip でBUY指値 (ブレイクアウト確認)
  → SL: 直近20本スウィング安値 - spread
  → TP: entry + SL距離 × 1.5
  クールダウン: long方向60分

SHORT:
  sig.close < MA
  |sig.high - MA| <= MA × 0.0003
  MA slope <= -0.0001
  ピンバー条件:
    上ヒゲ >= レンジの60%
    ボディ <= レンジの30%
  → 発注: sig.low - 1pip でSELL指値
  → SL: 直近20本スウィング高値 + spread
  → TP: entry - SL距離 × 1.5
  クールダウン: short方向60分
```

### 決済条件
- **TP**: entry ± SL距離 × 1.5（指値注文時に設定）
- **SL**: スウィング安値/高値 + スプレッド（最低10pips保証）
- 発注形式: 指値注文（PENDING）、前足の更新で既存指値をキャンセル・再発注

---

## 10. SMC_GBPAUD (trail_monitor.py 管理)

### 概要
GBPAUD対象のスマートマネーコンセプト戦略。Sell専用。エントリーは別プロセス(smc_gbpaud.py v4)が担当し、SL管理はtrail_monitorが行う。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | 20260002 |
| 注文コメント | `SMC_GBPAUD` |
| 方向 | Sell専用 |
| 時間足 | H1 (エントリー) / D1 (HTF) |
| 稼働時間帯 | 8-20 UTC |
| MAX_POS | 1 |

### トレーリング設定（trail_monitorより）
| パラメータ | 値 |
|-----------|-----|
| stage2 | なし（Stage2 SL移動は非適用） |
| stage3_activate | ATR×1.0以上でトレーリング開始 |
| stage3_distance | ATR×0.7（トレーリング幅） |

> **注意**: smc_gbpaud.py はリポジトリに含まれていない可能性あり。詳細なエントリー条件はそちらを参照。

---

## 11. トレーリングストップ共通仕様 (trail_monitor.py v15)

### 概要
BB/MOM/STR/SMC_GBPAUDポジションのSLを動的に更新する常駐プロセス。

### 基本設定
| 項目 | 値 |
|------|-----|
| 更新間隔 | 30秒 |
| ATR計算 | 5分足 EMA14 |
| 最小更新幅 | ATR×0.05 |
| Stage2 発動 | 利益 >= ATR×0.7 + コスト(pips) |
| ハートビート出力 | 5分ごと |

### Stage2/Stage3 設定（戦略別）

| 戦略 | stage2 | stage2_distance | stage3_activate | stage3_distance |
|------|--------|-----------------|-----------------|-----------------|
| BB_(共通) | ✅ | ATR×0.3 | ATR×1.2 | ATR×0.8 |
| BB_GBPJPY | ❌ | - | **ATR×99（無効）** | ATR×0.8 |
| BB_USDJPY | ❌ | - | **ATR×99（無効）** | ATR×0.8 |
| BB_EURUSD | ✅ | ATR×0.1 | ATR×1.2 | ATR×0.8 |
| BB_GBPUSD | ✅ | ATR×1.0 | ATR×1.2 | ATR×0.8 |
| BB_EURJPY | ❌ | - | **ATR×99（無効）** | ATR×0.8 |
| MOM_JPY | ✅ | ATR×1.0 | ATR×0.7 | ATR×0.3 |
| MOM_GBJ | ✅ | ATR×1.0 | ATR×0.5 | ATR×0.8 |
| MOM_ENZ | ✅ | ATR×1.0 | ATR×0.7 | ATR×0.3 |
| MOM_ECA | ✅ | ATR×1.0 | ATR×0.5 | ATR×0.3 |
| MOM_GBU | ✅ | ATR×1.0 | ATR×0.5 | ATR×0.3 |
| STR（全ペア） | ✅ | ATR×0.2 | ATR×0.8 | ATR×0.6 |
| SMC_GBPAUD | ❌ | - | ATR×1.0 | ATR×0.7 |

### Stage定義
- **Stage2**: 利益 >= ATR×0.7+コスト → SLを entry + ATR×stage2_distance に移動（利益確保）
- **Stage3**: 利益 >= ATR×stage3_activate → SLを現在値 - ATR×stage3_distance に移動（トレーリング）
- 優先度: Stage3 > Stage2（より有利なステージが常に優先）

### BB_GBPJPY/USDJPY/EURJPY Stage3無効化の根拠（v14確定, v15 BT再確認 2026-05-19）

**根本原因（v14）:**
- bb_monitorはH1 ATRでTP設定（SL = H1_ATR × 2.5, TP = SL × 1.5 = H1_ATR × 3.75）
- trail_monitorのStage3判定は5m ATRベース（`profit_dist >= 5m_ATR × 1.2`）
- H1 ATR ≈ 5〜8倍 × 5m ATR → Stage3発動 ≈ TP前3-5%の地点で起動
- 実稼働70件: TP到達2件（2.9%）、trail/SL勝ちの平均=687円（設計TP大幅未達）
- → stage3_activate=99 でtrail事実上無効化

**BT再確認（v15, 2026-05-19, optimizer/trail_redesign_bt.py）:**

TP比率ベースtrail（選択肢C）グリッドサーチ: activate=[0.3-0.8] × distance=[0.05-0.20]

| ペア | trail無効(baseline) | 最良trail設定 | 判定 |
|------|-------------------|-------------|------|
| GBPJPY | **PF=1.105**  WR=42.6%  n=850 | act=0.80,dist=0.20  PF=1.028 | trail無効がベスト |
| USDJPY | **PF=1.147**  WR=41.9%  n=422 | act=0.80,dist=0.20  PF=1.079 | trail無効がベスト |
| EURJPY | **PF=1.058**  WR=41.3%  n=889 | act=0.80,dist=0.20  PF=1.014 | trail無効がベスト |

- activateを上げるほど（=trail発動を遅らせるほど）PF改善し、極限=trail無効が最良
- BB平均回帰エントリーはtrail途中確定が常に不利（TP到達 or SL到達の二択構造が最適）
- → stage3_activate=99（trail実質無効）を確定設定とする

---

## 12. 共通リスク管理 (risk_manager.py v2)

### ロット計算方式
```python
risk_amount  = balance × 0.015          # 残高の1.5%
loss_per_lot = sl_dist × 100,000 × rate # JPYペア: rate=1.0, 非JPY: rate=150.0(USDJPY想定)
lot = risk_amount / loss_per_lot
lot = round(lot / 0.01) × 0.01          # 0.01ロット単位
lot = clamp(lot, MIN=0.01, MAX=0.2)
```

### ATR計算
| 戦略 | 時間足 | 本数 |
|------|--------|------|
| BB系 | H1 | 14本 EWM |
| その他 (M5) | M5 | 20本 EWM |
| D1戦略 (MOM/CORR/STR/TRI) | D1 | 14本 単純平均 |

### ATR下限値 (Floor)
| ケース | 値 |
|--------|-----|
| JPYペア 5分足 | 0.005 |
| 非JPYペア 5分足 | 0.00002 |
| TRI | 0.0003 |
| MOM_JPY | 0.30 |
| MOM_GBJ | 0.50 |
| CORR / STR | 0.0003 |

### TP/SL乗数（calc_tp_sl）
| 戦略 | TP乗数 | SL乗数 |
|------|--------|--------|
| BB | 3.0 | 2.0 (ペア別sl_atr_multで上書き) |
| TRI | 1.5 | 4.0 |
| MOM_JPY | 3.0 | 1.0 |
| MOM_GBJ | 1.0 | 0.5 |
| CORR | 1.5 | 2.0 |
| STR | 2.5 | 1.5 |
| デフォルト | 2.0 | 1.5 |

---

## Magic番号・コメント早見表

| 戦略 | Magic | コメント形式 | スクリプト |
|------|-------|-------------|-----------|
| BB逆張り | 20250001 | `BB_{PAIR}` | bb_monitor.py |
| TOD時間帯 | 20250002 | `TOD_{SYMBOL}` | tod_monitor.py |
| MOM_JPY | 20240101 | `FXBot_MOM_JPY` | daily_trade.py |
| MOM_GBJ | 20240102 | `FXBot_MOM_GBJ` | daily_trade.py |
| CORR | 20240103 | `FXBot_CORR` | daily_trade.py |
| STR | 20240104 | `FXBot_STR` | daily_trade.py |
| MOM_ENZ | 20240105 | `FXBot_MOM_ENZ` | daily_trade.py |
| MOM_ECA | 20240106 | `FXBot_MOM_ECA` | daily_trade.py |
| MOM_GBU | 20240107 | `FXBot_MOM_GBU` | daily_trade.py |
| TRI | 20240108 | `FXBot_TRI` | daily_trade.py |
| stat_arb | 20260001 | `stat_arb` | stat_arb_monitor.py |
| SMC_GBPAUD | 20260002 | `SMC_GBPAUD` | smc_gbpaud.py (別管理) |
| 200MA Pinbar | 20260003 | `ma200_pinbar` | ma200_pin_bar.py |
| SMA Squeeze | 20260010 | `SMA_SQ_{PAIR}` | sma_squeeze.py |
| COT極値 | 20260020 | `COT_{PAIR}` | cot_monitor.py |
| Grid NZDUSD | 20260030 | `GRID_NZD` | grid_monitor.py |
| Grid GBPJPY | 20260031 | `GRID_GBP` | grid_monitor.py |
| Grid CHFJPY | 20260032 | `GRID_CHF` | grid_monitor.py |
| Grid NZDJPY | 20260033 | `GRID_NZJ` | grid_monitor.py |
| Grid AUDCAD | 20260034 | `GRID_AUC` | grid_monitor.py |
| Grid EURGBP | 20260035 | `GRID_EUG` | grid_monitor.py |
| Grid AUDNZD | 20260036 | `GRID_AUN` | grid_monitor.py |
| Grid USDJPY | 20260037 | `GRID_USJ` | grid_monitor.py |
| Grid CADCHF | 20260038 | `GRID_CDC` | grid_monitor.py |
| Shock USDJPY | 20260060 | `SHK_UJ` | shock_monitor.py (demo + live 0.2lot) |

---

## 13. COT極値×日足トレンド (cot_monitor.py v3) — ★2026-10-10 停止

> **停止中**: axiory実稼働 n=5 PF=0.41 net-2.9万円、かつIS/OOS未検証のため停止推奨
> (CLAUDE.md 未決事項 2026-10-10)。`vps/stop_cot.bat` で恒久停止済み/停止手順を実行すること。
> `cot_monitor.bat` / `restart_cot.bat` は実行しない(再稼働してしまう)。v3で
> `--close-only`（既存ポジションのみ決済・新規エントリー停止）を追加済み。

### 概要
CFTC TFF（Traders in Financial Futures）レポートのLeveraged Funds COT Index（156週ローリング）が極値（>90 or <10）に達したペアで、D1 EMA50トレンドと一致する方向にスイングエントリー。週次ファンダメンタル×テクニカルの複合戦略。

### 基本情報
| 項目 | 値 |
|------|-----|
| Magic番号 | **20260020** |
| 注文コメント | `COT_{PAIR}` |
| ループ間隔 | 3600秒（1時間） |
| 最大総ポジション | 3（1ペアにつき1） |
| 最大保有日数 | 14日（max_hold_days強制決済） |
| クールダウン | **v2: 168時間(1週間)/ペア**。決済(SL/TP/max_hold)後、deal履歴ベースで同銘柄の再エントリーを禁止。週次COTシグナルが残る限り即再エントリーして負けテーゼ反復・max_hold空回りを起こす不具合を是正（1ペア1週間1エントリー上限） |
| 稼働ブローカー | oanda（週次シグナルのため1ブローカーで十分） |

### COTデータ仕様
| 項目 | 値 |
|------|-----|
| データ源 | CFTC Socrata API (`publicreporting.cftc.gov/resource/gpe5-46if.json`) |
| レポート種別 | TFF FutOnly（Leveraged Funds Net）|
| COT Index計算 | 156週ローリング (s - min) / (max - min) × 100 |
| 更新タイミング | 毎週金曜 20:30 UTC（火曜引け・3日ラグ） |
| キャッシュ | `cot_cache.json`（7日間有効・金曜夜に自動更新） |
| 強制更新 | `--refresh-cot` フラグ |

### 対象ペア・設定
| ペア | CFTC コード | Sign | COT High閾値 | COT Low閾値 | 有効 |
|------|------------|------|------------|-----------|------|
| EURUSD | 099741 | +1 | >90 → SHORT | <10 → LONG | ✅ |
| GBPUSD | 096742 | +1 | >90 → SHORT | <10 → LONG | ✅ |
| USDJPY | 097741 | -1 | >90 → LONG | <10 → SHORT | ✅ |

**Signの意味:**
- +1: 先物ロングネット増加 = 通貨高 = 価格上昇方向
- -1: JPY先物は USD/JPY と逆向き（JPY先物Long = USDJPY下落）→ 符号反転

### エントリー条件（順番）
1. **COT Index極値確認**: >90（ロング偏り過剰→逆張りSHORT）または <10（ショート偏り過剰→逆張りLONG）
2. **D1 EMA50フィルター**: 終値がEMA50より上 → LONGのみ許可 / EMA50より下 → SHORTのみ許可
3. **ポジション確認**: 同一ペアにポジションなし、総ポジション < 3、**クールダウン外（直近168hに同銘柄の決済なし / v2）**

### 決済条件
| 条件 | 詳細 |
|------|------|
| TP | エントリーから 3.0×ATR(14, D1) |
| SL | エントリーから 1.5×ATR(14, D1) |
| 強制決済 | 14日経過 → `check_max_hold()` でクローズ |

### バックテスト結果（cot_extreme_bt.py、2023-07-14〜2026-02-27）
| ペア | n | 勝率 | PF | 備考 |
|------|---|------|----|------|
| EURUSD | 16 | 75% | 1.940 | |
| GBPUSD | 17 | 94% | 9.739 | LONG方向特に強い |
| USDJPY | 17 | 71% | 1.958 | |
| **全体** | **50** | **80%** | **1.968** | |

**感度分析（COT閾値）:**
| 閾値 | n | 勝率 | PF |
|-----|---|------|----|
| >90/<10 | 21 | 81% | 6.344 |
| >80/<20 | 50 | 80% | 1.968 |

**注意事項:**
- LONG方向PF=5.888 vs SHORT方向PF=0.983（2023-2026のUSD強含み相場影響）
- SHORT方向の実稼働パフォーマンスを重点監視すること
- 週1〜2回程度のエントリー頻度（低頻度・高期待値型）

### 起動方法（停止前の参考・現在は使用しない）
```bat
REM VPS上で実行
C:\Users\Administrator\fx_bot\vps\cot_monitor.bat

REM COTデータ強制更新して起動する場合
pythonw.exe cot_monitor.py --broker oanda --refresh-cot
```

### 停止方法（2026-10-10〜）
```bat
REM 1) (任意) 既存ポジションのみ決済、新規エントリーは停止
pythonw.exe cot_monitor.py --broker axiory --close-only
pythonw.exe cot_monitor.py --broker exness --close-only

REM 2) デーモン完全停止
C:\Users\Administrator\fx_bot\vps\stop_cot.bat
```
Windows Task Schedulerへの登録は無い（`cot_monitor.bat`が直接pythonw.exeを起動する方式のため、
`schtasks /delete`は不要。`schtasks /Query /FO LIST | findstr /I cot`で未登録を確認済み）。

### ログファイル
- `cot_monitor_log_oanda.txt`（メインログ）
- `cot_cache.json`（COTデータキャッシュ）

---

## 14. グリッド戦略 (grid_monitor.py v8)

### 概要
双方向グリッド（Long/Short 同時稼働）。ATR幅でグリッドを形成し、Choppiness Index（レンジ相場フィルター）が高い時のみエントリー。max_levels に達した後48時間タイマーで強制決済する B48 Exit を採用。

**v6（2026-06-02 パラメータ最適化）**: float-stop込み2年BTで CHFJPY/NZDJPY が負エッジと判明。真因は `max_levels=7` で含み損が深く積まれ、48hを待たず float-stop(-1.5M) が先に発動 → **B48がデッド**。対策として max_levels 浅化 + ci_threshold 厳格化で B48 を主決済化。

**v7（2026-06-02 float_stop結合最適化）**: float_stopは深いラダーのテール保険としてのみ有効。浅いラダーでは緩め固定が正解。NZDJPY -500k→-1.0M で lv7 復活、AUDCAD lv5/fs-750k に改善。

**v8（2026-06-13 改善ツールキット導入・Dukascopy 11年BT）**: PF期待値バー（IS-selectable ∧ OOS>1.2 ∧ wfoMin>1.0）を超えた全ペアを推奨設定でフォワードテスト可能に。新per-pairノブ（既定OFF=v7挙動）:
- **mom_thr**: 24h ATR正規化リターン(t-1)が不利方向>閾値なら新規/追加建て見送り（long: ret24≤-thr / short: ret24≥+thr）。診断「不利トレンドへの追加=ナイフ掴み」を遮断。
- **mom120_thr**: 同ゲートを120h(5日)地平線で（EURGBP）。
- **cull_frac**: ラダー含み損が cull_frac×float_stop を下回ると最悪レッグ1本のみ成行決済（一斉float-stop前の段階減量）。
- **taper**: レベルkのロット=base×taper^(k-1)（深い逆行追加のロットを構造的に縮小）。
- **dir_mode**: `both`/`long_only`(carryグリッド=USDJPY/NZDJPY, short構造的壊滅)/`regime_short`(close>SMA(sma_period)の上昇局面のみ新規short停止=AUDCAD/AUDNZD/CADCHF)。
- **short_lot_mult**: ソフトな方向チルト（EURGBP=0.5）。**tp_mult**: per-leg TP距離=grid_width×tp_mult（EURGBP=0.8）。

知見=救済の2類型: ①JPYクロスcarry-grid(long-only)=NZDJPY/USDJPY ②相関クロスgrid(両側/レジーム+combo)=AUDCAD/AUDNZD/EURGBP/CADCHF。GBPJPY/CHFJPY/EURUSDは構造的に救済不可（No-Go据置）。

### 対象ペアと確定パラメータ（v8 フォワードテスト構成）

| ペア | Magic | atr/lv/ci | FLOAT_STOP | dir_mode | mom/cull/taper | 追加 | full PF | IS / OOS / wfoMin | 区分 |
|------|-------|-----------|-----------|----------|----------------|------|--------|-------------------|------|
| AUDCAD | 20260034 | 1.5/5/65 | -750k | regime_short(SMA1200) | 2.0/0.5/0.7 | — | **2.84** | 3.60/2.21/1.20 | ✅Go筆頭 |
| EURGBP | 20260035 | 1.5/5/65 | -1.32M | both | 2.0/0.5/0.7 | mom120=4, tp0.8, short_lot0.5 | 1.59 | 1.41/2.09/1.65 | ✅相関クロス |
| AUDNZD | 20260036 | 1.5/5/65 | -625k | regime_short(SMA1200) | 2.0/0.5/0.7 | — | 1.32 | 1.27/1.43/1.05 | ✅相関クロス(限界) |
| USDJPY | 20260037 | 1.5/5/65 | -876k | long_only | 2.0/0.5/0.7 | — | 1.65 | 1.36/2.14/1.38 | ✅carry(スケール禁止) |
| NZDJPY | 20260033 | 1.5/7/61.8 | -1.0M | long_only | 2.0/0.5/0.7 | — | 1.28 | 1.08/1.70/1.29 | ✅carry(スケール禁止) |
| CADCHF | 20260038 | 1.5/5/65 | -943k | regime_short(SMA1200) | —/0.6/— | cull0.6(DD圧縮) | 1.45 | 1.45/1.46/1.35 | ✅相関クロス(2026-06-15発見) |

- BT根拠（Dukascopy 11年, IS=2015-21凍結→OOS=2022-26/WFO）: optimizer/grid_dd_reduction_bt.py（mom/cull/taper）、grid_dirbias_improve_bt.py（方向バイアス/レジーム）、grid_event_trend_gate_bt.py（mom120）、grid_exit_lot_bt.py（tp_mult）、grid_toolkit_allpairs_bt.py（全ペア展開）、**grid_corrcross_screen.py/_bt.py（相関クロス銘柄スクリーニング=CADCHF発見）**。
- **CADCHF（2026-06-15 追加・4本目のGo）**: 相関クロス11本の2段階スクリーニングで唯一採用バー通過。推奨=R-SMA1200（combo OFF=Step Bでplainが+comboを資本効率0.43>0.30・P(5yr損)0.3%<1.4%・DD1.44M<1.48Mで上回る）。short側が構造的に強く（short-only PF1.87）上昇局面のみ新規short停止。**2026-06-21: cull_frac=0.6 を追加（候補2 DD圧縮・clean Pareto win=req_cap_99 3.03M→2.27M(-25%)/net/yr↑/nFS17→1/OOS1.39→1.46/wfoMin1.31→1.35。IS1.56→1.45はISピークが取れただけでIS↔OOS反転でない）。出所 grid_capheavy_ddcompress_result.csv。**
- **No-Go据置（v8でも features OFF = 純v7挙動、既定で非起動）**: GBPJPY 20260031 / CHFJPY 20260032 / NZDUSD 20260030。年次PF診断（grid_yearly_pf_diag.py）でトレンド焼け/政策リスク/ペッグが構造的原因と確定、ツールキットでも救済不可。
- **必要資本（Step B再算定 grid_stepb_recompute.py / grid_corrcross_stepb.py, lot1.0/破産<1%）**: AUDCAD req_cap_99=734k（旧v7の24%・資本効率139%/yr・P(5yr損)0%）/ **CADCHF 2.27M（cull0.6 DD圧縮後・旧3.03M/資本効率0.43=AUDCADに次ぐ2位・P(5yr損)0.3%）** / AUDNZD 1.41M / EURGBP 4.21M / NZDJPY 4.34M(P損17%) / USDJPY 4.55M(P損23%)。実マネーlot=自己資本÷req_cap_99。carry系はスケール禁止。Tier付け=Tier1 AUDCAD最優先、Tier2分散=CADCHF/EURGBP/AUDNZD。

### 基本情報

| 項目 | 値 |
|------|-----|
| スクリプト | grid_monitor.py v8 |
| TF | H1（ATR計算）/ D1 resample（CI計算）|
| ロット | demo: LOT_PER_PAIR（1.0=BT等価）／ live: LIVE_LOT_PER_PAIR（国内25倍安全） |
| ループ間隔 | 60秒 |
| ハートビート | 30サイクル毎（約30分） |
| 稼働ブローカー | demo: axiory / exness ／ live: oanda_live（国内OANDA・実口座） |

### ロット・リスク設計

| ペア | LOT | DD_DAY | DD_WEEK | FLOAT_STOP | 備考 |
|------|-----|--------|---------|------------|------|
| AUDCAD | 1.00 | -750,000 | -1,500,000 | -750,000 | demo / v8 FT |
| NZDJPY | 1.00 | -1,000,000 | -2,000,000 | -1,000,000 | demo / v8 FT(carry) |
| EURGBP | 1.00 | -1,320,000 | -2,640,000 | -1,320,000 | demo / v8 FT |
| AUDNZD | 1.00 | -625,000 | -1,250,000 | -625,000 | demo / v8 FT |
| USDJPY | 1.00 | -876,000 | -1,750,000 | -876,000 | demo / v8 FT(carry) |
| CADCHF | 1.00 | -943,000 | -1,886,000 | -943,000 | demo / v8 FT(相関クロス) |
| GBPJPY | 1.00 | -500,000 | -1,500,000 | -1,500,000 | No-Go(非起動) |
| CHFJPY | 1.00 | -500,000 | -1,500,000 | -1,500,000 | No-Go(非起動) |
| NZDUSD | 0.01 | -5,000 | -15,000 | -15,000 | 停止中 |

- demo forward-test は lot=1.0（BT lot=1.0と直接比較可能）。実マネー移行時は lot=自己資本÷req_cap_99。
- **実口座（oanda_live・国内25倍, 2026-06-21 go-live）**: req_cap でなく**証拠金**が律速。`LIVE_LOT_PER_PAIR`（25倍安全＝S0で AUDCAD 0.15/CADCHF 0.05/AUDNZD 0.08/EURGBP 0.05）＋ `place_order` の証拠金ガード（維持率<150%で `live_margin_skip`）＋ float_stop/DD を live lot 比でスケール。state/log は broker 別（`grid_monitor_state_{PAIR}_{broker}.json`）。carry/No-Go は live lot 不在＝実口座では非取引。詳細は optimizer/grid_deployment_plan.md §0b。
- v8 新決済: **worst-leg cull**（含み損>cull_frac×float_stop で最悪1レッグ成行）と **lot taper**（深レベルのロット縮小）が float-stop の手前で段階的にDDを抑制。

### グリッドロジック

| 条件 | 詳細 |
|------|------|
| grid_width | ATR(H1, 14) × atr_mult |
| Long追加 | 最安エントリーから grid_width 下落時 |
| Short追加 | 最高エントリーから grid_width 上昇時 |
| TP | エントリー ± grid_width（1ステップ先） |
| SL | なし |

### B48 Exit（最大レベル到達後タイマー決済）

- Long / Short それぞれ独立したタイマー
- max_levels（ペア別 3/5/7）到達時刻を記録
- 48時間経過 → その方向の全ポジションを成行決済
- TP が発火してカウントが max_levels を下回ると → タイマーリセット
- **v6設計意図**: ラダーを浅く（lv3/5）することで、最大深度の含み損が浅くなり B48 が float-stop より先に発動 → 単発損を緩やかに限定する主決済として機能（旧lv7では float-stop が先行し B48 はデッドだった）

### Float Stop（v4〜）

- 方向ごとの含み損が FLOAT_STOP_JPY を下回った場合、B48タイマーを待たず即時成行決済
- **v7注**: float_stopは深いラダーのテール保険としてのみ有効。浅いラダーでは緩め固定（非発動）が最適で、きつくすると回復可能ポジを切りPF・DD悪化。

### バックテスト結果詳細（v7 / grid_floatstop_bt.py + grid_floatstop_sweep.py: float-stop込みフル2年 2024-04〜2026-04）

旧BT（grid_levels_bt.py / 旧仕様）は float-stop 未実装・lot0.02 のため過大評価だった。以下は float-stop を実装しライブlotで回した結果（net=PF, 損切り込み, v7確定構成）。

| ペア | 構成(ci/atr/lv/fs) | PF | net円 | n_tp | n_b48 | worst単発 | max_dd |
|------|--------------------|----|-------|------|-------|-----------|--------|
| GBPJPY | 61.8/1.5/7/-1.5M | 1.96 | +5,965,956 | 269 | 0 | -1.62M | 3.40M |
| CHFJPY | 65/1.0/3/-1.5M | 1.51 | +1,412,119 | 146 | 9 | -0.65M | 0.61M |
| NZDJPY | 61.8/1.5/7/**-1.0M** | **2.36** | **+4,546,370** | 307 | 2 | -1.05M | 1.05M |
| AUDCAD | 65/1.0/5/**-750k** | **4.01** | **+5,499,879** | 332 | 5 | -0.45M | 0.45M |
| NZDUSD | 61.8/2.0/7/-15k | 1.81 | +15,905 | 121 | 0 | -0.02M | 0.02M |

**バージョン別 純益の推移（反転→float_stop最適化）**

| ペア | 旧(lv7原型) | v6 | v7(float_stop最適) |
|------|-------------|-----|--------------------|
| CHFJPY | 0.70 / -3.76M | 1.51 / +1.41M | 1.51 / +1.41M（据置）|
| NZDJPY | 0.96 / -0.43M | 1.65 / +1.92M | **2.36 / +4.55M** |
| AUDCAD | 1.26 / +2.63M | 2.75 / +4.28M | **4.01 / +5.50M** |

**float_stop感応度（CHFJPY ci65/atr1.0/lv3, 緩め固定が最適の証跡）**

| float_stop | PF | net | n_fs | maxDD |
|-----------:|---:|----:|-----:|------:|
| -300k | 0.98 | -89k | 14 | 980k |
| -500k | 1.03 | +144k | 7 | 1,053k |
| -1.0M〜-2.0M | 1.51 | +1.41M | 0 | 608k |

**IS/OOS頑健性（grid_floatstop_sweep.py / 2024-04〜2025-04 vs 2025-04〜2026-04, v7構成）**

| ペア | IS PF/net | OOS PF/net | 損失イベント(IS+OOS) |
|------|-----------|------------|----------------------|
| CHFJPY 65/1.0/3/-1.5M | 1.34 / +736k | 2.22 / +676k | 9 |
| NZDJPY 61.8/1.5/7/-1.0M | 2.19 / +大 | 2.65 / +大 | 4 |
| AUDCAD 65/1.0/5/-750k | 5.61 / +大 | 2.92 / +大 | 5 |

### 起動方法

**正式: restart_grid.ps1**（grid_monitor.bat は廃止済み）。全デーモンをキルして全ペア×ブローカーを再起動・起動確認まで実施。

```powershell
cd C:\Users\Administrator\fx_bot
git pull origin main
powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_grid.ps1
REM オプション: -IncludeLegacy（GBPJPY/CHFJPY も起動） / -IncludeNZDUSD / -WhatIf
```

個別起動が必要な場合のみ:
```powershell
pythonw.exe grid_monitor.py --pair AUDCAD --broker axiory
```

**ドレイン（close-only）モード — No-Goペアの既存ポジション解消用**:
GBPJPY/CHFJPY 等を v8 で非起動にすると既存ポジションが無管理（B48/float-stop/cull が効かず）になる。`--close-only` で**新規建てを一切行わず、TP/B48/float-stop/cull の元ロジックだけで既存ラダーを自然解消**できる（含み損ポジは反転TPを待ち、逆行時は float-stop が上限）。全決済後は heartbeat に `close_only flat` が出るのでデーモン停止可。
```powershell
REM 既存GBPJPYポジションを建てているブローカー全てで起動（例: axiory + exness）
pythonw.exe grid_monitor.py --pair GBPJPY --broker axiory --close-only
pythonw.exe grid_monitor.py --pair GBPJPY --broker exness --close-only
```

### ログファイル / Stateファイル

| ファイル名 | 説明 |
|-----------|------|
| `grid_log_{PAIR}_{broker}.txt` | 取引ログ（例: grid_log_GBPJPY_axiory.txt） |
| `grid_monitor_state_{PAIR}.json` | B48タイマー・日次/週次PnL永続化 |

### ログ出力仕様

```
entry LONG lot=1.00 price=... grid_width=... level=X/N  (N=max_levels per pair)
tp_close LONG price=... pnl=+XXXX JPY hold=Xh
b48_close LONG positions=X total_pnl=+XXXX JPY
filter_block ci=XX.X (threshold=65.0)  (ペア別: 61.8 or 65.0)
heartbeat alive long_pos=X/7 short_pos=X/7 ci=XX.X
loop_error ...
```

---

## 15. 経済指標戦略 (news_monitor.py v1)

### 概要
ForexFactory JSON から高インパクト経済指標をリアルタイム取得し、B条件(サプライズZスコア)とC条件(値動き確認)の複合シグナルでエントリーするニューストレード戦略。

### 基本情報

| 項目 | 値 |
|------|-----|
| スクリプト | news_monitor.py v1.2 |
| magic | 20260040 |
| STRATEGY_TAG | NEWS |
| ループ間隔 | 60秒 |
| ハートビート | 30サイクル毎（約30分） |
| 稼働ブローカー | axiory / exness |
| データソース | ForexFactory JSON (今週分) |
| 重複防止 | 処理済みイベントID(`_processed_ids`)を `news_processed_ids.json` に永続化（**修正: 旧版はメモリのみ→再起動でイベント窓内に同一指標を再トレードしうるギャップを是正**。14日より古いIDは自動剪定） |

### 対象指標・ペア

| 指標 | 通貨 | ペア | 方向 | 条件 |
|------|------|------|------|------|
| Non-Farm Employment Change (NFP) | USD | USDJPY | LONG | USD+サプライズ |
| CPI m/m (US) | USD | USDJPY | LONG | USD+サプライズ |
| CPI m/m (US) | USD | EURUSD | SHORT | USD+サプライズ |
| CPI y/y (GB) | GBP | GBPUSD | LONG | GBP+サプライズ |
| CPI y/y (GB) | GBP | GBPJPY | LONG | GBP+サプライズ |

### エントリー条件 (B+C複合)

| 条件 | 詳細 |
|------|------|
| B条件 | サプライズZ >= surprise_z_th (forecast がある場合に適用) |
| C条件 | 発表後 delay_min 分後の値動き >= move_th_pips (方向一致) |
| エントリー | B AND C (forecast あり) / C のみ (forecast なし) |
| Z計算 | surprise_raw = actual - forecast (なければ actual - previous) |
| Z窓 | 同一指標種別の過去 surprise_window 件 |

### 確定パラメータ (2026-05-24 Mac暫定BT / 1h精度)

| パラメータ | 値 | 備考 |
|-----------|---|------|
| delay_min | 2 | 発表後エントリー遅延(分) |
| move_th_pips | 5.0 | C条件: 値動き閾値(pips) |
| surprise_z_th | 0.5 | B条件: Zスコア閾値 |
| sl_pips | 5.0 | SL(固定pips) |
| rr | 3.0 | TP = move_th × rr |
| hold_max_min | 30 | 最大保有(分) / 強制決済 |
| surprise_window | 12 | Zスコア計算ウィンドウ |
| lot | 0.1 | 最大ロット (rm.calc_lot でリスク計算後にキャップ) |
| max_pos | 1 | 同時エントリー上限 |

**スリッページ想定 (指標発表時)**

| ペア | スリッページ |
|------|------------|
| USDJPY | 3.0 pips |
| EURUSD | 2.0 pips |
| GBPUSD | 2.5 pips |
| GBPJPY | 4.0 pips |

### バックテスト結果 (Mac/1h精度, n=31, 2024-05〜2026-05)

⚠️ forecast=前回値(naive近似)のため精度限定。VPS M1+実forecast取得後に再BT予定。

| 指標 | PF | WR | n |
|------|----|----|---|
| 全体 | 2.146 | 58.1% | 31 |
| NFP (USDJPY) | 5.14 | 67% | 3 |
| US CPI (USDJPY/EURUSD) | 11.13 | 67% | 6 |
| GB CPI (GBPUSD/GBPJPY) | 999 | 100% | 2 |

### パラメータ更新手順 (VPS BT完了後)

```
1. VPS で: python optimizer/news_event_bt.py
2. optimizer/news_bt_result.csv の上位行 (PF>1.3, n>=15) を確認
3. news_monitor.py の PARAMS セクション「BT最適化対象」を上位値で更新
4. コメント「最終更新:」日付を更新
5. git commit/push -> VPS: git pull -> news_monitor.bat で再起動
```

### 起動方法

```bat
REM VPS上で実行 (axiory + exness 同時起動)
C:\Users\Administrator\fx_bot\vps\news_monitor_all.bat

REM 個別ブローカー起動例
pythonw.exe news_monitor.py --broker axiory

REM ロジック確認 (MT5発注なし)
python news_monitor.py --broker axiory --dry-run
```

### ログファイル / Stateファイル

| ファイル名 | 説明 |
|-----------|------|
| `news_monitor_log_axiory.txt` | axiory ログ |
| `news_monitor_log_exness.txt` | exness ログ |
| `news_surprise_cache.json` | Zスコア計算用サプライズ履歴 (共有) |
| `data/news_history_{broker}.csv` | 決済済みトレード履歴 (phase1_judgment.py 互換) |

### ログ出力仕様

```
NEWS scheduled: 2026-06-06_Non-Farm_USD_USDJPY z=1.45 pre_px=154.200 entry_check=12:32:00 UTC
NEWS entry: USDJPY LONG lot=0.1 z=1.45 move=6.2pips entry=154.820 sl=154.570 tp=155.770
NEWS exit:  USDJPY LONG pnl=+15.0pips profit=1500JPY reason=TP
NEWS skip (B cond fail): ... z=0.23 th=0.5
NEWS skip (max_pos): ...
NEWS force-close: USDJPY LONG hold=30.5min ticket=XXXXXXX
heartbeat alive pos=0/1 pending=0 cycle=30
loop error: ...
```

---

## 16. 相関クロス平均回帰 3段不等分割 (mr_monitor.py v2)

### 概要
相関クロス（同一ドライバを共有し独立トレンドを持たない通貨ペア）の **H4 足 Z-score 平均回帰** を、**「配分（資本の不等分割）」でエッジを強化**する戦略。Grid（絶対水準のナンピン）とは別建付けで、素のZ平均回帰に「高乖離（高Z）域への資本集中」を最適化したもの。核心の発見＝**平均回帰の改善はエントリーの選別（フィルタ）でなく高Zへの資本配分**（BT: `optimizer/dynamic_lot_mr_bt.py` / 横展開検証: `optimizer/mr_tiered_transfer_bt.py`）。

### 基本情報

| 項目 | 値 |
|------|-----|
| スクリプト | mr_monitor.py v2 |
| 時間足 | H4（確定足で判定・次足始値約定の analog） |
| 稼働ブローカー | axiory / exness（demo フォワードテスト先行。live は LIVE_LOT_SCALE>0 まで拒否） |
| ループ間隔 | 300秒（決済はライブtickで毎サイクル応答的に判定） |
| 単一クラスタ | 同時に片側のみ保有（反対側クラスタの同時保有なし） |
| State / Log | `mr_monitor_state_{PAIR}_{broker}.json` / `mr_log_{PAIR}_{broker}.txt` |

### 対象ペアと確定構成（BT IS=2015-21 / OOS=2022-26 / 年次WFO）

| ペア | magic | tag | 決済 | z_stop | vol_th | BT実績 | 位置付け |
|------|-------|-----|------|-------:|-------:|--------|----------|
| AUDCAD | 20260050 | MR_AC | A（一括MA回帰） | 4.5 | 0.70 | OOS PF 2.60 / wfoMin 1.81 | Tier1 主軸 |
| CADCHF | 20260051 | MR_CC | B（Tier3部分利確） | 4.0 | 0.90 | OOS PF 1.26 / IS 1.28 / wfoMin 0.91 | Tier2 分散 |
| GBPNZD | 20260052 | MR_GN | B（Tier3部分利確, max_hold 96） | 5.5 | 0.90 | IS 1.31 / OOS 1.68 / wfoMin 1.21 | demo(2026-12追加) |
| NZDCAD | 20260053 | MR_NC | A（一括MA回帰, max_hold 72） | 5.5 | 0.70 | IS 1.83 / OOS 1.34 / wfoMin 0.73 | demo(2026-12追加, 年別基準未達) |

- **AUDNZD（限界 OOS 1.24/wfoMin 1.04）・EURGBP（IS↔OOS 符号反転で棄却）は不採用**。
- **決済ロジックは回帰速度 T_reg（|Z|>=2.0→Z=0 までの本数）で選定**: CADCHF は最速（中央値19本）で部分利確（B）が最適、AUDCAD は中庸（21本）で一括（A）。
- **ポートフォリオ**: MRスリーブ間相関 ≤0.13・MR⟷同一ペアGrid相関 0.09〜0.29（別エッジ）。AUDCAD+CADCHF を逆ボラ加重（0.45/0.55）で **Sharpe 1.09 / MaxDD 151＝AUDCAD単独（1.03/222）の Pareto 改善**。

### 3段不等分割エントリー（共通・凍結）
```
z = (close - SMA40) / SD40   (直近確定足 t-1, lookahead なし)
Tier1 |z|>=2.0 -> 0.2 lot ;  Tier2 |z|>=2.5 -> 0.3 ;  Tier3 |z|>=3.0 -> 0.5
  (最大合計 exposure = 1.0 lot * LOT_SCALE) ; short if z>0, long if z<0
高ボラ・ロットスロットル: Tier1 シグナル足で ATR パーセンタイル(t-1, 直近500本) >= vol_th なら
  全段ロットを VOL_MULT(=0.5) 倍（エントリーは止めず exposure のみ圧縮＝エッジ維持）。
  スロットル係数は Tier1 で固定し全レッグに適用（BT一致）。
```

### 決済（ペア別）
- **構成A（AUDCAD）一括**: 価格が SMA40（z=0）へ回帰でバスケット全決済。
- **構成B（CADCHF）深部部分利確**: 最深 Tier3 レッグを |z|<=PARTIAL_Z(=1.5) で先に部分利確 → 残り T1/T2 は SMA40（z=0）で決済。`n_filled_max`（到達ティア数の単調カウンタ＝BTの next_tier）で管理し、B で部分決済された Tier3 が再建てされない。
- **共通ハードストップ/タイムストップ（バスケット全体）**: ハード |z|>=z_stop（AUDCAD 4.5 / CADCHF 4.0）、タイムストップ MAX_HOLD_BARS=48本（H4＝8日）。

### 起動方法
```powershell
# VPS（git pull 後）。監視タスク FX_MR_Monitor_All 登録済みならこちら（watcher ごと再起動、重複起動しない）
powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_watcher.ps1 -Family mr
# 監視タスク未登録時のみ（watcher稼働中は重複防止のため自動で中止する）
powershell -ExecutionPolicy Bypass -File C:\Users\Administrator\fx_bot\vps\restart_mr.ps1
# 単体起動
python mr_monitor.py --pair CADCHF --broker axiory
```

### ログ出力仕様
```
start  symbol=CADCHF magic=20260051 lot_scale=1.0 tiers=[2.0, 2.5, 3.0]/[0.2, 0.3, 0.5] exit=B z_stop=4.0 vol_th=0.90 partial_z=1.5 close_only=False
entry T1 short lot=0.2 price=0.65432 z=2.14 tmul=1.00 thr=2.0
entry T3 short lot=0.5 price=0.65890 z=3.05 tmul=1.00 thr=3.0
partial_tp T3 short legs=1 z=1.47 pnl=+820     # 構成B: 最深ティアを 1.5σ で部分利確
exit_TP short legs=2 held=11bar z=0.02 pnl=+1240
heartbeat alive side=flat legs=0 z=0.43 sma=0.65510 atr_pct=0.31 held=0bar
```

### 実装注意 / live 投入条件
- **live は demo フォワードテスト完走まで拒否**（LIVE_LOT_SCALE=0）。CADCHF を live 投入する際は **CADCHF 自身の MC95 DD** からロットを算定（AUDCAD の値を流用しない）。
- demo lot_scale=1.0（ティアロット 0.2/0.3/0.5 ＝ BT 比較可能）。昇格条件は AUDCAD と同様（3ヶ月 ∧ 約定≥30 ∧ ハード/タイムストップ最低1回発火 ∧ 実現PF>1.2）。

### バスケット（AUDCAD+CADCHF 同時稼働）昇格/キルスイッチ設計（2026-10-10）

**課題**: `mr_forward_review.py` の昇格ゲート/キルスイッチは**ペア単独**で判定する。しかし実運用（demo も live も）は2本を**同一アカウントで同時稼働**するため、各ペア単独のMC95を単純合算した資本要件は過大（分散効果を無視）であり、逆に「各ペア単独では未発火でも、2本が同時に逆行する複合ドローダウン」は単独判定では捕捉できない。本節はBTトレード列を時系列マージし合算MC95を算出（`optimizer/mr_joint_basket_mc.py`）した上で、バスケット単位の昇格/キルスイッチを設計する。

**手法（2方式を併記）**: 両ペアのBT（AUDCAD: 構成A/z_stop4.5/vt0.70、CADCHF: 構成B/z_stop4.0/vt0.90、lot_scale=1.0=demo同一スケール）の全トレードをJPY換算（AUDCAD 1,080円/CADCHF 1,850円 per lot-pip、`mr_forward_review.PAIRS`と同一値）した上で、
  1. **(a) トレード順シャッフルMC**（`audcad_stress_test.mc_maxdd`と同一手法を流用、2本のトレードを1本の列にマージしてシャッフル10,000回）。時間の前後関係を捨てる単純な手法。
  2. **(b) ブロックブートストラップ**（`grid_joint_stepb.py`と同一手法。暦月0埋め・整列した月次バスケット＝AUDCAD月次+CADCHF月次を先に合算してから月ブロック(block=3, horizon=60mo, 20000回)でリサンプル＝月内の同時点相関を保持）。

| 系列 | 手法 | MC50 | MC95 | MC99 | MC99.9 |
|---|---|---:|---:|---:|---:|
| AUDCAD単独 | shuffle | — | 443,575円 | 536,496円 | — |
| CADCHF単独 | shuffle | — | 805,317円 | 966,469円 | — |
| 単純合算（線形和） | shuffle | — | 1,248,892円 | — | — |
| **BASKET** | shuffle | 495,847円 | **774,353円** | 949,907円 | 1,154,502円 |
| AUDCAD単独 | block | — | 378,966円 | 513,718円 | — |
| CADCHF単独 | block | — | 623,216円 | 833,329円 | — |
| 単純合算（線形和） | block | — | 1,002,182円 | — | — |
| **BASKET** | block | 321,986円 | **653,232円** | 861,586円 | 1,179,059円 |

（lot_scale=1.0=demo同一スケール基準。再現: `python3 optimizer/mr_joint_basket_mc.py`。月次相関 AUDCAD⟷CADCHF = +0.073〜+0.13 と弱相関のため、**バスケットMC95は単純合算の線形和より約35〜38%小さい**＝2本同時稼働はペア別に資本を積むより効率的）。

**採用基準（保守側＝2手法の大きい方を取る）**: **basket_req_cap_99 = 949,907円（lot_scale=1.0, shuffle手法の99%ile。block手法の861,586円より高い＝保守的）**。実現バスケットmaxDD（時系列どおり、BTフル期間）は508,560円で基準の約54%に収まっている。

**昇格条件案（個別ゲートに「バスケット」条件を追加する2段構成）**:
1. **個別ゲート（既存, 計画§5）が両ペアともクリア**: 3ヶ月 ∧ 約定≥30 ∧ ハード/タイムストップ最低1回発火 ∧ 実現PF>1.2。2026-10-10時点: **CADCHF=クリア**（96日/n30/SL12回/PF2.29）、**AUDCAD=未達**（86日/n26、あと数件・数日）。
2. **バスケット条件（新設）**: 両ペアの実約定を時系列マージした**合算の実現maxDD** が `basket_req_cap_99 × lot_scale` を一度も超過していないこと。単独ゲートは「各ペアが単独で健全か」のみを見るため、2本の複合ドローダウンはこの条件で別途確認する。
3. live ロットは **`lot_scale = 許容DD予算 ÷ basket_req_cap_99`** で算定し、AUDCAD/CADCHF 双方に**同一の lot_scale**を適用する（各ペア単独のMC95から個別にロットを決めると合算リスクを過小評価する／逆に単純合算で決めると過度に保守的になる）。

**キルスイッチ条件案（個別キルスイッチに「バスケット」バックストップを追加）**:
1. **個別キルスイッチ（既存, 計画§4, `mr_forward_review.kill_check`）が第一防衛線**: ローリング12ヶ月PF<1.0（n≥10）、または実現maxDD>そのペア単独のMC95。
2. **バスケット・キルスイッチ（新設, バックストップ）**: 両ペアを合算した「ローリング12ヶ月の実現PF（基準: `pf_12mo`と同じロジックをマージ後の時系列に適用）」が1.0未満、**または**合算の実現maxDDが `basket_req_cap_99 × lot_scale` を超過。これは「各ペア単独では未発火だが、同時保有による相関構造の変化（想定していた低相関が崩れる）で複合ドローダウンが膨らむ」ケースを捕捉するための層であり、個別キルスイッチの代替ではなく上乗せ。発火時は**両ペアの新規エントリーを停止**し、月次相関（本節表の+0.073〜+0.13）が実際に拡大していないかを再検証する（`[[project_mr_health_monitor_20260716]]`の「予測でなく実現ベースの決定論モニタに集約」方針と同じ設計思想）。
3. **実装済み（2026-10-10）**: `mr_forward_review.py --basket`（AUDCAD+CADCHFの生レッグを連結→同じクラスタ集約→合算PF/maxDD/ローリング12moPFを算出し、`mc95_jpy`は`basket_req_cap_99`で上書き）を追加し、`kill_check()`をそのまま再利用。`daily_gate.py`が個別2回の呼び出しに加えてこれも実行し、発火時は同じ`mr_kill`フラグ型で`BASKET(AUDCAD+CADCHF)`ラベルの検知を追加。回帰テストは `optimizer/test_mr_forward_review_killswitch.py` [6]。

**留保**: 本バスケットMC95はBT（2015-2026）由来。実デモは2026-07開始で両ペア合計n=56クラスタのみのため、相関前提（+0.073〜+0.13）がデモ期間でも保たれているかは要継続監視。また `audcad_stress_test.py` を現状のまま再実行すると**高ボラ・ロットスロットルが効いていない値（MC95=637 lot-pip）が出る**（`_Args`に`vol_throttle_th`が渡っておらず`run_bt_tiered3`既定値1.01=OFFで評価されるため）。本節の数値は`mr_tiered_transfer_bt.make_cfg`（=デプロイ済み`vps/mr_monitor.py`と同一cfg）を直接使う`mr_joint_basket_mc.py`で算出しており、この食い違いの影響は受けていない。

---

## 17. USDJPY 急変追随 (shock_monitor.py v2) — 2026-12-11 デモ + 実口座

| 項目 | 値 |
|---|---|
| スクリプト | vps/shock_monitor.py / 起動 vps/restart_watcher.ps1 -Family shock（監視タスク FX_Shock_Monitor_All 登録後）。未登録時のみ vps/restart_shock.ps1 (.bat) |
| magic / tag | 20260060 / `SHK_UJ` |
| ブローカー | demo (axiory, exness) + live (oanda_live) |
| ロット | demo 0.1 / live 0.2 (`LIVE_LOT_PER_PAIR`, 1pip=200円, 2026-12-11 いわささん選択。MC年DD99 7.1〜7.9万円, AUDCAD MR live込み 6.4〜7.1万円, BT最悪1回 -3.6万円) |
| live停止 | 実現損益(live開始以降, このmagic)が最高値から `LIVE_MAX_DD_JPY`=80,000円下落 → 新規停止(保有分は通常決済)。再開は状態ファイルの hard_stop_active を false に |

- **シグナル**: 直近60分(M5確定足12本)の値幅 rw / 過去20日(確定H1 480本)の1時間リターン標準偏差 >= 6.0 で、rwの方向へ成行。シグナル後288本(M5確定足, 取引時間24h)は見送り(v2。v1は暦の24hで、金曜の急変後に月曜早朝の追加シグナルを通していた)。60分窓に70分超の欠損があれば見送り。スプレッド>6pipsは見送り。
- **決済**: 建玉から4時間後に成行。保護SL=2.0×|rw|(サーバー側, BTでSLなしと同値)。
- **BT** (`optimizer/shock_momentum_bt.py`, USDJPY 5m 2015-12〜2026-06, IS=2016-21/OOS=2022-26): k6/4h/コスト2pips で IS n95 PF1.64(上位3件除外1.21) / OOS n98 PF2.11(同1.69)、OOS年別最低PF1.37。コスト4pipsで IS1.44/OOS1.98。k6〜7×保有3〜6hで台地。MC(月次3ヶ月ブロック, コスト3pips): 12ヶ月平均+272pips, P(赤字年)0.20, DD99 353pips(0.1lotで約3.5万円)。
- **弱点**: 2017-21年はほぼトントン(荒れた年に稼ぐ型)。IS成績は少数の大きな事象への依存がOOSより強い。
- **却下した近縁案**: 指標発表時刻固定の追随/逆張り(IS↔OOS符号反転)、急変の逆張り(介入後の戻り狙い含む, IS/OOSとも負)、EURJPY/GBPJPY/クロスへの展開(不安定)。詳細 `optimizer/results/shock_momentum/report.md`。
- **実口座前テスト (v2, `optimizer/results/shock_momentum/live_readiness.md`)**: 乱数対照(ランダム時刻で直近60分の方向に追随)に対し IS p=0.0002 / OOS p<0.0002。コスト8pipsでも IS1.10/OOS1.74。エントリー5分遅延で IS1.16/OOS2.05、15分遅延で IS1.05/OOS1.61(初動の数分に依存)。全期間をlive版 `compute_signal()` に再生: v1の暦24hクールダウンでは OOS PF1.52(BT 2.04)に落ち、原因は介入翌週の月曜早朝の2件(-254, -228pips)。v2(本数カウント)で live OOS n98 PF2.02 とBTに一致。Dukascopy 1h近似の未使用期間 2026-06〜12: n10 PF1.76。2015年: n10 PF0.63。
- **実装パリティ(v1)**: 2024-03〜08の履歴を `compute_signal()` に再生し、BTの17シグナル中16件が同じ足で発火(残りは祝日の薄商いでσの標本差により発火時刻がずれた)。

