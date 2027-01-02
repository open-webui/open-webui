import importlib.util
import json
import pathlib
import sys
import types
import unittest


def _load_chat_variables():
    mod_jc = types.ModuleType('open_webui.utils.json_codec')
    mod_jc.JSONCodec = json
    sys.modules.setdefault('open_webui', types.ModuleType('open_webui'))
    sys.modules.setdefault('open_webui.utils', types.ModuleType('open_webui.utils'))
    sys.modules['open_webui.utils.json_codec'] = mod_jc

    path = pathlib.Path(__file__).resolve().parents[1] / 'backend' / 'open_webui' / 'utils' / 'chat_variables.py'
    spec = importlib.util.spec_from_file_location('open_webui.utils.chat_variables', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cv = _load_chat_variables()


class TestChatVariablesParsing(unittest.TestCase):
    def test_split_properties_ignores_unmatched_closing_brackets(self):
        parts = cv.split_properties('text:placeholder=foo]:default=bar', ':')
        self.assertEqual(parts, ['text', 'placeholder=foo]', 'default=bar'])
        parsed = cv.parse_variable_definition('text:placeholder=foo]:default=bar')
        self.assertEqual(parsed, {'type': 'text', 'placeholder': 'foo]', 'default': 'bar'})

    def test_parse_json_value_keeps_single_quote_character(self):
        self.assertEqual(cv.parse_json_value('"'), '"')
        self.assertEqual(cv.parse_json_value('""'), '')
        self.assertEqual(cv.parse_json_value('"hello"'), 'hello')


if __name__ == '__main__':
    unittest.main()
