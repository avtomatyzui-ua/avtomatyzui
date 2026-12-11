"""Відео 04: угоди зі звітів тестера → CSV і підсумки для results.md.

У CSV потрапляють лише угоди (час, тип, напрям, обсяг, ціна, комісія, своп,
прибуток, баланс, коментар). Дані рахунку (логін, ім'я, сервер) не копіюються.

Запуск: python analyze.py <тека зі звітами grid_*.htm>
Пише data/deals_<X>.csv і data/summary.json.
"""
import csv
import html
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).parent
DATA = HERE / "data"
RUNS = ["A", "B", "C", "A_ticks"]


def cells(row: str) -> list[str]:
    raw = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)
    return [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in raw]


def num(s: str) -> float:
    s = s.replace("\xa0", "").replace(" ", "")
    return float(s) if s else 0.0


def deals(src: Path) -> list[dict]:
    text = src.read_bytes().decode("utf-16")
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S):
        c = cells(row)
        # Час | Угода | Символ | Тип | Напрям | Обсяг | Ціна | Ордер | Комісія | Своп | Прибуток | Баланс | Коментар
        if len(c) == 13 and re.match(r"\d{4}\.\d\d\.\d\d", c[0]) and c[1].isdigit():
            out.append(dict(time=c[0], type=c[3], entry=c[4], volume=c[5], price=c[6],
                            commission=num(c[8]), swap=num(c[9]), profit=num(c[10]),
                            balance=num(c[11]), comment=c[12]))
    return out


def baskets(tag: str) -> list[dict]:
    p = DATA / f"grid_baskets_{tag}.csv"
    if not p.exists():
        return []
    with p.open(encoding="ascii") as f:
        return list(csv.DictReader(f, delimiter=";"))


def main(reports: str) -> None:
    summary = {}
    for tag in RUNS:
        d = deals(Path(reports) / f"grid_{tag}.htm")
        with (DATA / f"deals_{tag}.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(d[0].keys()), delimiter=";")
            w.writeheader()
            w.writerows(d)
        swap = sum(x["swap"] for x in d)
        comm = sum(x["commission"] for x in d)
        prof = sum(x["profit"] for x in d if x["type"] != "balance")
        net = prof + swap + comm
        so = [x for x in d if x["comment"].startswith("so ")]
        s = dict(deals=len(d), final_balance=round(d[-1]["balance"], 2),
                 net=round(net, 2), swap=round(swap, 2), commission=round(comm, 2),
                 net_without_swap=round(net - swap, 2),
                 peak_balance=round(max(x["balance"] for x in d), 2),
                 stopout_deals=len(so), stopout_time=so[0]["time"] if so else None)
        b = baskets(tag)
        if b:
            closed = [x for x in b if x["reason"] == "TP"]
            s["baskets"] = len(b)
            s["baskets_plus"] = sum(1 for x in b if float(x["net"]) > 0)
            s["tp_baskets_with_loss"] = [x["id"] for x in closed if float(x["net"]) <= 0]
            s["max_orders"] = max(int(x["orders"]) for x in b)
            worst = min(b, key=lambda x: float(x["worst_float_usd"]))
            s["worst_basket"] = worst
            s["longest_tp_basket_days"] = None
            if closed:
                from datetime import datetime
                fmt = "%Y.%m.%d %H:%M"
                dur = [((datetime.strptime(x["close_time"], fmt) - datetime.strptime(x["open_time"], fmt)).total_seconds() / 86400, x["id"]) for x in closed]
                s["longest_tp_basket_days"] = [round(max(dur)[0], 1), max(dur)[1]]
            s["over_1000_pips"] = [x["id"] for x in b if float(x["max_dist_pips"]) > 1000]
        summary[tag] = s
        print(tag, json.dumps(s, ensure_ascii=False))
    (DATA / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])
