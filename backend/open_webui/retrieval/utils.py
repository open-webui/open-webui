from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import time
from typing import Any, Awaitable, Optional, Union
from urllib.parse import quote

import aiohttp
import numpy as np
import regex
import requests
import tiktoken
from fastapi import HTTPException
from open_webui.config import (
    EMBEDDING_PREFIX_FIELD_NAME,
    VECTOR_DB,
)
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    AIOHTTP_CLIENT_ALLOW_REDIRECTS,
    AIOHTTP_CLIENT_SESSION_SSL,
    AIOHTTP_CLIENT_TIMEOUT_EMBEDDING,
    BYPASS_RETRIEVAL_ACCESS_CONTROL,
    EMBEDDING_MAX_RETRIES,
    ENABLE_ADMIN_CHAT_ACCESS,
    ENABLE_FORWARD_USER_INFO_HEADERS,
    ENABLE_RETRIEVAL_UNSCOPED_COLLECTIONS,
    MPS_INFERENCE_LOCK,
    OFFLINE_MODE,
    RETRIEVAL_SOURCE_METADATA_KEYS,
    USE_SLIM,
)
from open_webui.models.access_grants import AccessGrants
from open_webui.models.artifacts import Artifacts
from open_webui.models.canvases import Canvases
from open_webui.models.chats import Chats
from open_webui.models.files import SHARED_CHUNK_METADATA_KEYS, Files, filter_embedded_file_metadata
from open_webui.models.folders import Folders
from open_webui.models.knowledge import Knowledges
from open_webui.models.notes import Notes
from open_webui.models.config import Config
from open_webui.models.users import UserModel
from open_webui.retrieval.loaders.base import Document
from open_webui.retrieval.loaders.youtube import YoutubeLoader
from open_webui.retrieval.vector.async_client import ASYNC_VECTOR_DB_CLIENT
from open_webui.retrieval.external import retrieve_external_knowledge
from open_webui.retrieval.vector.factory import get_vector_db_client
from open_webui.retrieval.vector.main import GetResult, SearchResult
from open_webui.retrieval.web.utils import get_web_loader
from open_webui.utils.access_control.artifacts import has_artifact_access
from open_webui.utils.access_control.canvases import has_canvas_access
from open_webui.utils.access_control.files import get_owner_accessible_folder_files, has_access_to_file
from open_webui.utils.access_control.folders import has_folder_access
from open_webui.utils.access_control.notes import has_note_access
from open_webui.utils.canvases import view_canvas
from open_webui.utils.headers import get_json_bearer_headers, include_user_info_headers
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.misc import bm25_scores, get_content_from_message, get_message_list, strict_match_mime_type
from open_webui.utils.secrets import resolve_secret, resolve_secret_sync
from open_webui.utils.session_pool import get_session
from pydantic import BaseModel, ConfigDict

log = logging.getLogger(__name__)


def is_youtube_url(url: str) -> bool:
    youtube_regex = r'^(https?://)?(www\.)?(youtube\.com|youtu\.be)/.+$'
    return re.match(youtube_regex, url) is not None


async def is_media_content_type(content_type: str | None) -> bool:
    content_type = content_type or ''
    stt_supported = await Config.get('audio.stt.supported_content_types', [])
    return content_type.startswith(('image/', 'video/')) or bool(strict_match_mime_type(stt_supported, content_type))


def get_loader(request, url: str, config: dict):
    if is_youtube_url(url):
        return YoutubeLoader(
            url,
            language=config['rag.youtube_loader_language'],
            proxy_url=resolve_secret_sync(config['rag.youtube_loader_proxy_url']),
        )
    return get_web_loader(url, config)


def build_loader_from_config(config: dict):
    """Build a document loader with the shared retrieval settings."""
    from open_webui.retrieval.loaders.main import Loader

    return Loader(config)


def _extract_text_from_binary_response(
    request, response: requests.Response, url: str, config: dict
) -> tuple[str, list]:
    """Download response body to a temp file and extract text using the Loader pipeline."""
    import mimetypes
    import tempfile
    import urllib.parse

    content_type = response.headers.get('Content-Type', '').split(';')[0].strip()

    # Derive filename from URL path, falling back to Content-Disposition or mime guess
    url_path = urllib.parse.urlparse(url).path
    filename = os.path.basename(url_path) if url_path else ''

    if not filename or '.' not in filename:
        # Try Content-Disposition header
        cd = response.headers.get('Content-Disposition', '')
        if 'filename=' in cd:
            filename = cd.split('filename=')[-1].strip('"\'')

    if not filename or '.' not in filename:
        ext = mimetypes.guess_extension(content_type) or ''
        filename = f'download{ext}'
    elif not mimetypes.guess_type(filename)[0] and content_type != 'application/octet-stream':
        # The dot in names like arXiv's 1706.03762 is not an extension.
        filename += mimetypes.guess_extension(content_type) or ''

    suffix = '.' + filename.split('.')[-1].lower() if '.' in filename else ''

    max_size = config['rag.file.max_size']
    max_bytes = int(max_size) * 1024 * 1024 if max_size else 0

    tmp_fd, tmp_path = tempfile.mkstemp(suffix=suffix)
    try:
        downloaded = 0
        # Stream to disk; response.content buffers the whole body in memory first.
        with os.fdopen(tmp_fd, 'wb') as tmp:
            for chunk in response.iter_content(64 * 1024):
                downloaded += len(chunk)
                if max_bytes and downloaded > max_bytes:
                    raise ValueError(ERROR_MESSAGES.FILE_TOO_LARGE(size=f'{max_size} MB'))
                tmp.write(chunk)

        loader = build_loader_from_config(config)
        docs = loader.load(filename, content_type, tmp_path)
        for doc in docs:
            doc.metadata['source'] = url
        content = ' '.join([doc.page_content for doc in docs])
        return content, docs
    finally:
        os.remove(tmp_path)


TEXT_APPLICATION_CONTENT_TYPES = {
    'application/javascript',
    'application/json',
    'application/xml',
    'application/x-javascript',
}


def _is_text_content_type(content_type: str) -> bool:
    """Return True if the content type should be handled by the web loader."""
    ct = content_type.split(';')[0].strip().lower()
    if not ct:
        return True
    if ct.startswith('text/'):
        return True
    if ct in TEXT_APPLICATION_CONTENT_TYPES:
        return True
    return ct.endswith(('+xml', '+json'))


async def get_content_from_url(request, url: str, *, config: dict | None = None) -> tuple[str, list]:
    if config is None:
        config = await Config.get_many(
            'rag.content_extraction_engine',
            'rag.datalab_marker_additional_config',
            'rag.datalab_marker_api_base_url',
            'rag.datalab_marker_api_key',
            'rag.datalab_marker_disable_image_extraction',
            'rag.datalab_marker_force_ocr',
            'rag.datalab_marker_format_lines',
            'rag.datalab_marker_output_format',
            'rag.datalab_marker_paginate',
            'rag.datalab_marker_skip_cache',
            'rag.datalab_marker_strip_existing_ocr',
            'rag.datalab_marker_use_llm',
            'rag.docling_api_key',
            'rag.docling_api_timeout',
            'rag.docling_params',
            'rag.docling_server_url',
            'rag.document_intelligence_endpoint',
            'rag.document_intelligence_key',
            'rag.document_intelligence_model',
            'web.loader.ssl_verification',
            'web.search.exa_api_key',
            'rag.external_document_loader_api_key',
            'rag.external_document_loader_headers',
            'rag.external_document_loader_url',
            'web.loader.external_web_loader_api_key',
            'web.loader.external_web_loader_url',
            'rag.file.max_size',
            'web.loader.firecrawl_api_url',
            'web.loader.firecrawl_api_key',
            'web.loader.firecrawl_timeout',
            'web.search.microsoft_web_iq_api_base_url',
            'web.search.microsoft_web_iq_api_key',
            'web.search.microsoft_web_iq_language',
            'rag.mineru_api_key',
            'rag.mineru_api_mode',
            'rag.mineru_api_timeout',
            'rag.mineru_api_url',
            'rag.mineru_file_extensions',
            'rag.mineru_params',
            'rag.mistral_ocr_api_base_url',
            'rag.mistral_ocr_api_key',
            'rag.mistral_ocr_params',
            'rag.mistral_ocr_use_base64',
            'rag.paddleocr_vl_base_url',
            'rag.paddleocr_vl_token',
            'rag.pdf_extract_images',
            'rag.pdf_loader_mode',
            'web.loader.playwright_timeout',
            'web.loader.playwright_ws_url',
            'web.search.tavily_api_key',
            'web.search.tavily_extract_depth',
            'rag.tika_server_url',
            'rag.tika_server_version',
            'web.loader.concurrent_requests',
            'web.loader.engine',
            'web.loader.timeout',
            'web.search.trust_env',
            'rag.youtube_loader_language',
            'rag.youtube_loader_proxy_url',
        )

    # The rest of this function performs synchronous, blocking work: an SSRF-guarded
    # `requests` probe and a synchronous document loader (`loader.load()`). Run it in a
    # worker thread so the event loop stays free while waiting on network/parsing.
    return await asyncio.to_thread(_get_content_from_url_sync, request, url, config)


def _get_content_from_url_sync(request, url: str, config: dict):
    from open_webui.retrieval.web.utils import WEB_LOADER_HEADERS, validate_url, get_ssrf_safe_requests_session

    # Validate URL before making any request (blocks private IPs, non-HTTP, filter list)
    validate_url(url)

    # Send YouTube URLs directly to YoutubeLoader; probing youtu.be can misclassify its 303 as binary.
    if is_youtube_url(url):
        loader = get_loader(request, url, config)
        docs = loader.load()
        content = ' '.join([doc.page_content for doc in docs])
        return content, docs

    # Streamed GET to check Content-Type without downloading the body.
    # allow_redirects=False prevents redirect-based SSRF: validate_url() above is
    # called on the originally-submitted URL only; following 3xx redirects without
    # re-validation would let an attacker reach private IPs (RFC1918, loopback,
    # cloud-metadata 169.254.169.254) via a public host that redirects internally.
    try:
        # Probe through the connect-time SSRF guard; bare requests.get re-resolves (DNS-rebinding gap).
        session = get_ssrf_safe_requests_session()
        # Match the web loader's request, or sites that block unknown clients make a file look like a web page.
        session.headers = WEB_LOADER_HEADERS
        session.verify = config['web.loader.ssl_verification']
        response = session.get(url, stream=True, timeout=30, allow_redirects=AIOHTTP_CLIENT_ALLOW_REDIRECTS)
        response.raise_for_status()
        content_type = response.headers.get('Content-Type', '')
    except Exception:
        content_type = ''
        response = None

    # Text / HTML / unknown — use the configured web loader
    if response is None or _is_text_content_type(content_type):
        if response is not None:
            response.close()
        loader = get_loader(request, url, config)
        docs = loader.load()
        content = ' '.join([doc.page_content for doc in docs])
        return content, docs

    # Binary content (PDF, DOCX, XLSX, PPTX, etc.) — download and extract
    try:
        return _extract_text_from_binary_response(request, response, url, config)
    finally:
        response.close()


CHUNK_HASH_KEY = '_chunk_hash'


def _content_hash(text: str) -> str:
    """SHA-256 hash of text, used as a stable chunk identifier for RRF dedup."""
    return hashlib.sha256(text.encode()).hexdigest()


def _bm25_search(
    collection_result: GetResult,
    query: str,
    k: int,
    enable_enriched_texts: bool,
) -> list[Document]:
    original_texts = collection_result.documents[0]
    metadatas = [
        {**meta, CHUNK_HASH_KEY: _content_hash(original_texts[idx])}
        for idx, meta in enumerate(collection_result.metadatas[0])
    ]
    bm25_texts = get_enriched_texts(collection_result) if enable_enriched_texts else original_texts
    # regex's \w keeps combining marks attached, unlike re's.
    corpus = [regex.findall(r'\w+', text.casefold()) for text in bm25_texts]
    scores = bm25_scores(corpus, regex.findall(r'\w+', query.casefold()))
    ranked = sorted(range(len(bm25_texts)), key=scores.__getitem__, reverse=True)[:k]
    return [Document(page_content=original_texts[idx], metadata=metadatas[idx]) for idx in ranked]


async def _vector_search(collection_name: str, query: str, embedding_function: Any, k: int) -> list[Document]:
    embedding = await embedding_function(query, await Config.get('rag.embedding_query_prefix'))
    result = await ASYNC_VECTOR_DB_CLIENT.search(
        collection_name=collection_name,
        vectors=[embedding],
        limit=k,
    )
    return _search_result_to_documents(result)


def query_doc(collection_name: str, query_embedding: list[float], k: int, user: UserModel = None):
    log.debug('query_doc:doc %s', collection_name)
    result = get_vector_db_client().search(
        collection_name=collection_name,
        vectors=[query_embedding],
        limit=k,
    )

    if result:
        log.debug('query_doc:result %s %s', result.ids, result.metadatas)

    return result


def get_doc(collection_name: str, user: UserModel = None):
    try:
        log.debug('get_doc:doc %s', collection_name)
        result = get_vector_db_client().get(collection_name=collection_name)

        if result:
            log.debug('query_doc:result %s %s', result.ids, result.metadatas)

        return result
    except Exception as e:
        log.exception(f'Error getting doc {collection_name}: {e}')
        raise e


def get_enriched_texts(collection_result: GetResult) -> list[str]:
    enriched_texts = []
    for idx, text in enumerate(collection_result.documents[0]):
        metadata = collection_result.metadatas[0][idx]
        metadata_parts = [text]

        # Add filename (repeat twice for extra weight in BM25 scoring)
        if metadata.get('name'):
            filename = metadata['name']
            filename_tokens = filename.replace('_', ' ').replace('-', ' ').replace('.', ' ')
            metadata_parts.append(f'Filename: {filename} {filename_tokens} {filename_tokens}')

        # Add title if available
        if metadata.get('title'):
            metadata_parts.append(f'Title: {metadata["title"]}')

        # Add document section headings if available (from markdown splitter)
        if metadata.get('headings') and isinstance(metadata['headings'], list):
            headings = ' > '.join(str(h) for h in metadata['headings'])
            metadata_parts.append(f'Section: {headings}')

        # Add source URL/path if available
        if metadata.get('source'):
            metadata_parts.append(f'Source: {metadata["source"]}')

        # Add snippet for web search results
        if metadata.get('snippet'):
            metadata_parts.append(f'Snippet: {metadata["snippet"]}')

        enriched_texts.append(' '.join(metadata_parts))

    return enriched_texts


def _search_result_to_documents(result: SearchResult | None) -> list[Document]:
    ids = result.ids[0] if result and result.ids else []
    metadatas = result.metadatas[0] if result and result.metadatas else []
    documents = result.documents[0] if result and result.documents else []
    distances = result.distances[0] if result and result.distances else []

    docs = []
    for idx in range(len(ids)):
        document = documents[idx]
        metadata = dict(metadatas[idx] or {})
        metadata[CHUNK_HASH_KEY] = _content_hash(document)
        if idx < len(distances):
            metadata.setdefault('score', distances[idx])
        docs.append(Document(metadata=metadata, page_content=document))
    return docs


def _supports_native_hybrid_search() -> bool:
    supports_hybrid_search = getattr(ASYNC_VECTOR_DB_CLIENT, 'supports_hybrid_search', None)
    if supports_hybrid_search is not None:
        return bool(supports_hybrid_search)
    return callable(getattr(ASYNC_VECTOR_DB_CLIENT, 'hybrid_search', None))


def _distance_sort_key(item: tuple[float | None, Any, Any]) -> float:
    return float('-inf') if item[0] is None else item[0]


def _reciprocal_rank_fusion(doc_lists: list[list[Document]], weights: list[float]) -> list[Document]:
    rank_constant = 60
    rrf_scores = {}
    unique_docs = {}
    for doc_list, weight in zip(doc_lists, weights):
        for rank, doc in enumerate(doc_list, start=1):
            doc_hash = doc.metadata[CHUNK_HASH_KEY]
            rrf_scores[doc_hash] = rrf_scores.get(doc_hash, 0.0) + weight / (rank + rank_constant)
            unique_docs.setdefault(doc_hash, doc)
    return [unique_docs[doc_hash] for doc_hash in sorted(rrf_scores, key=rrf_scores.__getitem__, reverse=True)]


async def query_doc_with_native_hybrid_search(
    collection_name: str,
    query: str,
    embedding_function,
    k: int,
    reranking_function,
    k_reranker: int,
    r: float,
    hybrid_bm25_weight: float,
) -> Optional[dict]:
    try:
        if not await asyncio.to_thread(_supports_native_hybrid_search):
            return None

        query_vectors = []
        if hybrid_bm25_weight < 1:
            query_vectors = [await embedding_function(query, await Config.get('rag.embedding_query_prefix'))]

        result = await ASYNC_VECTOR_DB_CLIENT.hybrid_search(
            collection_name=collection_name,
            query=query,
            vectors=query_vectors,
            limit=k,
            hybrid_bm25_weight=hybrid_bm25_weight,
        )
        if result is None:
            return None

        documents = _search_result_to_documents(result)
        if not documents:
            return {'distances': [[]], 'documents': [[]], 'metadatas': [[]]}

        compressor = RerankCompressor(
            embedding_function=embedding_function,
            top_n=k_reranker,
            reranking_function=reranking_function,
            r_score=r,
        )
        compressed = await compressor.acompress_documents(documents, query)

        distances = [d.metadata.get('score') for d in compressed]
        documents = [d.page_content for d in compressed]
        metadatas = [d.metadata for d in compressed]

        if k < k_reranker:
            sorted_items = sorted(zip(distances, documents, metadatas), key=_distance_sort_key, reverse=True)
            sorted_items = sorted_items[:k]

            if sorted_items:
                distances, documents, metadatas = map(list, zip(*sorted_items))
            else:
                distances, documents, metadatas = [], [], []

        return {
            'distances': [distances],
            'documents': [documents],
            'metadatas': [metadatas],
        }
    except HTTPException:
        raise
    except Exception as e:
        log.debug('Native hybrid search failed for %s, falling back to legacy hybrid search: %s', collection_name, e)
        return None


async def query_doc_with_hybrid_search(
    collection_name: str,
    collection_result: Optional[GetResult],
    query: str,
    embedding_function,
    k: int,
    reranking_function,
    k_reranker: int,
    r: float,
    hybrid_bm25_weight: float,
    enable_enriched_texts: bool = False,
    native_hybrid_search: bool = True,
) -> dict:
    if native_hybrid_search and not enable_enriched_texts:
        native_result = await query_doc_with_native_hybrid_search(
            collection_name=collection_name,
            query=query,
            embedding_function=embedding_function,
            k=k,
            reranking_function=reranking_function,
            k_reranker=k_reranker,
            r=r,
            hybrid_bm25_weight=hybrid_bm25_weight,
        )
        if native_result is not None:
            return native_result

    if collection_result is None:
        collection_result = await ASYNC_VECTOR_DB_CLIENT.get(collection_name=collection_name)

    # First check if collection_result has the required attributes
    if (
        not collection_result
        or not hasattr(collection_result, 'documents')
        or not hasattr(collection_result, 'metadatas')
    ):
        log.warning(f'query_doc_with_hybrid_search:no_docs {collection_name}')
        return {'documents': [], 'metadatas': [], 'distances': []}

    # Now safely check the documents content after confirming attributes exist
    if not collection_result.documents or len(collection_result.documents) == 0 or not collection_result.documents[0]:
        log.warning(f'query_doc_with_hybrid_search:no_docs {collection_name}')
        return {'documents': [], 'metadatas': [], 'distances': []}

    log.debug('query_doc_with_hybrid_search:doc %s', collection_name)

    # Use CHUNK_HASH_KEY for dedup so enriched BM25 texts don't defeat RRF
    if hybrid_bm25_weight <= 0:
        tasks = [_vector_search(collection_name, query, embedding_function, k)]
        weights = [1.0]
    elif hybrid_bm25_weight >= 1:
        tasks = [asyncio.to_thread(_bm25_search, collection_result, query, k, enable_enriched_texts)]
        weights = [1.0]
    else:
        tasks = [
            asyncio.to_thread(_bm25_search, collection_result, query, k, enable_enriched_texts),
            _vector_search(collection_name, query, embedding_function, k),
        ]
        weights = [hybrid_bm25_weight, 1.0 - hybrid_bm25_weight]

    doc_lists = await asyncio.gather(*tasks)
    fused_docs = _reciprocal_rank_fusion(doc_lists, weights)

    compressor = RerankCompressor(
        embedding_function=embedding_function,
        top_n=k_reranker,
        reranking_function=reranking_function,
        r_score=r,
    )

    result = await compressor.acompress_documents(fused_docs, query)

    distances = [doc.metadata.get('score') for doc in result]
    documents = [doc.page_content for doc in result]
    metadatas = [doc.metadata for doc in result]

    # retrieve only min(k, k_reranker) items, sort and cut by distance if k < k_reranker
    if k < k_reranker:
        sorted_items = sorted(zip(distances, documents, metadatas), key=_distance_sort_key, reverse=True)
        sorted_items = sorted_items[:k]

        if sorted_items:
            distances, documents, metadatas = map(list, zip(*sorted_items))
        else:
            distances, documents, metadatas = [], [], []

    result = {
        'distances': [distances],
        'documents': [documents],
        'metadatas': [metadatas],
    }

    log.debug('query_doc_with_hybrid_search:result %s %s', result['metadatas'], result['distances'])
    return result


def merge_get_results(get_results: list[dict]) -> dict:
    # Initialize lists to store combined data
    combined_documents = []
    combined_metadatas = []
    combined_ids = []

    for data in get_results:
        combined_documents.extend(data['documents'][0])
        combined_metadatas.extend(data['metadatas'][0])
        combined_ids.extend(data['ids'][0])

    # Create the output dictionary
    result = {
        'documents': [combined_documents],
        'metadatas': [combined_metadatas],
        'ids': [combined_ids],
    }

    return result


def merge_and_sort_query_results(query_results: list[dict], k: int) -> dict:
    # Initialize lists to store combined data
    combined = dict()  # To store documents with unique document hashes

    for data in query_results:
        if (
            len(data.get('distances', [])) == 0
            or len(data.get('documents', [])) == 0
            or len(data.get('metadatas', [])) == 0
        ):
            continue

        distances = data['distances'][0]
        documents = data['documents'][0]
        metadatas = data['metadatas'][0]

        for distance, document, metadata in zip(distances, documents, metadatas):
            if isinstance(document, str):
                doc_hash = (metadata or {}).get(CHUNK_HASH_KEY) or _content_hash(document)

                if doc_hash not in combined:
                    combined[doc_hash] = (distance, document, metadata)
                    continue  # if doc is new, no further comparison is needed

                # if doc is alredy in, but new distance is better, update
                existing_distance = combined[doc_hash][0]
                if distance is not None and (existing_distance is None or distance > existing_distance):
                    combined[doc_hash] = (distance, document, metadata)

    combined = list(combined.values())
    # Sort the list based on distances
    combined.sort(key=_distance_sort_key, reverse=True)

    # Slice to keep only the top k elements
    sorted_distances, sorted_documents, sorted_metadatas = zip(*combined[:k]) if combined else ([], [], [])

    # Create and return the output dictionary
    return {
        'distances': [list(sorted_distances)],
        'documents': [list(sorted_documents)],
        'metadatas': [list(sorted_metadatas)],
    }


def get_all_items_from_collections(collection_names: list[str]) -> dict:
    results = []

    for collection_name in collection_names:
        if collection_name:
            try:
                result = get_doc(collection_name=collection_name)
                if result is not None:
                    results.append(result.model_dump())
            except Exception as e:
                log.exception(f'Error when querying the collection: {e}')
        else:
            pass

    return merge_get_results(results)


async def query_collection(
    request,
    collection_names: list[str],
    queries: list[str],
    embedding_function,
    k: int,
    user: UserModel | None = None,
) -> dict:
    collection_names = list(dict.fromkeys(collection_names))
    config = await Config.get_many(
        'rag.enable_hybrid_search',
        'rag.embedding_query_prefix',
        'rag.top_k_reranker',
        'rag.relevance_threshold',
        'rag.hybrid_bm25_weight',
        'rag.enable_hybrid_search_enriched_texts',
    )
    # When request is provided, try hybrid search + reranking if enabled
    if request and config.get('rag.enable_hybrid_search'):
        try:
            reranking_function = await get_app_reranking_function(request.app, user)
            return await query_collection_with_hybrid_search(
                collection_names=collection_names,
                queries=queries,
                embedding_function=embedding_function,
                k=k,
                reranking_function=reranking_function,
                k_reranker=config.get('rag.top_k_reranker'),
                r=config.get('rag.relevance_threshold'),
                hybrid_bm25_weight=config.get('rag.hybrid_bm25_weight'),
                enable_enriched_texts=config.get('rag.enable_hybrid_search_enriched_texts'),
            )
        except HTTPException:
            raise
        except Exception as e:
            log.debug('Hybrid search failed, falling back to vector search: %s', e)

    results = []
    last_error = None
    failed_collection_names = set()

    def process_query_collection(collection_name, query_embedding):
        try:
            if collection_name:
                result = query_doc(
                    collection_name=collection_name,
                    k=k,
                    query_embedding=query_embedding,
                )
                if result is not None:
                    return result.model_dump(), None, collection_name
            return None, None, collection_name
        except HTTPException:
            raise
        except Exception as e:
            return None, e, collection_name

    # Sanitize: filter out None/empty queries to prevent embedding crashes
    # (e.g. when get_last_user_message returns None)
    queries = [q for q in queries if q]
    if not queries:
        log.warning('query_collection: all queries were None or empty, returning empty results')
        return {'distances': [[]], 'documents': [[]], 'metadatas': [[]]}

    # Generate all query embeddings (in one call)
    query_embeddings = await embedding_function(queries, prefix=config['rag.embedding_query_prefix'])
    log.debug('query_collection: processing %s queries across %s collections', len(queries), len(collection_names))

    task_results = await asyncio.gather(
        *[
            asyncio.to_thread(process_query_collection, collection_name, query_embedding)
            for query_embedding in query_embeddings
            for collection_name in collection_names
        ]
    )

    for result, err, collection_name in task_results:
        if err is not None:
            last_error = err
            failed_collection_names.add(collection_name)
        elif result is not None:
            results.append(result)

    if failed_collection_names:
        log.error(
            'query_collection: %s collection(s) had failing queries: %s',
            len(failed_collection_names),
            ', '.join(sorted(failed_collection_names)),
            exc_info=last_error,
        )

    return merge_and_sort_query_results(results, k=k)


async def query_collection_with_hybrid_search(
    collection_names: list[str],
    queries: list[str],
    embedding_function,
    k: int,
    reranking_function,
    k_reranker: int,
    r: float,
    hybrid_bm25_weight: float,
    enable_enriched_texts: bool = False,
) -> dict:
    collection_names = list(dict.fromkeys(collection_names))
    results = []
    last_error = None
    failed_collection_names = set()

    if not enable_enriched_texts:

        async def process_native_query(collection_name, query):
            result = await query_doc_with_native_hybrid_search(
                collection_name=collection_name,
                query=query,
                embedding_function=embedding_function,
                k=k,
                reranking_function=reranking_function,
                k_reranker=k_reranker,
                r=r,
                hybrid_bm25_weight=hybrid_bm25_weight,
            )
            return result

        native_task_results = await asyncio.gather(
            *[process_native_query(collection_name, query) for collection_name in collection_names for query in queries]
        )
        if native_task_results and all(result is not None for result in native_task_results):
            return merge_and_sort_query_results(native_task_results, k=k)

    # Fetch collections concurrently once, then reuse the results across queries and documents.
    log.debug(
        'query_collection_with_hybrid_search: prefetching %d collections',
        len(collection_names),
    )

    async def _fetch_collection(name: str):
        try:
            return name, await ASYNC_VECTOR_DB_CLIENT.get(collection_name=name)
        except HTTPException:
            raise
        except Exception as e:
            log.exception(f'Failed to fetch collection {name}: {e}')
            failed_collection_names.add(name)
            return name, None

    collection_results = dict(await asyncio.gather(*(_fetch_collection(name) for name in collection_names)))

    log.debug('Starting hybrid search for %s queries in %s collections...', len(queries), len(collection_names))

    async def process_query(collection_name, query):
        try:
            result = await query_doc_with_hybrid_search(
                collection_name=collection_name,
                collection_result=collection_results[collection_name],
                query=query,
                embedding_function=embedding_function,
                k=k,
                reranking_function=reranking_function,
                k_reranker=k_reranker,
                r=r,
                hybrid_bm25_weight=hybrid_bm25_weight,
                enable_enriched_texts=enable_enriched_texts,
                native_hybrid_search=False,
            )
            return result, None, collection_name
        except Exception as e:
            return None, e, collection_name

    # Prepare tasks for all collections and queries
    # Avoid running any tasks for collections that failed to fetch data (have assigned None)
    tasks = [
        (collection_name, query)
        for collection_name in collection_names
        if collection_results[collection_name] is not None
        for query in queries
    ]

    # Run all queries in parallel using asyncio.gather
    task_results = await asyncio.gather(*[process_query(collection_name, query) for collection_name, query in tasks])

    for result, err, collection_name in task_results:
        if err is not None:
            last_error = err
            failed_collection_names.add(collection_name)
        elif result is not None:
            results.append(result)

    if failed_collection_names:
        log.error(
            'query_collection_with_hybrid_search: %s collection(s) had failing queries: %s',
            len(failed_collection_names),
            ', '.join(sorted(failed_collection_names)),
            exc_info=last_error,
        )

    if failed_collection_names and not results:
        raise Exception('Hybrid search failed for all collections. Using Non-hybrid search as fallback.')

    return merge_and_sort_query_results(results, k=k)


EMBEDDING_RETRY_STATUS_CODES = {429, 500, 502, 503, 504}


def generate_openai_batch_embeddings(
    model: str,
    texts: list[str],
    url: str = 'https://api.openai.com/v1',
    key: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('generate_openai_batch_embeddings:model %s batch size: %s', model, len(texts))
    json_data = {'input': texts, 'model': model}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        json_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    headers = get_json_bearer_headers(key)
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)

    r = requests.post(
        f'{url}/embeddings',
        headers=headers,
        json=json_data,
    )
    r.raise_for_status()
    data = r.json()
    if 'data' in data:
        return [elem['embedding'] for elem in data['data']]
    else:
        raise ValueError("Unexpected OpenAI embeddings response: missing 'data' key")


async def agenerate_openai_batch_embeddings(
    model: str,
    texts: list[str],
    url: str = 'https://api.openai.com/v1',
    key: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('agenerate_openai_batch_embeddings:model %s batch size: %s', model, len(texts))
    form_data = {'input': texts, 'model': model}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        form_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    headers = get_json_bearer_headers(key)
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)

    session = await get_session()
    async with session.post(
        f'{url}/embeddings',
        headers=headers,
        json=form_data,
        ssl=AIOHTTP_CLIENT_SESSION_SSL,
        timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_EMBEDDING),
    ) as r:
        r.raise_for_status()
        data = await r.json()
        if 'data' in data:
            return [item['embedding'] for item in data['data']]
        else:
            raise ValueError("Unexpected OpenAI embeddings response: missing 'data' key")


def generate_azure_openai_batch_embeddings(
    model: str,
    texts: list[str],
    url: str,
    key: str = '',
    version: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('generate_azure_openai_batch_embeddings:deployment %s batch size: %s', model, len(texts))
    json_data = {'input': texts}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        json_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    url = f'{url}/openai/deployments/{model}/embeddings?api-version={version}'

    for _ in range(5):
        headers = {
            'Content-Type': 'application/json',
            'api-key': key,
        }
        if ENABLE_FORWARD_USER_INFO_HEADERS and user:
            headers = include_user_info_headers(headers, user)

        r = requests.post(
            url,
            headers=headers,
            json=json_data,
        )
        if r.status_code == 429:
            retry = float(r.headers.get('Retry-After', '1'))
            time.sleep(retry)
            continue
        r.raise_for_status()
        data = r.json()
        if 'data' in data:
            return [elem['embedding'] for elem in data['data']]
        else:
            raise ValueError("Unexpected Azure OpenAI embeddings response: missing 'data' key")
    raise Exception('Azure OpenAI embedding request failed: max retries (429) exceeded')


async def agenerate_azure_openai_batch_embeddings(
    model: str,
    texts: list[str],
    url: str,
    key: str = '',
    version: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('agenerate_azure_openai_batch_embeddings:deployment %s batch size: %s', model, len(texts))
    form_data = {'input': texts}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        form_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    full_url = f'{url}/openai/deployments/{model}/embeddings?api-version={version}'

    headers = {
        'Content-Type': 'application/json',
        'api-key': key,
    }
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)

    session = await get_session()
    async with session.post(
        full_url,
        headers=headers,
        json=form_data,
        ssl=AIOHTTP_CLIENT_SESSION_SSL,
        timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_EMBEDDING),
    ) as r:
        r.raise_for_status()
        data = await r.json()
        if 'data' in data:
            return [item['embedding'] for item in data['data']]
        else:
            raise ValueError("Unexpected Azure OpenAI embeddings response: missing 'data' key")


def generate_ollama_batch_embeddings(
    model: str,
    texts: list[str],
    url: str,
    key: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('generate_ollama_batch_embeddings:model %s batch size: %s', model, len(texts))
    json_data = {'input': texts, 'model': model, 'truncate': True}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        json_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    headers = get_json_bearer_headers(key)
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)

    r = requests.post(
        f'{url}/api/embed',
        headers=headers,
        json=json_data,
    )
    if r.status_code != 200:
        error_detail = r.json().get('error', r.text)
        raise Exception(f'Ollama embed error ({r.status_code}): {error_detail}')
    data = r.json()

    if 'embeddings' in data:
        return data['embeddings']
    else:
        raise ValueError("Unexpected Ollama embeddings response: missing 'embeddings' key")


async def agenerate_ollama_batch_embeddings(
    model: str,
    texts: list[str],
    url: str,
    key: str = '',
    prefix: str = None,
    user: UserModel = None,
) -> list[list[float]]:
    log.debug('agenerate_ollama_batch_embeddings:model %s batch size: %s', model, len(texts))
    form_data = {'input': texts, 'model': model, 'truncate': True}
    if isinstance(EMBEDDING_PREFIX_FIELD_NAME, str) and isinstance(prefix, str):
        form_data[EMBEDDING_PREFIX_FIELD_NAME] = prefix

    headers = get_json_bearer_headers(key)
    if ENABLE_FORWARD_USER_INFO_HEADERS and user:
        headers = include_user_info_headers(headers, user)

    session = await get_session()
    async with session.post(
        f'{url}/api/embed',
        headers=headers,
        json=form_data,
        ssl=AIOHTTP_CLIENT_SESSION_SSL,
        timeout=aiohttp.ClientTimeout(total=AIOHTTP_CLIENT_TIMEOUT_EMBEDDING),
    ) as r:
        if r.status != 200:
            try:
                error_data = await r.json(content_type=None)
                error_detail = error_data.get('error', str(error_data))
            except ValueError:
                error_detail = await r.text()
            raise aiohttp.ClientResponseError(
                r.request_info,
                r.history,
                status=r.status,
                message=f'Ollama embed error ({r.status}): {error_detail}',
                headers=r.headers,
            )
        data = await r.json()
        if 'embeddings' in data:
            return data['embeddings']
        else:
            raise ValueError("Unexpected Ollama embeddings response: missing 'embeddings' key")


def get_embedding_function(
    embedding_engine,
    embedding_model,
    embedding_function,
    url,
    key,
    embedding_batch_size,
    azure_api_version=None,
    enable_async=True,
    concurrent_requests=0,
) -> Awaitable:
    if embedding_engine == '':
        # Sentence transformers: CPU-bound sync operation
        async def async_embedding_function(query, prefix=None, user=None):
            if USE_SLIM:
                raise HTTPException(503, 'Configure an external embedding engine (openai, ollama, azure_openai).')
            # Deferred so a missing local model degrades RAG instead of crashing boot.
            if embedding_function is None:
                raise ValueError(
                    'No embedding model is loaded. Set EMBEDDING_MODEL to a valid '
                    'SentenceTransformer model name, or configure an external '
                    'EMBEDDING_ENGINE (ollama, openai, azure_openai).'
                )

            def encode():
                with MPS_INFERENCE_LOCK:
                    return embedding_function.encode(
                        query,
                        batch_size=int(embedding_batch_size),
                        **({'prompt': prefix} if prefix else {}),
                    ).tolist()

            return await asyncio.to_thread(encode)

        return async_embedding_function
    elif embedding_engine in ['ollama', 'openai', 'azure_openai']:
        embedding_function = lambda query, prefix=None, user=None: generate_embeddings(
            engine=embedding_engine,
            model=embedding_model,
            text=query,
            prefix=prefix,
            url=url,
            key=key,
            user=user,
            azure_api_version=azure_api_version,
        )

        async def async_embedding_function(query, prefix=None, user=None):
            if isinstance(query, list):
                # Create batches
                batches = [query[i : i + embedding_batch_size] for i in range(0, len(query), embedding_batch_size)]

                if enable_async:
                    log.debug('generate_multiple_async: Processing %s batches in parallel', len(batches))
                    # Use semaphore to limit concurrent embedding API requests
                    # 0 = unlimited (no semaphore)
                    if concurrent_requests:
                        semaphore = asyncio.Semaphore(concurrent_requests)

                        async def generate_batch_with_semaphore(batch):
                            async with semaphore:
                                return await embedding_function(batch, prefix=prefix, user=user)

                        tasks = [generate_batch_with_semaphore(batch) for batch in batches]
                    else:
                        tasks = [embedding_function(batch, prefix=prefix, user=user) for batch in batches]
                    tasks = [asyncio.ensure_future(task) for task in tasks]
                    try:
                        batch_results = await asyncio.gather(*tasks)
                    except BaseException:
                        for task in tasks:
                            task.cancel()
                        raise
                else:
                    log.debug('generate_multiple_async: Processing %s batches sequentially', len(batches))
                    batch_results = []
                    for batch in batches:
                        batch_results.append(await embedding_function(batch, prefix=prefix, user=user))

                # Flatten results — raise if any batch failed
                embeddings = []
                for i, batch_embeddings in enumerate(batch_results):
                    if batch_embeddings is None:
                        raise Exception(f'Embedding generation failed for batch {i + 1}/{len(batches)}')
                    embeddings.extend(batch_embeddings)

                log.debug(
                    'generate_multiple_async: Generated %s embeddings from %s parallel batches',
                    len(embeddings),
                    len(batches),
                )
                return embeddings
            else:
                return await embedding_function(query, prefix, user)

        return async_embedding_function
    else:
        raise ValueError(f'Unknown embedding engine: {embedding_engine}')


async def generate_embeddings(
    engine: str,
    model: str,
    text: Union[str, list[str]],
    prefix: Union[str, None] = None,
    **kwargs,
):
    url = kwargs.get('url', '')
    key = kwargs.get('key', '')
    user = kwargs.get('user')

    if prefix is not None and EMBEDDING_PREFIX_FIELD_NAME is None:
        if isinstance(text, list):
            text = [f'{prefix}{text_element}' for text_element in text]
        else:
            text = f'{prefix}{text}'

    texts = text if isinstance(text, list) else [text]
    for attempt in range(EMBEDDING_MAX_RETRIES + 1):
        try:
            if engine == 'ollama':
                embeddings = await agenerate_ollama_batch_embeddings(
                    **{
                        'model': model,
                        'texts': texts,
                        'url': url,
                        'key': key,
                        'prefix': prefix,
                        'user': user,
                    }
                )
            elif engine == 'openai':
                embeddings = await agenerate_openai_batch_embeddings(model, texts, url, key, prefix, user)
            elif engine == 'azure_openai':
                embeddings = await agenerate_azure_openai_batch_embeddings(
                    model,
                    texts,
                    url,
                    key,
                    kwargs.get('azure_api_version', ''),
                    prefix,
                    user,
                )
            else:
                return None
            break
        except aiohttp.ClientResponseError as e:
            if e.status not in EMBEDDING_RETRY_STATUS_CODES or attempt == EMBEDDING_MAX_RETRIES:
                raise
            try:
                delay = min(10.0, max(0.0, float(e.headers['Retry-After'])))
            except (KeyError, TypeError, ValueError):
                delay = min(8.0, float(2**attempt))
            log.warning('Embedding request to %s returned HTTP %s; retrying in %.1fs', url, e.status, delay)
            await asyncio.sleep(delay)
        except (aiohttp.ClientConnectionError, TimeoutError) as e:
            if attempt == EMBEDDING_MAX_RETRIES:
                raise
            delay = min(8.0, float(2**attempt))
            log.warning('Embedding request to %s failed; retrying in %.1fs: %r', url, delay, e)
            await asyncio.sleep(delay)

    if embeddings is None:
        return None
    return embeddings[0] if isinstance(text, str) else embeddings


def get_reranking_function(reranking_engine, reranking_model, reranking_function, reranking_batch_size=32):
    if USE_SLIM and reranking_model and reranking_engine not in ('external', 'decisions'):

        def unavailable(query, documents, user=None):
            raise HTTPException(
                503, 'Configure an external reranker, or clear the reranking model to use cosine scoring.'
            )

        return unavailable
    if reranking_function is None:
        return None
    if reranking_engine in ('external', 'decisions'):
        return lambda query, documents, user=None: reranking_function.predict(
            [(query, doc.page_content) for doc in documents], user=user
        )
    else:

        def predict(query, documents, user=None):
            with MPS_INFERENCE_LOCK:
                return reranking_function.predict(
                    [(query, doc.page_content) for doc in documents], batch_size=int(reranking_batch_size)
                )

        return predict


RERANKING_CONFIG_KEYS = (
    'rag.enable_hybrid_search',
    'rag.bypass_embedding_and_retrieval',
    'rag.reranking_engine',
    'rag.reranking_model',
    'rag.external_reranker_url',
    'rag.external_reranker_api_key',
    'rag.external_reranker_timeout',
    'rag.reranking_batch_size',
)


async def get_app_reranking_function(app, user=None):
    """The reranker for the stored settings, bound to user; None scores by embeddings instead.

    An external or Decisions reranker is built per call, so every instance follows config changes.
    A local model is this instance's app.state.rf.
    """
    config = await Config.get_many(*RERANKING_CONFIG_KEYS)
    if not config['rag.enable_hybrid_search'] or config['rag.bypass_embedding_and_retrieval']:
        return None

    engine = config['rag.reranking_engine']
    model = (config['rag.reranking_model'] or '').strip()
    url = (config['rag.external_reranker_url'] or '').strip()
    rf = app.state.rf
    if engine == 'external':
        from open_webui.retrieval.models.external import ExternalReranker

        timeout = config['rag.external_reranker_timeout']
        rf = (
            ExternalReranker(
                url=url,
                api_key=await resolve_secret(config['rag.external_reranker_api_key']),
                model=model,
                timeout=int(timeout) if timeout else None,
            )
            if model
            else None
        )
    elif engine == 'decisions':
        from open_webui.retrieval.models.decisions import DecisionsReranker

        timeout = config['rag.external_reranker_timeout']
        rf = (
            DecisionsReranker(
                api_key=await resolve_secret(config['rag.external_reranker_api_key']),
                url=url,
                model=model,
                timeout=int(timeout) if timeout else None,
            )
            if model
            else None
        )

    reranking_function = get_reranking_function(engine, model, rf, config['rag.reranking_batch_size'])
    if reranking_function is None:
        return None
    return lambda query, documents: reranking_function(query, documents, user=user)


# UUIDs, SHA-256 digests, and prefixed variants thereof all fit [A-Za-z0-9_-].
# Anything else cannot be a real Open WebUI collection and could break out of
# a Milvus expression literal.
_SAFE_COLLECTION_NAME_RE = re.compile(r'^[A-Za-z0-9_-]{1,255}$')


def _is_safe_collection_name(name: str) -> bool:
    return isinstance(name, str) and bool(_SAFE_COLLECTION_NAME_RE.fullmatch(name))


def resolve_collection_names(collection_name: str) -> set[str]:
    """Names that may share a vector collection after backend normalization."""
    normalized_name = collection_name.lower().replace('_', '-').strip('-')
    collection_names = {normalized_name}
    # Weaviate prepends C to digit-leading names, so both spellings can reach the same collection.
    if normalized_name[:1].isdigit():
        collection_names.add(f'c{normalized_name}')
    elif normalized_name.startswith('c') and normalized_name[1:2].isdigit():
        collection_names.add(normalized_name[1:])
    return collection_names


async def has_access_to_collection(collection_name: str, user: UserModel, access_type: str) -> bool:
    """Require access to every recognized collection, preserving the policy for unknown names."""
    has_authorized_collection = False
    for resolved_name in resolve_collection_names(collection_name):
        if resolved_name == 'knowledge-bases' or resolved_name.startswith('user-memory-'):
            return False
        if resolved_name.startswith('file-'):
            has_access = await has_access_to_file(
                file_id=resolved_name[len('file-') :], access_type=access_type, user=user
            )
        elif resolved_name.startswith('web-search-'):
            has_access = resolved_name.startswith(f'web-search-{user.id}-')
        else:
            has_access = await Knowledges.check_access_by_user_id(resolved_name, user.id, permission=access_type)
            if not has_access and not await Knowledges.get_knowledge_by_id(resolved_name):
                continue

        # A denied collection must win even when another name is authorized or unscoped names are enabled.
        if not has_access:
            return False
        has_authorized_collection = True

    return has_authorized_collection or ENABLE_RETRIEVAL_UNSCOPED_COLLECTIONS


async def filter_accessible_collections(
    collection_names: set[str],
    user: UserModel,
    access_type: str = 'read',
) -> set[str]:
    """
    Return only the collection names the user is allowed to access.
    Admins bypass all checks.  For non-admins the policy is:

      - any name with characters outside [A-Za-z0-9_-] → rejected
      - file-*          → validated via has_access_to_file
      - user-memory-*   → always denied (accessed via memory routes)
      - web-search-*    → ephemeral per-query collections, owner-bound to web-search-{user.id}-*
      - knowledge-bases → always denied (system meta-collection)
      - everything else → if the name matches a knowledge base, validated
                          via Knowledges.check_access_by_user_id; if no
                          such KB exists, denied by default.  When
                          ENABLE_RETRIEVAL_UNSCOPED_COLLECTIONS is True,
                          the name is treated as a legacy/ephemeral
                          collection and allowed.

    Access to every recognized collection is required; unknown names do not override a denial.
    """
    # Applied before the admin bypass — malformed names should never reach the vector store.
    safe_names = {n for n in collection_names if _is_safe_collection_name(n)}
    rejected = collection_names - safe_names
    if rejected:
        log.warning(
            'filter_accessible_collections: rejected %d collection name(s) with unsafe characters (user_id=%s)',
            len(rejected),
            getattr(user, 'id', '<unknown>'),
        )

    if user.role == 'admin':
        return safe_names

    validated = set()
    for collection_name in safe_names:
        if await has_access_to_collection(collection_name, user, access_type):
            validated.add(collection_name)
    return validated


async def filter_chunk_metadata(metadatas: list[list[dict]], user: UserModel) -> None:
    """Narrow the metadata of chunks from files this user does not own, in place."""
    file_ids = {
        metadata['file_id']
        for document_metadatas in metadatas
        for metadata in document_metadatas
        if isinstance(metadata, dict) and metadata.get('file_id')
    }
    if not file_ids:
        return
    file_owner_ids = await Files.get_owner_ids_by_file_ids(list(file_ids))
    for document_metadatas in metadatas:
        for idx, metadata in enumerate(document_metadatas):
            file_id = metadata.get('file_id') if isinstance(metadata, dict) else None
            if file_id and file_owner_ids.get(file_id) != user.id:
                document_metadatas[idx] = {k: v for k, v in metadata.items() if k in SHARED_CHUNK_METADATA_KEYS}


def filter_source_metadata(metadata: dict) -> dict:
    """Keep allowed metadata; expose uploaded-file pages as 1-based for the model."""
    result = {key: metadata[key] for key in RETRIEVAL_SOURCE_METADATA_KEYS if metadata.get(key) is not None}
    if metadata.get('file_id') and not metadata.get('external'):
        page = result.get('page')
        if type(page) is float and page.is_integer():
            page = int(page)
        if type(page) is int and page >= 0:
            result['page'] = page + 1
    return result


TIKTOKEN_DISALLOWED_SPECIAL = ()


def is_full_text(content: str, config: dict) -> bool:
    threshold = config.get('rag.full_context_char_threshold') or 0
    if threshold and config.get('rag.full_text_threshold_type') == 'token':
        encoding = tiktoken.get_encoding(config['rag.tiktoken_encoding_name'])
        return 0 < len(encoding.encode(content, disallowed_special=TIKTOKEN_DISALLOWED_SPECIAL)) <= threshold
    return 0 < len(content) <= threshold


async def get_sources_from_items(
    request,
    items,
    queries,
    embedding_function,
    k,
    reranking_function,
    k_reranker,
    r,
    hybrid_bm25_weight,
    hybrid_search,
    full_context=False,
    user: UserModel | None = None,
):
    log.debug('items: %s %s %s %s %s', items, queries, embedding_function, reranking_function, full_context)

    context_config = await Config.get_many(
        'rag.bypass_embedding_and_retrieval',
        'rag.full_context_char_threshold',
        'rag.full_text_threshold_type',
        'rag.tiktoken_encoding_name',
    )
    bypass_embedding_and_retrieval = context_config.get('rag.bypass_embedding_and_retrieval')
    extracted_collections = []
    query_results = []
    folder_items = set()
    expanded_folders = set()

    items = list(items)
    for item in items:
        if item.get('type') != 'folder' or not user:
            continue
        folder_id = item.get('id')
        if not folder_id or folder_id in expanded_folders:
            continue
        expanded_folders.add(folder_id)

        folder = await Folders.get_folder_by_id(folder_id)
        if folder and (user.role == 'admin' or await has_folder_access(user.id, folder, 'read', db=None)):
            files = await get_owner_accessible_folder_files(folder)
            folder_items.update((entry.get('type'), entry.get('id')) for entry in files if isinstance(entry, dict))
            items.extend(files)

    for item in items:
        query_result = None
        collection_names = []

        if item.get('type') == 'text':
            # Raw Text
            # Used during temporary chat file uploads or web page & youtube attachements

            content = (item.get('file') or {}).get('data', {}).get('content') or ''
            metadata = {
                key: value
                for key, value in ((item.get('file') or {}).get('meta') or {}).items()
                if key in SHARED_CHUNK_METADATA_KEYS
            }
            if item.get('context') == 'full' or await asyncio.to_thread(is_full_text, content, context_config):
                if item.get('file'):
                    # if item has file data, use it
                    query_result = {
                        'documents': [[item.get('file', {}).get('data', {}).get('content')]],
                        'metadatas': [[metadata]],
                    }

            if query_result is None:
                # Fallback
                if item.get('collection_name'):
                    # If item has a collection name, use it
                    collection_names.append(item.get('collection_name'))
                elif item.get('file'):
                    # If item has file data, use it
                    query_result = {
                        'documents': [[item.get('file', {}).get('data', {}).get('content')]],
                        'metadatas': [[metadata]],
                    }
                else:
                    # Fallback to item content
                    query_result = {
                        'documents': [[item.get('content')]],
                        'metadatas': [[{'name': item.get('name')}]],
                    }

        elif item.get('type') == 'note':
            # Note Attached
            note = await Notes.get_note_by_id(item.get('id'))

            if note and (user.role == 'admin' or await has_note_access(user.id, note, 'read')):
                # User has access to the note
                query_result = {
                    'documents': [[page['content'].get('md', '') for page in note.data['pages']]],
                    'metadatas': [
                        [
                            {
                                'file_id': note.id,
                                'note_id': note.id,
                                'page_id': page['id'],
                                'parent_id': page.get('parent_id'),
                                'name': f'{note.title} / {page["title"]}',
                                'source': f'/notes/{note.id}?page={page["id"]}',
                            }
                            for page in note.data['pages']
                        ]
                    ],
                }

        elif item.get('type') == 'canvas':
            # Canvas Attached
            canvas = await Canvases.get_canvas_by_id(item.get('id'))

            if canvas and (user.role == 'admin' or await has_canvas_access(user.id, canvas, 'read')):
                # User has access to the canvas
                query_result = {
                    'documents': [[JSONCodec.dumps(await view_canvas(canvas, user), ensure_ascii=False)]],
                    'metadatas': [[{'file_id': canvas.id, 'name': canvas.title, 'source': f'/canvases/{canvas.id}'}]],
                }

        elif item.get('type') == 'artifact':
            # Artifact Attached
            from open_webui.utils.artifacts import read_file, tool_summary

            artifact = await Artifacts.get_artifact_by_id(item.get('id'))

            if artifact and (user.role == 'admin' or await has_artifact_access(user.id, artifact, 'read')):
                # User has access to the artifact: its page, and what else it holds by name
                page = next(file for file in artifact.data['files'] if file['path'] == 'index.html')
                summary = {
                    'id': artifact.id,
                    'title': artifact.title,
                    'files': [{'path': file['path'], 'size': file['size']} for file in artifact.data['files']],
                    'tools': [tool_summary(tool) for tool in artifact.data['tools']],
                    'state': artifact.state or {},
                }
                metadata = {'file_id': artifact.id, 'name': artifact.title, 'source': f'/artifacts/{artifact.id}'}
                query_result = {
                    'documents': [
                        [
                            JSONCodec.dumps(summary, ensure_ascii=False),
                            (await read_file(page)).decode('utf-8', errors='replace'),
                        ]
                    ],
                    'metadatas': [[metadata, {**metadata}]],
                }

        elif item.get('type') == 'chat':
            # Chat Attached
            chat = await Chats.get_chat_by_id(item.get('id'))
            has_read_access = bool(
                chat and ((user.role == 'admin' and ENABLE_ADMIN_CHAT_ACCESS) or chat.user_id == user.id)
            )

            if chat and not has_read_access:
                has_read_access = await AccessGrants.has_access(
                    user_id=user.id,
                    resource_type='shared_chat',
                    resource_id=chat.id,
                    permission='read',
                )

            if chat and not has_read_access and chat.folder_id:
                folder = await Folders.get_folder_by_id(chat.folder_id)
                has_read_access = folder and await has_folder_access(user.id, folder, 'read', db=None)

            if has_read_access:
                messages_map = chat.chat.get('history', {}).get('messages', {})
                message_id = chat.chat.get('history', {}).get('currentId')

                if messages_map and message_id:
                    # Reconstruct the message list in order
                    message_list = get_message_list(messages_map, message_id)
                    message_history = '\n'.join(
                        [
                            f'#### {role.capitalize()}\n{get_content_from_message(message) or ""}\n'
                            for message in message_list
                            if (role := message.get('role'))
                        ]
                    )

                    # User has access to the chat
                    query_result = {
                        'documents': [[message_history]],
                        'metadatas': [[{'file_id': chat.id, 'name': chat.title}]],
                    }

        elif item.get('type') == 'url':
            content, docs = await get_content_from_url(request, item.get('url'))
            if docs:
                query_result = {
                    'documents': [[content]],
                    'metadatas': [[{'url': item.get('url'), 'name': item.get('url')}]],
                }
        elif item.get('type') == 'file':
            if item.get('context') == 'full' or bypass_embedding_and_retrieval:
                if item.get('file', {}).get('data', {}).get('content', ''):
                    # Manual Full Mode Toggle
                    # Used from chat file modal, we can assume that the file content will be available from item.get("file").get("data", {}).get("content")
                    query_result = {
                        'documents': [[item.get('file', {}).get('data', {}).get('content', '')]],
                        'metadatas': [
                            [
                                {
                                    'file_id': item.get('id'),
                                    'name': item.get('name'),
                                    **item.get('file').get('data', {}).get('metadata', {}),
                                }
                            ]
                        ],
                    }
                elif item.get('id'):
                    file_object = await Files.get_file_by_id(item.get('id'))
                    if file_object and (
                        user.role == 'admin'
                        or file_object.user_id == user.id
                        or await has_access_to_file(item.get('id'), 'read', user)
                        or ('file', item.get('id')) in folder_items
                    ):
                        query_result = {
                            'documents': [[file_object.data.get('content', '')]],
                            'metadatas': [
                                [
                                    {
                                        'file_id': item.get('id'),
                                        'name': file_object.filename,
                                        'source': file_object.filename,
                                    }
                                ]
                            ],
                        }
            else:
                # Chunked-retrieval fallback — verify read access before
                # exposing the file's vector collection (same posture as the
                # full-context branch above).
                file_id = item.get('id')
                if file_id:
                    file_object = await Files.get_file_by_id(file_id)
                    if BYPASS_RETRIEVAL_ACCESS_CONTROL or (
                        file_object
                        and (
                            user.role == 'admin'
                            or file_object.user_id == user.id
                            or await has_access_to_file(file_id, 'read', user)
                            or ('file', file_id) in folder_items
                        )
                    ):
                        content = (file_object.data or {}).get('content') or '' if file_object else ''
                        if await asyncio.to_thread(is_full_text, content, context_config):
                            query_result = {
                                'documents': [[content]],
                                'metadatas': [
                                    [
                                        {
                                            'file_id': file_id,
                                            'name': file_object.filename,
                                            'source': file_object.filename,
                                        }
                                    ]
                                ],
                            }
                        elif item.get('legacy'):
                            collection_names.append(f'{file_id}')
                        else:
                            collection_names.append(f'file-{file_id}')

        elif item.get('type') == 'collection':
            # Manual Full Mode Toggle for Collection
            knowledge_base = await Knowledges.get_knowledge_by_id(item.get('id'))

            if knowledge_base and (
                user.role == 'admin'
                or knowledge_base.user_id == user.id
                or await AccessGrants.has_access(
                    user_id=user.id,
                    resource_type='knowledge',
                    resource_id=knowledge_base.id,
                    permission='read',
                )
                or ('collection', item.get('id')) in folder_items
            ):
                if (knowledge_base.meta or {}).get('source') == 'external':
                    query_result = await retrieve_external_knowledge(
                        request,
                        knowledge_base,
                        queries=queries,
                        count=k,
                        user=user,
                    )
                    extracted_collections.append(knowledge_base.id)

                else:
                    if item.get('context') == 'full' or bypass_embedding_and_retrieval:
                        files = await Knowledges.get_files_by_id(knowledge_base.id)
                        documents = [(file.data or {}).get('content') or '' for file in files]
                        query_result = {
                            'documents': [documents],
                            'metadatas': [
                                [{'file_id': file.id, 'name': file.filename, 'source': file.filename} for file in files]
                            ],
                        }
                    else:
                        if item.get('legacy'):
                            if BYPASS_RETRIEVAL_ACCESS_CONTROL:
                                collection_names = item.get('collection_names', [])
                            else:
                                # Legacy KB: item.collection_names is client-supplied.
                                # Validate against the KB's actual files to prevent
                                # cross-tenant collection name substitution.
                                files = await Knowledges.get_files_by_id(knowledge_base.id)
                                owned_names = {f'file-{f.id}' for f in files}
                                owned_names.add(knowledge_base.id)
                                valid_names = [n for n in (item.get('collection_names') or []) if n in owned_names]
                                collection_names = valid_names if valid_names else [knowledge_base.id]
                        else:
                            collection_names.append(item['id'])

        elif item.get('docs'):
            # BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL
            query_result = {
                'documents': [[doc.get('content') for doc in item.get('docs')]],
                'metadatas': [[doc.get('metadata') for doc in item.get('docs')]],
            }
        elif item.get('type') == 'web_search' and item.get('collection_name'):
            # Trusted server-generated collection; authorized by
            # filter_accessible_collections below (allowlists web-search-*).
            collection_names.append(item['collection_name'])
        elif item.get('collection_name'):
            if BYPASS_RETRIEVAL_ACCESS_CONTROL:
                collection_names.append(item['collection_name'])
            else:
                log.debug(
                    "get_sources_from_items: ignoring untrusted direct collection_name '%s' on item without type",
                    item.get('collection_name'),
                )
        elif item.get('collection_names'):
            if BYPASS_RETRIEVAL_ACCESS_CONTROL:
                collection_names.extend(item['collection_names'])
            else:
                log.debug(
                    'get_sources_from_items: ignoring untrusted direct collection_names on item without type',
                )

        # If query_result is None
        # Fallback to collection names and vector search the collections
        if query_result is None and collection_names:
            collection_names = set(collection_names).difference(extracted_collections)
            if not collection_names:
                log.debug('skipping %s as it has already been extracted', item)
                continue

            # Filter out collections the user cannot read
            if user and (item.get('type'), item.get('id')) not in folder_items:
                collection_names = await filter_accessible_collections(collection_names, user)
                if not collection_names:
                    log.debug('access denied for all collections in item %s', item)
                    continue

            try:
                if full_context:
                    # Sync helper makes blocking VECTOR_DB_CLIENT calls;
                    # offload so the async caller's event loop stays free.
                    query_result = await asyncio.to_thread(get_all_items_from_collections, collection_names)
                else:
                    query_result = await query_collection(
                        request,
                        collection_names=collection_names,
                        queries=queries,
                        embedding_function=embedding_function,
                        k=k,
                        user=user,
                    )
            except Exception as e:
                log.exception(e)

            extracted_collections.extend(collection_names)

        if query_result:
            if 'data' in item:
                del item['data']
            query_results.append({**query_result, 'file': item})

    sources = []
    for query_result in query_results:
        try:
            if 'documents' in query_result:
                if 'metadatas' in query_result:
                    source = {
                        'source': filter_embedded_file_metadata(query_result['file']),
                        'document': query_result['documents'][0],
                        'metadata': query_result['metadatas'][0],
                    }
                    if 'distances' in query_result and query_result['distances']:
                        source['distances'] = query_result['distances'][0]

                    sources.append(source)
        except Exception as e:
            log.exception(e)

    file_ids = {
        metadata['file_id']
        for source in sources
        for metadata in source['metadata']
        if isinstance(metadata, dict) and metadata.get('file_id') and not metadata.get('external')
    }
    if file_ids:
        file_names = {
            file.id: (file.meta or {}).get('name') for file in await Files.get_file_metadatas_by_ids(list(file_ids))
        }
        for source in sources:
            for metadata in source['metadata']:
                if isinstance(metadata, dict) and metadata.get('external'):
                    continue
                file_name = file_names.get(metadata.get('file_id')) if isinstance(metadata, dict) else None
                if file_name:
                    if metadata.get('source') == metadata.get('name'):
                        metadata['source'] = file_name
                    metadata['name'] = file_name
    await filter_chunk_metadata([source['metadata'] for source in sources], user)
    return sources


def get_model_path(model: str, update_model: bool = False):
    from huggingface_hub import snapshot_download

    # Construct huggingface_hub kwargs with local_files_only to return the snapshot path
    cache_dir = os.getenv('SENTENCE_TRANSFORMERS_HOME')

    local_files_only = not update_model

    if OFFLINE_MODE:
        local_files_only = True

    snapshot_kwargs = {
        'cache_dir': cache_dir,
        'local_files_only': local_files_only,
    }

    log.debug('model: %s', model)
    log.debug('snapshot_kwargs: %s', snapshot_kwargs)

    # Inspiration from upstream sentence_transformers
    if os.path.exists(model) or ('\\' in model or model.count('/') > 1) and local_files_only:
        # If fully qualified path exists, return input, else set repo_id
        return model
    elif '/' not in model:
        # Set valid repo_id for model short-name
        model = 'sentence-transformers' + '/' + model

    snapshot_kwargs['repo_id'] = model

    # Attempt to query the huggingface_hub library to determine the local path and/or to update
    try:
        model_repo_path = snapshot_download(**snapshot_kwargs)
        log.debug('model_repo_path: %s', model_repo_path)
        return model_repo_path
    except Exception as e:
        log.exception(f'Cannot determine model snapshot path: {e}')
        if OFFLINE_MODE:
            raise
        return model


import operator
from typing import Optional, Sequence


def cosine_similarity(query, documents) -> np.ndarray:
    """Score one query against documents without loading a model runtime."""
    if len(documents) == 0:
        return np.array([], dtype=float)
    query = np.asarray(query, dtype=float).reshape(-1)
    documents = np.asarray(documents, dtype=float)
    query = query / max(np.linalg.norm(query), 1e-12)
    documents = documents / np.maximum(np.linalg.norm(documents, axis=1, keepdims=True), 1e-12)
    return documents @ query


class RerankCompressor(BaseModel):
    model_config = ConfigDict(extra='forbid', arbitrary_types_allowed=True)

    embedding_function: Any
    top_n: int
    reranking_function: Any
    r_score: float

    async def acompress_documents(
        self,
        documents: Sequence[Document],
        query: str,
    ) -> list[Document]:
        if not documents:
            return []
        reranking = self.reranking_function is not None

        scores = None
        if reranking:
            scores = await asyncio.to_thread(self.reranking_function, query, documents)
        else:
            query_embedding = await self.embedding_function(query, await Config.get('rag.embedding_query_prefix'))
            doc_texts = [doc.page_content for doc in documents]
            document_embedding = await self.embedding_function(
                doc_texts, await Config.get('rag.embedding_content_prefix')
            )
            scores = cosine_similarity(query_embedding, document_embedding)

        if scores is not None:
            docs_with_scores = list(
                zip(
                    documents,
                    scores.tolist() if not isinstance(scores, list) else scores,
                )
            )
            if self.r_score:
                docs_with_scores = [(d, s) for d, s in docs_with_scores if s >= self.r_score]

            result = sorted(docs_with_scores, key=operator.itemgetter(1), reverse=True)
            final_results = []
            for doc, doc_score in result[: self.top_n]:
                metadata = doc.metadata
                metadata['score'] = doc_score
                doc = Document(
                    page_content=doc.page_content,
                    metadata=metadata,
                )
                final_results.append(doc)
            return final_results
        else:
            log.warning('No valid scores found, check your reranking function. Returning original documents.')
            return [
                Document(
                    page_content=doc.page_content,
                    metadata={key: value for key, value in doc.metadata.items() if key != 'score'},
                )
                for doc in documents[: self.top_n]
            ]
