"""Створює ini-файли тестера MT5 (UTF-16 LE з BOM) для відео 03.

Запуск: python make_ini.py  → tester/*.ini і tester/*.set
"""
from pathlib import Path

TESTER = Path(__file__).parent / "tester"
COMMON = dict(Symbol="GOLD", Model="1", ExecutionMode="0", Optimization="0",
              FromDate="2021.01.01", ToDate="2025.12.31", ForwardMode="0",
              Deposit="1000", Currency="USD", Leverage="1:100", ProfitInPips="0",
              Visual="0", ReplaceReport="1", ShutdownTerminal="1")

# назва прогону: (радник, ТФ, параметри або None)
RUNS = {
    "datacheck": ("Data_Check", "M1", None),
    "A_H1":      ("RSI_Gold_Demo", "H1", {"InpMode": 0, "InpTag": "A_H1"}),
    "B_H1":      ("RSI_Gold_Demo", "H1", {"InpMode": 1, "InpTag": "B_H1"}),
    "HOLD":      ("RSI_Gold_Demo", "H1", {"InpMode": 2, "InpTag": "HOLD"}),
    "A_H4":      ("RSI_Gold_Demo", "H4", {"InpMode": 0, "InpTag": "A_H4"}),
    "B_H4":      ("RSI_Gold_Demo", "H4", {"InpMode": 1, "InpTag": "B_H4"}),
}
FIXED = {"InpLot": 0.01, "InpRsi": 14, "InpLow": 30.0, "InpHigh": 70.0,
         "InpAtr": 14, "InpSlAtr": 2.0, "InpTpAtr": 2.0, "InpMagic": 20261204}


BS = chr(92)


BS = chr(92)  # зворотна скісна риска для шляхів Windows


def write(path: Path, lines: list[str]) -> None:
    path.write_bytes(b"\xff\xfe" + "\r\n".join(lines + [""]).encode("utf-16-le"))


for name, (expert, tf, params) in RUNS.items():
    lines = ["[Tester]", "Expert=Avtomatyzui" + BS + f"{expert}.ex5"]
    if params is not None:
        setname = f"RSI_Gold_{name}.set"
        p = {**FIXED, **params}
        write(TESTER / setname, [f"{k}={v}" for k, v in p.items()])
        lines.append(f"ExpertParameters={setname}")
    lines += [f"{k}={v}" for k, v in COMMON.items() if k != "Symbol"]
    lines.insert(2 + (params is not None), f"Symbol={COMMON['Symbol']}")
    lines.insert(3 + (params is not None), f"Period={tf}")
    lines.append("Report=Avtomatyzui" + BS + f"rsi_gold_{name}")
    write(TESTER / f"tester_{name}.ini", lines)
    print(name, "ok")
