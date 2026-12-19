"""Regression tests for the full-text half of pgvector hybrid search.

``PgvectorClient.hybrid_search`` filtered the full-text side with
``plainto_tsquery('simple', :query)``, which ANDs every word of the query. The queries the model
writes for ``query_knowledge_files`` are six to ten words long, so a chunk had to contain every
one of them, stop words included, and the full-text side returned nothing or almost nothing
(issue #36747).

The statement now treats the query words as alternatives and keeps the chunks that match at
least two of them (one for a single-word query), ranked by how many words matched.

The tests run the SQL against PostgreSQL. Set ``OPEN_WEBUI_TEST_PGVECTOR_URL`` to a disposable
database, for example ``postgresql+psycopg://postgres:test@localhost:5432/openwebui_test``; they
are skipped when it is not set.
"""

from __future__ import annotations

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from open_webui.retrieval.vector.dbs.pgvector import PgvectorClient

DATABASE_URL = os.getenv('OPEN_WEBUI_TEST_PGVECTOR_URL')

pytestmark = pytest.mark.skipif(
    not DATABASE_URL,
    reason='set OPEN_WEBUI_TEST_PGVECTOR_URL to a PostgreSQL database to run these tests',
)

COLLECTION = 'hybrid_search_test'

# The chunks and the query from issue #36747: the query has eight words and only `l3141-5` shares
# more than two of them; `other` shares none; `one_lexeme` shares a single word (`maladie`).
CHUNKS = {
    'l3141-5': (
        'Sont considérées comme périodes de travail effectif pour la détermination de la durée du congé : '
        "les périodes pendant lesquelles l'exécution du contrat de travail est suspendue pour cause d'arrêt "
        "de travail lié à un accident ou une maladie d'origine non professionnelle."
    ),
    'l3141-3': (
        'Le salarié a droit à un congé de deux jours et demi ouvrables par mois de travail effectif chez le '
        'même employeur.'
    ),
    'l1226-1': (
        "Tout salarié ayant une année d'ancienneté dans l'entreprise bénéficie, en cas d'absence au travail "
        "justifiée par l'incapacité résultant de maladie ou d'accident, d'une indemnité complémentaire."
    ),
    'other': ('La déclaration de TVA est déposée chaque mois par les entreprises soumises au régime réel normal.'),
    'one_lexeme': 'Une maladie passagère.',
}
QUERY = 'congés payés acquis pendant un arrêt maladie salarié'


@pytest.fixture
def client():
    engine = create_engine(DATABASE_URL)
    session = sessionmaker(bind=engine)()
    with engine.begin() as connection:
        connection.execute(text('DROP TABLE IF EXISTS document_chunk'))
        connection.execute(
            text(
                'CREATE TABLE document_chunk ('
                'id text PRIMARY KEY, collection_name text NOT NULL, text text, vmetadata jsonb)'
            )
        )
        for chunk_id, chunk_text in CHUNKS.items():
            connection.execute(
                text(
                    'INSERT INTO document_chunk (id, collection_name, text, vmetadata) '
                    "VALUES (:id, :collection_name, :chunk_text, '{}'::jsonb)"
                ),
                {'id': chunk_id, 'collection_name': COLLECTION, 'chunk_text': chunk_text},
            )
        connection.execute(
            text(
                'CREATE INDEX idx_document_chunk_text_search ON document_chunk '
                "USING GIN (to_tsvector('simple', coalesce(text, '')))"
            )
        )

    pgvector_client = PgvectorClient.__new__(PgvectorClient)
    pgvector_client.session = session
    try:
        yield pgvector_client
    finally:
        session.close()
        engine.dispose()


def hybrid_ids(client, query: str) -> list[str]:
    result = client.hybrid_search(
        collection_name=COLLECTION,
        query=query,
        vectors=[],
        limit=10,
        hybrid_bm25_weight=1.0,
    )
    assert result is not None
    return result.ids[0]


def test_query_words_are_matched_as_alternatives_instead_of_all_at_once(client):
    ids = hybrid_ids(client, QUERY)

    assert ids[0] == 'l3141-5'
    assert set(ids) == {'l3141-5', 'l1226-1', 'l3141-3'}


def test_a_chunk_matching_only_one_query_word_is_left_out(client):
    ids = hybrid_ids(client, QUERY)

    assert 'one_lexeme' not in ids
    assert 'other' not in ids


def test_single_word_query_keeps_matching_that_word(client):
    ids = hybrid_ids(client, 'maladie')

    assert set(ids) == {'l3141-5', 'l1226-1', 'one_lexeme'}


def test_query_without_words_returns_no_matches(client):
    ids = hybrid_ids(client, '!!! ???')

    assert ids == []
