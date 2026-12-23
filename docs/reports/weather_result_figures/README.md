# Weather result figures and tables

10 figures and 6 tables for the weather model (v1.0.0), in the same style as the wearable set in [../result_figures](../result_figures/README.md).
No model was retrained and nothing is simulated. Two scripts:

1. `evaluate.py` scores the served model on weather after its training data (from 25 Oct 2026) and scores the weather agencies' archived
   rain forecasts. It downloads what it needs from Open-Meteo (free, no key, CC BY 4.0, non-commercial use) and writes `results.json`.
2. `make_figures.py` draws everything from `results.json` and the stored backtest (`models/weather/1.0.0/metrics.json`). It checks the two
   against each other first and stops if they disagree.

- `png/`: 300 dpi, for Word and slides. `pdf/`: vector, for LaTeX and journals.
- `tables/`: `tables.docx`, `tables.tex` (needs `booktabs`), one CSV per table, and `all_horizons.csv` with every hour from 1 to 48.

## Suggested captions

| Figure | Caption |
|---|---|
| 01 | Mean absolute error of the Trident model by hours ahead, against two simple forecasts: no change (persistence) and the same hour of the last observed day. Test year, 2,905 forecasts. |
| 02 | Mean pinball loss of every candidate on the test year (lower is better; shading compares models within one column; bold is the best). Outlined: the model Trident uses, chosen on the six months before the test year. |
| 03 | Share of observations inside the 80% range (p10 to p90) on the test year, before and after calibration. |
| 04 | Heavy rain (at least 64.5 mm in 24 h, the IMD "heavy" class) on the test year: Trident model against the weather agencies' own forecasts. The 35 events come from only 3 storms. |
| 05 | Heavy hourly rain (at least 7.6 mm in an hour) on the test year, high estimate (p90). |
| 06 | Training and validation loss of the GRU per epoch. |
| 07 | Mean absolute error on weather after the training data (448 forecasts, 25 Oct to 19 Dec 2026), with and without the live correction. Rain and pressure are not corrected. |
| 08 | Change in mean absolute error caused by the live correction, by weather input, with 95% confidence intervals from resampled 5-day blocks. |
| 09 | Share of observations inside the 80% range on the weather after the training data. |
| 10 | Forecasts made 24 hours earlier, with their 80% range, against what happened. |

## State these in the paper

- **The live correction does not clearly reduce the error on Trident's real input.** Temperature −2.1%, wind −4.6%, humidity +1.8%; every 95%
  confidence interval includes zero. It does help the wind range: 72% of observations inside before, 79% after (target 80%).
  With other inputs it helps more (NOAA GFS: −8.0%, −13.3%, −17.9%). Earlier documents quoted large gains measured with GFS (for example
  temperature 1.049 to 0.885 °C). Trident does not use GFS as its input, so do not quote those.
- **Truth is a weather model's analysis, not a weather station.** The live input, the training archive and the truth are the same product for
  Chennai: ECMWF IFS (compared hour by hour, no difference). The archive holds ERA5 and ERA5-Land up to 2016.
- **Heavy rain is weak.** The model's high estimate caught 15 of 35 heavy-rain forecasts and the middle estimate none. The agencies' forecasts
  caught 10 for the next 24 hours and 6 for 25 to 48 hours ahead. Since January 2024 they caught 19 and 15 of 52, from 5 storms. These are too few storms for firm conclusions.
- **The agencies' result is slightly pessimistic.** The archive keeps forecasts issued about one and two days before each hour, while the
  live service reads the newest one. Model and agencies together were not scored: the backtest models were not kept.
- **There was no heavy rain after 25 Oct 2026** in the scored period, so figures 7 to 10 say nothing about storms. They cover 8 weeks of one season.
- **Pressure ranges are too narrow:** 69% inside instead of 80% on the new weather.
- The small saw-tooth in the rain error comes from forecasts starting every 3 hours, so each hour ahead meets the same hours of the day.
