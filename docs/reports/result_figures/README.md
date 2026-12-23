# Result figures and tables

Drawn by `make_figures.py` from results saved during training. No model was run or retrained and nothing is simulated.
Sources: every model's score for every test window (`data/Parquet/*_oof.parquet`), fold scores (`data/JSON/*.json`),
`docs/reports/MODEL_TOURNAMENT_RESULTS.md`, and `metrics.json` + `calibration.json` in `models/wearable/<head>/2.0.0/`.
The Parquet and JSON files are not in git. The script checks the sources against each other and stops if they disagree.

- `png/`: 300 dpi, for Word and slides. `pdf/`: vector, for LaTeX and journals.
- `tables/`: `tables.docx`, `tables.tex` (needs `booktabs`) and one CSV per table.

## Suggested captions

| Figure | Caption |
|---|---|
| 01 | Macro F1 of every candidate at Stage 1 (mean ± SD, with each fold as a small dot, over 5 subject-wise folds, default settings, threshold 0.5). MiniRocket was not entered for fall because its 4-frame window is too short. Axes differ between panels. |
| 02 | AUROC and balanced accuracy of every candidate at Stage 1. Shading compares models within one head; bold is the best. |
| 03 | Log-loss and expected calibration error at Stage 1, before calibration. Darker is better, within one head. |
| 04 | Stage 1 macro F1 against latency and model size. |
| 05 | Differences between finalists after tuning, with 95% CIs from 1,000 subject-level bootstrap resamples. |
| 06 | Final models: macro F1 and AUROC with 95% CIs from 1,000 subject-level bootstrap resamples (out-of-fold, unseen subjects). |
| 07 | Final models: F1 for each class. |
| 08 | Final models on each dataset, and on external datasets never used in training. |
| 09 | ROC curves of the final models after calibration, with the operating point. Activity shows each class against the rest. |
| 10 | Precision-recall curves of the final models. Dashed lines are the prevalence, which is what a random classifier scores. |
| 11 | Confusion matrices at the chosen thresholds. Percentages are of each actual class. |
| 12 | Sensitivity, specificity and macro F1 against the decision threshold. |
| 13 | Fall model: falls detected and false alarms per 8 h against the threshold. Held-out points were saved at 7 thresholds. |
| 14 | Expected calibration error before and after cross-fitted calibration. |
| 15 | ROC curves of every candidate at Stage 1 (bottom), and the top-left corner magnified (top; axes differ between panels). Activity is the macro average of one-vs-rest curves. |
| 16 | Precision-recall curves of every candidate at Stage 1. |
| 17 | Reliability diagrams of the final models before and after calibration, with the number of windows per bin. Bins with fewer than 30 windows are left out. |

## State these in the paper

- **Two sets of scores.** Figures 1–5 use a 0.5 threshold before calibration. Figures 6–14 use calibrated final models
  at their chosen thresholds. That is why fall macro F1 is 0.898 in the tournament and 0.867 in the final model.
- **Thresholds were chosen on the same out-of-fold predictions** that the cross-validation scores use, so those scores
  may be slightly optimistic. The external results do not have this problem.
- **Fall: the 1D-CNN ranks better than Extra-Trees** (Stage 1 AUROC 0.995 vs 0.990, average precision 0.917 vs 0.817).
  Extra-Trees led on macro F1 at a 0.5 threshold, which was the selection rule. State that rule in the paper.
- **Binary confusion matrices** use the saved sensitivity and specificity, which give whole-number counts and reproduce the
  saved macro F1 and PPV. The activity matrix is counted directly from the predictions.
- **Curves in figures 9, 10 and 17** use calibration refitted by the script. Subjects with equal window counts can fall into
  different calibration folds on another computer, so recomputed values differ slightly from the saved ones (at most 0.001
  AUROC and 0.003 macro F1). Printed scores and operating points are the saved ones. AUROC intervals and the average
  precision in figure 10 come from the refitted scores.
- **Still not available:** full curves on the external datasets and loss per epoch, because training did not save them.
