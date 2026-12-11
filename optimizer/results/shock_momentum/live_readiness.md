# USDJPY shock momentum: live readiness tests (2026-12-11)

Strategy: |60-min move| / sigma(H1, 480) >= 6 -> follow for 4h, SL 2x|move|, one signal per 288 M5 bars.
Data: USDJPY 5m 2015-12..2026-06 (IS 2016-21, OOS 2022-26); Dukascopy 1h 2014-12..2026-12 for unseen spans.
Scripts: `live_tests/` (t1 robustness, t2 null/MC, t3 1h unseen spans, t4 live-code replay, looptest2 stub loop).
They were run with local paths (/home/user/work/...); adjust before re-running.

## Verdict
Pass for a small live lot, with one code fix (v2 cooldown). The edge is real against a
random-entry null, survives cost and moderate latency, and the live signal code reproduces
the BT once the cooldown counts bars. It is a fat-tailed strategy: a few large shock days
carry the result, 2017-2021 were flat, and the first minutes after the signal matter.

## Results (cost 3 pips unless noted)
| test | IS 2016-21 | OOS 2022-26 |
|---|---|---|
| base k6 h4 SL2 | n95 PF1.53 +625 | n98 PF2.04 +2188 |
| cost 2 / 4 / 6 / 8 pips | 1.64 / 1.43 / 1.26 / 1.10 | 2.10 / 1.97 / 1.85 / 1.74 |
| entry delay 5 / 10 / 15 / 30 min | 1.16 / 1.23 / 1.05 / 1.14 | 2.05 / 1.81 / 1.61 / 1.50 |
| null: random bars, follow 60-min sign, same n | p=0.0002 (null mean -302) | p<0.0002 (null mean -289) |
| drop top 3 / 5 / 10 trades (OOS PF) | - | 1.75 / 1.53 / 1.12 |
| live code replay, v1 wall-clock 24h cooldown | n95 PF1.47 | n101 PF1.52 +1387 |
| live code replay, v2 288-bar cooldown | n94 PF1.54 | n98 PF2.02 +2153 |

- Plateau (IS/OOS PF): k5.5-7 x hold 3-6h all IS>=1.08 and OOS>=1.59; k5 and hold 2h weak in IS.
  Window 30 min with sigma 480/960 is negative in IS; 60-min window is the stable one.
- SL multiple 1.0-3.0 barely changes PF (the SL is a catastrophe stop).
- Yearly pips: 2016 +555, 2017 -69, 2018 -22, 2019 +89, 2020 +42, 2021 +31, 2022 +913, 2023 +157,
  2024 +640, 2025 +283, 2026H1 +196. Win rate 55%, worst trade -176 pips, max losing streak 6,
  historic max DD 331 pips (to 2024-09). MAE median 22 / p90 87 / max 218 pips.
- MC (monthly 3-month blocks, 20k paths, 12 months): cost 3: mean +273, p5 -141, P(loss) 0.19,
  DD95 268, DD99 350 pips. Cost 6: mean +219, P(loss) 0.27, DD99 395 pips.
- 1h approximation (Dukascopy), spans never used in design: 2026-06-09..12-10 n10 PF1.76 +100;
  2015 n10 PF0.63 -79 (2015-08-24 flash crash -111). Overlap with 5m: IS PF1.64, OOS PF2.06.

## Live-code finding (fixed in v2)
v1 measured the 24h cooldown in wall-clock time, so after a Friday shock it fired again at the
Monday open. The BT counts 288 bars (24 trading hours). Two such Monday-open trades right after
interventions lost -254 (2022-10-23) and -228 pips (2024-04-29) and blocked a +210 BT trade.
v2 counts closed M5 bars since the last signal; the replay then matches the BT on 191/193 bars.

## Live sizing (chosen 2026-12-11: 0.2 lot, stop 80,000 JPY)
| lot | 12-mo mean (cost 3-6) | DD99 alone | DD99 with live AUDCAD MR 0.1 | worst trade |
|---|---|---|---|---|
| 0.05 | +11k to +14k | 17k-20k | ~29k | -9k |
| 0.1 | +22k to +27k | 35k-40k | 36k-39k | -18k |
| 0.2 | +44k to +54k | 71k-79k | 64k-71k | -36k |
| 0.3 | +65k to +82k | 105k-118k | 97k-110k | -54k |
Monthly correlation with live AUDCAD MR: 0.04.

### Earlier proposal
0.1 lot (10k USD) -> 1 pip = 100 JPY. 12-month DD99 35-40k JPY, worst single trade -17.6k JPY,
12-month mean about +22k to +27k JPY. Hard stop LIVE_MAX_DD_JPY = 40,000 JPY of realized
peak-to-trough P&L stops new entries until a human resets it.

## Live risks not covered by the BT
- OANDA spread at the moment of a shock is unknown. Entries skip above 6 pips and the signal is
  then consumed (no retry); intervention moments may be skipped.
- Fills during a shock can slip; 15-min delay already cuts IS PF to 1.05.
- About 18 signals a year, so a year of live results cannot confirm or reject the edge by itself.
