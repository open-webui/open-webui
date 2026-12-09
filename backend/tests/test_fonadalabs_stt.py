"""Focused request/response tests; run in the backend runtime with unittest."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from open_webui.routers import audio


class Response:
    def __init__(self, status, body):
        self.status, self.body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, **kwargs):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


class FonadaLabsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / 'speech.mp3'
        self.path.write_bytes(b'audio bytes')
        values = {
            'audio.stt.fonadalabs.api_key': 'test-key',
            'audio.stt.fonadalabs.api_base_url': 'https://api.fonada.ai',
            'audio.stt.fonadalabs.language': 'hi',
        }
        self.config = patch.object(audio.Config, 'get', AsyncMock(side_effect=lambda key: values[key]))
        self.config.start()
        self.addCleanup(self.config.stop)
        self.calls = []
        self.responses = []
        self.session = type('Session', (), {'post': self.post})()
        self.pool = patch.object(audio, 'get_session', AsyncMock(return_value=self.session))
        self.pool.start()
        self.addCleanup(self.pool.stop)
        self.sleep = patch.object(audio.asyncio, 'sleep', AsyncMock())
        self.sleep.start()
        self.addCleanup(self.sleep.stop)

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.responses.pop(0)

    async def invoke(self, metadata=None):
        return await audio._transcribe_fonadalabs(None, str(self.path), self.path.name, metadata, self.tmp.name, 'result')

    async def test_success_and_multipart(self):
        self.responses = [Response(200, {'text': ' नमस्ते '})]
        result = await self.invoke()
        self.assertEqual(result, {'text': 'नमस्ते'})
        url, kwargs = self.calls[0]
        self.assertEqual(url, 'https://api.fonada.ai/v3/asr/transcribe')
        self.assertEqual(kwargs['headers']['Authorization'], 'Bearer test-key')
        fields = {headers['name']: value for headers, _, value in kwargs['data']._fields}
        self.assertEqual(fields['language_id'], 'hi')
        self.assertEqual(b''.join([chunk async for chunk in fields['file']]), b'audio bytes')
        self.assertTrue((Path(self.tmp.name) / 'result.json').exists())

    async def test_retry_recreates_multipart(self):
        self.responses = [Response(503, {'detail': {'error': 'upstream_unavailable'}}), Response(200, {'text': 'ok'})]
        self.assertEqual(await self.invoke(), {'text': 'ok'})
        self.assertEqual(len(self.calls), 2)
        self.assertIsNot(self.calls[0][1]['data'], self.calls[1][1]['data'])

    async def test_retry_limit_and_error_message(self):
        self.responses = [Response(503, {'detail': {'error': 'upstream_unavailable', 'message': 'ASR unavailable'}}) for _ in range(3)]
        with self.assertRaises(HTTPException) as caught:
            await self.invoke()
        self.assertIn('ASR unavailable', caught.exception.detail)
        self.assertEqual(len(self.calls), 3)
        self.assertFalse((Path(self.tmp.name) / 'result.json').exists())

    async def test_auth_error_not_retried(self):
        self.responses = [Response(401, {'message': 'Invalid API key'})]
        with self.assertRaises(HTTPException):
            await self.invoke()
        self.assertEqual(len(self.calls), 1)

    async def test_non_json_gateway_error_retried(self):
        self.responses = [Response(502, ValueError('invalid json')), Response(200, {'text': 'ok'})]
        self.assertEqual(await self.invoke(), {'text': 'ok'})

    async def test_unsupported_language_never_uploaded(self):
        with self.assertRaises(HTTPException) as caught:
            await self.invoke({'language': 'fr'})
        self.assertEqual(caught.exception.status_code, 400)
        self.assertFalse(self.calls)

    async def test_failed_conversion_keeps_useful_error(self):
        self.path = self.path.with_suffix('.webm')
        self.path.write_bytes(b'audio')
        with patch.object(audio, 'convert_audio_to_mp3', return_value=None):
            with self.assertRaises(HTTPException) as caught:
                await self.invoke()
        self.assertIn('Could not convert', caught.exception.detail)

    async def test_invalid_response_not_cached(self):
        self.responses = [Response(200, [])]
        with self.assertRaises(HTTPException):
            await self.invoke()
        self.assertFalse((Path(self.tmp.name) / 'result.json').exists())


class ChunkAssemblyTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_chunk_is_joined_in_order(self):
        handler = AsyncMock(side_effect=[{'text': 'Beginning'}, {'text': 'Middle'}, {'text': 'Final words'}])
        with patch.object(audio.Config, 'get', AsyncMock(return_value='fonadalabs')), \
             patch.object(audio, 'BYPASS_PYDUB_PREPROCESSING', False), \
             patch.object(audio, 'is_audio_conversion_required', return_value=False), \
             patch.object(audio, 'compress_audio', return_value='source'), \
             patch.object(audio, 'split_audio', return_value=['one', 'two', 'three']) as split, \
             patch.object(audio, 'transcription_handler', handler), \
             patch.object(audio.asyncio, 'sleep', AsyncMock()):
            result = await audio.transcribe(None, 'source')
        self.assertEqual(result['text'], 'Beginning Middle Final words')
        self.assertEqual(handler.await_count, 3)
        self.assertEqual(split.call_args.kwargs['max_duration_ms'], 60_000)


class DurationChunkTests(unittest.TestCase):
    def test_small_bytes_long_duration_includes_final_tail(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'long.wav'
            audio.AudioSegment.silent(duration=125_000, frame_rate=16000).export(source, format='wav')
            self.assertLess(source.stat().st_size, audio.MAX_FILE_SIZE)
            chunks = audio.split_audio(str(source), audio.MAX_FILE_SIZE, max_duration_ms=60_000)
            durations = [len(audio.AudioSegment.from_file(path)) for path in chunks]
            self.assertEqual(durations, [60_000, 60_000, 5_000])
            self.assertTrue(source.exists())

    def test_other_providers_keep_size_only_behavior(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / 'long.wav'
            source.write_bytes(b'unchanged')
            self.assertEqual(audio.split_audio(str(source), audio.MAX_FILE_SIZE), [str(source)])


if __name__ == '__main__':
    unittest.main()
