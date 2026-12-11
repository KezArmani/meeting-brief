# Step 6 · Evaluate five meetings

Run each sample twice. The **transcript** path measures extraction from a known script. The **audio** path measures transcription plus extraction. Comparing the two helps explain why a task was missed or an owner was misidentified.

## 1. Prepare the references

The five source scripts are in `samples/meeting-transcripts.md`. The corresponding MP3s are in `samples/audio`. The existing JSON in `samples/meeting-minutes.json` provides draft references with five summaries, seven decisions and 23 actions. It is used for review. The API receives the selected input and meeting title.

Read or listen to each source, then write or revise its reference summary in your own words to meet the brief's human-written reference requirement. Check the decision and action labels before seeing the generated results. Choose how much timing detail you expect the extractor to preserve. For example, Daniel proposes meeting the morning team **ten minutes before the stock count** around **00:52–00:59**, while the draft says **before the Thursday count**. Keep your grading policy consistent across both input paths.

| Meeting | Detail to check against the source |
|---|---|
| Customer Portal Launch | Ben sends Leah the list by Friday noon. Leah is the recipient. The launch is limited to 50 existing customers. |
| Stock Count Pilot | Grace prints the labels and puts them up before Thursday. Daniel books the scanners and offers to show the morning team how to use them. |
| Training Rollout | The two training sessions are each 30 minutes. Marcus sends Hannah the attendance record by Friday next week. |
| Dashboard Release | Jack publishes after Ethan confirms the totals. The live-data agenda follow-up has no named owner. |
| Supplier Renewal | Hugo calls the supplier tomorrow and obtains the offer in writing by Friday. The team agrees to seek an extension. |

## 2. Capture the results

Leave the Step 5 backend running. Open a second PowerShell window in the extracted Step 6 `meeting_brief` folder:

```powershell
py -m pip install "httpx>=0.27,<1"
py evaluate.py run --mode both
py evaluate.py prepare --mode both
```

The first evaluation command submits the five scripts and five MP3s using FastAPI. It uses the running worker's Groq key. The script stores the meeting ID as soon as the API accepts it, then follows the job until the completed brief is saved. If a job is still processing when the script times out, rerun the command to resume polling with the same ID. For a terminal failure, check the reported error. Use `--retry-failed` with the next run once the problem is resolved to resubmit failed cases. Completed runs are reused. Use a new `--out` folder if you want to compare a different model or prompt.

For a quicker first pass, use `--mode transcript` in all three commands and a separate `--out evaluation_results_text` folder. Use `--mode both` in the standard folder when you are ready for the paired comparison.

## 3. Review the generated briefs

Open `evaluation_results/review_packet.md` to read the expected and generated summaries and numbered items. The audio section also shows Whisper's transcript. Open the two CSVs in Excel or a text editor and save them as CSV with their original headers and IDs.

| File | What to enter |
|---|---|
| `items_to_review.csv` | In `reference_match`, enter the matching reference ID, such as `D1` for a decision or `A1` for an action. Use `extra` for an unsupported item or `duplicate` for a repeated item. Use each reference ID once per meeting and path. |
| `items_to_review.csv` | For matched actions, fill `owner_correct` and `deadline_correct` with `yes` or `no`. Count equivalent phrasing as correct. If the source leaves a field unstated, a missing value is correct. |
| `summaries_to_review.csv` | Give factuality and coverage separate scores of 0, 1 or 2. Note the most important error or omission. |

**Factuality** scores whether the summary's claims are supported. Give **2** for all material claims supported, **1** for one or more minor inaccuracies with no materially wrong claim, and **0** for any materially false or unsupported claim.

**Coverage** scores whether the summary captures the main outcome and important conditions. Give **2** for both, **1** for a partial account, and **0** if it misses or reverses the main outcome.

Match decisions and tasks by meaning. A recognisable task can match even if its owner or deadline is wrong. Score those fields separately. For a split or combined item, choose the closest unused match and explain the difference in `notes`. The scorer uses one-to-one matching. An important unpaired reference counts as missed under this rubric.

For audio errors, compare with the original script and the Whisper transcript. For example, if Whisper has “Friday noon” but the brief says “Monday”, note that as an extraction error. If the time is already wrong in Whisper's text, record the transcription error.

## 4. Generate the report

```powershell
py evaluate.py report --mode both
```

Open `evaluation_results/evaluation_report.md`. Precision measures how many generated items matched a reference. Recall measures how many reference items were found. F1 balances those rates. The report also shows owner and deadline accuracy among matched tasks, actual counts by meeting, summary scores and notes on mistakes. A task the model skipped reduces action recall. It is outside the denominator for owner and deadline accuracy.

Use one concrete correct example and one error or omission when you discuss the results. These five recordings are short, scripted meetings. The results provide evidence for this sample and leave long, noisy or overlapping speech for a separate evaluation.
