# USDJPY スプレッド記録 (OANDA MT5)

計測専用。発注せず、magic や heartbeat / process_watcher などの監視系にも関与しない。
目的は仲値前ロング判断に使う 07:00 台と 09:45-10:40 の実スプレッド計測。

| ファイル | 内容 |
|---|---|
| `vps/spread_logger.py` | 平日 06:45-07:30 / 09:45-10:40 (JST) に毎秒 bid/ask を記録 |
| `vps/spread_summary.py` | 時刻別の中央値/90%点、五十日とそれ以外の比較 |
| `vps/register_spread_logger.bat` | タスク3本を登録 |
| `logs/spread_USDJPY_YYYYMM.csv` | 記録データ (git管理外) |
| `logs/spread_summary.md` / `.csv` | 集計結果 (git管理外) |

## 前提

- OANDA MT5 端末が GUI でログイン済み (OTP)。接続は `broker_config.py` の `oanda_live` (path_only、ログイン番号を照合)。
- VPS の時刻帯が JST (タスクの起動時刻はVPSローカル時刻。スクリプト内の窓判定はJSTで固定)。
- Administrator がログオン中 (他の FX_* タスクと同じ。RDPは切断でよく、サインアウトは不可)。

## VPS セットアップ

認証は SSH デプロイキー (CLAUDE.md「GitHub運用」)。origin は `git@github-fxbot:Iwa110/fx_bot.git` のまま使う。

1. 取得

```
cd C:\Users\Administrator\fx_bot
git pull origin main
```

2. 祝日ライブラリを追加 (集計で使用)

```
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe -m pip install jpholiday
```

3. タスク登録 (管理者として実行)

```
C:\Users\Administrator\fx_bot\vps\register_spread_logger.bat
```

| タスク名 | 起動 | 内容 |
|---|---|---|
| FX_Spread_Logger_0645 | 月-金 06:44 | 07:30 で自動終了 |
| FX_Spread_Logger_0945 | 月-金 09:44 | 10:40 で自動終了 |
| FX_Spread_Summary | 土 10:30 | 週次集計 |

4. 確認 (記録窓の中で実行する。窓外だと `[SKIP]` を出して終了する)

```
schtasks /Run /TN FX_Spread_Logger_0945
```

```
type C:\Users\Administrator\fx_bot\logs\spread_logger.log
```

`[OK] 接続: oanda_live symbol=USDJPY` が出て CSV の行が増えていればよい。

解除:

```
schtasks /Delete /TN FX_Spread_Logger_0645 /F
schtasks /Delete /TN FX_Spread_Logger_0945 /F
schtasks /Delete /TN FX_Spread_Summary /F
```

## 集計

土曜に自動実行。手動なら:

```
C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe C:\Users\Administrator\fx_bot\vps\spread_summary.py
```

オプション: `--days 7` (直近区分の日数)、`--bin 5` (時刻バケット分。`--bin 1` で1分刻み)。

## 読み方の注意

- **米国夏時間/冬時間で表が分かれる。** NYロールオーバーは JSTで夏06:00 / 冬07:00 なので、07:00台は混ぜない。
- 中央値/90%点は該当する全秒をプールした値。**日数**列を必ず見る。五十日は月6日前後なので、数ヶ月分たまるまで差は参考値。
- 五十日: 5/10/15/20/25日と月末。休業日は直前営業日に繰上げ (BT `scan_common.py` と同定義。30日は月末でなければ含まない)。
- 「その他」には日本の祝日の平日も含まれる。
- ティックが60秒超変化していない行と、起動直後でまだ変化を観測していない行は除外する。冬時間の月曜 07:00 前は市場が開いておらず、ここで落ちる。
- CSV を VPS 上で Excel で開いたままにすると、その間の行は書けずに欠落する。コピーを開くこと。
