import docx

doc = docx.Document(r"E:\DATN\Báo cáo tuần 8.docx")
print("Paragraphs:", len(doc.paragraphs))
print("Tables:", len(doc.tables))
for i, t in enumerate(doc.tables):
    print(f"Table {i+1}: {len(t.rows)} rows, {len(t.columns)} cols")
