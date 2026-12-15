"""Щотижневий звіт продажів з кількох Excel-вивантажень — одним запуском.

Бере data/sales_<філія>_<рік>-W<тиждень>.xlsx, чистить дані й створює
report_<рік>-W<тиждень>.xlsx з підсумком, графіками й журналом проблем.
Запуск:  python report.py                  (останній повний тиждень у data/)
         python report.py --week 2026-W50
"""
import argparse
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

import pandas as pd
import xlsxwriter

BRANCHES = {"kyiv": "Київ-Центр", "lviv": "Львів", "odesa": "Одеса", "kharkiv": "Харків"}
COLUMNS = ["Дата", "Чек", "Товар", "Категорія", "Кількість", "Ціна", "Знижка, %", "Касир"]
# Словник для НАШИХ вивантажень: як колонку назвали у філії -> як вона зветься у звіті
SYNONYMS = {
    "дата": "Дата", "чек": "Чек", "товар": "Товар", "категорія": "Категорія",
    "кількість": "Кількість", "к-сть": "Кількість",
    "ціна": "Ціна", "ціна, грн": "Ціна",
    "знижка, %": "Знижка, %", "касир": "Касир",
}
TEXT_COLUMNS = ["Чек", "Товар", "Категорія", "Касир"]
NUMBER_COLUMNS = ["Кількість", "Ціна", "Знижка, %"]
FILE_NAME = re.compile(r"^sales_([a-z]+)_(\d{4})-W(\d{2})\.xlsx$")
NA = "н/д"
MONEY = '#,##0.00 "₴"'
FIXED_CREATED = datetime(2026, 12, 14, 12, 0)  # фіксована дата у властивостях — для відтворюваності
A4 = 9  # код розміру паперу в Excel


class ReportError(Exception):
    """Зрозуміла помилка для людини — показуємо без traceback."""


# ---------- пошук файлів ----------

def week_monday(week: str) -> date:
    return date.fromisocalendar(int(week[:4]), int(week[-2:]), 1)


def find_files(folder: Path, week: str | None) -> tuple[str, dict]:
    weeks: dict[str, dict[str, Path]] = {}
    for path in folder.glob("*.xlsx"):
        match = FILE_NAME.match(path.name)
        if not match:
            continue  # чужі файли й замки Excel (~$...) пропускаємо
        branch, year, num = match.groups()
        if branch not in BRANCHES:
            raise ReportError(f"{path.name}: невідома філія «{branch}»")
        try:
            date.fromisocalendar(int(year), int(num), 1)
        except ValueError:
            raise ReportError(f"{path.name}: немає тижня W{num} у {year} році")
        weeks.setdefault(f"{year}-W{num}", {})[branch] = path
    if not weeks:
        raise ReportError(f"у теці «{folder}» немає файлів sales_<філія>_<рік>-W<NN>.xlsx")
    if week is None:  # типово — останній тиждень, де є всі філії
        complete = [w for w, files in weeks.items() if set(files) == set(BRANCHES)]
        week = max(complete or weeks)
    if week not in weeks:
        raise ReportError(f"немає файлів за тиждень {week}")
    return week, weeks


def previous_week(week: str) -> str:
    year, num, _ = (week_monday(week) - timedelta(days=7)).isocalendar()
    return f"{year}-W{num:02d}"


# ---------- читання й очистка одного файлу ----------

def is_empty(value) -> bool:
    return value is None or (isinstance(value, float) and pd.isna(value))


def parse_number(value) -> tuple[Decimal | None, bool]:
    """Повертає (число або None, чи було воно записане текстом). Не число -> ValueError."""
    if is_empty(value):
        return None, False
    was_text = isinstance(value, str)
    if was_text:
        value = (value.strip().replace(" ", "").replace(" ", "")
                 .replace(" ", "").replace(",", "."))
        if not value:
            return None, False
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError
    if not number.is_finite():
        raise ValueError
    return number, was_text


def to_kop(value: Decimal) -> int:
    """Гривні -> копійки з округленням, як у касовому чеку."""
    return int((value * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def read_sheet(path: Path) -> pd.DataFrame:
    try:
        return pd.read_excel(path, sheet_name="Продажі", dtype=object)
    except PermissionError:
        raise ReportError(f"{path.name}: файл відкритий в іншій програмі — закрийте його")
    except ValueError:
        raise ReportError(f"{path.name}: немає листа «Продажі»")
    except Exception:
        raise ReportError(f"{path.name}: не вдалося прочитати як Excel-файл")


def rename_columns(df: pd.DataFrame, file_name: str) -> pd.DataFrame:
    rename = {}
    for column in df.columns:
        key = re.sub(r"\s+", " ", str(column)).strip().lower()
        if key not in SYNONYMS:
            raise ReportError(f"{file_name}: невідома колонка «{column}»")
        rename[column] = SYNONYMS[key]
    if len(set(rename.values())) != len(rename):
        raise ReportError(f"{file_name}: дві колонки означають одне й те саме")
    missing = [c for c in COLUMNS if c not in rename.values()]
    if missing:
        raise ReportError(f"{file_name}: немає колонки «{', '.join(missing)}»")
    return df.rename(columns=rename)[COLUMNS]


class Journal:
    """Журнал «Проблеми»: що знайшли в якому рядку якого файлу і що зробили."""

    def __init__(self):
        self.rows = []

    def add(self, branch, file_name, row, kind, found, action):
        self.rows.append({"Філія": branch, "Файл": file_name, "Рядок": row, "Тип": kind,
                          "Що знайдено": found, "Що зроблено": action})

    def count(self, kind: str) -> int:
        return sum(r["Тип"] == kind for r in self.rows)


def clean_file(code: str, path: Path, week: str, journal: Journal) -> tuple[list[dict], int]:
    """Чистить один файл філії. Повертає (рядки для звіту, скільки рядків прочитано)."""
    branch = BRANCHES[code]
    df = rename_columns(read_sheet(path), path.name)
    monday = week_monday(week)
    seen, rows = set(), []

    for i, rec in enumerate(df.to_dict("records")):
        line = i + 2  # номер рядка в Excel (1 — заголовок)
        log = lambda kind, found, action: journal.add(branch, path.name, line, kind, found, action)

        # 1. зайві пробіли в текстах
        for col in TEXT_COLUMNS:
            raw = "" if is_empty(rec[col]) else str(rec[col])
            rec[col] = re.sub(r"\s+", " ", raw).strip()
            if rec[col] != raw:
                log("пробіли", f"зайві пробіли в «{col}»", "прибрано")

        # 2. числа, зокрема записані текстом
        try:
            for col in NUMBER_COLUMNS:
                rec[col], was_text = parse_number(rec[col])
                if was_text:
                    log("число текстом", f"число текстом у «{col}»", "перетворено на число")
        except ValueError:
            log("виключено", f"не число в «{col}»", "рядок виключено")
            continue

        # 3. повні дублі рядка (ключ — разом із філією)
        key = (branch, *(rec[c] if not isinstance(rec[c], datetime) else rec[c].date() for c in COLUMNS))
        if key in seen:
            log("дубль", "дубль рядка",
                "видалено (допущення: повтор вивантаження; два однакові рядки в чеку можуть бути й справжніми)")
            continue
        seen.add(key)

        # 4. порожня ціна — ціну не вигадуємо
        if rec["Ціна"] is None:
            log("порожня ціна", "порожня ціна", "рядок не входить у виручку")
            continue

        # 5. решта перевірок значень
        day = rec["Дата"]
        day = day.date() if isinstance(day, datetime) else day
        problem = None
        if not isinstance(day, date):
            problem = "дата не розпізнана"
        elif not monday <= day <= monday + timedelta(days=6):
            problem = f"дата {day:%d.%m.%Y} поза тижнем {week}"
        elif not rec["Чек"]:
            problem = "порожній номер чека"
        elif rec["Кількість"] is None or rec["Кількість"] <= 0 or rec["Кількість"] % 1:
            problem = "кількість не ціле додатне число"
        elif rec["Ціна"] <= 0:
            problem = "ціна не додатна"
        elif rec["Знижка, %"] is not None and not 0 <= rec["Знижка, %"] <= 100:
            problem = "знижка поза 0–100 %"
        if problem:
            log("виключено", problem, "рядок виключено")
            continue
        if rec["Знижка, %"] is None:
            log("порожня знижка", "порожня знижка", "вважаємо 0 %")
            rec["Знижка, %"] = Decimal(0)
        if to_kop(rec["Ціна"]) != rec["Ціна"] * 100:
            log("ціна округлена", "у ціні більше 2 знаків після коми", "округлено до копійок")

        qty, price = int(rec["Кількість"]), to_kop(rec["Ціна"])
        gross = qty * price
        rows.append({**rec, "Дата": day, "Філія": branch, "Кількість": qty, "Ціна_коп": price,
                     "Брутто_коп": gross,
                     "Виручка_коп": int((gross * (100 - rec["Знижка, %"]) / 100)
                                        .quantize(Decimal(1), rounding=ROUND_HALF_UP))})
    return rows, len(df)


def load_week(week: str, files: dict, journal: Journal) -> tuple[pd.DataFrame, int]:
    rows, read = [], 0
    for code in sorted(files):
        file_rows, file_read = clean_file(code, files[code], week, journal)
        rows += file_rows
        read += file_read
    removed = len(journal.rows) - sum(  # рядки журналу, що не прибирають рядок з даних
        journal.count(k) for k in ("пробіли", "число текстом", "порожня знижка", "ціна округлена"))
    if read != len(rows) + removed:  # страховка від тихої втрати рядків
        raise ReportError(f"баланс рядків не сходиться: прочитано {read}, у звіті {len(rows)}, "
                          f"прибрано {removed}")
    if not rows:
        raise ReportError(f"за {week} після очистки не лишилося жодного рядка")
    return pd.DataFrame(rows), read


# ---------- метрики ----------

def round_div(a: int, b: int) -> int:
    return int((Decimal(a) / b).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def calc_stats(df: pd.DataFrame) -> dict:
    revenue, gross = int(df["Виручка_коп"].sum()), int(df["Брутто_коп"].sum())
    checks = len(df[["Філія", "Чек"]].drop_duplicates())
    by_branch = df.groupby("Філія").agg(revenue=("Виручка_коп", "sum"), checks=("Чек", "nunique"))
    top = (df.groupby(["Товар", "Категорія"], as_index=False)["Виручка_коп"].sum()
             .sort_values(["Виручка_коп", "Товар"], ascending=[False, True]).head(5))
    return {
        "revenue": revenue,
        "checks": checks,
        "avg_check": round_div(revenue, checks),
        "discount_share": (gross - revenue) / gross,
        "by_branch": by_branch,
        "by_day": df.groupby("Дата")["Виручка_коп"].sum(),
        "by_category": df.groupby("Категорія")["Виручка_коп"].sum().sort_values(ascending=False),
        "top": top,
    }


def change(now: int, before: int | None):
    """Зміна у частках (0.063 = +6,3 %) або «н/д», якщо порівнювати нема з чим."""
    return NA if not before else (now - before) / before


# ---------- запис звіту ----------

def uah(kop: int) -> float:
    return kop / 100


class Formats:
    def __init__(self, wb):
        add = wb.add_format
        self.bold = add({"bold": True})
        self.head = add({"bold": True, "bg_color": "#1F2937", "font_color": "#FFFFFF", "border": 1})
        self.title = add({"bold": True, "font_size": 14})
        self.money = add({"num_format": MONEY})
        self.money_total = add({"num_format": MONEY, "bold": True, "top": 1})
        self.pct = add({"num_format": "0.0%"})
        self.pct_total = add({"num_format": "0.0%", "bold": True, "top": 1})
        self.total = add({"bold": True, "top": 1})
        self.date = add({"num_format": "dd.mm.yyyy"})
        self.red = add({"bg_color": "#F8B4B4", "font_color": "#7F1D1D"})
        self.green = add({"bg_color": "#B7E4C7", "font_color": "#14532D"})


def write_summary(wb, f, week, stats, prev, prev_week):
    ws = wb.add_worksheet("Підсумок")
    ws.set_column("A:A", 28)
    ws.set_column("B:B", 18)
    monday = week_monday(week)
    ws.write_string("A1", f"Щотижневий звіт продажів {week} "
                          f"({monday:%d.%m}–{monday + timedelta(days=6):%d.%m.%Y})", f.title)
    kpi = [("Виручка", uah(stats["revenue"]), f.money),
           ("Чеків", stats["checks"], None),
           ("Середній чек", uah(stats["avg_check"]), f.money),
           ("Частка знижок", stats["discount_share"], f.pct),
           (f"Зміна до {prev_week}", change(stats["revenue"], prev["revenue"] if prev else None), f.pct)]
    for row, (name, value, fmt) in enumerate(kpi, start=2):
        ws.write_string(row, 0, name, f.bold)
        ws.write(row, 1, value, fmt)

    ws.write_row(8, 0, ["Дата", "Виручка"], f.head)
    for row, (day, kop) in enumerate(stats["by_day"].items(), start=9):
        ws.write_datetime(row, 0, datetime.combine(day, datetime.min.time()), f.date)
        ws.write_number(row, 1, uah(int(kop)), f.money)
    last = 8 + len(stats["by_day"])
    chart = wb.add_chart({"type": "line"})
    chart.add_series({"name": "Виручка по днях", "marker": {"type": "circle"},
                      "categories": ["Підсумок", 9, 0, last, 0], "values": ["Підсумок", 9, 1, last, 1]})
    chart.set_title({"name": "Виручка по днях, ₴"})
    chart.set_legend({"none": True})
    chart.set_x_axis({"date_axis": True, "num_format": "dd.mm", "major_unit": 1, "major_unit_type": "days"})
    chart.set_y_axis({"num_format": "#,##0"})
    ws.insert_chart("D3", chart, {"x_scale": 1.3, "y_scale": 1.1})


def write_branches(wb, f, stats, prev, prev_week):
    ws = wb.add_worksheet("По філіях")
    ws.set_column("A:E", 16)
    ws.set_column("F:F", 12)
    ws.write_row(0, 0, ["Філія", "Виручка", "Чеків", "Середній чек", f"Виручка {prev_week}", "Зміна, %"], f.head)
    by_branch = stats["by_branch"]
    before = prev["by_branch"]["revenue"].reindex(by_branch.index) if prev else None
    for row, (branch, data) in enumerate(by_branch.iterrows(), start=1):
        revenue, checks = int(data["revenue"]), int(data["checks"])
        was = None if before is None or pd.isna(before[branch]) else int(before[branch])
        ws.write_string(row, 0, branch)
        ws.write_number(row, 1, uah(revenue), f.money)
        ws.write_number(row, 2, checks)
        ws.write_number(row, 3, uah(round_div(revenue, checks)), f.money)
        ws.write(row, 4, NA if was is None else uah(was), f.money)
        delta = change(revenue, was)
        ws.write(row, 5, delta, f.pct if delta != NA else None)

    n = len(by_branch)
    total = n + 1  # рядок «Разом» (рахуємо з 0)
    ws.write_string(total, 0, "Разом", f.total)
    # Формули з готовим значенням (value) — щоб програми без перерахунку не показали 0
    ws.write_formula(total, 1, f"=SUM(B2:B{n + 1})", f.money_total, uah(stats["revenue"]))
    ws.write_formula(total, 2, f"=SUM(C2:C{n + 1})", f.total, stats["checks"])
    ws.write_formula(total, 3, f"=ROUND(B{total + 1}/C{total + 1},2)", f.money_total, uah(stats["avg_check"]))
    if prev:
        ws.write_formula(total, 4, f"=SUM(E2:E{n + 1})", f.money_total, uah(prev["revenue"]))
    else:
        ws.write_string(total, 4, NA, f.total)
    ws.write(total, 5, change(stats["revenue"], prev["revenue"] if prev else None), f.pct_total)
    for fmt, sign in ((f.red, "<"), (f.green, ">")):
        ws.conditional_format(1, 5, total, 5, {"type": "formula", "format": fmt,
                                               "criteria": f"=AND(ISNUMBER(F2),F2{sign}0)"})

    chart = wb.add_chart({"type": "column"})
    chart.add_series({"name": "Виручка", "fill": {"color": "#2563EB"},
                      "categories": ["По філіях", 1, 0, n, 0], "values": ["По філіях", 1, 1, n, 1]})
    if prev:
        chart.add_series({"name": f"Виручка {prev_week}", "fill": {"color": "#9CA3AF"},
                          "categories": ["По філіях", 1, 0, n, 0], "values": ["По філіях", 1, 4, n, 4]})
    chart.set_title({"name": "Виручка по філіях, ₴"})
    chart.set_y_axis({"num_format": "#,##0"})
    chart.set_legend({"position": "bottom"})
    ws.insert_chart("H2", chart)


def write_top(wb, f, stats):
    ws = wb.add_worksheet("ТОП товарів")
    ws.set_column("A:A", 8)
    ws.set_column("B:B", 26)
    ws.set_column("C:D", 16)
    ws.write_row(0, 0, ["Місце", "Товар", "Категорія", "Виручка"], f.head)
    for place, item in enumerate(stats["top"].to_dict("records"), start=1):
        ws.write_number(place, 0, place)
        ws.write_string(place, 1, item["Товар"])
        ws.write_string(place, 2, item["Категорія"])
        ws.write_number(place, 3, uah(int(item["Виручка_коп"])), f.money)


def write_categories(wb, f, stats):
    ws = wb.add_worksheet("Категорії")
    ws.set_column("A:C", 16)
    ws.write_row(0, 0, ["Категорія", "Виручка", "Частка"], f.head)
    for row, (category, kop) in enumerate(stats["by_category"].items(), start=1):
        ws.write_string(row, 0, category)
        ws.write_number(row, 1, uah(int(kop)), f.money)
        ws.write_number(row, 2, int(kop) / stats["revenue"], f.pct)


def write_problems(wb, f, journal):
    ws = wb.add_worksheet("Проблеми")
    columns = ["Філія", "Файл", "Рядок", "Тип", "Що знайдено", "Що зроблено"]
    for col, width in zip("ABCDEF", (12, 28, 8, 14, 30, 60)):
        ws.set_column(f"{col}:{col}", width)
    ws.write_row(0, 0, columns, f.head)
    for row, item in enumerate(journal.rows, start=1):
        for col, name in enumerate(columns):
            value = item[name]
            ws.write_number(row, col, value) if name == "Рядок" else ws.write_string(row, col, value)
    ws.autofilter(0, 0, max(len(journal.rows), 1), len(columns) - 1)
    ws.freeze_panes(1, 0)


def write_data(wb, f, df):
    ws = wb.add_worksheet("Дані")
    columns = ["Філія", "Дата", "Чек", "Товар", "Категорія", "Кількість", "Ціна", "Знижка, %", "Виручка"]
    for col, width in zip("ABCDEFGHI", (12, 11, 11, 26, 14, 10, 12, 10, 12)):
        ws.set_column(f"{col}:{col}", width)
    ws.write_row(0, 0, columns, f.head)
    ordered = df.sort_values(["Філія", "Дата", "Чек", "Товар"], kind="stable")
    for row, item in enumerate(ordered.to_dict("records"), start=1):
        ws.write_string(row, 0, item["Філія"])
        ws.write_datetime(row, 1, datetime.combine(item["Дата"], datetime.min.time()), f.date)
        for col, name in ((2, "Чек"), (3, "Товар"), (4, "Категорія")):
            ws.write_string(row, col, item[name])
        ws.write_number(row, 5, item["Кількість"])
        ws.write_number(row, 6, uah(item["Ціна_коп"]), f.money)
        ws.write_number(row, 7, float(item["Знижка, %"]))
        ws.write_number(row, 8, uah(item["Виручка_коп"]), f.money)
    ws.autofilter(0, 0, len(df), len(columns) - 1)
    ws.freeze_panes(1, 0)


def write_report(path: Path, week, stats, prev, prev_week, df, journal):
    tmp = path.with_name(path.stem + ".tmp.xlsx")  # пишемо в тимчасовий файл:
    wb = xlsxwriter.Workbook(tmp)                   # при збої старий звіт лишається цілим
    wb.set_properties({"title": f"Звіт продажів {week}", "author": "Автоматизуй",
                       "created": FIXED_CREATED})
    f = Formats(wb)
    write_summary(wb, f, week, stats, prev, prev_week)
    write_branches(wb, f, stats, prev, prev_week)
    write_top(wb, f, stats)
    write_categories(wb, f, stats)
    write_problems(wb, f, journal)
    write_data(wb, f, df)
    for sheet in wb.worksheets():  # друк і рендер: альбомна A4, усе в ширину сторінки
        sheet.set_paper(A4)
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
    wb.close()
    try:
        os.replace(tmp, path)
    except PermissionError:
        tmp.unlink(missing_ok=True)
        raise ReportError(f"{path.name} відкритий в іншій програмі — закрийте його й запустіть знову")


# ---------- запуск ----------

def money_text(kop: int) -> str:
    return f"{kop / 100:,.2f}".replace(",", " ").replace(".", ",")


def build(args) -> None:
    started = time.perf_counter()
    week, weeks = find_files(Path(args.data), args.week)
    missing = sorted(set(BRANCHES) - set(weeks[week]))
    journal = Journal()
    df, read = load_week(week, weeks[week], journal)
    stats = calc_stats(df)

    prev_week, prev = previous_week(week), None
    if prev_week in weeks and set(weeks[prev_week]) == set(weeks[week]):
        try:
            prev = calc_stats(load_week(prev_week, weeks[prev_week], Journal())[0])
        except ReportError as e:
            print(f"Увага: {prev_week} не порівнюємо ({e})")

    out = Path(f"report_{week}.xlsx")
    write_report(out, week, stats, prev, prev_week, df, journal)

    print(f"Тиждень {week}: файлів {len(weeks[week])}, прочитано рядків {read} → у звіті {len(df)}")
    if missing:
        print(f"  УВАГА: немає файлів філій: {', '.join(BRANCHES[c] for c in missing)}")
    print(f"  видалено дублів: {journal.count('дубль')}, без ціни: {journal.count('порожня ціна')}, "
          f"чисел текстом виправлено: {journal.count('число текстом')}")
    if journal.count("виключено"):
        print(f"  УВАГА: виключено некоректних рядків: {journal.count('виключено')} — див. лист «Проблеми»")
    print(f"  виручка: {money_text(stats['revenue'])} грн")
    print(f"Готово: {out}  ({time.perf_counter() - started:.1f} с)")


def main() -> int:
    parser = argparse.ArgumentParser(description="Щотижневий звіт продажів з Excel-вивантажень")
    parser.add_argument("--week", help="тиждень у форматі 2026-W50 (типово — останній повний)")
    parser.add_argument("--data", default="data", help="тека з вивантаженнями")
    parser.add_argument("--debug", action="store_true", help="показати технічні деталі помилки")
    args = parser.parse_args()
    try:
        build(args)
    except ReportError as e:
        print(f"Помилка: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        if args.debug:
            raise
        print(f"Помилка: неочікувана ситуація ({type(e).__name__}). "
              f"Запустіть з --debug, щоб побачити деталі.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
