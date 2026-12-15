"""Генератор синтетичних вивантажень продажів для відео 05 «Звіт з Excel».

Створює data/sales_<філія>_2026-W<NN>.xlsx з навмисним «брудом»
і data/_truth_W<NN>.json — еталон, порахований з ЧИСТИХ рядків до бруду.
Усі дані вигадані. Запуск:  python make_data.py
"""
import argparse
import json
import random
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from openpyxl import Workbook

YEAR = 2026
WEEKS = (49, 50, 51)
DATA = Path("data")
COLUMNS = ["Дата", "Чек", "Товар", "Категорія", "Кількість", "Ціна", "Знижка, %", "Касир"]

BRANCHES = {  # код у назві файлу -> назва філії
    "kyiv": "Київ-Центр",
    "lviv": "Львів",
    "odesa": "Одеса",
    "kharkiv": "Харків",
}
RENAMES = {  # «формат вивантаження» окремих філій
    "lviv": {"Кількість": "К-сть"},
    "odesa": {"Ціна": "Ціна, грн"},
}

CATALOG = [  # (товар, категорія, ціна в копійках) — вигадані позиції
    ("Кава мелена 250 г", "Кава й чай", 18950),
    ("Кава в зернах 1 кг", "Кава й чай", 64900),
    ("Чай чорний 100 г", "Кава й чай", 8475),
    ("Чай зелений 100 г", "Кава й чай", 9230),
    ("Круасан масляний", "Випічка", 4250),
    ("Багет пшеничний", "Випічка", 3190),
    ("Хліб житній", "Випічка", 4780),
    ("Тістечко ягідне", "Випічка", 7650),
    ("Молоко 2,5% 1 л", "Молочне", 4390),
    ("Сир твердий 200 г", "Молочне", 12880),
    ("Йогурт натуральний", "Молочне", 3560),
    ("Масло вершкове 200 г", "Молочне", 10920),
    ("Сік яблучний 1 л", "Напої", 6150),
    ("Вода мінеральна 1,5 л", "Напої", 2690),
    ("Лимонад домашній", "Напої", 5480),
    ("Мед гречаний 400 г", "Бакалія", 21500),
    ("Шоколад чорний 100 г", "Бакалія", 7925),
    ("Печиво вівсяне", "Бакалія", 5640),
    ("Горіхи волоські 200 г", "Бакалія", 15870),
    ("Варення вишневе", "Бакалія", 13300),
]
PRODUCT = {name: (cat, price) for name, cat, price in CATALOG}


def line_kop(qty: int, price_kop: int, disc: int) -> int:
    """Виручка рядка в копійках, як рядок касового чека (округлення до копійки)."""
    value = Decimal(qty * price_kop) * (Decimal(100 - disc) / Decimal(100))
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def clean_rows(week: int, rng: random.Random) -> dict:
    """Чисті рядки по філіях. Товари в межах чека не повторюються."""
    monday = date.fromisocalendar(YEAR, week, 1)
    rows = {}
    for code in BRANCHES:
        out, check_no = [], rng.randint(1000, 4000)
        cashiers = [f"K-{i:02d}" for i in range(1, rng.randint(3, 5) + 1)]
        for d in range(7):
            day = monday + timedelta(days=d)
            for _ in range(rng.randint(40, 80)):
                check_no += 1
                cashier = rng.choice(cashiers)
                for name in rng.sample(list(PRODUCT), rng.randint(1, 5)):
                    out.append({
                        "Дата": day,
                        "Чек": f"{check_no:06d}",
                        "Товар": name,
                        "Категорія": PRODUCT[name][0],
                        "Кількість": rng.choices([1, 2, 3], [70, 22, 8])[0],
                        "Ціна": PRODUCT[name][1],  # копійки
                        "Знижка, %": rng.choices([0, 5, 10], [75, 15, 10])[0],
                        "Касир": cashier,
                    })
        rows[code] = out
    return rows


def truth(rows: dict, week: int, injected: dict) -> dict:
    total = gross = 0
    by_branch, by_day, by_cat, by_prod = (defaultdict(int) for _ in range(4))
    checks = set()
    for code, items in rows.items():
        for r in items:
            kop = line_kop(r["Кількість"], r["Ціна"], r["Знижка, %"])
            total += kop
            gross += r["Кількість"] * r["Ціна"]
            by_branch[BRANCHES[code]] += kop
            by_day[r["Дата"].isoformat()] += kop
            by_cat[r["Категорія"]] += kop
            by_prod[r["Товар"]] += kop
            checks.add((code, r["Чек"]))
    avg = int((Decimal(total) / len(checks)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    top5 = sorted(by_prod.items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return {
        "week": f"{YEAR}-W{week:02d}",
        "note": "усі суми — у копійках; пораховано з чистих рядків до внесення бруду",
        "clean_rows": sum(len(v) for v in rows.values()),
        "revenue_kop": total,
        "gross_kop": gross,
        "discount_kop": gross - total,
        "discount_share": round((gross - total) / gross, 6),
        "checks": len(checks),
        "avg_check_kop": avg,
        "by_branch_kop": dict(sorted(by_branch.items())),
        "by_day_kop": dict(sorted(by_day.items())),
        "by_category_kop": dict(sorted(by_cat.items())),
        "top5_kop": [[name, kop] for name, kop in top5],
        "injected": injected,
    }


def add_dirt(rows: dict, rng: random.Random):
    """Повертає рядки для запису (з брудом) і лічильники внесеного бруду.

    Кожен вид бруду — на окремих (непересічних) чистих рядках:
    пробіли й числа текстом змінюють лише вигляд значення; дублі — копії
    чистих рядків; порожні ціни — ДОДАТКОВІ рядки, яких немає в еталоні.
    """
    out, injected = {}, defaultdict(lambda: defaultdict(int))
    for code, items in rows.items():
        recs = [dict(r) for r in items]
        idx = list(range(len(recs)))
        rng.shuffle(idx)
        spaces, idx = idx[:rng.randint(3, 6)], idx[6:]
        texts, idx = (idx[:rng.randint(4, 8)], idx[8:]) if code == "kharkiv" else ([], idx)
        dups = idx[:rng.randint(2, 5)]
        for i in spaces:
            name = recs[i]["Товар"]
            recs[i]["Товар"] = rng.choice([f"  {name}", f"{name} ", name.replace(" ", "  ", 1)])
            injected[BRANCHES[code]]["spaces"] += 1
        for i in texts:
            recs[i]["Ціна"] = f"{recs[i]['Ціна'] / 100:.2f}".replace(".", ",")
            injected[BRANCHES[code]]["text_numbers"] += 1
        extra = [dict(recs[i]) for i in dups]
        injected[BRANCHES[code]]["duplicates"] = len(extra)
        # порожня ціна: додатковий рядок у наявному чеку, товар якого в чеку ще немає
        by_check = defaultdict(set)
        for r in recs:
            by_check[r["Чек"]].add(r["Товар"].strip())
        for check in rng.sample(sorted(by_check), rng.randint(2, 4)):
            base = next(r for r in recs if r["Чек"] == check)
            name = rng.choice([p for p in PRODUCT if p not in by_check[check]])
            extra.append({**base, "Товар": name, "Категорія": PRODUCT[name][0],
                          "Кількість": 1, "Ціна": None, "Знижка, %": 0})
            injected[BRANCHES[code]]["empty_price"] += 1
        for r in extra:  # дублі й порожні ціни — у випадкових місцях файлу
            recs.insert(rng.randint(0, len(recs)), r)
        out[code] = recs
    return out, {k: dict(v) for k, v in sorted(injected.items())}


def write_xlsx(path: Path, recs: list, columns: list, renames: dict):
    wb = Workbook()
    ws = wb.active
    ws.title = "Продажі"
    ws.append([renames.get(c, c) for c in columns])
    for r in recs:
        row = []
        for c in columns:
            v = r[c]
            if c == "Ціна" and isinstance(v, int):
                v = v / 100  # гривні з копійками
            row.append(v)
        ws.append(row)
    date_col = columns.index("Дата") + 1  # формат дати — саме колонці «Дата», де б вона не стояла
    for (cell,) in ws.iter_rows(min_row=2, min_col=date_col, max_col=date_col):
        cell.number_format = "DD.MM.YYYY"
    props = wb.properties
    props.creator = props.lastModifiedBy = "Автоматизуй"
    props.created = props.modified = datetime(2026, 12, 14, 12, 0, 0)
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description="Синтетичні вивантаження продажів")
    ap.add_argument("--weeks", type=int, nargs="+", default=list(WEEKS))
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    for week in args.weeks:
        rng = random.Random(f"avtomatyzui-05-{YEAR}-W{week:02d}")
        rows = clean_rows(week, rng)
        dirty, injected = add_dirt(rows, rng)
        columns = COLUMNS[:]
        if week == 51:  # контрольний тиждень: інший порядок колонок
            rng.shuffle(columns)
        for code, recs in dirty.items():
            path = DATA / f"sales_{code}_{YEAR}-W{week:02d}.xlsx"
            write_xlsx(path, recs, columns, RENAMES.get(code, {}))
        t = truth(rows, week, injected)
        (DATA / f"_truth_W{week:02d}.json").write_text(
            json.dumps(t, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"W{week:02d}: 4 файли, чистих рядків {t['clean_rows']}, "
              f"чеків {t['checks']}, виручка {t['revenue_kop'] / 100:,.2f} грн")


if __name__ == "__main__":
    main()
