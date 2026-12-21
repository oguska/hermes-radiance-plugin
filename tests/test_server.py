import json
import unittest
from unittest.mock import patch

from plugins import radiance


class Server(unittest.TestCase):
    @patch.object(radiance, '_server_root', return_value='http://localhost')
    @patch.object(radiance, '_request')
    def test_inspect(self, request, root):
        model = 'org/a+b'
        card = {'id': model, 'state': 'cold'}
        fleet = {'models': [card]}
        request.return_value = 200, fleet
        result = json.loads(radiance.handle_fleet({'model': model}))
        self.assertIn('model_info_error', result)
        self.assertEqual(request.call_count, 1)
        card['state'] = 'resident'
        info = {'server': {'model': model, 'path': 'private'},
                'engine': {'prefix_cache': False, 'kv_groups': [{'bytes': 7, 'path': 'private'}]}}
        request.side_effect = [(200, fleet), (200, info)]
        result = json.loads(radiance.handle_fleet({'model': model}))
        self.assertNotIn('private', str(result))
        self.assertEqual(result['model_info']['engine']['kv_groups'], [{'bytes': 7}])
        self.assertEqual(request.call_args.args, ('GET', 'http://localhost/server_info?model=org%2Fa%2Bb'))

    @patch.object(radiance, '_read_env', return_value='')
    def test_other_chat_provider_is_not_radiance(self, env):
        with patch.dict('sys.modules', {'hermes_cli.config': unittest.mock.Mock()}):
            from hermes_cli.config import load_config
            load_config.return_value = {'model': {'provider': 'other', 'base_url': 'https://other/v1'}}
            self.assertEqual(radiance._server_root(), 'http://127.0.0.1:8000')

    @patch.object(radiance, '_server_root', return_value='http://localhost')
    @patch.object(radiance, '_request')
    def test_check_never_applies(self, request, root):
        request.return_value = 200, {'models': ['m'], 'virtual': [], 'path': 'private'}
        args = {'action': 'reload_check', 'candidate': 'models: {}'}
        result = json.loads(radiance.handle_admin(args))
        self.assertTrue(result['ok'])
        self.assertNotIn('private', str(result))
        request.assert_called_once_with('POST', 'http://localhost/admin/reload/check', b'models: {}')
        args['action'] = 'reload'
        self.assertFalse(json.loads(radiance.handle_admin(args))['ok'])
        self.assertEqual(request.call_count, 1)

    @patch.object(radiance, '_server_root', return_value='http://localhost')
    @patch.object(radiance, '_request')
    def test_reload_refusal(self, request, root):
        from io import BytesIO
        from urllib.error import HTTPError
        body = BytesIO(b'{"error":{"message":"listener change requires restart"}}')
        request.side_effect = HTTPError(root.return_value, 409, 'Conflict', {}, body)
        result = radiance.handle_admin({'action': 'reload_check', 'candidate': 'models: []'})
        self.assertIn('requires restart', result)
