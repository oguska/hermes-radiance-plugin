import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import URLError

from plugins.radiance.dashboard import plugin_api as api


class Dashboard(unittest.TestCase):
    @patch.object(api, '_server_root', return_value='http://localhost')
    @patch.object(api, '_request')
    def test_load_timeout_is_uncertain_not_failure(self, request, root):
        body = SimpleNamespace(action='load', model='q')
        for error in (TimeoutError(), URLError(TimeoutError())):
            request.side_effect = error
            self.assertTrue(api.admin(body)['unconfirmed'])
            self.assertGreaterEqual(request.call_args.kwargs.get('timeout', 10), 120)
        request.side_effect = ConnectionRefusedError()
        with self.assertRaises(api.HTTPException) as exc:
            api.admin(body)
        self.assertEqual(exc.exception.status_code, 502)
