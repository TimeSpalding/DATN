from pathlib import Path
import docx

REPO_ROOT = Path(__file__).resolve().parents[1]
doc = docx.Document(str(REPO_ROOT / "Báo cáo tuần 8.docx"))
print("Paragraphs:", len(doc.paragraphs))
print("Tables:", len(doc.tables))
for i, t in enumerate(doc.tables):
    print(f"Table {i+1}: {len(t.rows)} rows, {len(t.columns)} cols")
