# ロット配分計画 2026-12

作成: 2026-12-03

---

## 1. BB EURJPY 未決済ポジション調査（Task 1）

### 結論

- **324件/6.85lot** = 2026-07-27バグ(axiory 19本) + 2026-05-28バグ(exness 305本)の累計呼称
- 現在オープン: **axiory EURJPY SELL 19本**（magic=20250001, comment=BB_time_stop, lot=0.2×19=3.8lot）
- exness 305本は全決済済み(2026-05-28, avg -7円/本, v29修正前のv26バグ)

### 2026-07-27バグ詳細

**根本原因**: `manage_dynamic_exit()` の close リクエストに `'position': p.ticket` が欠落

```python
# vps/bb_monitor.py ~line 954（現状 — バグあり）
req = {
    'action':       mt5.TRADE_ACTION_DEAL,
    'symbol':       p.symbol,
    'volume':       p.volume,
    'type':         close_type,
    'price':        close_price,
    'deviation':    20,
    'magic':        20250001,
    'comment':      'BB_time_stop',
    # ← 'position': p.ticket が無い
}
```

axiory はヘッジ口座のため、`position` 未指定の SELL 注文は既存 BUY を決済せず **新規 SELL** を建てる。
週末マーケット休場中(2026-07-26 23:59〜07-27 06:03 JST)は毎分 code=10018(MARKET_CLOSED)で失敗。
開場後(06:04〜06:22 JST)の 19 分間、毎分 1 本ずつ SELL が開設され計 19 本。

**secondary bug**: `manage_dynamic_exit` は `comment[3:]='time_stop'` を `BB_PAIRS.get()` するが
`'time_stop'` はキーに存在しないため `continue` → 19本の BB_time_stop 建玉は自身の管理外に。

**現在の状態**: 19本 open price ~186.3、現値 ~173.7 → 含み益 **+約480万円**（EURJPY大幅下落）
→ 決済タイミングは手動確認が必要（このセッションでは決済不可・分析のみ）

### 修正内容（PR提案）

```python
req = {
    'action':       mt5.TRADE_ACTION_DEAL,
    'symbol':       p.symbol,
    'volume':       p.volume,
    'type':         close_type,
    'price':        close_price,
    'deviation':    20,
    'position':     p.ticket,          # ← 追加
    'magic':        20250001,
    'comment':      'BB_time_stop',
    'type_time':    mt5.ORDER_TIME_GTC,
    'type_filling': mt5.ORDER_FILLING_IOC,
}
```

---

## 2. 週次 PnL / lot 系列（Task 2）

### 戦略別サマリ（2026-07-01 以降、全ブローカー合算）

| 戦略 | avg lot | n | PF | 週平均(円) | 週 std |
|------|---------|---|----|-----------:|-------:|
| Grid_AUDCAD | 0.394 | 174 | 2.45 | +37,246 | 63,804 |
| Grid_CADCHF | 0.617 | 72 | 2.96 | +49,005 | 114,864 |
| Grid_AUDNZD | 0.498 | 41 | 1.46 | +14,000 | 13,248 |
| Grid_EURGBP | 0.245 | 38 | 6.61 | +7,037 | 10,241 |
| MR_AC | 0.216 | 44 | 2.15 | +6,249 | 21,869 |
| MR_CC | 0.198 | 54 | 1.21 | +1,414 | 19,335 |

### OANDA equity 週次変化（account_snapshot より）

| 週 | OANDA balance 変化 | OANDA equity 変化 |
|----|-----------------:|------------------:|
| 2026-10/W2 | +6,869 | +36,633 |
| 2026-10/W3 | 0 | -29,275 |
| 2026-11/W4 | +61,064 | +67,842 |
| 2026-12/W1 | -32,797 | -7,574 |

> OANDA は Grid_AUDCAD / CADCHF のみ。snapshot 開始が 2026-10-10 のため週次サンプル数 = 4 週。

### BT OOS 2022-26 との比較

現行 live データは 2026-07 開始でサンプル数不足（6〜17 週）のため、
分布比較には統計的信頼性がない。次回評価基準：**全 4 ペア 26 週（6ヶ月）到達時**。

---

## 3. ロット配分最適化（Task 3）

### 条件

- **OANDA 残高**: 491,504円
- **目標**: 週平均 PnL ≥ 5,000円
- **制約**: 月次 block-bootstrap MC 99% 最大 DD ≤ 30%（= ≤ 147,451円）
- **固定**: AUDCAD = S0 = 0.15 lot / CADCHF = S0 = 0.05 lot（変更不可）
- **候補**: AUDNZD / EURGBP / MR_AC / MR_CC

### 分析結果

**固定分のみで既に目標達成**:

| 戦略 | lot | 期待週 PnL | 注 |
|------|-----|----------:|---|
| Grid_AUDCAD | 0.15 | +14,190円 | OANDA固定 |
| Grid_CADCHF | 0.05 | +3,969円 | OANDA固定 |
| **合計** | — | **+18,158円/week** | 目標 5,000円 ✓ |

**Block-bootstrap MC（10,000試行）99% 月次最大 DD = 71,546円（14.6%）**

→ 目標 ≥ 5,000円/week ✓ かつ DD ≤ 30% ✓ を **追加候補なし** で達成

### 候補追加の場合の感度

| 候補追加 | lot | 合計週 PnL | DD99% | 判定 |
|---------|-----|----------:|------:|------|
| Grid_EURGBP | 0.10 | 21,031 | 64,891(13.2%) | ✓ |
| Grid_EURGBP | 0.50 | 32,520 | 66,835(13.6%) | ✓ |
| MR_AC | 0.10 | 21,053 | 73,988(15.1%) | ✓ |
| MR_AC | 0.30 | 26,842 | 120,763(24.6%) | ✓ |
| MR_AC | 0.50 | 32,630 | 202,819(41.3%) | ✗ |
| MR_CC | 0.20 | 19,585 | 106,335(21.6%) | ✓ |
| MR_CC | 0.30 | 20,299 | 152,568(31.0%) | ✗ |

**現時点の推奨**: 固定 S0 のみ継続運用（目標達成 + DD 余裕大）。
候補を追加するなら MR_AC ≤ 0.30 lot または Grid_EURGBP は DD 寄与が小さく安全。

### OANDA 証拠金チェック（S0 ロット）

| 戦略 | lot | 証拠金（1run） |
|------|-----|------------:|
| AUDCAD | 0.15 | 60,000円 |
| CADCHF | 0.05 | 21,600円 |
| **合計** | — | **81,600円（残高比16.6%）** |

維持率ガード 150% 条件下で残高 491,504円に対して十分余裕あり。

---

## 4. フォールバック（Task 4）

固定 S0 で目標達成のため、**フォールバックシナリオは不要**。
最低資本（週 5,000円・DD 30%）の下界推計: 約 **15〜20 万円**（CADCHF S0=0.05 の証拠金律速）。

---

## 5. MR 昇格基準チェック（Task 5）

| 条件 | MR_AC | MR_CC |
|------|-------|-------|
| 3 ヶ月以上 | ✅ 104日 | ✅ 152日 |
| 30 約定以上 | ✅ 44本 | ✅ 54本 |
| SL 発火あり | ✅ MR_AC_ZSTOP | ✅ MR_CC_ZSTOP |
| PF > 1.2 | ✅ 2.151 | ✅ 1.206（ギリギリ） |

**→ MR_AC / MR_CC 両方とも全昇格基準クリア**

ただし MR_CC は PF=1.206 と基準ギリギリ。ロットスケールアップ前にさらに 1〜2 ヶ月の観察推奨。

---

## 6. 次アクション

1. **[要確認] BB fix PR をマージ後 VPS で git pull** → bb_monitor.py 更新
2. **[要判断] axiory EURJPY 19本の含み益決済タイミング**（約480万円, 手動）
3. MR_AC S1 昇格（lot×1.25）実施可能 → `LIVE_LOT_SCALE` を 0 → 1 に変更して PR
4. MR_CC は 1〜2 ヶ月追加観察後に昇格判断
5. OANDA への MR_AC/EURGBP 追加は任意（固定 S0 で目標達成のため急がない）
