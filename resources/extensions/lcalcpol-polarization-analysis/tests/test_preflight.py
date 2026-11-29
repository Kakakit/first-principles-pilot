import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from preflight import inspect


class PolarizationPreflightTests(unittest.TestCase):
    def test_existing_fixture_and_incomplete_sample(self):
        text = (ROOT/'tests/fixtures/OUTCAR').read_text()
        for sample, complete, expected in [(text, True, 'APPLICABLE'), ('other data', True, 'NOT_APPLICABLE'),
                                           ('other data', False, 'BASIC')]:
            with self.subTest(expected=expected):
                result = inspect({'samples':[{'text':sample,'complete':complete}], 'source_count':1})
                self.assertEqual(result['status'], expected)
