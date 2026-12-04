"""Аналіз прогонів тестера для відео 03: цифри для сценарію + графіки 1920×1080.

Вхід:  data/deals_<run>.csv, data/summary_<run>.json, data/equity_<run>.csv
Вихід: data/stats.json, charts/*.png
"""
import csv
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt

HERE = Path(__file__).parent
DATA, CHARTS = HERE / "data", HERE / "charts"
CHARTS.mkdir(exist_ok=True)

BG, FG, GRID = "#0f1117", "#e6e6e6", "#2a2d36"
BLUE, RED, GRAY, YELLOW, GREEN = "#4fc3f7", "#ff5252", "#9e9e9e", "#ffd54f", "#69f0ae"
RUNS = {
    "A_H1": ("Правило А (RSI 30/70), H1", BLUE),
    "B_H1": ("Правило Б (+ стоп і тейк 2×ATR), H1", YELLOW),
    "HOLD": ("Купив і тримав", GRAY),
    "A_H4": ("Правило А, H4", BLUE),
    "B_H4": ("Правило Б, H4", YELLOW),
}
DEPOSIT = 1000.0


def load_deals(run: str) -> list[dict]:
    with open(DATA / f"deals_{run}.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["dt"] = datetime.strptime(r["time"], "%Y.%m.%d %H:%M:%S")
        for k in ("volume", "price", "commission", "swap", "profit", "balance"):
            r[k] = float(r[k])
    return rows


def load_equity(run: str) -> list[dict]:
    with open(DATA / f"equity_{run}.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["dt"] = datetime.strptime(r["time"], "%Y.%m.%d %H:%M")
        for k in ("close", "balance", "equity"):
            r[k] = float(r[k])
        r["position"] = int(r["position"])
    return rows


def trades(rows: list[dict]) -> list[dict]:
    """Закриті угоди: прибуток + своп + комісії входу й виходу."""
    out, opened = [], None
    for r in rows:
        if r["entry"] == "in":
            opened = r
        elif r["entry"] in ("out", "in/out") and opened is not None:
            out.append({
                "open": opened["dt"], "close": r["dt"],
                "dir": "buy" if opened["type"] == "buy" else "sell",
                "price_in": opened["price"], "price_out": r["price"],
                "profit": r["profit"], "swap": r["swap"],
                "commission": r["commission"] + opened["commission"],
                "net": r["profit"] + r["swap"] + r["commission"] + opened["commission"],
                "reason": (r["comment"].split(" ")[0] or "signal").lower(),
            })
            opened = None
    return out


def max_dd(eq: list[dict]) -> tuple[float, float, datetime, datetime]:
    """Максимальна просадка еквіті за барами: $ і % від піку."""
    peak, peak_t, best = -1e18, None, (0.0, 0.0, None, None)
    for r in eq:
        if r["equity"] > peak:
            peak, peak_t = r["equity"], r["dt"]
        dd = peak - r["equity"]
        if dd > best[0]:
            best = (dd, 100 * dd / peak, peak_t, r["dt"])
    return best


def streak(tr: list[dict]) -> tuple[int, float]:
    best, cur, money, cur_money = 0, 0, 0.0, 0.0
    for t in tr:
        if t["net"] < 0:
            cur, cur_money = cur + 1, cur_money + t["net"]
            if cur > best:
                best, money = cur, cur_money
        else:
            cur, cur_money = 0, 0.0
    return best, round(money, 2)


def stats(run: str) -> dict:
    deals, eq = load_deals(run), load_equity(run)
    summary = json.loads((DATA / f"summary_{run}.json").read_text(encoding="utf-8"))
    tr = trades(deals)
    wins = [t for t in tr if t["net"] > 0]
    gp = sum(t["net"] for t in tr if t["net"] > 0)
    gl = -sum(t["net"] for t in tr if t["net"] < 0)
    swap = sum(r["swap"] for r in deals)
    comm = sum(r["commission"] for r in deals)
    net = deals[-1]["balance"] - DEPOSIT
    dd, ddp, dd_from, dd_to = max_dd(eq)
    s_n, s_money = streak(tr)
    per_year = defaultdict(float)
    for t in tr:
        per_year[t["close"].year] += t["net"]
    reasons = defaultdict(int)
    for t in tr:
        reasons[t["reason"]] += 1
    in_market = sum(1 for r in eq if r["position"] != 0) / len(eq)
    # Тестер не рахував маржу для GOLD (порожній «Уровень маржи»), тож стоп-аут не спрацьовував.
    # Дата, коли еквіті вперше впало до нуля = коли реальний депозит закінчився б.
    zero = next((r for r in eq if r["equity"] <= 0), None)
    zero_info = None
    if zero:
        before = [t for t in tr if t["close"] <= zero["dt"]]
        zero_info = {"date": zero["dt"].strftime("%Y-%m-%d %H:%M"), "trades_before": len(before),
                     "months_from_start": round((zero["dt"] - eq[0]["dt"]).days / 30.44, 1)}
    return {
        "label": RUNS[run][0],
        "tester": summary,
        "trades": len(tr),
        "buys": sum(t["dir"] == "buy" for t in tr),
        "sells": sum(t["dir"] == "sell" for t in tr),
        "win_rate": round(100 * len(wins) / len(tr), 1) if tr else 0,
        "win_rate_buy": round(100 * sum(t["net"] > 0 for t in tr if t["dir"] == "buy") / max(1, sum(t["dir"] == "buy" for t in tr)), 1),
        "win_rate_sell": round(100 * sum(t["net"] > 0 for t in tr if t["dir"] == "sell") / max(1, sum(t["dir"] == "sell" for t in tr)), 1),
        "net_buy": round(sum(t["net"] for t in tr if t["dir"] == "buy"), 2),
        "net_sell": round(sum(t["net"] for t in tr if t["dir"] == "sell"), 2),
        "profit_factor_calc": round(gp / gl, 2) if gl else None,
        "net_profit": round(net, 2),
        "final_balance": round(deals[-1]["balance"], 2),
        "swap_total": round(swap, 2),
        "commission_total": round(comm, 2),
        "net_without_swap": round(net - swap, 2),
        "max_dd_bar_usd": round(dd, 2),
        "max_dd_bar_pct": round(ddp, 1),
        "max_dd_from": dd_from.strftime("%Y-%m-%d") if dd_from else None,
        "max_dd_to": dd_to.strftime("%Y-%m-%d") if dd_to else None,
        "min_equity": round(min(r["equity"] for r in eq), 2),
        "max_equity": round(max(r["equity"] for r in eq), 2),
        "longest_loss_streak": s_n,
        "longest_loss_streak_usd": s_money,
        "best_trade": round(max((t["net"] for t in tr), default=0), 2),
        "worst_trade": round(min((t["net"] for t in tr), default=0), 2),
        "avg_win": round(gp / len(wins), 2) if wins else 0,
        "avg_loss": round(-gl / (len(tr) - len(wins)), 2) if len(tr) > len(wins) else 0,
        "exit_reasons": dict(reasons),
        "per_year": {y: round(v, 2) for y, v in sorted(per_year.items())},
        "time_in_market_pct": round(100 * in_market, 1),
        "deposit_wiped": zero_info,
        "first_trade": tr[0]["open"].strftime("%Y-%m-%d %H:%M") if tr else None,
        "price_start": eq[0]["close"], "price_end": eq[-1]["close"],
    }


def style(ax, title: str) -> None:
    ax.set_facecolor(BG)
    ax.set_title(title, color=FG, fontsize=26, pad=20, loc="left")
    ax.tick_params(colors=FG, labelsize=16)
    for s in ax.spines.values():
        s.set_color(GRID)
    ax.grid(color=GRID, linewidth=1)
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))


def fig():
    f, ax = plt.subplots(figsize=(19.2, 10.8), dpi=100)
    f.patch.set_facecolor(BG)
    return f, ax


def save(f, name: str) -> None:
    f.tight_layout(pad=2.0)
    f.savefig(CHARTS / name, facecolor=BG)
    plt.close(f)


def chart_price(eq):
    f, ax = fig()
    ax.plot([r["dt"] for r in eq], [r["close"] for r in eq], color=YELLOW, linewidth=1.6)
    style(ax, "Золото (GOLD), закриття годинних свічок, 2021–2025")
    ax.set_ylabel("$ за унцію", color=FG, fontsize=18)
    save(f, "price_gold.png")


def chart_equity(runs: list[str], name: str, title: str):
    f, ax = fig()
    for run in runs:
        eq = load_equity(run)
        label, color = RUNS[run]
        ax.plot([r["dt"] for r in eq], [r["equity"] for r in eq], color=color, linewidth=2, label=label)
    ax.axhline(DEPOSIT, color=FG, linestyle="--", linewidth=1, alpha=0.6)
    style(ax, title)
    ax.set_ylabel("Еквіті, $", color=FG, fontsize=18)
    ax.legend(facecolor=BG, edgecolor=GRID, labelcolor=FG, fontsize=18, loc="upper left")
    save(f, name)


def chart_drawdown(run: str):
    eq = load_equity(run)
    peak, dd = -1e18, []
    for r in eq:
        peak = max(peak, r["equity"])
        dd.append(r["equity"] - peak)
    f, ax = fig()
    ax.fill_between([r["dt"] for r in eq], dd, 0, color=RED, alpha=0.6)
    style(ax, f"Просадка еквіті від піку — {RUNS[run][0]}")
    ax.set_ylabel("$", color=FG, fontsize=18)
    save(f, f"drawdown_{run}.png")


def main():
    runs = [r for r in RUNS if (DATA / f"deals_{r}.csv").exists()]
    result = {r: stats(r) for r in runs}
    (DATA / "stats.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    chart_price(load_equity("HOLD"))
    chart_equity(["A_H1", "B_H1", "HOLD"], "equity_H1.png", "Еквіті: RSI-правила проти «купив і тримав», H1, 0.01 лота")
    chart_equity(["A_H4", "B_H4", "HOLD"], "equity_H4.png", "Еквіті: ті самі правила на H4")
    chart_equity(["A_H1", "B_H1"], "equity_rules_H1.png", "Еквіті правил А і Б, H1")
    for r in runs:
        chart_drawdown(r)
    for r, s in result.items():
        print(f"{r:5} net {s['net_profit']:>9} | PF {s['tester'].get('profit_factor')} | trades {s['trades']} "
              f"| win {s['win_rate']}% | DD {s['tester'].get('equity_dd_max')} | swap {s['swap_total']} "
              f"| comm {s['commission_total']} | no-swap {s['net_without_swap']} | in mkt {s['time_in_market_pct']}% | wiped {s['deposit_wiped']}")


if __name__ == "__main__":
    main()


def rsi_wilder(closes: list[float], n: int = 14) -> list[float]:
    """RSI Вайлдера з цін закриття (для ілюстрації на графіку епізоду)."""
    out = [float("nan")] * len(closes)
    gains = losses = 0.0
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        g, l = max(ch, 0.0), max(-ch, 0.0)
        if i <= n:
            gains += g; losses += l
            if i == n:
                gains, losses = gains / n, losses / n
        else:
            gains = (gains * (n - 1) + g) / n
            losses = (losses * (n - 1) + l) / n
        if i >= n:
            out[i] = 100.0 if losses == 0 else 100 - 100 / (1 + gains / losses)
    return out


def chart_episode(run: str, t_open: str, name: str, title: str, pad_days: int = 10):
    from datetime import timedelta
    tr = [t for t in trades(load_deals(run)) if t["open"].strftime("%Y-%m-%d %H:%M") == t_open][0]
    raw = load_equity(run)
    # у CSV рядок бару N містить закриття бару N-1: прив'язуємо ціну до часу її бару
    eq = [{"dt": raw[i - 1]["dt"], "close": raw[i]["close"]} for i in range(1, len(raw))]
    rsi = rsi_wilder([r["close"] for r in eq])
    # розрив лінії на вихідних і святах (проміжок > 6 год), щоб не малювати пласких відрізків
    for i in range(1, len(eq)):
        if (eq[i]["dt"] - eq[i - 1]["dt"]).total_seconds() > 6 * 3600:
            eq[i]["gap"] = True
    lo, hi = tr["open"] - timedelta(days=pad_days), tr["close"] + timedelta(days=pad_days)
    idx = [i for i, r in enumerate(eq) if lo <= r["dt"] <= hi]
    f, (ax, ax2) = plt.subplots(2, 1, figsize=(19.2, 10.8), dpi=100, sharex=True,
                                gridspec_kw={"height_ratios": [3, 1]})
    f.patch.set_facecolor(BG)
    def broken(vals):
        xs, ys = [], []
        for i in idx:
            if eq[i].get("gap"):
                xs.append(eq[i]["dt"]); ys.append(float("nan"))
            xs.append(eq[i]["dt"]); ys.append(vals[i])
        return xs, ys
    ax.plot(*broken([r["close"] for r in eq]), color=YELLOW, linewidth=1.8)
    col = GREEN if tr["dir"] == "buy" else RED
    word = "Купівля" if tr["dir"] == "buy" else "Продаж"
    ax.scatter([tr["open"]], [tr["price_in"]], s=260, color=col, zorder=5, marker="^" if tr["dir"] == "buy" else "v")
    ax.scatter([tr["close"]], [tr["price_out"]], s=260, color=FG, zorder=5, marker="X")
    ax.annotate(f"{word} {tr['price_in']:.0f}", (tr["open"], tr["price_in"]), color=col, fontsize=20,
                xytext=(15, -40 if tr["dir"] == "sell" else 25), textcoords="offset points")
    ax.annotate(f"Вихід {tr['price_out']:.0f}: {tr['net']:+.0f} $", (tr["close"], tr["price_out"]), color=FG,
                fontsize=20, xytext=(-330, 15), textcoords="offset points")
    style(ax, title)
    ax.set_ylabel("$ за унцію", color=FG, fontsize=18)
    ax2.plot(*broken(rsi), color=BLUE, linewidth=1.5)
    for lvl in (30, 70):
        ax2.axhline(lvl, color=GRAY, linestyle="--", linewidth=1)
    ax2.set_ylim(0, 100)
    style(ax2, "")
    ax2.set_ylabel("RSI(14)", color=FG, fontsize=18)
    for a_ in (ax, ax2):
        a_.xaxis.set_major_locator(mdates.WeekdayLocator(byweekday=0, interval=1 if pad_days < 20 else 2))
        a_.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    save(f, name)


if __name__ == "__main__" and True:
    chart_episode("A_H1", "2025-08-20 19:00", "episode_sell_2025.png",
                  "Правило А, H1: продаж на «перекупленості» 20.08.2025")
    chart_episode("A_H1", "2022-08-17 02:00", "episode_buy_2022.png",
                  "Правило А, H1: купівля на «перепроданості» 17.08.2022")
