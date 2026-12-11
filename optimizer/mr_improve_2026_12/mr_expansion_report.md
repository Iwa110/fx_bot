# MR 他ペア展開 + 急変追随の25ペア検証 (2026-12-11)
データ: data/dukas-1h-crosses (25ペア, 2014-12〜2026-12-10, 欠損・重複なし)。IS=2015-21 / OOS=2022-26。
MR設定はペア別チューニングなしの転用4種: A(z4.5,vol0.7) / A72(h72,z5.0) / B(Tier3部分利確, z4.0, vol0.9) / Bc6(B+停止後6本休止)。コストは保守値(表 mrx_25pairs.csv), +1pipでも確認。

## 有力
- GBPNZD: 4設定すべてOOS PF1.34以上。IS選択(B z5.5 h96)で IS1.31 / OOS1.68 / OOS年別最低1.21、+1pipで1.30/1.66。z5.0〜5.5×h48〜96で台地。弱点: pips変動が大きく単独MC DD99≈97万円(1lot換算)。
- NZDCAD: 4設定すべてIS1.39以上・OOS1.19以上。IS選択(A z5.5 h72)で IS1.83 / OOS1.34。ただしOOS年別最低0.73(2026)と2018年0.56があり、年別基準(0.9)は未達。
- 月次相関: AUDCAD 0.12 / CADCHF -0.11 / GBPNZD 0.26 と低い。
- バスケットMC(1lot換算, 12ヶ月): 現行2ペア 年平均39万/DD99 38万 → +NZDCAD 58万/47万 → +GBPNZD 72万/67万 → 4ペア 91万/80万。P(赤字年) 0.066→0.046〜0.051。

## 不合格・微妙
- IS↔OOS符号反転: EURCAD(IS1.75→OOS0.77), GBPJPY/NZDJPY/AUDUSD/GBPUSD(IS<1→OOS>1.2)。
- 両期間とも1前後: NZDCHF, GBPCHF, EURCHF, GBPCAD, EURNZD, USDCAD, USDCHF, USDJPY。
- 微妙: EURUSD B(1.11/1.20), AUDNZD A72(1.24/1.25), CHFJPY A72(1.23/1.23, 年別0.68), GBPAUD Bc6(1.08/1.30)。
- 注意: 25ペア×4設定=100通りから選んでいるので、OOS1.2超は数件が偶然でも出る。設定を変えても崩れない GBPNZD/NZDCAD を優先。

## 急変追随(1h版, 4h保有)の25ペア展開
- k5/k6 の両方でIS・OOSとも1超えはUSDJPYとEURGBPのみ。EURGBPは5分足が無く要追加確認。ドル系(EURUSD/GBPUSD/AUDUSD/USDCAD/USDCHF)は不安定。
