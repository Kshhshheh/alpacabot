"""
dashboard/api.py — Flask backend for the browser dashboard

Run with: python dashboard/api.py
Opens at: http://localhost:5000

Serves:
  GET /api/state       — current bot state (portfolio, positions, drawdown)
  GET /api/trades      — trade history
  GET /api/backtest    — last backtest results
  GET /api/resets      — drawdown reset history
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from flask import Flask, jsonify, send_from_directory

app = Flask(__name__, static_folder="static")


def _read_jsonl(path: str) -> list:
    if not os.path.exists(path):
        return []
    records = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return records


def _read_json(path: str, default=None):
    if not os.path.exists(path):
        return default
    with open(path) as f:
        return json.load(f)


@app.route("/api/state")
def state():
    data = _read_json("logs/state.json", {
        "status":    "not_started",
        "portfolio": 0,
        "message":   "Bot has not started yet. Run: python bot.py"
    })
    return jsonify(data)


@app.route("/api/trades")
def trades():
    records = _read_jsonl("logs/trades.jsonl")
    return jsonify({"trades": records[-100:]})   # last 100


@app.route("/api/resets")
def resets():
    records = _read_jsonl("logs/resets.jsonl")
    return jsonify({"resets": records})


@app.route("/api/backtest")
def backtest_results():
    data = _read_json("logs/backtest_results.json", {})
    return jsonify(data)


@app.route("/")
def index():
    return send_from_directory("static", "index.html")


if __name__ == "__main__":
    import config
    port = config.DASHBOARD_PORT
    print(f"\n🖥  Dashboard running at http://localhost:{port}\n")
    app.run(port=port, debug=False)
