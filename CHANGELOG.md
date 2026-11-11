# Changelog

## v1.0.5

- Analyze page batches independently with at most three concurrent model calls, replacing the sequential cumulative-summary chain.
- Merge per-batch summaries by page order in a single text-only call, skipping it for single-batch PDFs.
- Clarify the prompt so classroom exercises and examples are not reported as homework.
- Repair LaTeX and malformed Unicode escapes in model JSON before parsing, including summary-only responses.
- Truncate only the summary in group messages once the text exceeds 1500 characters, keeping homework and links.
- Name uploads `MM月DD日-NN.pdf`, record the client-reported modification time, and always create one content page per upload.
- Add GitHub Actions CI (tests, Ruff) and a release workflow that packages an installable ZIP.
