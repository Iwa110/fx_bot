"""
shock_monitor.py - USDJPY shock momentum (post-shock continuation) monitor v1  [DEMO ONLY]

Strategy (BT: optimizer/shock_momentum_bt.py, report optimizer/results/shock_momentum/report.md):
  Detect an extreme 60-minute move on USDJPY and follow it for 4 hours.
    rw    = close(last closed M5 bar) - close(12 M5 bars earlier)       (60-min move)
    sigma = std of H1 close-to-close returns over the last 480 CLOSED H1 bars (20 days)
    z     = rw / sigma
  Entry : |z| >= Z_TH (6.0) on a newly closed M5 bar -> market order in the direction
          of rw (next-bar-open analog). At most one signal per COOL_SEC (24h).
  Exit  : time exit HOLD_SEC (4h) after entry, at market.
          Protective server-side SL at SL_MULT (2.0) x |rw| from entry
          (BT: SL2.0 = no-SL result, MC DD99 353 vs 352 pips; SL1.0 raised DD99 to 423.
          It only protects the position if the daemon dies).
  Most signals come from US data releases (8:30/10:00 ET), FOMC, Tokyo hours and
  MoF intervention days. A fixed release-time rule failed (IS<->OOS sign flip);
  only extreme shocks continue, and only on USDJPY (EURJPY/GBPJPY/crosses unstable).

BT (USDJPY 5m 2015-12..2026-06, IS=2016-21 / OOS=2022-26, k=6, hold 4h, cost 2 pips):
  IS  n95 PF1.64 (top-3 removed 1.21) / OOS n98 PF2.11 (top-3 removed 1.69)
  OOS worst year PF1.37. Cost 4 pips: IS 1.44 / OOS 1.98. Plateau k6-7 x hold 3-6h.
  MC (monthly 3-month blocks, 20k paths, cost 3 pips): 12-month mean +272 pips,
  P(loss year) 0.20, DD99 352 pips. ~18 trades/year.
  Weakness: 2017-2021 roughly flat; it earns in volatile years.

Live is REFUSED (demo forward test first). Magic 20260060 / tag SHK_UJ.
State: shock_monitor_state_{PAIR}_{broker}.json   Log: shock_log_{PAIR}_{broker}.txt

Run:
  python shock_monitor.py --broker axiory
  python shock_monitor.py --broker axiory --close-only
"""
import sys
import os
import time
import argparse
import json
from datetime import datetime

import MetaTrader5 as mt5
import pandas as pd
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from broker_utils import connect_mt5, disconnect_mt5, build_symbol_map, is_live_broker

# ══════════════════════════════════════════
# Strategy constants (frozen = BT confirmed)
# ══════════════════════════════════════════
Z_TH            = 6.0               # |60-min move| / sigma threshold
WIN_BARS        = 12                # M5 bars in the move window (60 min)
SIG_H1_BARS     = 480               # sigma window (closed H1 bars = 20 days)
SIG_H1_MIN      = 240               # minimum H1 returns for sigma
GAP_MAX_SEC     = 70 * 60           # window must be gap-free (12 bars <= 70 min)
HOLD_SEC        = 4 * 3600          # time exit
COOL_SEC        = 24 * 3600         # one signal per 24h (BT cool = 288 M5 bars)
SL_MULT         = 2.0               # catastrophe SL = SL_MULT * |rw| from entry
MAX_SPREAD_PIPS = 6.0               # skip entry if spread wider (BT cost 2-4 pips)
LOT_DEMO        = 0.1               # demo lot (report figures are per 0.1 lot)

LOOP_INTERVAL   = 15                # seconds (M5 signal; responsive time exit)
HB_CYCLES       = 240               # heartbeat every ~1h

PAIR_CONFIG = {
    'USDJPY': {'magic': 20260060, 'tag': 'SHK_UJ'},
}

# ══════════════════════════════════════════
# Runtime globals (set in main())
# ══════════════════════════════════════════
MAGIC        = 20260060
STRATEGY_TAG = 'SHK_UJ'
SYMBOL       = 'USDJPY'
BROKER_KEY   = 'axiory'
LOT          = LOT_DEMO
CLOSE_ONLY   = False
_SYMBOL_MAP: dict = {}

def _rsym() -> str:
    return _SYMBOL_MAP.get(SYMBOL, SYMBOL)

# ══════════════════════════════════════════
# Logging / state
# ══════════════════════════════════════════
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOG_FILE  = os.path.join(_BASE_DIR, 'shock_log.txt')

def log(msg: str) -> None:
    ts   = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    line = ts + '  ' + STRATEGY_TAG + '  ' + msg
    print(line)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass

_STATE_FILE = os.path.join(_BASE_DIR, 'shock_monitor_state.json')
_STATE_DEFAULTS = {
    'last_eval_bar':    0,     # server epoch of the last closed M5 bar evaluated
    'last_signal_bar':  0,     # server epoch of the bar that fired the last signal
}

def load_state() -> dict:
    try:
        with open(_STATE_FILE, 'r', encoding='utf-8') as f:
            s = json.load(f)
        for k, v in _STATE_DEFAULTS.items():
            s.setdefault(k, v)
        return s
    except Exception:
        return dict(_STATE_DEFAULTS)

def save_state(s: dict) -> None:
    try:
        with open(_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump(s, f, indent=2, ensure_ascii=False)
    except Exception as e:
        log('state_save_error ' + str(e))

# ══════════════════════════════════════════
# Data / signal (closed bars only; times are broker server epoch)
# ══════════════════════════════════════════
def _closed(tf, n: int):
    bars = mt5.copy_rates_from_pos(_rsym(), tf, 0, n)
    if bars is None or len(bars) < 3:
        return None
    df = pd.DataFrame(bars).sort_values('time').reset_index(drop=True)
    return df.iloc[:-1]                         # drop the forming bar

def compute_sigma():
    h1 = _closed(mt5.TIMEFRAME_H1, SIG_H1_BARS + 5)
    if h1 is None:
        return None
    r = h1['close'].diff().dropna().iloc[-SIG_H1_BARS:]
    if len(r) < SIG_H1_MIN:
        return None
    s = float(r.std())                          # ddof=1, matches pandas rolling std in BT
    return s if s > 0 else None

def compute_signal():
    """Return dict for the last closed M5 bar, or None."""
    m5 = _closed(mt5.TIMEFRAME_M5, WIN_BARS + 5)
    if m5 is None or len(m5) < WIN_BARS + 1:
        return None
    t_last = int(m5['time'].iloc[-1])
    t_prev = int(m5['time'].iloc[-1 - WIN_BARS])
    rw = float(m5['close'].iloc[-1] - m5['close'].iloc[-1 - WIN_BARS])
    sigma = compute_sigma()
    if sigma is None:
        return {'bar': t_last, 'z': float('nan'), 'rw': rw, 'gap_ok': False, 'sigma': None}
    return {'bar': t_last, 'z': rw / sigma, 'rw': rw, 'sigma': sigma,
            'gap_ok': (t_last - t_prev) <= GAP_MAX_SEC}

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

def place_entry(direction: int, rw: float, z: float) -> bool:
    sym  = _rsym()
    info = mt5.symbol_info(sym)
    tick = mt5.symbol_info_tick(sym)
    if info is None or tick is None:
        log('order_failed symbol_info/tick=None')
        return False
    spread = (tick.ask - tick.bid) / _pip(info)
    if spread > MAX_SPREAD_PIPS:
        log('entry_skip spread=%.1fpips > %.1f z=%.2f' % (spread, MAX_SPREAD_PIPS, z))
        return False
    if direction > 0:
        otype, price = mt5.ORDER_TYPE_BUY, tick.ask
        sl = price - SL_MULT * abs(rw)
    else:
        otype, price = mt5.ORDER_TYPE_SELL, tick.bid
        sl = price + SL_MULT * abs(rw)
    vol = _round_lot(LOT)
    req = {
        'action': mt5.TRADE_ACTION_DEAL, 'symbol': sym, 'volume': vol,
        'type': otype, 'price': price, 'tp': 0.0, 'sl': round(sl, info.digits),
        'deviation': 30, 'magic': MAGIC, 'comment': STRATEGY_TAG,
        'type_time': mt5.ORDER_TIME_GTC, 'type_filling': mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res is None or res.retcode != mt5.TRADE_RETCODE_DONE:
        log('order_failed %s code=%s' %
            ('long' if direction > 0 else 'short', res.retcode if res else 'None'))
        return False
    log('entry %s lot=%s price=%s sl=%s z=%.2f move=%.1fpips spread=%.1f' %
        ('long' if direction > 0 else 'short', vol, round(price, info.digits),
         round(sl, info.digits), z, rw / _pip(info), spread))
    return True

def close_position(p, reason: str) -> None:
    sym  = _rsym()
    tick = mt5.symbol_info_tick(sym)
    if tick is None:
        return
    is_long = (p.type == mt5.ORDER_TYPE_BUY)
    req = {
        'action': mt5.TRADE_ACTION_DEAL, 'symbol': sym, 'volume': p.volume,
        'type': mt5.ORDER_TYPE_SELL if is_long else mt5.ORDER_TYPE_BUY,
        'price': tick.bid if is_long else tick.ask, 'deviation': 30, 'magic': MAGIC,
        'comment': STRATEGY_TAG + '_' + reason, 'position': p.ticket,
        'type_time': mt5.ORDER_TIME_GTC, 'type_filling': mt5.ORDER_FILLING_IOC,
    }
    res = mt5.order_send(req)
    if res and res.retcode == mt5.TRADE_RETCODE_DONE:
        log('exit %s ticket=%s pnl=%.0f held=%.1fh' %
            (reason, p.ticket, p.profit, (tick.time - p.time) / 3600.0))
    else:
        log('close_failed ticket=%s code=%s' % (p.ticket, res.retcode if res else 'None'))

# ══════════════════════════════════════════
# Main loop
# ══════════════════════════════════════════
def main_loop():
    state = load_state()
    cycle = 0
    log('start  symbol=%s magic=%d lot=%s z_th=%.1f hold=%dh sl_mult=%.1f cool=%dh close_only=%s' %
        (SYMBOL, MAGIC, LOT, Z_TH, HOLD_SEC // 3600, SL_MULT, COOL_SEC // 3600, CLOSE_ONLY))
    last_sig = None
    while True:
        cycle += 1
        try:
            tick = mt5.symbol_info_tick(_rsym())
            positions = my_positions()

            # ── Time exit (every cycle) ──
            if tick is not None:
                for p in positions:
                    if tick.time - p.time >= HOLD_SEC:
                        close_position(p, 'TIME')
                positions = my_positions()

            # ── Entry (once per newly closed M5 bar) ──
            sig = compute_signal()
            if sig is not None and sig['bar'] != state['last_eval_bar']:
                last_sig = sig
                state['last_eval_bar'] = sig['bar']
                z = sig['z']
                fire = (sig['gap_ok'] and not np.isnan(z) and abs(z) >= Z_TH)
                cooled = (sig['bar'] - int(state['last_signal_bar'])) >= COOL_SEC
                if fire and not cooled:
                    log('signal_skip cooldown z=%.2f' % z)
                elif fire and positions:
                    log('signal_skip position_open z=%.2f' % z)
                elif fire and CLOSE_ONLY:
                    log('signal_skip close_only z=%.2f' % z)
                elif fire:
                    state['last_signal_bar'] = sig['bar']
                    place_entry(1 if sig['rw'] > 0 else -1, sig['rw'], z)
                save_state(state)

            # ── Heartbeat ──
            if cycle % HB_CYCLES == 0:
                zs = ('%.2f' % last_sig['z']) if last_sig and not np.isnan(last_sig['z']) else 'na'
                log('heartbeat alive legs=%d z=%s' % (len(positions), zs))
        except Exception as e:
            log('loop_error ' + str(e))

        try:
            sys.path.insert(0, _BASE_DIR)
            import heartbeat_check as hb_mod
            hb_mod.record_heartbeat('shock_monitor_' + SYMBOL + '_' + BROKER_KEY)
        except Exception as e:
            log('heartbeat記録エラー: ' + str(e))

        time.sleep(LOOP_INTERVAL)

# ══════════════════════════════════════════
# Entry point
# ══════════════════════════════════════════
def main():
    global MAGIC, STRATEGY_TAG, SYMBOL, BROKER_KEY, LOT, LOG_FILE, _STATE_FILE, CLOSE_ONLY

    ap = argparse.ArgumentParser(description='USDJPY shock momentum monitor v1 (demo only)')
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

    LOG_FILE    = os.path.join(_BASE_DIR, 'shock_log_' + SYMBOL + '_' + BROKER_KEY + '.txt')
    _STATE_FILE = os.path.join(_BASE_DIR,
                               'shock_monitor_state_' + SYMBOL + '_' + BROKER_KEY + '.json')

    if is_live_broker(BROKER_KEY):
        log('LIVE refuse: shock_monitor is demo-only until the forward test passes')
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
        main_loop()
    finally:
        disconnect_mt5()


if __name__ == '__main__':
    main()
