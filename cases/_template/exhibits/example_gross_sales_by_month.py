"""EXAMPLE chart: gross sales by month, shop and café, as a line chart.

Proves the exhibit workflow end to end. Replace or delete it in a real case.

Chart scripts only read their CSV and draw. They never calculate metrics.
Called by scripts/run_exhibits.py from the repo root as:

    python <this script> <csv path> <png path>
"""

import sys

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import FuncFormatter

csv_path, png_path = sys.argv[1], sys.argv[2]

plt.style.use("styles/series.mplstyle")

# The house style reserves color slot 1 for the shop and slot 2 for the café.
# Look colors up by business so they never shift if a series is missing.
slots = plt.rcParams["axes.prop_cycle"].by_key()["color"]
SERIES = [("shop", "Shop", slots[0]), ("cafe", "Café", slots[1])]

data = pd.read_csv(csv_path, parse_dates=["metric_time__month"])

fig, ax = plt.subplots()
for business, label, color in SERIES:
    rows = data[data["ticket_line__business"] == business].sort_values("metric_time__month")
    if rows.empty:
        continue
    ax.plot(rows["metric_time__month"], rows["gross_sales"], marker="o", color=color, label=label)
    # Direct label at the last point, in text ink (the marker carries the color).
    last = rows.iloc[-1]
    ax.annotate(
        label,
        (last["metric_time__month"], last["gross_sales"]),
        xytext=(10, 0),
        textcoords="offset points",
        va="center",
    )

ax.set_title("Gross sales by month (example)")
ax.set_ylim(bottom=0)
ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"${value:,.0f}"))
ax.xaxis.set_major_locator(mdates.MonthLocator())
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
ax.margins(x=0.08)
ax.legend(loc="upper left")

fig.savefig(png_path)
