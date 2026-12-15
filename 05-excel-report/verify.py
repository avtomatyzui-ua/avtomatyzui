"""Незалежна перевірка звіту (V1–V12 з TEST_PLAN.md).

Нічого не імпортує з report.py і make_data.py: читає лише еталон
data/_truth_W<NN>.json і готовий звіт (openpyxl, кешовані значення);
report.py запускає лише як окрему програму (для V7b, V10, V12).
Запуск:  python verify.py --week 2026-W50
         python verify.py --same report_A.xlsx report_B.xlsx   (V8)
         python verify.py --errors                              (V7b, V10, V10b, V10c, V12)
         python verify.py --control                             (V6b)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from openpyxl import load_workbook

SHEETS = ["Підсумок", "По філіях", "ТОП товарів", "Категорії", "Проблеми", "Дані"]
KINDS = {"дубль": "duplicates", "порожня ціна": "empty_price",
         "число текстом": "text_numbers", "пробіли": "spaces"}
HERE = Path(__file__).resolve().parent
USER = Path.home().name
results = []


def check(code: str, name: str, ok, detail: str = ""):
    ok = bool(ok)
    results.append(ok)
    print(f"[{'OK ' if ok else 'FAIL'}] {code} {name}" + (f" — {detail}" if detail and not ok else ""))


def kop(value) -> int:
    return round(value * 100)


def rows(ws, first=2, cols=2):
    out = []
    for row in ws.iter_rows(min_row=first, max_col=cols, values_only=True):
        if row[0] is None:
            break
        out.append(row)
    return out


def load_truth(week: str):
    path = HERE / "data" / f"_truth_W{week[-2:]}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def iso_prev(week: str) -> str:
    y, w, _ = (date.fromisocalendar(int(week[:4]), int(week[-2:]), 1) - timedelta(days=7)).isocalendar()
    return f"{y}-W{w:02d}"


def verify_week(week: str, report: Path):
    truth = load_truth(week)
    prev_week = iso_prev(week)
    prev = load_truth(prev_week) if prev_week[:4] == week[:4] else None
    wb = load_workbook(report, data_only=True)  # кешовані значення
    wbf = load_workbook(report)                 # формули
    check("V4", "листи", wb.sheetnames == SHEETS, str(wb.sheetnames))
    s, b, top_ws, cat_ws, pr, data = (wb[n] for n in SHEETS)

    # V1 — виручка
    kpi = {r[0]: r[1] for r in s.iter_rows(min_row=3, max_row=7, max_col=2, values_only=True)}
    check("V1", "виручка загалом", kop(kpi["Виручка"]) == truth["revenue_kop"],
          f"{kop(kpi['Виручка'])} ≠ {truth['revenue_kop']}")
    branches = {r[0]: kop(r[1]) for r in rows(b) if r[0] != "Разом"}
    check("V1", "по філіях", branches == truth["by_branch_kop"], str(branches))
    days = {r[0].date().isoformat(): kop(r[1]) for r in rows(s, first=10)}
    check("V1", "по днях", days == truth["by_day_kop"], str(days))
    cats = {r[0]: kop(r[1]) for r in rows(cat_ws)}
    check("V1", "по категоріях", cats == truth["by_category_kop"], str(cats))

    # V1b — незалежний перерахунок з листа «Дані» (рядок за рядком)
    by_b, by_d, by_c, checks = defaultdict(int), defaultdict(int), defaultdict(int), set()
    n_rows = 0
    for r in data.iter_rows(min_row=2, max_col=9, values_only=True):
        if r[0] is None:
            break
        n_rows += 1
        by_b[r[0]] += kop(r[8])
        by_d[r[1].date().isoformat()] += kop(r[8])
        by_c[r[4]] += kop(r[8])
        checks.add((r[0], r[2]))
    check("V1b", "перерахунок з «Дані»", dict(by_b) == truth["by_branch_kop"]
          and dict(by_d) == truth["by_day_kop"] and dict(by_c) == truth["by_category_kop"]
          and len(checks) == truth["checks"], "суми з «Дані» не сходяться з еталоном")

    # V2 — чеки, середній чек, ТОП-5, частка знижок
    check("V2", "чеків", kpi["Чеків"] == truth["checks"], f"{kpi['Чеків']} ≠ {truth['checks']}")
    check("V2", "середній чек", kop(kpi["Середній чек"]) == truth["avg_check_kop"],
          f"{kop(kpi['Середній чек'])} ≠ {truth['avg_check_kop']}")
    top = [[r[1], kop(r[3])] for r in rows(top_ws, cols=4)]
    check("V2", "ТОП-5", top == truth["top5_kop"], str(top))
    check("V2", "частка знижок", abs(kpi["Частка знижок"] - truth["discount_share"]) < 1e-6,
          f"{kpi['Частка знижок']} ≠ {truth['discount_share']}")

    # V3 — журнал «Проблеми» за колонкою «Тип» = внесеному бруду
    found = defaultdict(lambda: defaultdict(int))
    for r in pr.iter_rows(min_row=2, max_col=4, values_only=True):
        if r[0] is not None:
            found[r[0]][KINDS.get(r[3], r[3])] += 1
    found = {k: dict(sorted(v.items())) for k, v in sorted(found.items())}
    want = {k: dict(sorted(v.items())) for k, v in sorted(truth["injected"].items())}
    check("V3", "«Проблеми» = внесеному бруду", found == want, f"{found} ≠ {want}")
    check("V3", "рядків у «Дані» = чистим", n_rows == truth["clean_rows"], f"{n_rows}")

    # V5 — діаграми: тип, серії, діапазони, назви
    def charts(name):
        return [(ch.tagname, [sr.tx.v for sr in ch.series],
                 [(sr.cat.numRef or sr.cat.strRef).f for sr in ch.series],
                 [sr.val.numRef.f for sr in ch.series]) for ch in wbf[name]._charts]
    sc, bc = charts("Підсумок"), charts("По філіях")
    check("V5", "діаграма «Підсумок»", sc == [("lineChart", ["Виручка по днях"],
          ["Підсумок!$A$10:$A$16"], ["Підсумок!$B$10:$B$16"])], str(sc))
    names = ["Виручка"] + ([f"Виручка {prev_week}"] if prev else [])
    vals = ["'По філіях'!$B$2:$B$5"] + (["'По філіях'!$E$2:$E$5"] if prev else [])
    check("V5", "діаграма «По філіях»", bc == [("barChart", names, ["'По філіях'!$A$2:$A$5"] * len(names),
          vals)], str(bc))

    # V5b — форматування
    fb, fd = wbf["По філіях"], wbf["Дані"]
    cf = [(str(c.sqref), sorted(r.formula[0] for r in c.rules)) for c in fb.conditional_formatting]
    check("V5b", "умовне форматування «Зміна»",
          cf == [("F2:F6", ["AND(ISNUMBER(F2),F2<0)", "AND(ISNUMBER(F2),F2>0)"])], str(cf))
    check("V5b", "«Дані»: автофільтр і закріплення",
          fd.auto_filter.ref == f"A1:I{truth['clean_rows'] + 1}" and fd.freeze_panes == "A2",
          f"{fd.auto_filter.ref} {fd.freeze_panes}")
    cells = [fb["B2"], fb["D2"], fb["B6"], wbf["Підсумок"]["B3"], fd["G2"], fd["I2"]]
    check("V5b", "грошовий формат", all("₴" in c.number_format for c in cells))

    # V6 — рядок «Разом»: формули з готовими значеннями
    want6 = {"B6": (sum(truth["by_branch_kop"].values()), "=SUM(B2:B5)"),
             "C6": (truth["checks"], "=SUM(C2:C5)"),
             "D6": (truth["avg_check_kop"], "=ROUND(B6/C6,2)")}
    if prev:
        want6["E6"] = (prev["revenue_kop"], "=SUM(E2:E5)")
    ok6 = True
    for cell, (value, formula) in want6.items():
        cached = b[cell].value
        cached = cached if cell == "C6" else (kop(cached) if cached else None)
        ok6 &= fb[cell].value == formula and cached == value and value != 0
    check("V6", "«Разом» — формули з готовими значеннями", ok6)

    # V7 — зміна до попереднього ISO-тижня
    if prev:
        ok = abs(kpi[f"Зміна до {prev_week}"] - (truth["revenue_kop"] - prev["revenue_kop"])
                 / prev["revenue_kop"]) < 1e-9
        for r in rows(b, cols=6):
            if r[0] != "Разом":
                w = (truth["by_branch_kop"][r[0]] - prev["by_branch_kop"][r[0]]) / prev["by_branch_kop"][r[0]]
                ok &= isinstance(r[5], float) and abs(r[5] - w) < 1e-9
        check("V7", f"зміна до {prev_week}", ok)
    else:
        check("V7", f"зміна до {prev_week}: немає еталона попереднього тижня", False)

    check_zip_privacy(report)


def check_zip_privacy(path: Path):
    with zipfile.ZipFile(path) as z:
        core = z.read("docProps/core.xml").decode("utf-8")
        leak = [n for n in z.namelist() if USER.encode("utf-8") in z.read(n)]
    check("V12", f"метадані {path.name}", "Автоматизуй" in core and not leak, str(leak))


def all_values(path: Path):
    wb = load_workbook(path, data_only=True)
    return {ws.title: [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb}


def run_report(cwd: Path, *args):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, str(HERE / "report.py"), *args], cwd=cwd,
                       capture_output=True, text=True, encoding="utf-8", env=env)
    return r.returncode, r.stdout + r.stderr


def sandbox(tmp: Path, weeks=("W49", "W50")):
    (tmp / "data").mkdir()
    for w in weeks:
        for f in (HERE / "data").glob(f"sales_*_2026-{w}.xlsx"):
            shutil.copy(f, tmp / "data" / f.name)
    return tmp / "data"


def clean_output(out: str, tmp: Path) -> bool:
    return ("Traceback" not in out and USER not in out and str(tmp) not in out
            and str(HERE) not in out)


def verify_errors():
    # V10 / V10b — зламані колонки
    cases = {"невідома колонка": ("V10", "Касир", "Продавець", "Продавець"),
             "немає обов'язкової колонки": ("V10b", "Касир", None, "Касир"),
             "латинська K у «К-сть»": ("V10b", "К-сть", "K-сть", "K-сть"),
             "дві колонки з одним значенням": ("V10b", "Касир", "Кількість", "дві колонки")}
    for name, (code, old, new, must) in cases.items():
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            target = sandbox(tmp) / "sales_lviv_2026-W50.xlsx"
            wb = load_workbook(target)
            for cell in wb.active[1]:
                if cell.value == old:
                    if new is None:
                        wb.active.delete_cols(cell.column)
                    else:
                        cell.value = new
                    break
            wb.save(target)
            rc, out = run_report(tmp, "--week", "2026-W50")
            check(code, name, rc != 0 and "Помилка:" in out and "sales_lviv_2026-W50.xlsx" in out
                  and must in out and clean_output(out, tmp), out.strip())

    # V10c — немає листа «Продажі», пошкоджений файл
    for name, damage in (("немає листа «Продажі»", "sheet"), ("пошкоджений файл", "corrupt")):
        with tempfile.TemporaryDirectory() as t:
            tmp = Path(t)
            target = sandbox(tmp) / "sales_lviv_2026-W50.xlsx"
            if damage == "sheet":
                wb = load_workbook(target)
                wb.active.title = "Аркуш1"
                wb.save(target)
            else:
                target.write_bytes(b"not a zip file")
            rc, out = run_report(tmp, "--week", "2026-W50")
            check("V10c", name, rc != 0 and "Помилка:" in out and "sales_lviv_2026-W50.xlsx" in out
                  and clean_output(out, tmp), out.strip())

    # V7b — у попередньому тижні немає однієї філії -> «н/д», без падіння
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        (sandbox(tmp) / "sales_lviv_2026-W49.xlsx").unlink()
        rc, out = run_report(tmp, "--week", "2026-W50")
        ok = rc == 0
        if ok:
            wb = load_workbook(tmp / "report_2026-W50.xlsx", data_only=True)
            kpi = {r[0]: r[1] for r in wb["Підсумок"].iter_rows(min_row=3, max_row=7, max_col=2, values_only=True)}
            col_f = [r[0] for r in wb["По філіях"].iter_rows(min_row=2, max_row=6, min_col=6, max_col=6,
                                                            values_only=True)]
            ok = kpi["Зміна до 2026-W49"] == "н/д" and col_f == ["н/д"] * 5 and len(wb["По філіях"]._charts) == 1
        check("V7b", "неповний попередній тиждень → «н/д»", ok, out.strip())

    # V12 — вивід терміналу і вхідні файли
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        sandbox(tmp)
        rc, out = run_report(tmp, "--week", "2026-W50")
        check("V12", "вивід терміналу без шляхів і імені користувача", rc == 0 and clean_output(out, tmp), out)
    leaks = []
    for f in sorted((HERE / "data").glob("sales_*.xlsx")):
        with zipfile.ZipFile(f) as z:
            core = z.read("docProps/core.xml").decode("utf-8")
            if "Автоматизуй" not in core or any(USER.encode("utf-8") in z.read(n) for n in z.namelist()):
                leaks.append(f.name)
    check("V12", "метадані вхідних файлів", not leaks, str(leaks))


def verify_control():
    """V6b: та сама SUM без value -> програми без перерахунку бачать 0."""
    import xlsxwriter
    out = HERE / "render"
    out.mkdir(exist_ok=True)
    path = out / "control_no_value.xlsx"
    wb = xlsxwriter.Workbook(path)
    wb.set_properties({"author": "Автоматизуй"})
    ws = wb.add_worksheet("Контроль")
    ws.write_column("A1", [100.5, 200, 50])
    ws.write_formula("A4", "=SUM(A1:A3)")               # без value
    ws.write_formula("B4", "=SUM(A1:A3)", None, 350.5)  # з value
    wb.close()
    v = load_workbook(path, data_only=True)["Контроль"]
    check("V6b", "без value збережено 0, з value — сума", v["A4"].value in (0, None) and v["B4"].value == 350.5,
          f"A4={v['A4'].value} B4={v['B4'].value}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--week")
    ap.add_argument("--report")
    ap.add_argument("--same", nargs=2)
    ap.add_argument("--errors", action="store_true")
    ap.add_argument("--control", action="store_true")
    a = ap.parse_args()
    if a.week:
        verify_week(a.week, Path(a.report or f"report_{a.week}.xlsx"))
    if a.same:
        x, y = (all_values(Path(p)) for p in a.same)
        check("V8", "повторний запуск — ті самі значення",
              x == y and len(x.get("Дані", [])) > 1, "звіти різні або порожні")
    if a.errors:
        verify_errors()
    if a.control:
        verify_control()
    print(f"Підсумок: {sum(results)}/{len(results)} OK")
    return 0 if results and all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
