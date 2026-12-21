import json
import unittest
from unittest.mock import patch

from plugins import radiance


class Retrieval(unittest.TestCase):
    def setUp(self):
        tools = {}
        class Registry:
            def register_tool(self, **tool):
                tools[tool['name']] = tool['handler']

            def register_hook(self, *args):
                pass

        radiance.register(Registry())
        self.tools = tools
        self.enterContext(patch.object(radiance, '_server_root', return_value='http://localhost'))
        self.request = self.enterContext(patch.object(radiance, '_request'))

    def call(self, tool, **args):
        self.assertIn(tool, self.tools)
        return json.loads(self.tools[tool](args))

    def test_rerank(self):
        args = dict(model='org/rank', query='q', documents=['a', 'b'], top_n=1)
        rows = [{'index': 1, 'relevance_score': 0.8}]
        self.request.return_value = 200, {'results': rows}
        result = self.call('radiance_rerank', **args)
        self.assertEqual(result['results'], rows)
        self.request.assert_called_once_with('POST', 'http://localhost/v1/rerank', args, timeout=120)
        args['top_n'] = 0
        for extra in [[], rows, [{'index': 0, 'relevance_score': 0.9}]]:
            self.request.return_value = 200, {'results': rows + extra}
            self.assertFalse(self.call('radiance_rerank', **args)['ok'])
        self.assertNotIn('top_n', self.request.call_args.args[2])

    def test_embed(self):
        args = dict(model='org/embed', input=['first', 'second'])
        rows = [{'index': 1, 'embedding': [1.0]}, {'index': 0, 'embedding': [0.0]}]
        self.request.return_value = 200, {'data': rows}
        self.assertEqual(self.call('radiance_embed', **args)['data'], rows)
        self.request.assert_called_once_with('POST', 'http://localhost/v1/embeddings', args, timeout=120)
        for vector in [[], [False], [float('nan')], [1, 2]]:
            rows[0]['embedding'] = vector
            self.assertFalse(self.call('radiance_embed', **args)['ok'])

    def test_bad_inputs_never_post(self):
        self.assertFalse(self.call('radiance_embed', model='m', input=[' '])['ok'])
        self.assertFalse(self.call('radiance_rerank', model='m', query='q', documents=['a'], top_n=True)['ok'])
        self.request.assert_not_called()
