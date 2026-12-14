import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from retrieval.retrievers import DenseRetriever


class FakeSentenceTransformer:
    document_encode_calls = 0

    def __init__(self, model_name, **_kwargs):
        self.model_name = model_name

    def encode(self, texts, normalize_embeddings, show_progress_bar):
        FakeSentenceTransformer.document_encode_calls += 1
        return np.asarray(
            [[float(index), float(len(text))] for index, text in enumerate(texts)]
        )


class DenseEmbeddingCacheTests(unittest.TestCase):
    def setUp(self):
        FakeSentenceTransformer.document_encode_calls = 0
        self.documents = [
            {
                "doc_id": "doc-1",
                "title": "Routing Address",
                "product_area": "Email-to-Case",
                "section": "Setup",
                "text": "Configure and activate the routing address.",
            },
            {
                "doc_id": "doc-2",
                "title": "Case Status",
                "product_area": "Case Management",
                "section": "Status",
                "text": "Review the current Case status.",
            },
        ]

    def test_second_retriever_loads_embeddings_from_disk(self):
        fake_module = types.SimpleNamespace(
            SentenceTransformer=FakeSentenceTransformer
        )

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)

            with patch.dict(sys.modules, {"sentence_transformers": fake_module}):
                first = DenseRetriever(
                    self.documents,
                    model_name="fixture-model",
                    cache_dir=cache_dir,
                )
                second = DenseRetriever(
                    self.documents,
                    model_name="fixture-model",
                    cache_dir=cache_dir,
                )

            self.assertEqual(FakeSentenceTransformer.document_encode_calls, 1)
            self.assertEqual(first.cache_path, second.cache_path)
            self.assertTrue(first.cache_path.exists())
            np.testing.assert_array_equal(first.embeddings, second.embeddings)

    def test_corpus_change_creates_a_new_cache(self):
        fake_module = types.SimpleNamespace(
            SentenceTransformer=FakeSentenceTransformer
        )

        with tempfile.TemporaryDirectory() as directory:
            cache_dir = Path(directory)
            changed_documents = [dict(document) for document in self.documents]
            changed_documents[0]["text"] = "Updated routing instructions."

            with patch.dict(sys.modules, {"sentence_transformers": fake_module}):
                first = DenseRetriever(
                    self.documents,
                    model_name="fixture-model",
                    cache_dir=cache_dir,
                )
                changed = DenseRetriever(
                    changed_documents,
                    model_name="fixture-model",
                    cache_dir=cache_dir,
                )

            self.assertNotEqual(first.cache_path, changed.cache_path)
            self.assertEqual(FakeSentenceTransformer.document_encode_calls, 2)


if __name__ == "__main__":
    unittest.main()
