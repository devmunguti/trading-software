from app.config import Settings
from app.engine.levels import LevelBook
from app.engine.setup import detect_confirmation
from app.engine.storyline import detect_events
from app.engine.structure import Break, find_structure_breaks
from app.engine.types import Bar

H = 3600


def bars_from(closes, t0=0, step=H, start=None, wick=0.0):
    out, prev = [], closes[0] if start is None else start
    for k, c in enumerate(closes):
        o = prev
        out.append(Bar(t0 + k * step, o, max(o, c) + wick, min(o, c) - wick, c))
        prev = c
    return out


def test_resistance_support_and_flip():
    # up, up, down -> resistance at close of 2nd bullish; later closes above it -> flips to support
    b = bars_from([10, 11, 12, 11, 10, 13, 14], start=9)
    book = LevelBook("H1", sig_window=1)
    book.run(b)
    res = [lv for lv in book.levels if lv.source == "av" and lv.kind == "resistance" and lv.price == 12]
    assert res and res[0].role == "support" and res[0].flips == 1


def test_open_close_level():
    b = bars_from([10, 11, 12], start=9)          # two bullish candles
    book = LevelBook("H1", include_oc=True)
    book.run(b)
    oc = [lv for lv in book.levels if lv.source == "oc"]
    assert oc and oc[0].price == 10 and oc[0].kind == "support"


def test_bearish_structure_break():
    closes = [10, 12, 11, 13, 12, 14, 13, 15, 14, 13, 11, 9]
    br = find_structure_breaks(bars_from(closes), n=1)
    assert [(x.direction, x.idx) for x in br] == [("bearish", 10)]


def test_no_break_without_trend_context():
    closes = [10, 11, 10.5, 11.5, 11, 12.5, 12, 13]   # uptrend continuation is not a QM
    assert find_structure_breaks(bars_from(closes), n=1) == []


def test_storyline_needs_both_rejection_and_break():
    wk = 7 * 86400
    # weekly resistance 105 (idx 4 closes 105, idx 5 closes 104); idx 8 wicks above 105, closes 104
    closes = [100, 101, 102, 103, 105, 104, 103, 102, 104]
    bars = bars_from(closes, step=wk, start=99)
    bars[8] = Bar(bars[8].t, 102, 106, 102, 104)
    t8 = bars[8].t
    no_break = detect_events("W1", bars, [], sig_window=2)
    assert no_break == []
    brk = [Break(t8 + 2 * 86400, 0, "bearish", 100.0)]
    ev = detect_events("W1", bars, brk, sig_window=2)
    assert len(ev) == 1 and ev[0].direction == "bearish" and ev[0].strength == "same"
    wrong_dir = [Break(t8 + 2 * 86400, 0, "bullish", 100.0)]
    assert detect_events("W1", bars, wrong_dir, sig_window=2) == []
    nxt = [Break(t8 + wk + 3600, 0, "bearish", 100.0)]
    assert detect_events("W1", bars, nxt, sig_window=2)[0].strength == "next"


def _setup_data():
    t0 = 86400 * 100
    h4_closes = [100, 101, 102, 103, 105, 104, 103, 104.8, 104.2]
    h4 = bars_from(h4_closes, t0=t0, step=4 * H, start=99)
    h4[8] = Bar(h4[8].t, 104.8, 105.5, 104.0, 104.2)          # taps 105, closes below: rejection
    t8 = h4[8].t
    pre = [10, 12, 11, 13, 12, 14, 13, 15]                    # rising zigzag, 8 hours before t8
    tail = [14, 13, 11, 9]                                    # 4 H1 bars inside the signal candle
    closes = [100 + 0.5 * c for c in pre + tail]
    h1 = bars_from(closes, t0=t8 - 8 * H, step=H, start=105)
    d1 = bars_from([100, 101, 102], t0=t0 - 2 * 86400, step=86400, start=99, wick=0.5)
    return h4, h1, d1


def test_confirmation_setup_sell():
    cfg = Settings(_env_file=None)
    h4, h1, d1 = _setup_data()
    setup, checks = detect_confirmation(h4=h4, h1=h1, d1=d1, daily_dir="bearish", weekly_dir="bearish",
                                        pip=0.1, utc_offset=0, cfg=cfg)
    assert setup is not None, checks
    assert setup["side"] == "sell"
    # the H4 level is 104.8; entry is refined to an H1 resistance within 30 pips (3.0) above it
    assert setup["base_level"] == 104.8 and setup["entry_source"] == "refined H1 level"
    assert 104.8 < setup["entry"] <= 107.8
    assert abs(setup["sl"] - (setup["entry"] + 2.0)) < 1e-6      # 20 pips x 0.1
    assert abs(setup["tp"] - (setup["entry"] - 10.0)) < 1e-6     # 100 pips
    assert setup["rr"] == 5.0
    assert setup["expiry_t"] == h4[8].t + 8 * H
    assert "weekly aligned" in setup["tags"]


def test_setup_blocked_when_direction_disagrees_or_asia():
    cfg = Settings(_env_file=None)
    h4, h1, d1 = _setup_data()
    s, why = detect_confirmation(h4=h4, h1=h1, d1=d1, daily_dir="bullish", weekly_dir=None, pip=0.1, utc_offset=0, cfg=cfg)
    assert s is None
    # shift the signal candle into the first 4 hours of its day -> Asian session, skipped
    d1b = [Bar(b.t + 8 * H, b.o, b.h, b.l, b.c) for b in d1]   # day now opens exactly at the signal candle
    s, why = detect_confirmation(h4=h4, h1=h1, d1=d1b, daily_dir="bearish", weekly_dir=None, pip=0.1, utc_offset=0, cfg=cfg)
    assert s is None and "Asian" in why[0]
