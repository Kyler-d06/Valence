# First Review — a small, synthetic Valence example

These three fictional input files are supplied solely to demonstrate the current public release. They contain no personal or company data.

## 1. Start with a clean local workspace

Use a fresh copy of the public Valence source on a nonsynchronized fixed local drive and install Python 3.14 as described in the [main README](../../README.md). In PowerShell, from the distribution's root:

```powershell
$sample = Join-Path $HOME "Valence-Synthetic-FirstReview"
if (Test-Path -LiteralPath $sample) { throw "Choose a new, empty local sample folder." }
New-Item -ItemType Directory -Path $sample
Copy-Item -LiteralPath ".\examples\first-review\inputs\manual.txt" -Destination $sample
Copy-Item -LiteralPath ".\examples\first-review\inputs\stock.csv" -Destination $sample
Copy-Item -LiteralPath ".\examples\first-review\inputs\prices.csv" -Destination $sample
python -B "Valence Shell Orchestrator/valence_v1/open_center.py" --workspace $sample --name "First Review"
```

Choose a different absolute ordinary local folder if your home directory is synchronized or redirected. The command registers an exact workspace for metadata selection; it does not grant a content read. If you already have a workspace mapping in that source copy, the command will refuse to replace it. Use a fresh copy or an existing approved sample workspace instead; do not delete or edit a live database just to try this example.

Open the displayed loopback address in your browser. Choose **First Review** in the Project selector. CPU tools are sufficient.

## 2. Find one exact fact in a manual

1. Click **+ Local file or folder**, then **Choose folder**. Select the sample folder and confirm the native metadata-selection prompt.
2. Click **+ Choose files in folder** and select only `manual.txt`. Check that its visible member ordinal is **1**.
3. In the chat box, enter this exact request:

   ```text
   knowledge selected sources 1 field "Inspection interval"
   ```

4. Click **Send**. Review and approve the native review plan, then the separate exact-file read confirmation. Declining prevents the read.
5. Inspect the cited finding. The expected value is **30 days**, from **manual.txt, line 3**. The independent check must agree before the result is presented as a reviewed finding.

You can check the answer by opening the supplied [manual](inputs/manual.txt) yourself. No job starts and no file is modified.

## 3. Calculate a total from two CSV files

1. Select the sample folder again (or remove the existing selected member). Add `stock.csv` first, then `prices.csv` separately. Check that the visible order is **1: stock.csv, 2: prices.csv**. Correct the selection if needed.
2. Enter:

   ```text
   study selected sources 1,2 join item as text one-to-one sum qty * cost
   ```

3. Click **Send**. Review and approve the native plan and each of the two exact-file read confirmations separately.
4. Inspect the reviewed total and line citations. The expected total is **15.75**. Both CSVs are unchanged; the result is not an external submission, a new job, or a financial decision.

Independent arithmetic:

| Item | Quantity | Cost | Extended cost |
| --- | ---: | ---: | ---: |
| bolts | 3 | 1.25 | 3.75 |
| washers | 8 | 0.50 | 4.00 |
| brackets | 2 | 4.00 | 8.00 |
| **Total** | | | **15.75** |

The exact decimal values originate from [stock.csv](inputs/stock.csv) and [prices.csv](inputs/prices.csv). Valence's independent referee must agree with the reviewed computation. A missing approval, changed source, or unsupported request should be held rather than guessed.

These are intentionally small, supported deterministic reviews, not demonstrations of general autonomous AI or local model inference. Close the server with Ctrl+C when you finish.
