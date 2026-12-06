# USDJPY 介入検知後の戻り売り(③) イベントスタディ

検証のみ(実装なし)。価格データ: Dukascopy BID 5m 2015-07-03〜2026-12-01(2026-06-30以降は1分足を5分足に集約)。
MT5 M5 (OANDA/axiory) は 2025-08-04〜 しかないため、照合にのみ使用。

| run | 内容 | 結論 |
|---|---|---|
| `run1_2026-12-06/` | 検知5種 x 戻し38/50% x 最大2/3回 x trail ATR(D1)x1.0/1.5 = 40構成 (`study.py`, `report.py`) | 全不合格。E[R] 最大 +0.26R |
| `run3/` | 2.0円/50%/SL b/(i) 固定で出口3種 E1/X1/X2 (`study3.py`)。検証B(2010-12 反転)はデータが無く中止 | 全不合格。最良の X2 でも E[R]一致 +0.40R(LOO +0.15R) |
| `run2_2026-12-06/` | 2.0円検知固定で 指標除外2 x SL2 x 出口3 = 12構成 (`study2.py`) | 全不合格。LOO E[R] は (i)/b/E3 の +0.01R 以外すべて負 |

- `calendar_used.csv`: 実際に使った指標カレンダー(USD/JPY の高重要度、2025-04-07以前は ⑫ FF。以降は CPI/NFP/FOMC/BOJ の公式日程、BOJ は 02:00〜05:00 UTC 窓)。
  これを固定することで、未追跡の `optimizer/econ_calendar/ff_calendar_utc.csv` が無くても再現できる。
- `cache/`(git管理外): 5m pickle と Grid v8 legs。削除しても入力ファイルから再生成される(Grid legs は `results/usdjpy_event_2026_12/cache/grid_v8_legs.pkl` か `optimizer/grid_news_filter_bt.py` から生成)。
- 実行: `cd results/intervention && ../../.venv_dukas/bin/python -I study2.py`
- 実装する場合の magic 番号の候補: 20260060(未使用。20260050 は MR_AC が使用中)
