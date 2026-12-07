import logging
import math
from concurrent.futures import ThreadPoolExecutor

import requests
from open_webui.env import REQUESTS_VERIFY
from open_webui.retrieval.models.base_reranker import BaseReranker
from open_webui.utils.json_codec import JSONCodec
from open_webui.utils.tool_search import parse_decision_scores

log = logging.getLogger(__name__)

# Prompts from "Decision Models as Rerankers" (arXiv 2611.35121), Section 3.
MULTIPLE_CHOICE_PROMPT = 'Which passage is the most relevant to the query?'
PER_PASSAGE_PROMPT = (
    'Is the passage relevant to the query, meaning it contains information that answers, supports or contradicts it?'
)


class DecisionsReranker(BaseReranker):
    def __init__(self, api_key: str, url: str, model: str, timeout: int | None = None):
        self.api_key = api_key
        self.url = url
        self.model = model
        self.timeout = timeout

    def post(self, input: dict, question: dict) -> dict:
        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        r = requests.post(
            f'{self.url.rstrip("/")}/decisions',
            headers=headers,
            json={
                'model': self.model,
                'input': JSONCodec.dumps(input, ensure_ascii=False),
                'questions': [question],
            },
            timeout=self.timeout,
            verify=REQUESTS_VERIFY,
            allow_redirects=False,
        )
        r.raise_for_status()
        return r.json()

    def choose(self, query: str, documents: list[str]) -> list[float]:
        """One multiple-choice question over every passage, in first-stage order."""
        labels = [f'p{index}' for index in range(len(documents))]
        response = self.post(
            {'query': query, 'passages': dict(zip(labels, documents))},
            {
                'type': 'choice',
                'name': 'best',
                'instructions': MULTIPLE_CHOICE_PROMPT,
                'choices': [{'value': label} for label in labels],
            },
        )
        answer = response['answers'][0]
        if answer.get('type') != 'choice':
            raise ValueError(f'unexpected answer type {answer.get("type")}')
        probabilities = {item['value']: item['probability'] for item in answer['probabilities']}
        scores = [probabilities.get(label, 0.0) for label in labels]
        if any(type(score) not in (int, float) or not 0 <= score <= 1 or not math.isfinite(score) for score in scores):
            raise ValueError('invalid probability')
        return [float(score) for score in scores]

    def judge(self, query: str, document: str) -> float:
        """One yes/no question for one passage."""
        response = self.post(
            {'query': query, 'passage': document},
            {'type': 'predicate', 'name': 'rel', 'instructions': PER_PASSAGE_PROMPT},
        )
        return parse_decision_scores(response, {'rel'})['rel']

    def predict(self, sentences: list[tuple[str, str]], user=None) -> list[float] | None:
        query = sentences[0][0]
        documents = [document for _, document in sentences]

        # A choice question needs at least two choices.
        if len(documents) > 1:
            try:
                return self.choose(query, documents)
            except Exception as e:
                log.warning('Decisions multiple-choice reranking failed, asking per passage: %s', type(e).__name__)

        with ThreadPoolExecutor() as executor:
            futures = [executor.submit(self.judge, query, document) for document in documents]
        scores = []
        for future in futures:
            try:
                scores.append(future.result())
            except Exception as e:
                log.error('Error in Decisions reranking: %s', type(e).__name__)
                scores.append(None)
        if all(score is None for score in scores):
            return None
        # A passage that could not be scored ranks below every scored one.
        return [0.0 if score is None else score for score in scores]
