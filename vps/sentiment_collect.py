"""
sentiment_collect.py - 国内個人ポジションデータ日次収集
  1. TFX (くりっく365) 定形帳票CSV: 取引数量 + 建玉数量 (売買内訳は非公開)
  2. OANDA v3 positionBook: 価格帯別ロング/ショート比率
実行: 毎日 08:10 / 18:10 JST (タスクスケジューラ登録済み)
"""
import os, sys, csv, gzip, json, ssl, logging, urllib.request, urllib.parse
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------
BASE_DIR  = os.path.dirname(os.path.abspath(__file__))
ENV_PATH  = os.path.join(BASE_DIR, '.env')
DATA_DIR  = os.path.join(BASE_DIR, '..', 'data', 'sentiment')
RAW_DIR   = os.path.join(DATA_DIR, 'raw')
LOG_PATH  = os.path.join(BASE_DIR, '..', 'logs', 'sentiment_collect.log')

TFX_PAIRS  = ['USD/JPY', 'EUR/JPY', 'GBP/JPY', 'AUD/JPY']
OANDA_PAIRS = ['USD_JPY', 'EUR_JPY', 'GBP_JPY', 'AUD_JPY']

TFX_PAIR_TO_KEY = {p: p.replace('/', '') for p in TFX_PAIRS}  # 'USD/JPY' -> 'USDJPY'
JST = timezone(timedelta(hours=9))

TFX_CSV_URL = 'https://www.tfx.co.jp/kawase/document/PRT-010-CSV-003-{date}.CSV'
OANDA_API_BASE = 'https://api-fxtrade.oanda.com'

# TFX CSV 列インデックス (D01行)
# D01, date, flag, pair, name, prev_settle, open, ot, high, ht, low, lt, close, ct,
#   prev_close, change, swap, trading_volume, open_interest
_COL_PAIR     = 3
_COL_VOLUME   = 17
_COL_OI_TOTAL = 18

# ---------------------------------------------------------------------------
# ロガー
# ---------------------------------------------------------------------------
def _setup_logger():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    logger = logging.getLogger('sentiment')
    if logger.handlers:
        return logger
    logger.setLevel(logging.DEBUG)
    fh = logging.FileHandler(LOG_PATH, encoding='utf-8')
    fh.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s',
                                       datefmt='%Y-%m-%d %H:%M:%S'))
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(logging.Formatter('%(levelname)s %(message)s'))
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger

log = _setup_logger()

# ---------------------------------------------------------------------------
# ユーティリティ
# ---------------------------------------------------------------------------
def _load_env():
    env = {}
    if os.path.exists(ENV_PATH):
        with open(ENV_PATH, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if '=' in line and not line.startswith('#'):
                    k, v = line.split('=', 1)
                    env[k.strip()] = v.strip()
    return env


def _ssl_ctx():
    ctx = ssl._create_unverified_context()
    return ctx


def _fetch(url, headers=None, timeout=30):
    req = urllib.request.Request(url, headers=headers or {},
                                  method='GET')
    with urllib.request.urlopen(req, context=_ssl_ctx(), timeout=timeout) as r:
        return r.read()


def send_discord(msg, webhook):
    if not webhook:
        return
    data = json.dumps({'content': msg}).encode('utf-8')
    req  = urllib.request.Request(
        webhook, data=data,
        headers={'Content-Type': 'application/json', 'User-Agent': 'Mozilla/5.0'})
    try:
        urllib.request.urlopen(req, context=_ssl_ctx(), timeout=15)
    except Exception as e:
        log.warning('Discord送信失敗: %s', e)


def _jst_today():
    return datetime.now(JST).date()


def _prev_biz_days(base_date, n=5):
    """base_date を含まず直近 n 営業日（土日スキップ）を新しい順に返す"""
    result = []
    d = base_date - timedelta(days=1)
    while len(result) < n:
        if d.weekday() < 5:
            result.append(d)
        d -= timedelta(days=1)
    return result


# ---------------------------------------------------------------------------
# CSV 冪等書き込みヘルパー
# ---------------------------------------------------------------------------
def _upsert_csv(path, fieldnames, row):
    """date キーが一致する既存行を上書きして新行を追加（冪等）"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    today_str = str(row['date'])
    rows = []
    if os.path.exists(path):
        with open(path, encoding='utf-8', newline='') as f:
            reader = csv.DictReader(f)
            for r in reader:
                if r.get('date') != today_str:
                    rows.append(r)
    rows.append(row)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


# ---------------------------------------------------------------------------
# 1. TFX (くりっく365) 取得
# ---------------------------------------------------------------------------
def collect_tfx():
    """
    TFX 定形帳票 CSV から USDJPY/EURJPY/GBPJPY/AUDJPY の
    取引数量・建玉数量（合計）を取得して CSV に保存する。
    注: TFX 公開データは建玉合計のみ。売建玉・買建玉の内訳は非公開。
    """
    today = _jst_today()
    target_dates = [today] + _prev_biz_days(today, 5)

    raw_data = None
    used_date = None
    for d in target_dates:
        url = TFX_CSV_URL.format(date=d.strftime('%Y%m%d'))
        try:
            raw_data = _fetch(url)
            used_date = d
            log.info('TFX CSV 取得成功: %s', url)
            break
        except Exception as e:
            log.debug('TFX CSV 取得失敗 %s: %s', d, e)

    if raw_data is None:
        log.error('TFX: 有効なCSVが見つかりませんでした（過去5営業日試行）')
        return False, 'TFX: CSV取得失敗（全候補日404）', {}

    try:
        text = raw_data.decode('cp932', errors='replace')
    except Exception as e:
        log.error('TFX: デコード失敗: %s', e)
        return False, f'TFX: デコード失敗 {e}', {}

    results = {}
    for line in text.splitlines():
        parts = line.split(',')
        if len(parts) < 19 or parts[0] != 'D01':
            continue
        pair_sym = parts[_COL_PAIR].strip()
        if pair_sym not in TFX_PAIRS:
            continue
        try:
            volume = int(parts[_COL_VOLUME].strip())
            oi     = int(parts[_COL_OI_TOTAL].strip())
        except ValueError:
            log.warning('TFX: 数値変換失敗 pair=%s line=%s', pair_sym, line[:60])
            continue
        key = TFX_PAIR_TO_KEY[pair_sym]
        results[key] = {'volume': volume, 'oi': oi}

        fieldnames = ['date', 'source', 'pair',
                      'trading_volume', 'open_interest_total']
        row = {
            'date': used_date.isoformat(),
            'source': 'tfx',
            'pair': key,
            'trading_volume': volume,
            'open_interest_total': oi,
        }
        path = os.path.join(DATA_DIR, f'tfx_{key}.csv')
        _upsert_csv(path, fieldnames, row)
        log.info('TFX saved: %s date=%s vol=%s oi=%s', key, used_date, volume, oi)

    missing = [TFX_PAIR_TO_KEY[p] for p in TFX_PAIRS if TFX_PAIR_TO_KEY[p] not in results]
    if missing:
        log.warning('TFX: 取得できなかったペア: %s', missing)

    ok = len(results) == len(TFX_PAIRS)
    pairs_got = list(results.keys())
    return ok, f'TFX: {len(results)}/{len(TFX_PAIRS)}ペア取得 date={used_date}', results


# ---------------------------------------------------------------------------
# 2. OANDA positionBook 取得
# ---------------------------------------------------------------------------
def _oanda_position_book(inst, token, timeout=30):
    url = f'{OANDA_API_BASE}/v3/instruments/{inst}/positionBook'
    headers = {
        'Authorization': f'Bearer {token}',
        'Accept-Datetime-Format': 'RFC3339',
    }
    raw = _fetch(url, headers=headers, timeout=timeout)
    return json.loads(raw)


def _aggregate_position_book(pb_data):
    """
    positionBook レスポンスから集計値を計算する。
    Returns dict: long_pct, short_pct, near_long_pct, near_short_pct, price
    """
    book = pb_data.get('positionBook', {})
    buckets = book.get('buckets', [])
    price = float(book.get('price', 0))
    pct_band = price * 0.01  # ±1%

    total_long = 0.0
    total_short = 0.0
    near_long = 0.0
    near_short = 0.0

    for b in buckets:
        bp = float(b.get('price', 0))
        lng = float(b.get('longCountPercent', 0))
        sht = float(b.get('shortCountPercent', 0))
        total_long  += lng
        total_short += sht
        if price > 0 and abs(bp - price) <= pct_band:
            near_long  += lng
            near_short += sht

    return {
        'price':          round(price, 5),
        'long_pct':       round(total_long, 4),
        'short_pct':      round(total_short, 4),
        'near_long_pct':  round(near_long, 4),
        'near_short_pct': round(near_short, 4),
        'bucket_count':   len(buckets),
    }


def collect_oanda(token):
    today = _jst_today()
    results = {}
    errors  = []

    for inst in OANDA_PAIRS:
        pair_key = inst.replace('_', '')
        try:
            raw = _oanda_position_book(inst, token)

            os.makedirs(RAW_DIR, exist_ok=True)
            gz_path = os.path.join(RAW_DIR,
                        f'oanda_{pair_key}_{today.strftime("%Y%m%d")}.json.gz')
            with gzip.open(gz_path, 'wt', encoding='utf-8') as gz:
                json.dump(raw, gz, ensure_ascii=False)

            stats = _aggregate_position_book(raw)
            fieldnames = ['date', 'source', 'pair',
                          'price', 'long_pct', 'short_pct',
                          'near_long_pct', 'near_short_pct', 'bucket_count']
            row = {
                'date':           today.isoformat(),
                'source':         'oanda',
                'pair':           pair_key,
                'price':          stats['price'],
                'long_pct':       stats['long_pct'],
                'short_pct':      stats['short_pct'],
                'near_long_pct':  stats['near_long_pct'],
                'near_short_pct': stats['near_short_pct'],
                'bucket_count':   stats['bucket_count'],
            }
            path = os.path.join(DATA_DIR, f'oanda_{pair_key}.csv')
            _upsert_csv(path, fieldnames, row)
            results[pair_key] = stats
            log.info('OANDA saved: %s long=%.2f%% short=%.2f%%',
                     pair_key, stats['long_pct'], stats['short_pct'])

        except Exception as e:
            log.error('OANDA %s 失敗: %s', inst, e)
            errors.append(f'{inst}: {e}')

    ok = len(results) == len(OANDA_PAIRS) and not errors
    n  = len(results)
    msg = f'OANDA: {n}/{len(OANDA_PAIRS)}ペア取得'
    if errors:
        msg += f' 失敗: {errors}'
    return ok, msg, results


# ---------------------------------------------------------------------------
# Discord 週次サマリ（月曜のみ）
# ---------------------------------------------------------------------------
def _build_weekly_summary(tfx_results, oanda_results, today):
    lines = [f'【センチメント週次サマリ】{today}']
    lines.append('**TFX (くりっく365)**')
    if tfx_results:
        for pair, v in tfx_results.items():
            lines.append(f'  {pair}: 取引高={v["volume"]:,} 建玉={v["oi"]:,}')
    else:
        lines.append('  データなし')
    lines.append('**OANDA ポジションブック**')
    if oanda_results:
        for pair, v in oanda_results.items():
            lines.append(f'  {pair}: long={v["long_pct"]:.1f}% short={v["short_pct"]:.1f}%'
                         f' (near: L{v["near_long_pct"]:.1f}% S{v["near_short_pct"]:.1f}%)')
    else:
        lines.append('  データなし')
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------
def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    env     = _load_env()
    webhook = env.get('DISCORD_WEBHOOK', '')
    today   = _jst_today()

    failures = []
    tfx_results   = {}
    oanda_results = {}

    # 1. TFX
    try:
        ok, msg, tfx_results = collect_tfx()
        log.info('TFX 結果: %s', msg)
        if not ok:
            failures.append(msg)
    except Exception as e:
        msg = f'TFX: 予期しないエラー {e}'
        log.error(msg)
        failures.append(msg)

    # 2. OANDA
    oanda_token = os.environ.get('OANDA_API_TOKEN') or env.get('OANDA_API_TOKEN')
    if not oanda_token:
        msg = 'OANDA: OANDA_API_TOKEN 未設定のためスキップ'
        log.warning(msg)
    else:
        try:
            ok, msg, oanda_results = collect_oanda(oanda_token)
            log.info('OANDA 結果: %s', msg)
            if not ok:
                failures.append(msg)
        except Exception as e:
            msg = f'OANDA: 予期しないエラー {e}'
            log.error(msg)
            failures.append(msg)

    # Discord 通知: 失敗時
    if failures and webhook:
        body = '\n'.join(failures)
        send_discord(f':warning: sentiment_collect エラー ({today})\n```{body}```',
                     webhook)

    # Discord 通知: 月曜週次サマリ
    if today.weekday() == 0 and webhook:
        summary = _build_weekly_summary(tfx_results, oanda_results, today)
        send_discord(summary, webhook)

    log.info('sentiment_collect 完了 date=%s failures=%d', today, len(failures))
    sys.exit(1 if failures else 0)


if __name__ == '__main__':
    main()
