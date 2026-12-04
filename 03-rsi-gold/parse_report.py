"""Витягує угоди й підсумкові метрики зі звіту тестера MT5 (.htm, UTF-16).

У CSV потрапляють лише угоди (час, тип, напрям, обсяг, ціна, комісія, своп, прибуток, баланс, коментар).
У JSON — лише метрики з білого списку. Дані рахунку (логін, ім'я, сервер, компанія) не копіюються.

Запуск: python parse_report.py <report.htm> <deals.csv> <summary.json>
"""
import csv
import html
import json
import re
import sys

# Мітки звіту (російськомовний інтерфейс тестера) → ключ у JSON
WHITELIST = {
    "Качество истории:": "history_quality",
    "Бары:": "bars",
    "Тики:": "ticks",
    "Начальный депозит:": "deposit",
    "Плечо:": "leverage",
    "Чистая прибыль:": "net_profit",
    "Общая прибыль:": "gross_profit",
    "Общий убыток:": "gross_loss",
    "Прибыльность:": "profit_factor",
    "Матожидание выигрыша:": "expected_payoff",
    "Фактор восстановления:": "recovery_factor",
    "Коэффициент Шарпа:": "sharpe",
    "Уровень маржи:": "margin_level",
    "Абсолютная просадка по балансу:": "balance_dd_abs",
    "Абсолютная просадка по средствам:": "equity_dd_abs",
    "Максимальная просадка по балансу:": "balance_dd_max",
    "Максимальная просадка по средствам:": "equity_dd_max",
    "Относительная просадка по средствам:": "equity_dd_rel",
    "Всего трейдов:": "total_trades",
    "Всего сделок:": "total_deals",
    "Короткие трейды (% выигравших):": "short_trades",
    "Длинные трейды (% выигравших):": "long_trades",
    "Прибыльные трейды (% от всех):": "profit_trades",
    "Убыточные трейды (% от всех):": "loss_trades",
    "Самый большой прибыльный трейд:": "best_trade",
    "Самый большой убыточный трейд:": "worst_trade",
    "Средний прибыльный трейд:": "avg_win",
    "Средний убыточный трейд:": "avg_loss",
    "Максимальное количество непрерывных проигрышей (убыток):": "max_consec_losses",
    "Среднее время удержания позиции:": "avg_hold_time",
}


def cells(row: str) -> list[str]:
    raw = re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", row, flags=re.S)
    return [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in raw]


def num(s: str) -> float:
    s = s.replace("\xa0", "").replace(" ", "")
    return float(s) if s else 0.0


def main(src: str, dst_csv: str, dst_json: str) -> None:
    text = open(src, "rb").read().decode("utf-16")
    rows = [cells(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", text, flags=re.S)]

    summary = {}
    for r in rows:
        for i, c in enumerate(r[:-1]):
            if c in WHITELIST and WHITELIST[c] not in summary:
                summary[WHITELIST[c]] = r[i + 1]

    start = next(i for i, r in enumerate(rows) if "Баланс" in r and "Сделка" in r)
    head = rows[start]
    col = {name: head.index(name) for name in
           ("Время", "Тип", "Направление", "Объем", "Цена", "Комиссия", "Своп", "Прибыль", "Баланс", "Комментарий")}
    out = []
    for r in rows[start + 1:]:
        if len(r) < len(head) or not re.match(r"\d{4}\.\d\d\.\d\d", r[col["Время"]]):
            continue
        out.append({
            "time": r[col["Время"]], "type": r[col["Тип"]], "entry": r[col["Направление"]],
            "volume": num(r[col["Объем"]]), "price": num(r[col["Цена"]]),
            "commission": num(r[col["Комиссия"]]), "swap": num(r[col["Своп"]]),
            "profit": num(r[col["Прибыль"]]), "balance": num(r[col["Баланс"]]),
            "comment": r[col["Комментарий"]],
        })

    with open(dst_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    with open(dst_json, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    print(f"{dst_csv}: {len(out)} угод; метрик: {len(summary)}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3])
