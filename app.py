from __future__ import annotations

import csv
import io
import json
import math
import re
import tempfile
import uuid
from collections import Counter, defaultdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook


ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
EXPORTS = ROOT / "exports"
EXPORTS.mkdir(exist_ok=True)

STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has",
    "have", "in", "is", "it", "its", "of", "on", "or", "that", "the",
    "this", "to", "was", "were", "will", "with", "we", "you", "your",
}


class UserInputError(ValueError):
    pass


def split_txt_sentences(text: str) -> list[str]:
    parts = re.split(r"[.!?]+|\n+", text)
    return [clean_sentence(part) for part in parts if clean_sentence(part)]


def clean_sentence(value: Any) -> str:
    sentence = str(value or "").strip()
    sentence = re.sub(r"\s+", " ", sentence)
    return sentence


def parse_csv(data: bytes) -> list[str]:
    text = data.decode("utf-8-sig", errors="replace")
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample)
    except csv.Error:
        dialect = csv.excel

    reader = csv.reader(io.StringIO(text), dialect)
    rows = [[clean_sentence(cell) for cell in row] for row in reader]
    rows = [row for row in rows if any(row)]
    if not rows:
        return []

    first_row = [cell.lower() for cell in rows[0]]
    header_keywords = {"sentence", "sentences", "text", "statement", "content"}
    has_header = any(cell in header_keywords for cell in first_row)
    data_rows = rows[1:] if has_header else rows

    non_empty_by_column: defaultdict[int, list[str]] = defaultdict(list)
    for row in data_rows:
        for index, cell in enumerate(row):
            if cell:
                non_empty_by_column[index].append(cell)

    if not non_empty_by_column:
        return []

    column_index = max(non_empty_by_column, key=lambda idx: len(non_empty_by_column[idx]))
    return non_empty_by_column[column_index]


def parse_excel(data: bytes) -> list[str]:
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
        handle.write(data)
        temp_path = Path(handle.name)

    try:
        workbook = load_workbook(temp_path, read_only=True, data_only=True)
        sheet = workbook.active
        rows = [[clean_sentence(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
    finally:
        if "workbook" in locals():
            workbook.close()
        temp_path.unlink(missing_ok=True)

    rows = [row for row in rows if any(row)]
    if not rows:
        return []

    first_row = [cell.lower() for cell in rows[0]]
    header_keywords = {"sentence", "sentences", "text", "statement", "content"}
    has_header = any(cell in header_keywords for cell in first_row)
    data_rows = rows[1:] if has_header else rows

    by_column: defaultdict[int, list[str]] = defaultdict(list)
    for row in data_rows:
        for index, cell in enumerate(row):
            if cell:
                by_column[index].append(cell)

    if not by_column:
        return []

    column_index = max(by_column, key=lambda idx: len(by_column[idx]))
    return by_column[column_index]


def parse_upload(filename: str, data: bytes) -> list[str]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        sentences = parse_csv(data)
    elif suffix in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        sentences = parse_excel(data)
    elif suffix == ".txt":
        sentences = split_txt_sentences(data.decode("utf-8-sig", errors="replace"))
    else:
        raise UserInputError("Please upload a CSV, XLSX, or TXT file.")

    cleaned = []
    seen = set()
    for sentence in sentences:
        sentence = clean_sentence(sentence)
        if len(sentence) < 3:
            continue
        key = sentence.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(sentence)

    if len(cleaned) < 2:
        raise UserInputError("Add at least two readable sentences so clusters can be formed.")
    return cleaned


def tokenize(sentence: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z][a-zA-Z']+", sentence.lower())
    return [token for token in tokens if token not in STOP_WORDS and len(token) > 2]


def build_vectors(sentences: list[str]) -> tuple[list[dict[str, float]], list[str]]:
    tokenized = [tokenize(sentence) for sentence in sentences]
    document_frequency = Counter()
    for tokens in tokenized:
        document_frequency.update(set(tokens))

    total = len(sentences)
    vectors: list[dict[str, float]] = []
    for tokens in tokenized:
        counts = Counter(tokens)
        vector: dict[str, float] = {}
        for token, count in counts.items():
            idf = math.log((1 + total) / (1 + document_frequency[token])) + 1
            vector[token] = (count / max(len(tokens), 1)) * idf
        vectors.append(vector)

    keywords = [", ".join(token for token, _ in Counter(tokens).most_common(5)) for tokens in tokenized]
    return vectors, keywords


def cosine(left: dict[str, float], right: dict[str, float]) -> float:
    common = set(left).intersection(right)
    numerator = sum(left[token] * right[token] for token in common)
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    if not left_norm or not right_norm:
        return 0.0
    return numerator / (left_norm * right_norm)


def target_cluster_count(count: int) -> int:
    if count < 4:
        return count
    if count <= 20:
        return max(2, round(math.sqrt(count)))
    return min(60, max(6, round(math.sqrt(count) * 2.1)))


def minimum_merge_score(count: int) -> float:
    if count <= 30:
        return 0.10
    if count <= 120:
        return 0.085
    return 0.075


def average_vector(indexes: list[int], vectors: list[dict[str, float]]) -> dict[str, float]:
    centroid: defaultdict[str, float] = defaultdict(float)
    for index in indexes:
        for token, value in vectors[index].items():
            centroid[token] += value
    return {token: value / len(indexes) for token, value in centroid.items()}


def cluster_sentences(sentences: list[str]) -> dict[str, Any]:
    vectors, keywords = build_vectors(sentences)
    clusters = [[index] for index in range(len(sentences))]
    target = target_cluster_count(len(sentences))
    merge_floor = minimum_merge_score(len(sentences))
    max_cluster_size = max(4, math.ceil(len(sentences) / target * 2.4))

    while len(clusters) > target:
        best_pair: tuple[int, int] | None = None
        best_score = -1.0
        centroids = [average_vector(cluster, vectors) for cluster in clusters]
        for i in range(len(clusters)):
            for j in range(i + 1, len(clusters)):
                if len(clusters[i]) + len(clusters[j]) > max_cluster_size:
                    continue
                score = cosine(centroids[i], centroids[j])
                if score > best_score:
                    best_score = score
                    best_pair = (i, j)

        if best_pair is None or best_score < merge_floor:
            break
        left, right = best_pair
        clusters[left].extend(clusters[right])
        del clusters[right]

    result_clusters = []
    rows = []
    for cluster_number, indexes in enumerate(sorted(clusters, key=lambda group: group[0]), start=1):
        cluster_keywords = Counter()
        for index in indexes:
            cluster_keywords.update(tokenize(sentences[index]))
        label_terms = [term for term, _ in cluster_keywords.most_common(3)]
        label = " / ".join(label_terms).title() if label_terms else f"Cluster {cluster_number}"
        items = []
        for index in indexes:
            item = {
                "sentence": sentences[index],
                "keywords": keywords[index] or "No strong keywords",
            }
            items.append(item)
            rows.append({
                "Cluster": cluster_number,
                "Cluster Label": label,
                "Sentence": sentences[index],
                "Keywords": item["keywords"],
            })
        result_clusters.append({
            "id": cluster_number,
            "label": label,
            "count": len(items),
            "items": items,
        })

    export_id = write_export(rows)
    return {
        "sentenceCount": len(sentences),
        "clusterCount": len(result_clusters),
        "clusters": result_clusters,
        "downloadUrl": f"/download/{export_id}",
    }


def write_export(rows: list[dict[str, Any]]) -> str:
    export_id = f"{uuid.uuid4().hex}.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Clusters"
    headers = ["Cluster", "Cluster Label", "Sentence", "Keywords"]
    sheet.append(headers)
    for row in rows:
        sheet.append([row[header] for header in headers])

    for column in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in column)
        sheet.column_dimensions[column[0].column_letter].width = min(max(max_length + 2, 14), 70)

    workbook.save(EXPORTS / export_id)
    return export_id


class AppHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path in {"/", "/index.html"}:
            self.serve_file(STATIC / "index.html", "text/html; charset=utf-8")
            return
        if self.path == "/styles.css":
            self.serve_file(STATIC / "styles.css", "text/css; charset=utf-8")
            return
        if self.path == "/app.js":
            self.serve_file(STATIC / "app.js", "application/javascript; charset=utf-8")
            return
        if self.path.startswith("/download/"):
            export_name = self.path.rsplit("/", 1)[-1]
            export_path = EXPORTS / export_name
            if export_path.exists() and export_path.suffix == ".xlsx":
                self.serve_file(export_path, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", download_name="clustered_sentences.xlsx")
                return
        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        if self.path != "/api/cluster":
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        content_type = self.headers.get("Content-Type", "")
        match = re.search(r"boundary=(.+)", content_type)
        if not match:
            self.send_json({"error": "Upload a file using the file picker or drop zone."}, HTTPStatus.BAD_REQUEST)
            return

        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        try:
            filename, data = self.extract_multipart(body, match.group(1).encode())
            sentences = parse_upload(filename, data)
            self.send_json(cluster_sentences(sentences))
        except UserInputError as error:
            self.send_json({"error": str(error)}, HTTPStatus.BAD_REQUEST)
        except Exception:
            self.send_json({"error": "The file could not be processed. Check the format and try again."}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def extract_multipart(self, body: bytes, boundary: bytes) -> tuple[str, bytes]:
        marker = b"--" + boundary
        for part in body.split(marker):
            if b'Content-Disposition:' not in part or b'name="file"' not in part:
                continue
            header, _, payload = part.partition(b"\r\n\r\n")
            filename_match = re.search(rb'filename="([^"]+)"', header)
            if not filename_match:
                raise UserInputError("Choose a file before processing.")
            filename = filename_match.group(1).decode("utf-8", errors="replace")
            return filename, payload.rstrip(b"\r\n-")
        raise UserInputError("Choose a file before processing.")

    def serve_file(self, path: Path, content_type: str, download_name: str | None = None) -> None:
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        if download_name:
            self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: Any) -> None:
        return


def main() -> None:
    server = ThreadingHTTPServer(("127.0.0.1", 8765), AppHandler)
    print("Sentence Cluster Studio is running at http://127.0.0.1:8765")
    server.serve_forever()


if __name__ == "__main__":
    main()
