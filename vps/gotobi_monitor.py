"""
gotobi_monitor.py - USDJPY gotobi (Tokyo fix flow) monitor v1  [demo only]

Strategy (BT: optimizer/gotobi_bt.py, report optimizer/results/gotobi/report.md):
  On gotobi days (5/10/15/20/25 and month end; moved to the previous Japanese
  business day when that day is a weekend, a JP holiday, Dec 31 or Jan 1-3):
    08:00 JST  buy USDJPY                       (window 08:00-08:15, spread cap)
    09:54 JST  close the long and sell USDJPY   (window 09:54:00-09:55:30)
    11:00 JST  close the short
  Catastrophe SL 25 pips on each leg (server side).
  The switch is 1 minute BEFORE the 09:55 fix on purpose: in 1m bid/ask BT the edge
  holds for an early switch (09:52-09:55 OOS PF 1.41-1.48) but collapses when late
  (09:56 1.09, 09:58 1.01). 09:54 still gives OOS PF 1.54 if everything runs 1 min late.
  A short that missed its window is NOT opened late (late entry loses the edge).

BT (Dukascopy USDJPY 1m bid/ask 2016-01..2026-12, IS=2016-21 / OOS=2022-26,
    real bid/ask + 0.3 pip slippage per leg, switch 09:54):
  IS n429 PF1.71 / OOS n356 PF1.45 / 2026-07..12 (unused) n33 PF1.44
  Worst year PF 1.04 (2016). Non-gotobi days with the same rule: OOS PF 0.95.
  Monthly corr: MR_AC 0.03, SHK_UJ 0.16. MC (1 lot, 12 months): mean +301k JPY,
  P(loss year) 0.046, DD99 289k JPY. ~70 days/year.

Clock: decisions use the OS clock (UTC -> JST = UTC+9, Japan has no DST), not the
  MT5 server clock. The VPS clock must be NTP-synced; the startup log prints the
  server-minus-OS offset as a sanity check.

Live: refused (no LIVE_LOT_PER_PAIR). Demo lot 0.1.
Magic 20260070 / tag GTB_UJ.
State: gotobi_monitor_state_{PAIR}_{broker}.json   Log: gotobi_log_{PAIR}_{broker}.txt

Run:
  python gotobi_monitor.py --broker axiory
  python gotobi_monitor.py --broker axiory --close-only
"""
import sys
import os
import time
import argparse
import json
from datetime import datetime, date, timedelta, timezone

try:
    import MetaTrader5 as mt5
except ImportError:          # allows unit tests of the calendar/schedule off-VPS
    mt5 = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ══════════════════════════════════════════
# Strategy constants (frozen = BT confirmed)
# ══════════════════════════════════════════
ENTRY_HM        = (8, 0)            # JST buy
ENTRY_WIN_SEC   = 15 * 60           # retry window for the buy (spread cap)
SWITCH_HM       = (9, 54)           # JST close long + sell (1 min before the 09:55 fix)
SWITCH_WIN_SEC  = 90                # sell only within 09:54:00-09:55:30
EXIT_HM         = (11, 0)           # JST close short
SL_PIPS         = 25.0              # catastrophe SL per leg (BT SL25 = no-SL PF)
MAX_SPREAD_PIPS = 3.0               # skip/retry if wider (BT median 0.8 at 08:00, 0.4 at 09:55)
MAX_HOLD_SEC    = 4 * 3600          # safety: close any GTB position older than this
LOT_DEMO        = 0.1

LOOP_INTERVAL   = 2                 # seconds (switch timing matters to the minute)
HB_SEC          = 3600              # heartbeat log line
HB_RECORD_SEC   = 30                # heartbeat.json write interval

PAIR_CONFIG = {
    'USDJPY': {'magic': 20260070, 'tag': 'GTB_UJ'},
}

JST = timezone(timedelta(hours=9))

# Japanese public holidays (generated with the `holidays` package, 2026-12-11).
# Extend this set before 2029.
JP_HOLIDAYS = {
    '2026-01-01', '2026-01-12', '2026-02-11', '2026-02-23', '2026-03-20', '2026-04-29',
    '2026-05-03', '2026-05-04', '2026-05-05', '2026-05-06', '2026-07-20', '2026-08-11',
    '2026-09-21', '2026-09-22', '2026-09-23', '2026-10-12', '2026-11-03', '2026-11-23',
    '2027-01-01', '2027-01-11', '2027-02-11', '2027-02-23', '2027-03-21', '2027-03-22',
    '2027-04-29', '2027-05-03', '2027-05-04', '2027-05-05', '2027-07-19', '2027-08-11',
    '2027-09-20', '2027-09-23', '2027-10-11', '2027-11-03', '2027-11-23',
    '2028-01-01', '2028-01-10', '2028-02-11', '2028-02-23', '2028-03-20', '2028-04-29',
    '2028-05-03', '2028-05-04', '2028-05-05', '2028-07-17', '2028-08-11', '2028-09-18',
    '2028-09-22', '2028-10-09', '2028-11-03', '2028-11-23',
}
HOLIDAY_LAST_YEAR = 2028


# ══════════════════════════════════════════
# Calendar / schedule (pure functions, unit-tested)
# ══════════════════════════════════════════
def is_jp_business_day(d: date) -> bool:
    if d.weekday() >= 5:
        return False
    if d.isoformat() in JP_HOLIDAYS:
        return False
    if (d.month == 1 and d.day <= 3) or (d.month == 12 and d.day == 31):
        return False
    return True


def gotobi_days(year: int, month: int) -> set:
    """Gotobi business days of one month (each nominal day moved back to a business day
    in the same month)."""
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    last = (nxt - timedelta(days=1)).day
    out = set()
    for dd in sorted({5, 10, 15, 20, 25, last}):
        d = date(year, month, dd)
        while d.month == month and not is_jp_business_day(d):
            d -= timedelta(days=1)
        if d.month == month:
            out.add(d)
    return out


def is_gotobi(d: date) -> bool:
    return d in gotobi_days(d.year, d.month)


def _at(d: date, hm) -> datetime:
    return datetime(d.year, d.month, d.day, hm[0], hm[1], tzinfo=JST)


def decide(now_jst: datetime, state: dict, has_long: bool, has_short: bool,
           close_only: bool = False) -> list:
    """Actions for this loop: subset of 'open_long', 'close_long', 'open_short',
    'close_short', in execution order. `state` holds today's flags
    (long_opened / short_opened / switched) and is not modified here."""
    d = now_jst.date()
    gotobi = is_gotobi(d)
    t_entry, t_sw, t_exit = _at(d, ENTRY_HM), _at(d, SWITCH_HM), _at(d, EXIT_HM)
    acts = []
    # long: open only inside the morning window; close at/after the switch time
    if has_long and now_jst >= t_sw:
        acts.append('close_long')
    elif (gotobi and not close_only and not has_long and not has_short
          and not state.get('long_opened')
          and t_entry <= now_jst < t_entry + timedelta(seconds=ENTRY_WIN_SEC)):
        acts.append('open_long')
    # short: open only inside the switch window; close at/after the exit time
    if has_short and now_jst >= t_exit:
        acts.append('close_short')
    elif (gotobi and not close_only and not has_short and not state.get('short_opened')
          and t_sw <= now_jst < t_sw + timedelta(seconds=SWITCH_WIN_SEC)):
        acts.append('open_short')
    return acts


# ══════════════════════════════════════════
# Runtime globals (set in main())
# ══════════════════════════════════════════
MAGIC        = 20260070
STRATEGY_TAG = 'GTB_UJ'
SYMBOL       = 'USDJPY'
BROKER_KEY   = 'axiory'
LOT          = LOT_DEMO
CLOSE_ONLY   = False
_SYMBOL_MAP: dict = {}

_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE  = os.path.join(_BASE_DIR, 'gotobi_log.txt')
_STATE_FILE = os.path.join(_BASE_DIR, 'gotobi_monitor_state.json')


def _rsym() -> str:
    return _SYMBOL_MAP.get(SYMBOL, SYMBOL)


def log(msg: str) -> None:
    ts   = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = ts + '  ' + STRATEGY_TAG + '  ' + msg
    print(line)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


def new_day_state(d: date) -> dict:
    return {'day': d.isoformat(), 'long_opened': False, 'short_opened': False}


def load_state(d: date) -> dict:
    try:
        with open(_STATE_FILE, 'r', encoding='utf-8') as f:
            s = json.load(f)
        if s.get('day') == d.isoformat():
            return s
    except Exception:
        pass
    return new_day_state(d)


def save_state(s: dict) -> None:
    try:
        with open(_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(s, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log('state_save_error ' + str(e))


def now_jst() -> datetime:
    return datetime.now(timezone.utc).astimezone(JST)


# ══════════════════════════════════════════
# Positions / orders
# ══════════════════════════════════════════
def my_positions() -> list:
    pos = mt5.positions_get(symbol=_rsym())
    return [p for p in (pos or []) if p.magic == MAGIC]


def _pip(info) -> float:
    return info.point * (10 if info.digits in (3, 5) else 1)


def _round_lot(vol: float) -> float:
    info = mt5.symbol_info(_rsym())
    if info is None:
        return round(vol, 2)
    step = getattr(info, 'volume_step', 0.01) or 0.01
    vmin = getattr(info, 'volume_min', step) or step
    v = round(round(vol / step) * step, 8)
    return max(vmin, v)


def place_entry(direction: int, leg: str) -> bool:
    sym  = _rsym()
    info = mt5.symbol_info(sym)
    tick = mt5.symbol_info_tick(sym)
    if info is None or tick is None:
        log('order_failed %s symbol_info/tick=None' % leg)
        return False
    pip = _pip(info)
    spread = (tick.ask - tick.bid) / pip
    if spread > MAX_SPREAD_PIPS:
        log('entry_wait %s spread=%.1fpips > %.1f' % (leg, spread, MAX_SPREAD_PIPS))
        return False
    if direction > 0:
        otype, price, sl = mt5.ORDER_TYPE_BUY, tick.ask, tick.ask - SL_PIPS * pip
    else:
        otype, price, sl = mt5.ORDER_TYPE_SELL, tick.bid, tick.bid + SL_PIPS * pip
    vol = _round_lot(LOT)
    req = {
        'action': mt5.TRADE_ACTION_DEAL, 'symbol': sym, 'volume': vol,
        'type': otype, 'price': price, 'tp': 0.0, 'sl': round(sl, info.digits),
        'deviation': 20, 'magic': MAGIC, 'comment': STRATEGY_TAG + '_' + leg,
        'type_time': mt5.ORDER_TIME_GTC, 'type_filling': mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        log('order_failed %s code=%s' % (leg, res.retcode if res else 'None'))
        return False
    log('entry %s lot=%s price=%s sl=%s spread=%.1f jst=%s' %
        (leg, vol, round(price, info.digits), round(sl, info.digits), spread,
         now_jst().strftime('%H:%M:%S')))
    return True


def close_position(p, reason: str) -> bool:
    sym  = _rsym()
    tick = mt5.symbol_info_tick(sym)
    if tick is None:
        return False
    is_long = (p.type == mt5.ORDER_TYPE_BUY)
    req = {
        'action': mt5.TRADE_ACTION_DEAL, 'symbol': sym, 'volume': p.volume,
        'type': mt5.ORDER_TYPE_SELL if is_long else mt5.ORDER_TYPE_BUY,
        'price': tick.bid if is_long else tick.ask, 'deviation': 20, 'magic': MAGIC,
        'comment': STRATEGY_TAG + '_' + reason, 'position': p.ticket,
        'type_time': mt5.ORDER_TIME_GTC, 'type_filling': mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        log('exit %s ticket=%s pnl=%.0f jst=%s' %
            (reason, p.ticket, p.profit, now_jst().strftime('%H:%M:%S')))
        return True
    log('close_failed ticket=%s code=%s' % (p.ticket, res.retcode if res else 'None'))
    return False


# ══════════════════════════════════════════
# Main loop
# ══════════════════════════════════════════
def main_loop():
    t = now_jst()
    state = load_state(t.date())
    log('start  symbol=%s magic=%d lot=%s entry=%02d:%02d switch=%02d:%02d exit=%02d:%02d '
        'sl=%.0fpips close_only=%s today_gotobi=%s' %
        ((SYMBOL, MAGIC, LOT) + ENTRY_HM + SWITCH_HM + EXIT_HM +
         (SL_PIPS, CLOSE_ONLY, is_gotobi(t.date()))))
    if t.year > HOLIDAY_LAST_YEAR:
        log('WARNING JP_HOLIDAYS ends at %d: extend the list' % HOLIDAY_LAST_YEAR)
    last_hb = last_rec = 0.0
    while True:
        try:
            t = now_jst()
            if state.get('day') != t.date().isoformat():
                state = new_day_state(t.date())
                save_state(state)
                if is_gotobi(t.date()):
                    log('today is gotobi (%s)' % state['day'])
            positions = my_positions()
            tick = mt5.symbol_info_tick(_rsym())
            # safety: stale position (e.g. daemon down at the exit time on another day)
            if tick is not None:
                for p in positions:
                    if tick.time - p.time >= MAX_HOLD_SEC:
                        close_position(p, 'STALE')
                positions = my_positions()
            has_long = any(p.type == mt5.ORDER_TYPE_BUY for p in positions)
            has_short = any(p.type == mt5.ORDER_TYPE_SELL for p in positions)
            for a in decide(t, state, has_long, has_short, CLOSE_ONLY):
                if a == 'close_long':
                    for p in my_positions():
                        if p.type == mt5.ORDER_TYPE_BUY:
                            close_position(p, 'SWITCH')
                elif a == 'close_short':
                    for p in my_positions():
                        if p.type == mt5.ORDER_TYPE_SELL:
                            close_position(p, 'TIME')
                elif a == 'open_long':
                    if place_entry(1, 'LONG'):
                        state['long_opened'] = True
                        save_state(state)
                elif a == 'open_short':
                    if place_entry(-1, 'SHORT'):
                        state['short_opened'] = True
                        save_state(state)
            now = time.time()
            if now - last_hb >= HB_SEC:
                last_hb = now
                log('heartbeat alive legs=%d gotobi=%s' % (len(positions), is_gotobi(t.date())))
            if now - last_rec >= HB_RECORD_SEC:
                last_rec = now
                try:
                    import heartbeat_check as hb_mod
                    hb_mod.record_heartbeat('gotobi_monitor_' + SYMBOL + '_' + BROKER_KEY)
                except Exception as e:
                    log('heartbeat記録エラー: ' + str(e))
        except Exception as e:
            log('loop_error ' + str(e))
        time.sleep(LOOP_INTERVAL)


# ══════════════════════════════════════════
# Entry point
# ══════════════════════════════════════════
def main():
    global MAGIC, STRATEGY_TAG, SYMBOL, BROKER_KEY, LOT, LOG_FILE, _STATE_FILE, CLOSE_ONLY
    from broker_utils import connect_mt5, disconnect_mt5, build_symbol_map, is_live_broker

    ap = argparse.ArgumentParser(description='USDJPY gotobi (Tokyo fix) monitor v1, demo only')
    ap.add_argument('--pair', default='USDJPY', choices=list(PAIR_CONFIG.keys()))
    ap.add_argument('--broker', default=BROKER_KEY,
                    choices=['axiory', 'exness', 'oanda', 'oanda_demo', 'oanda_live'])
    ap.add_argument('--close-only', action='store_true',
                    help='drain mode: manage exits only, open no new entries')
    args = ap.parse_args()
    CLOSE_ONLY = args.close_only

    cfg = PAIR_CONFIG[args.pair]
    SYMBOL, MAGIC, STRATEGY_TAG = args.pair, cfg['magic'], cfg['tag']
    BROKER_KEY = args.broker
    LOT = LOT_DEMO
    LOG_FILE    = os.path.join(_BASE_DIR, 'gotobi_log_' + SYMBOL + '_' + BROKER_KEY + '.txt')
    _STATE_FILE = os.path.join(_BASE_DIR,
                               'gotobi_monitor_state_' + SYMBOL + '_' + BROKER_KEY + '.json')

    if is_live_broker(BROKER_KEY):
        log('LIVE refuse: gotobi_monitor is demo only')
        return

    if not connect_mt5(BROKER_KEY):
        log('MT5 init failed  broker=' + BROKER_KEY)
        return
    try:
        acc = mt5.account_info()
        if acc is None:
            log('account_info failed')
            return
        log('connected  broker=%s login=%s lot=%s' % (BROKER_KEY, acc.login, LOT))
        _SYMBOL_MAP.update(build_symbol_map([SYMBOL], BROKER_KEY))
        if not mt5.symbol_select(_rsym(), True):
            log('symbol_select failed for %s (%s)' % (_rsym(), mt5.last_error()))
        info = mt5.symbol_info(_rsym())
        tk = mt5.symbol_info_tick(_rsym())
        if info is not None:
            log('symbol %s contract_size=%s volume_min=%s' %
                (_rsym(), getattr(info, 'trade_contract_size', '?'), getattr(info, 'volume_min', '?')))
        if tk is not None:
            log('clock check: server-minus-OS offset = %.2f h (OS JST now %s)' %
                ((tk.time - time.time()) / 3600.0, now_jst().strftime('%Y-%m-%d %H:%M:%S')))
        main_loop()
    finally:
        disconnect_mt5()


if __name__ == '__main__':
    main()
