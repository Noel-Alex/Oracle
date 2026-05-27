from benchmark_bible_ingestion import batch_items, extract_embedding_vectors, extract_gliner_entities_count


def test_batch_items_preserves_order_and_tail_batch() -> None:
    items = list(range(10))

    batches = list(batch_items(items, 4))

    assert batches == [items[0:4], items[4:8], items[8:10]]


def test_extract_gliner_entities_count_sums_all_batch_results() -> None:
    payload = {
        "results": [
            {"text_index": 0, "entities": [{"text": "Moses"}, {"text": "Egypt"}]},
            {"text_index": 1, "entities": [{"text": "David"}]},
            {"text_index": 2, "entities": []},
        ]
    }

    assert extract_gliner_entities_count(payload) == 3


def test_extract_embedding_vectors_supports_plain_tei_response() -> None:
    payload = [[0.1, 0.2], [0.3, 0.4]]

    assert extract_embedding_vectors(payload) == payload


def test_extract_embedding_vectors_supports_openai_style_response() -> None:
    payload = {
        "data": [
            {"embedding": [0.1, 0.2]},
            {"embedding": [0.3, 0.4]},
        ]
    }

    assert extract_embedding_vectors(payload) == [[0.1, 0.2], [0.3, 0.4]]
