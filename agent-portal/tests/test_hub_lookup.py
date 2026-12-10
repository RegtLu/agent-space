import io
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import server


class LookupTest(unittest.TestCase):
    def test_only_not_found_counts_as_absent(self):
        for code in (404, 503):
            error = HTTPError('http://fixture', code, '', {}, None)
            with patch.object(server, 'urlopen', side_effect=error):
                if code == 404:
                    self.assertEqual(server.hub_agent('id'), {})
                else:
                    with self.assertRaises(server.Problem):
                        server.hub_agent('id')
        with patch.object(server, 'urlopen', return_value=io.BytesIO(b'{}')):
            with self.assertRaises(server.Problem):
                server.hub_agent('id')
