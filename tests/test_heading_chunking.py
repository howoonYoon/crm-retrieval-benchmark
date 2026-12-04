import unittest
from pathlib import Path

from evaluation.retrieval.heading_chunking import build_heading_documents, page_headings, split_passage


class HeadingChunkingTests(unittest.TestCase):
    def test_section_heading_splits_flat_pdf_text_and_preserves_parent_evidence(self):
        heading = "Create a Filtered Data Extension"
        before = " ".join(["import field details"] * 15) + " "
        after = heading + " " + " ".join(["select the data source"] * 15)
        document = {"doc_id": "pdf-1", "title": "Import Fields", "text": before + after}
        headings = page_headings(f"Import Results\n{heading}\nA paragraph about this task.")

        chunks = split_passage(document, headings)

        self.assertEqual([chunk["parent_doc_id"] for chunk in chunks], ["pdf-1", "pdf-1"])
        self.assertEqual(chunks[1]["title"], heading)
        self.assertEqual(chunks[1]["section"], heading)
        self.assertEqual("".join(chunk["text"] for chunk in chunks), document["text"])
        self.assertEqual(split_passage(document, headings, min_section_words=100), [document])

    def test_html_passage_does_not_require_pdf_cache(self):
        document = {"doc_id": "html-1", "document_type": "html", "section": "Setup"}
        self.assertEqual(build_heading_documents([document], Path("unused-pdf-cache")), [document])
