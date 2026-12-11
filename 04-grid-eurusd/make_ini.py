"""Створює ini- і set-файли тестера MT5 (UTF-16 LE з BOM) для відео 04.

Запуск: python make_ini.py  → tester/*.ini і tester/*.set
Правила — TEST_PLAN.md (зафіксовано до прогонів).
"""
from pathlib import Path

TESTER = Path(__file__).parent / "tester"
BS = chr(92)  # зворотна скісна риска для шляхів Windows

COMMON = dict(Symbol="EURUSD", ExecutionMode="0", Optimization="0",
              FromDate="2021.01.01", ToDate="2025.12.31", ForwardMode="0",
              Deposit="1000", Currency="USD", Leverage="1:100", ProfitInPips="0",
              Visual="0", ReplaceReport="1", ShutdownTerminal="1")

GRID = {"InpStartLot": 0.01, "InpLotMultiplier": 1.0, "InpGridStepPoints": 300,
        "InpTakeProfitPoints": 300, "InpMaxOrders": 10, "InpMagic": 20261211,
        "InpTag": "A", "InpExportD1": "false"}
# контроль C — радник пілоту 01 без змін, ті самі параметри, що Martingale_Demo_fixed.set
CONTROL = {"InpStartLot": 0.01, "InpMultiplier": 1.0, "InpMaxSteps": 8,
           "InpStopPoints": 300, "InpMagic": 20261203}

# назва прогону: (радник, ТФ, модель, параметри або None)
RUNS = {
    "datacheck": ("Data_Check_Grid", "M1", 1, None),
    "A":         ("GridTest", "H1", 1, {**GRID, "InpTag": "A", "InpExportD1": "true"}),
    "B":         ("GridTest", "H1", 1, {**GRID, "InpLotMultiplier": 1.5, "InpTag": "B"}),
    "C":         ("Martingale_Demo", "H1", 1, CONTROL),
    "A_ticks":   ("GridTest", "H1", 4, {**GRID, "InpTag": "A_ticks"}),
}


def write(path: Path, lines: list[str]) -> None:
    path.write_bytes(b"\xff\xfe" + "\r\n".join(lines + [""]).encode("utf-16-le"))


TESTER.mkdir(exist_ok=True)
for name, (expert, tf, model, params) in RUNS.items():
    lines = ["[Tester]", "Expert=Avtomatyzui" + BS + f"{expert}.ex5"]
    if params is not None:
        setname = f"Grid_{name}.set"
        write(TESTER / setname, [f"{k}={v}" for k, v in params.items()])
        lines.append(f"ExpertParameters={setname}")
    lines += [f"Symbol={COMMON['Symbol']}", f"Period={tf}", f"Model={model}"]
    lines += [f"{k}={v}" for k, v in COMMON.items() if k != "Symbol"]
    lines.append("Report=Avtomatyzui" + BS + f"grid_{name}")
    write(TESTER / f"tester_{name}.ini", lines)
    print(name, "ok")
