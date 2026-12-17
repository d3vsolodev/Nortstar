# Large-data page timing

Measured with `python manage.py benchmark_pages --runs 3` against an isolated local PostgreSQL
`inventory_loadtest` database containing 5,000 products and 100,000 stock-in ledger rows. Measurements
are warm, in-process Django test-client response times on the development workstation; they do not
include browser rendering, a reverse proxy, TLS, or concurrent client load.

| Page | Before shared dashboard balance aggregation | After | Change |
|---|---:|---:|---:|
| Dashboard | 465.8 ms | 421.1 ms | -9.6% |
| Stock | 296.7 ms | 312.8 ms | +16.1 ms |
| Movements | 15.9 ms | 16.8 ms | +0.9 ms |
| Purchase orders | 5.2 ms | 5.1 ms | -0.1 ms |
| Product catalog search | 14.5 ms | 14.5 ms | 0.0 ms |
| Reports | 86.7 ms | 81.4 ms | -5.3 ms |

The dashboard and reports reuse aggregated balances where their calculations overlap. The first and
second samples have the same database fixture and three measured runs after a warm-up request, but
small differences on this local server are timing noise. All six measured page medians were below
500 ms. Repeat the command on the client’s target database and hosting hardware before using these
numbers as a production capacity estimate.
