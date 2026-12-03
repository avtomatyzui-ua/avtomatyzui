"""Ймовірність хоча б однієї серії з K збитків поспіль за N угод.

Точний розрахунок динамічним програмуванням: стан = довжина поточної серії збитків.
Запуск: python probability.py  -> друкує таблицю й зберігає графік probability_curve.png
"""
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

K = 8
N_MAX = 2000
HERE = Path(__file__).parent


def curve(p_loss: float, k: int = K, n_max: int = N_MAX) -> list[float]:
    """Повертає список: [P(серія ≥k трапилась за n угод) для n = 0..n_max]."""
    state = [0.0] * k          # ймовірність бути в стані «j збитків поспіль», j < k
    state[0] = 1.0
    hit = 0.0                  # поглинаючий стан: серія вже трапилась
    out = [0.0]
    for _ in range(n_max):
        new = [0.0] * k
        new[0] = sum(state) * (1 - p_loss)       # виграш обнуляє серію
        for j in range(k - 1):
            new[j + 1] = state[j] * p_loss       # ще один збиток
        hit += state[k - 1] * p_loss             # k-й збиток поспіль
        state = new
        out.append(hit)
    return out


def main() -> None:
    c50, c52 = curve(0.50), curve(0.52)
    print("угод   p=0.50   p=0.52")
    for n in (100, 256, 500, 1000, 2000):
        print(f"{n:5d}  {c50[n]*100:6.1f}%  {c52[n]*100:6.1f}%")

    plt.rcParams.update({"font.size": 22, "font.family": "DejaVu Sans"})
    fig, ax = plt.subplots(figsize=(19.2, 10.8), dpi=100)
    bg, fg = "#0f1117", "#e6e6e6"
    fig.patch.set_facecolor(bg)
    ax.set_facecolor(bg)
    xs = range(N_MAX + 1)
    ax.plot(xs, [v * 100 for v in c50], color="#4fc3f7", lw=5, label="шанс збитку 50%")
    ax.plot(xs, [v * 100 for v in c52], color="#ff5252", lw=5, ls="--", label="шанс збитку 52% (спред)")
    for n in (100, 500, 1000, 2000):
        ax.scatter([n], [c50[n] * 100], s=180, color="#4fc3f7", zorder=5)
        ax.annotate(f"{c50[n]*100:.0f}%", (n, c50[n] * 100), textcoords="offset points",
                    xytext=(-20, 22) if n < 2000 else (-90, -55), color=fg, fontsize=26, weight="bold")
    ax.set_xlim(0, N_MAX)
    ax.set_ylim(0, 105)
    ax.set_xlabel("кількість угод", color=fg)
    ax.set_ylabel("шанс, що 8 збитків поспіль уже трапились, %", color=fg)
    ax.set_title("Серія з 8 збитків поспіль: питання часу", color=fg, fontsize=34, pad=24)
    ax.tick_params(colors=fg)
    for s in ax.spines.values():
        s.set_color("#444")
    ax.grid(color="#2a2d36")
    ax.legend(facecolor=bg, edgecolor="#444", labelcolor=fg, loc="lower right")
    fig.tight_layout()
    out = HERE / "probability_curve.png"
    fig.savefig(out, facecolor=bg)
    print("графік:", out.name)


if __name__ == "__main__":
    main()
