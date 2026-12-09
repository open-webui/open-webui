"""Transcript context and blank-reply tests; run in the backend runtime with unittest."""
import unittest

from open_webui.utils.middleware import (
    get_unindexed_tool_call_index,
    is_empty_model_output,
    process_messages_with_output,
    strip_reasoning_details,
)
from open_webui.utils.misc import convert_output_to_messages

TRANSCRIPT = "If you stay in your comfort zone, that's why you will fail."


def asr_message():
    # The shape MessageInput.svelte stores after FonadaLabs transcription.
    return {
        'role': 'user',
        'content': 'what does the video mean',
        'files': [
            {
                'type': 'text',
                'id': 'f1',
                'url': '',
                'file': '',
                'asr': True,
                'context': 'full',
                'name': 'clip.mp3',
                'content': TRANSCRIPT,
            }
        ],
    }


class InlineTextFileContextTests(unittest.TestCase):
    def test_native_tools_path_sends_transcript(self):
        [message] = process_messages_with_output(
            [asr_message()], include_file_context=True, include_inline_text_files=True
        )
        self.assertIn(TRANSCRIPT, message['content'])
        self.assertIn('name="clip.mp3"', message['content'])
        self.assertIn('Speech transcript', message['content'])
        self.assertTrue(message['content'].endswith('what does the video mean'))
        self.assertNotIn('files', message)

    def test_file_handler_path_is_not_duplicated(self):
        [message] = process_messages_with_output([asr_message()], include_inline_text_files=False)
        self.assertEqual(message['content'], 'what does the video mean')

    def test_list_content_and_earlier_turns(self):
        first = asr_message()
        first['content'] = [{'type': 'text', 'text': 'what does the video mean'}]
        messages = process_messages_with_output(
            [first, {'role': 'assistant', 'content': 'It is about growth.'}, {'role': 'user', 'content': 'shorter'}],
            include_inline_text_files=True,
        )
        self.assertIn(TRANSCRIPT, messages[0]['content'][0]['text'])
        self.assertEqual(messages[2]['content'], 'shorter')

    def test_stored_and_empty_files_are_not_inlined(self):
        message = asr_message()
        message['files'] = [
            {'type': 'text', 'url': '/api/v1/files/1', 'content': 'stored'},
            {'type': 'text', 'url': '', 'content': '   '},
            {'type': 'file', 'url': '', 'content': 'not text'},
        ]
        [processed] = process_messages_with_output([message], include_inline_text_files=True)
        self.assertEqual(processed['content'], 'what does the video mean')


class UnindexedToolCallTests(unittest.TestCase):
    def test_gemini_calls_without_index_get_new_indexes(self):
        calls = []
        first = {'id': 'call_1', 'function': {'name': 'ask_user', 'arguments': '{}'}}
        calls.append({**first, 'index': get_unindexed_tool_call_index(first, calls)})
        second = {'id': 'call_2', 'function': {'name': 'get_current_timestamp', 'arguments': '{}'}}
        self.assertEqual([c['index'] for c in calls], [0])
        self.assertEqual(get_unindexed_tool_call_index(second, calls), 1)

    def test_same_id_or_bare_fragment_continues_call(self):
        calls = [{'id': 'call_1', 'index': 0, 'function': {'name': 'f', 'arguments': '{"a"'}}]
        self.assertEqual(get_unindexed_tool_call_index({'id': 'call_1', 'function': {'arguments': ':1}'}}, calls), 0)
        self.assertEqual(get_unindexed_tool_call_index({'function': {'arguments': ':1}'}}, calls), 0)


class ThoughtSignatureTests(unittest.TestCase):
    signature = {'google': {'thought_signature': 'sig'}}

    def output(self):
        return [
            {
                'type': 'function_call',
                'id': 'call_1',
                'call_id': 'call_1',
                'name': 'get_current_timestamp',
                'arguments': '{}',
                'status': 'completed',
                'extra_content': self.signature,
            },
            {
                'type': 'function_call_output',
                'id': 'fco_1',
                'call_id': 'call_1',
                'output': [{'type': 'input_text', 'text': 'now'}],
                'status': 'completed',
            },
        ]

    def test_signature_is_replayed_with_its_call(self):
        assistant = convert_output_to_messages(self.output(), raw=True)[0]
        self.assertEqual(assistant['tool_calls'][0]['extra_content'], self.signature)

    def test_signature_is_dropped_for_another_model(self):
        assistant = convert_output_to_messages(strip_reasoning_details(self.output()), raw=True)[0]
        self.assertNotIn('extra_content', assistant['tool_calls'][0])


class EmptyOutputTests(unittest.TestCase):
    def test_blank_replies(self):
        self.assertTrue(is_empty_model_output([]))
        self.assertTrue(
            is_empty_model_output([{'type': 'message', 'content': [{'type': 'output_text', 'text': '  \n'}]}])
        )
        self.assertTrue(is_empty_model_output([{'type': 'reasoning', 'content': []}]))

    def test_text_or_tool_use_is_not_blank(self):
        self.assertFalse(
            is_empty_model_output([{'type': 'message', 'content': [{'type': 'output_text', 'text': 'Hi'}]}])
        )
        self.assertFalse(is_empty_model_output([{'type': 'function_call', 'name': 'ask_user'}]))


if __name__ == '__main__':
    unittest.main()
