# Sentence Cluster Studio

A local sentence clustering app that accepts CSV, XLSX, or TXT files, displays clustered results, and exports the clustered output as an Excel workbook.

## Run

```powershell
& "C:\Users\Shaurya Rt\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe" app.py
```

Open `http://127.0.0.1:8765`.

## Input

- CSV: one primary column of sentences, with or without a header.
- XLSX: one primary column of sentences, with or without a header such as `Sentence` or `Text`.
- TXT: sentences separated by periods, question marks, exclamation marks, or new lines.
