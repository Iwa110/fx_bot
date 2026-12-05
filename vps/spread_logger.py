"""
spread_logger.py - OANDA MT5 の USDJPY bid/ask を毎秒 CSV に記録する (計測専用・発注なし)

記録窓 (JST, 平日): 06:45-07:30 / 09:45-10:40
出力: logs/spread_USDJPY_YYYYMM.csv
列:
  ts_jst        取得時刻 (JST, 秒)
  bid, ask      symbol_info_tick の値
  spread_pips   (ask - bid) / 0.01
  tick_msc      ティック時刻 (MT5サーバ時刻のepochミリ秒。UTCではない)
  unchanged_sec tick_msc が最後に変化してからの秒数。起動後まだ変化を観測していなければ空欄。
                市場休止中の古いティックを集計側で除外するために使う。

Task Scheduler が各窓の1分前に起動し、窓の終了で本プロセスも終了する。
窓の途中で手動起動した場合は残り時間を記録する。窓外なら何もせず終了する。
手順: docs/spread_logger.md
"""
import argparse
import csv
import os
import sys
import time
from datetime import datetime, timedelta, timezone
from datetime import time as dtime
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import MetaTrader5 as mt5
except ImportError as e:
    print(f'[ERROR] 必須パッケージ未インストール: {e}')
    sys.exit(1)

from broker_utils import connect_mt5, disconnect_mt5, resolve_symbol

JST        = timezone(timedelta(hours=9))
LOG_DIR    = Path(__file__).resolve().parent.parent / 'logs'
BASE_SYM   = 'USDJPY'
PIP        = 0.01
WINDOWS    = [(dtime(6, 45), dtime(7, 30)), (dtime(9, 45), dtime(10, 40))]  # [start, end)
EARLY      = timedelta(minutes=5)   # 開始のこの時間前から起動していれば待機する
RETRY_SEC  = 15
MAX_MISS   = 10                     # 連続でtickが取れなければ再接続
COLS       = ['ts_jst', 'bid', 'ask', 'spread_pips', 'tick_msc', 'unchanged_sec']


def now_jst() -> datetime:
    return datetime.now(JST)


def current_window(now: datetime):
    """記録すべき窓 (start, end) を返す。土日・窓外は None。"""
    if now.weekday() >= 5:
        return None
    for s, e in WINDOWS:
        start = datetime.combine(now.date(), s, JST)
        end = datetime.combine(now.date(), e, JST)
        if start - EARLY <= now < end:
            return start, end
    return None


def sleep_to_next_second() -> None:
    time.sleep(1.0 - (time.time() % 1.0) + 0.005)


def append_row(row: list) -> None:
    """1行追記して閉じる。ts_jst (row[0]) の月でファイルを分ける。"""
    path = LOG_DIR / f'spread_{BASE_SYM}_{row[0][:4]}{row[0][5:7]}.csv'
    new = not path.exists() or path.stat().st_size == 0
    with open(path, 'a', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        if new:
            w.writerow(COLS)
        w.writerow(row)


def connect(broker: str):
    """接続してシンボル名を返す。失敗は None。"""
    if not connect_mt5(broker):
        return None
    sym = resolve_symbol(BASE_SYM, broker)
    # symbol_select は気配値表示に追加するだけ (非表示シンボルはtickが取れないため)
    if sym is None or not mt5.symbol_select(sym, True):
        print(f'[ERROR] {BASE_SYM} を選択できません: {mt5.last_error()}')
        disconnect_mt5()
        return None
    return sym


def record(broker: str, start: datetime, end: datetime) -> int:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    sym = None
    rows = 0
    miss = 0
    last_msc = None
    changed_at = None   # tick_msc の変化を最後に観測した monotonic 秒

    try:
        while now_jst() < end:
            if sym is None:
                sym = connect(broker)
                if sym is None:
                    time.sleep(RETRY_SEC)
                    continue
                print(f'[OK] 接続: {broker} symbol={sym}', flush=True)

            if now_jst() < start:
                sleep_to_next_second()
                continue

            tick = mt5.symbol_info_tick(sym)
            ts = now_jst()
            if ts >= end:
                break
            if tick is None or tick.bid <= 0 or tick.ask <= 0:
                miss += 1
                if miss >= MAX_MISS:
                    print(f'[WARN] tick取得失敗 {miss}回連続、再接続: {mt5.last_error()}', flush=True)
                    disconnect_mt5()
                    sym = None
                    miss = 0
            else:
                miss = 0
                mono = time.monotonic()
                if last_msc is not None and tick.time_msc != last_msc:
                    changed_at = mono
                last_msc = tick.time_msc
                age = '' if changed_at is None else int(mono - changed_at)
                try:
                    append_row([ts.strftime('%Y-%m-%d %H:%M:%S'),
                                f'{tick.bid:.3f}', f'{tick.ask:.3f}',
                                f'{(tick.ask - tick.bid) / PIP:.1f}',
                                tick.time_msc, age])
                    rows += 1
                except OSError as e:
                    # CSVをExcel等で開いているとWindowsは書込を拒否する。止めずに続行
                    print(f'[WARN] CSV書込失敗: {e}', flush=True)
            sleep_to_next_second()
    finally:
        disconnect_mt5()
    return rows


def main() -> None:
    ap = argparse.ArgumentParser(description='USDJPY spread logger (no orders)')
    ap.add_argument('--broker', default='oanda_live',
                    help='broker_config.BROKERS のキー (default: oanda_live)')
    args = ap.parse_args()

    win = current_window(now_jst())
    if win is None:
        print(f"[SKIP] 記録窓の外です: {now_jst():%Y-%m-%d %a %H:%M:%S} JST")
        return

    start, end = win
    print(f'[START] {start:%Y-%m-%d %H:%M}-{end:%H:%M} JST', flush=True)
    rows = record(args.broker, start, end)
    print(f'[END] {rows}行 ({now_jst():%H:%M:%S} JST)')
    if rows == 0:
        sys.exit(1)


if __name__ == '__main__':
    main()
