# Analysis

Jupyter notebooks for this case's resolution go here.

**Commit notebooks with their outputs.** GitHub renders a notebook's saved outputs, charts included, right in the browser, so readers can follow the analysis without running anything. Before committing, restart the kernel and run all cells top to bottom so the saved outputs match the code.

Notebooks follow the same rules as exhibits:

- Use governed metrics from the dbt semantic layer (`mf query`, or the marts built by dbt). Don't define new metrics in a notebook. If one is missing, propose it for the semantic layer.
- Business rules live in tested dbt model columns, not in notebook filters.
- Charts use the house style: `plt.style.use("styles/series.mplstyle")`, with the shop and café in their fixed colors.

The data is synthetic, and the generator is deterministic, so anyone can reproduce a notebook's results from the repo.
