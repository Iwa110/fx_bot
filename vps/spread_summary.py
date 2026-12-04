"""
spread_summary.py - spread_logger.py のCSVを週次集計する

logs/spread_USDJPY_*.csv を読み、時刻バケット別の中央値/90%点を
「五十日 / それ以外」「米国夏時間 / 冬時間」に分けて出力する。
  - 直近 --days 日と累計の2区分
  - 出力: logs/spread_summary.md (読む用) と logs/spread_summary.csv (累計・直近の全セル)

夏冬を分ける理由: NYロールオーバーは JSTで夏06:00 / 冬07:00。07:00台は季節で別物。
五十日の定義は backtests/new_scan_2026_12/scan_common.py と同じ:
  5/10/15/20/25日と月末。休業日(土日・祝日・12/31・1/1-1/3)なら直前の営業日に繰上げ。

依存: pandas, jpholiday
"""
import argparse
import calendar
import sys
from datetime import date, timedelta
from pathlib import Path

try:
    import jpholiday
    import pandas as pd
except ImportError as e:
    print(f'[ERROR] 必須パッケージ未インストール: {e}  -> python -m pip install pandas jpholiday')
    sys.exit(1)

LOG_DIR   = Path(__file__).resolve().parent.parent / 'logs'
MAX_STALE = 60  # unchanged_sec がこれを超える行 (と空欄) は除外


def is_biz_jp(d: date) -> bool:
    return d.weekday() < 5 and not jpholiday.is_holiday(d) and not (
        (d.month == 12 and d.day == 31) or (d.month == 1 and d.day <= 3))


def gotobi_days(start: date, end: date) -> set:
    """start-end を含む月(+翌月: 翌月初の五十日が繰上がる場合がある)の五十日。"""
    out = set()
    y, m = start.year, start.month
    last_y, last_m = (end.year + 1, 1) if end.month == 12 else (end.year, end.month + 1)
    while (y, m) <= (last_y, last_m):
        for day in (5, 10, 15, 20, 25, calendar.monthrange(y, m)[1]):
            d = date(y, m, day)
            while not is_biz_jp(d):
                d -= timedelta(days=1)
            out.add(d)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def us_season(d: date) -> str:
    """米国夏時間: 3月第2日曜 から 11月第1日曜の前日まで (JSTの平日の朝に対して正しい)。"""
    def nth_sunday(month: int, n: int) -> date:
        first = date(d.year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))
    # 日本時間の朝はNYの前日午後なので、切替日曜の翌日(月曜)朝から新しい季節になる
    return '夏' if nth_sunday(3, 2) < d <= nth_sunday(11, 1) else '冬'


def load(log_dir: Path) -> pd.DataFrame:
    files = sorted(log_dir.glob('spread_USDJPY_*.csv'))
    if not files:
        print(f'[ERROR] CSVがありません: {log_dir}')
        sys.exit(1)
    df = pd.concat([pd.read_csv(f) for f in files], ignore_index=True)
    df['ts'] = pd.to_datetime(df['ts_jst'], format='%Y-%m-%d %H:%M:%S', errors='coerce')
    df['spread_pips'] = pd.to_numeric(df['spread_pips'], errors='coerce')
    df['unchanged_sec'] = pd.to_numeric(df['unchanged_sec'], errors='coerce')
    return df.dropna(subset=['ts', 'spread_pips']).drop_duplicates('ts_jst')


def prepare(df: pd.DataFrame, bin_min: int) -> pd.DataFrame:
    df = df[df['unchanged_sec'] <= MAX_STALE].copy()  # 空欄(NaN)も落ちる
    df['date'] = df['ts'].dt.date
    goto = gotobi_days(df['date'].min(), df['date'].max()) if len(df) else set()
    df['kind'] = ['五十日' if d in goto else 'その他' for d in df['date']]
    df['season'] = [us_season(d) for d in df['date']]
    df['time'] = df['ts'].dt.floor(f'{bin_min}min').dt.strftime('%H:%M')
    return df


def aggregate(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby(['season', 'time', 'kind'])
    return g.agg(median=('spread_pips', 'median'),
                 p90=('spread_pips', lambda s: s.quantile(0.9)),
                 days=('date', 'nunique'),
                 n=('spread_pips', 'size')).reset_index()


def md_table(agg: pd.DataFrame) -> list:
    """五十日とその他を横に並べる。差 = 五十日 - その他。"""
    out = []
    for season, part in agg.groupby('season'):
        out += [f'\n### 米国{season}時間\n',
                '| 時刻(JST) | 五十日 中央値 | 五十日 90%点 | 日数 | その他 中央値 | その他 90%点 | 日数 | 中央値の差 | 90%点の差 |',
                '|---|---|---|---|---|---|---|---|---|']
        for t, rows in part.groupby('time'):
            cell = {r.kind: r for r in rows.itertuples()}
            a, b = cell.get('五十日'), cell.get('その他')
            cols = [t]
            for c in (a, b):
                cols += ['-', '-', '0'] if c is None else [f'{c.median:.2f}', f'{c.p90:.2f}', str(c.days)]
            if a is None or b is None:
                cols += ['-', '-']
            else:
                cols += [f'{a.median - b.median:+.2f}', f'{a.p90 - b.p90:+.2f}']
            out.append('| ' + ' | '.join(cols) + ' |')
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument('--log-dir', type=Path, default=LOG_DIR)
    ap.add_argument('--days', type=int, default=7, help='直近区分の日数 (default 7)')
    ap.add_argument('--bin', type=int, default=5, help='時刻バケットの分数 (default 5)')
    args = ap.parse_args()

    raw = load(args.log_dir)
    df = prepare(raw, args.bin)
    if df.empty:
        print('[ERROR] 有効な行がありません (全て古いティック)')
        sys.exit(1)

    last = df['date'].max()
    recent = df[df['date'] > last - timedelta(days=args.days)]
    md = [f'# USDJPY スプレッド集計 (pips)\n',
          f"期間 {df['date'].min()} - {last} / 有効 {len(df):,}行 / "
          f"除外(古いティック) {len(raw) - len(df):,}行 / {args.bin}分バケット"]
    frames = []
    for label, key, part in ((f'直近{args.days}日', 'recent', recent), ('累計', 'all', df)):
        agg = aggregate(part)
        md += [f'\n## {label}'] + md_table(agg)
        frames.append(agg.assign(scope=key))
    text = '\n'.join(md) + '\n'

    (args.log_dir / 'spread_summary.md').write_text(text, encoding='utf-8')
    out = pd.concat(frames, ignore_index=True)
    out[['scope', 'season', 'time', 'kind', 'median', 'p90', 'days', 'n']].to_csv(
        args.log_dir / 'spread_summary.csv', index=False, encoding='utf-8-sig', float_format='%.2f')
    try:
        sys.stdout.reconfigure(errors='replace')  # cp932コンソール対策
    except AttributeError:
        pass
    print(text)
    print(f"[OK] {args.log_dir / 'spread_summary.md'}")


if __name__ == '__main__':
    main()
