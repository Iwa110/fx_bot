# MR戦略の改善と新戦略探索 (2026-12-11)

対象: MR_AC (AUDCAD H4, live) と MR_CC (CADCHF H4, demo)。リポジトリ main (2026-12-10 時点) の
`vps/mr_monitor.py` と `optimizer/dynamic_lot_mr_bt.run_bt_tiered3` を読み、BTを完全再現してから検証。
データ: `data/*_1h_dukas.csv` (Dukascopy 1h, 2015-12〜2026-12-04)。IS=2016-21 / OOS=2022-26 / 年次WFO / コスト AUDCAD 2.0pip, CADCHF 2.5pip (+1pip感度も確認)。
MC: 暦月損益(0埋め)の3ヶ月ブロック・ブートストラップ 20,000本、lot_scale=1.0 (AUDCAD 1,080円/lot-pip, CADCHF 1,850円/lot-pip)。

## 1. 採用推奨

### 1-1. AUDCAD: 保有上限 48→72本 + z_stop 4.5→5.0
| 構成 | IS PF | OOS PF | OOS年次最小 | IS DD | OOS DD (pips) |
|---|---|---|---|---|---|
| 現行 h48/z4.5 | 1.12 | 2.26 | 1.09 | 322 | 102 |
| 案 h72/z5.0 | 1.40 | 2.89 | 1.43 | 205 | 142 |
| 案 +1pipコスト | 1.33 | 2.75 | 1.37 | 211 | 144 |

- 年次PF (案): 16:1.34 17:1.27 18:1.73 19:2.63 20:0.97 21:1.27 22:3.28 23:4.33 24:2.77 25:4.66 26:1.43 (現行は 17:0.95, 20:0.77)
- ISだけで選んでも同じ方向 (IS 1.12→1.40)。OOSで確認。崖でなく台地: h60/72/96 × z5.0/5.5/6.0 の全セルで IS≥1.30・OOS≥2.7。
- 同じ決済A のAUDNZDでも同方向 (IS 1.27→1.48, OOS 1.14→1.25)。決済BのCADCHFでは逆効果 (回帰が速いペアは短い保有が合う=既存のT_reg知見と整合)。
- MC (1年): 年平均 143k→207k円、P(1年赤字) 0.18→0.10、DD99 299k→262k円、5年DD99 494k→394k円、最大単発損 -152k→-121k円。
- 注意: OOS期間の実績DDは 102→142 pips に増える。live採用前に mr_forward_review の AUDCAD MC95 (現410.7 lot-pip) とステージのハードストップ閾値を再計算すること。

### 1-2. CADCHF: z-stop / time-stop 決済後 6本(=24h) の新規エントリー停止
| 構成 | IS PF | OOS PF | OOS年次最小 | IS DD | OOS DD |
|---|---|---|---|---|---|
| 現行 (B, z4.0) | 1.36 | 1.25 | 0.98 | 223 | 268 |
| 案 cool6 | 1.40 | 1.47 | 1.26 | 150 | 126 |
| 案 +1pipコスト | 1.32 | 1.38 | 1.18 | 162 | 143 |

- cool 3/6/12/24 のすべてで OOS 1.34〜1.49 (台地)。6が最良。
- MC (1年): DD99 443k→309k円、5年DD99 772k→510k円、P(1年赤字) 0.23→0.18。
- AUDCADには効かない (IS 1.12→1.01) ので AUDCAD には入れない。

### 1-3. バスケット (AUDCAD案 + CADCHF案, lot_scale=1.0)
- 月次相関 0.047。
- 現行: 年平均 284k円 / P(1年赤字) 0.15 / 1年DD99 535k円 / 5年DD99 845k円
- 案: 年平均 363k円 / P(1年赤字) 0.07 / 1年DD99 380k円 / 5年DD99 544k円

## 2. 不採用 (MR改善)
- 一律 z_tp 変更 (+0.5/+0.25/-0.25/-0.5): IS↔OOSで改善方向が揃わない、他ペアに転用不可。
- 段別TP [0.3,0,-0.3] (deep-run案): AUDCAD OOS 2.26→2.58 だが IS 1.13 で横ばい、CADCHF/AUDNZD では悪化 → 転用性なし。forward待ちのまま据え置きで良い。
- 指値エントリー (確定足を待たず±2σタッチで約定): 取引数・純益は増えるが DD が約2.8倍、リスク当たり効率は悪化。
- 停止後の再武装 (|z|<2 まで待つ): クールダウン(固定本数)より劣後。

## 3. 新戦略の探索結果 (いずれも不採用)
| 候補 | 結果 |
|---|---|
| MR横展開: NZDCAD / AUDCHF / NZDCHF (既存3ペアから合成) | NZDCAD IS1.36/OOS1.03/OOS年次最小0.50, AUDCHF IS0.78, NZDCHF IS0.73。合成OHLCは高安値が始値・終値のみの近似で、実AUDCADで試すとIS PFが0.26低く出る(悲観バイアス)。補正してもOOSが弱く不合格。NZDCADのみ実データ確認の余地あり。 |
| 日足MR (同4ペア, SMA20/30) | AUDCADのみIS/OOSともPF>1.4だが年6〜7回の薄標本でOOS年次最小0.34〜0.84。同ペアでH4と重複。不採用。 |
| 週明けギャップ逆張り | 見かけPF 10〜400 はDukascopy週明け初足のスプレッド拡大による値(ギャップ中央値15〜20pips)。1〜2時間遅らせるとCADCHF/EURGBPでIS<1.0・OOS>1.0の符号反転 → データ由来の偽エッジ。 |

- 副次確認: MR_AC の週明け初足エントリーは11年で12件・+72pips(全体の約5%)。結論は変わらない。

## 4. 検証できなかったこと
- Dukascopy (datafeed.dukascopy.com) はこの作業環境から接続不可。新ペアの真値データ取得・2026-12-04以降の足は未検証。
- NZDCAD を本採用判定するには VPS/Mac の `.venv_dukas` で `optimizer/fetch_dukascopy_ohlc.py` により 1h を取得して再実行が必要。

## 5. 反映案 (未push)
- `vps/mr_monitor.py` (このPR): PAIR_CONFIG に per-pair `max_hold` / `cool_bars` を追加 (AUDCAD z_stop5.0/max_hold72、CADCHF cool_bars6)、z-stop/time-stop 決済時に `cool_from_bar` を記録し新規Tier1をブロック。
- 推奨手順: demo(axiory/exness) に先行投入 → 数週間で挙動確認 → AUDCAD live へ。live反映前に MC95・ステージ閾値を再計算。
- 再現 (リポジトリ直下で): `FX_BOT_DIR=. python3 optimizer/mr_improve_2026_12/t3.py` (グリッド), `optimizer/mr_improve_2026_12/final.py` (最終比較とMC), `optimizer/mr_improve_2026_12/t1.py` (既存エンジン一致確認)。
- AUDCAD の live (oanda_live) は `live_override` で現行 z_stop 4.5 / max_hold 48 を維持。demo (axiory/exness) のみ新設定。
