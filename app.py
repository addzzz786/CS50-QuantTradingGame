from __future__ import annotations
import math, random
from datetime import datetime, timedelta, timezone
from typing import Dict, List
import pandas as pd
from flask import Flask, jsonify, render_template, request

from models import init_db, SessionLocal, Order, Position
from config import TICKERS, START_ISO, END_ISO, FREQ_MIN, SEED, DEFAULT_DRIFT, DEFAULT_VOL, STARTING_CASH

app = Flask(__name__)

PRICE_HISTORY: Dict[str, pd.Series] = {}
TIMESTAMPS: List[pd.Timestamp] = []
MONTH_EDGES: List[pd.Timestamp] = []
LAST_PRICE_VISIBLE: Dict[str, float] = {}

GAME = { "cash": STARTING_CASH, "visible_month_index": 0, "total_months": 0 }

# helpers
def annual_to_step(mu_annual: float, vol_annual: float, step_minutes: int):
    minutes_per_year = 365 * 24 * 60
    dt = step_minutes / minutes_per_year
    mu_step = mu_annual * dt
    vol_step = vol_annual * (dt ** 0.5)
    return mu_step, vol_step

def start_price_for(symbol: str) -> float:
    return {
        "BTC-USD": 65000.0, "XAUUSD": 2400.0, "XAGUSD": 28.0,
        "NVDA": 120.0, "AAPL": 190.0, "TSLA": 200.0
    }.get(symbol, 100.0)

def drift_vol_for(symbol: str):
    if symbol == "BTC-USD": return 0.25, 0.85
    if symbol in ("XAUUSD","XAGUSD"): return 0.05, 0.20
    if symbol in ("NVDA","TSLA"): return 0.15, 0.60
    if symbol == "AAPL": return 0.10, 0.35
    return DEFAULT_DRIFT, DEFAULT_VOL

def build_time_index(start_iso: str, end_iso: str, step_min: int):
    start_dt = datetime.fromisoformat(start_iso)
    end_dt = datetime.fromisoformat(end_iso)
    ts = []
    t = start_dt
    while t <= end_dt:
        ts.append(t)
        t = t + timedelta(minutes=step_min)
    return pd.to_datetime(ts)

def generate_series(symbol: str, index: List[datetime], step_min: int) -> pd.Series:
    try:
        base_seed = int(SEED) if SEED else 12345
    except Exception:
        base_seed = 12345
    rnd = random.Random((hash(symbol) ^ base_seed) & 0xFFFFFFFF)
    mu_ann, vol_ann = drift_vol_for(symbol)
    mu, vol = annual_to_step(mu_ann, vol_ann, step_min)
    price = start_price_for(symbol)
    vals = []
    for _ in range(len(index)):
        z = rnd.gauss(0.0, 1.0)
        price *= math.exp((mu - 0.5 * (vol**2)) + vol * z)
        anchor = start_price_for(symbol)
        price += 0.001 * (anchor - price)
        vals.append(max(0.01, price))
    return pd.Series(vals, index=pd.to_datetime(index), dtype=float)

def compute_month_edges(ts_index: List[pd.Timestamp]):
    df = pd.DataFrame(index=ts_index)
    df['month'] = df.index.to_period('M')
    edges = df.groupby('month').apply(lambda d: d.index.max())
    return list(edges.tolist())

def price_at_visible_end(symbol: str) -> float:
    end_ts = MONTH_EDGES[GAME["visible_month_index"]]
    s = PRICE_HISTORY[symbol]
    s_vis = s.loc[:end_ts]
    return float(s_vis.iloc[-1])

def update_last_prices_visible():
    for sym in TICKERS:
        LAST_PRICE_VISIBLE[sym] = price_at_visible_end(sym)

def equity_value_now() -> float:
    total = 0.0
    with SessionLocal() as sess:
        for p in sess.query(Position).all():
            last = LAST_PRICE_VISIBLE.get(p.symbol, 0.0)
            total += p.qty * last
    return total

def reset_game():
    global PRICE_HISTORY, TIMESTAMPS, MONTH_EDGES, LAST_PRICE_VISIBLE, GAME
    TIMESTAMPS = build_time_index(START_ISO, END_ISO, FREQ_MIN)
    PRICE_HISTORY = { sym: generate_series(sym, TIMESTAMPS, FREQ_MIN) for sym in TICKERS }
    MONTH_EDGES = compute_month_edges(TIMESTAMPS)
    GAME = { "cash": STARTING_CASH, "visible_month_index": 0, "total_months": len(MONTH_EDGES) }
    update_last_prices_visible()
    with SessionLocal() as sess:
        sess.query(Order).delete()
        sess.query(Position).delete()
        sess.commit()

# API 
@app.get("/api/history")
def api_history():
    symbol = request.args.get("symbol", TICKERS[0])
    end_ts = MONTH_EDGES[GAME["visible_month_index"]]
    s = PRICE_HISTORY[symbol].loc[:end_ts]
    points = [{ "time": int(ts.replace(tzinfo=timezone.utc).timestamp()), "value": float(v) } for ts, v in s.items()]
    return jsonify({ "symbol": symbol, "points": points, "visible_until": end_ts.isoformat(), "source": "synthetic" })

@app.get("/api/last")
def api_last():
    symbol = request.args.get("symbol", TICKERS[0])
    price = LAST_PRICE_VISIBLE.get(symbol)
    if price is None:
        return jsonify({ "error": "no data" }), 404
    return jsonify({ "symbol": symbol, "last": price })

@app.post("/api/order")
def api_order():
    data = request.get_json(force=True)
    symbol = data.get("symbol")
    side = str(data.get("side", "")).upper()
    qty = float(data.get("qty", 0))
    if symbol not in TICKERS:
        return jsonify({ "error": "unsupported symbol" }), 400
    if side not in ("BUY","SELL"):
        return jsonify({ "error": "side must be BUY or SELL" }), 400
    if qty <= 0:
        return jsonify({ "error": "quantity must be positive" }), 400

    exec_ts = MONTH_EDGES[GAME["visible_month_index"]]
    price = LAST_PRICE_VISIBLE.get(symbol)
    if price is None:
        return jsonify({ "error": "no price available" }), 400

    with SessionLocal() as sess:
        pos = sess.query(Position).filter_by(symbol=symbol).first()
        if side == "BUY":
            cost = price * qty
            if cost > GAME["cash"] + 1e-9:
                return jsonify({ "error": f"insufficient cash (have £{GAME['cash']:.2f})" }), 400
            GAME["cash"] -= cost
            if not pos:
                pos = Position(symbol=symbol, qty=0.0, avg_cost=0.0)
                sess.add(pos)
            new_qty = pos.qty + qty
            pos.avg_cost = (pos.avg_cost * pos.qty + price * qty) / new_qty if new_qty > 0 else 0.0
            pos.qty = new_qty
        else:
            held = pos.qty if pos else 0.0
            if qty > held + 1e-9:
                return jsonify({ "error": f"insufficient quantity (held {held})" }), 400
            GAME["cash"] += price * qty
            if pos:
                pos.qty = max(0.0, pos.qty - qty)
                if pos.qty == 0.0:
                    pos.avg_cost = 0.0
        sess.add(Order(ts=exec_ts, symbol=symbol, side=side, qty=qty, price=price))
        sess.commit()

    return jsonify({ "status": "filled", "symbol": symbol, "side": side, "qty": qty, "price": price, "cash": GAME["cash"], "ts": exec_ts.isoformat() })

@app.get("/api/orders")
def api_orders():
    rows = []
    with SessionLocal() as sess:
        for o in sess.query(Order).order_by(Order.ts.asc()).all():
            rows.append({
                "symbol": o.symbol, "side": o.side, "qty": o.qty, "price": o.price,
                "ts": o.ts.isoformat(), "time_unix": int(o.ts.replace(tzinfo=timezone.utc).timestamp())
            })
    return jsonify(rows)

@app.get("/api/portfolio")
def api_portfolio():
    rows = []
    with SessionLocal() as sess:
        for p in sess.query(Position).all():
            last = LAST_PRICE_VISIBLE.get(p.symbol, 0.0)
            mv = p.qty * last
            pnl = (last - p.avg_cost) * p.qty
            rows.append({ "symbol": p.symbol, "qty": p.qty, "avg_cost": p.avg_cost, "last": last, "market_value": mv, "unrealized_pnl": pnl })
    equity = equity_value_now()
    total = equity + GAME["cash"]
    return jsonify({ "cash": GAME["cash"], "equity": equity, "total": total, "positions": rows })

@app.get("/api/game")
def api_game():
    equity = equity_value_now()
    total = equity + GAME["cash"]
    return jsonify({
        "month_index": GAME["visible_month_index"],
        "month_count": GAME["total_months"],
        "visible_until": MONTH_EDGES[GAME["visible_month_index"]].isoformat(),
        "cash": GAME["cash"],
        "equity": equity,
        "total": total
    })

@app.post("/api/play")
def api_play():
    if GAME["visible_month_index"] < GAME["total_months"] - 1:
        GAME["visible_month_index"] += 1
        update_last_prices_visible()
    return api_game()

@app.post("/api/reset")
def api_reset():
    reset_game()
    return api_game()

@app.route("/")
def index():
    return render_template("index.html", tickers=TICKERS)

if __name__ == "__main__":
    init_db()
    reset_game()
    app.run(host="127.0.0.1", port=5000)
