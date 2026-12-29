"""Offline contract tests. Stub verdicts are NEVER scientific results."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fixture
import review


class Reviewer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)/'wrong'
        fixture.build(cls.root, falsehood=True)
        cls.binding, cls.packet = review.prepare(cls.root)
        cls.units = cls.packet['units']
        cls.stub = {'reviews':[dict(id=k,verdict='SUPPORTED',claims=u['allowed_support'],reason='TEST ONLY')
                               for k,u in cls.units.items()]}

    def test_semantic_mutation_reaches_reviewer(self):
        self.assertIn('was complete.', self.units['description.1']['text'])
        self.assertIn('does not yet define the complete', self.packet['citations']['C0001']['source_quote'])
        self.assertTrue(self.packet['context'])
        self.assertTrue(all(c['source_quote'] for c in self.packet['context'].values()))
        for verdict in review.VERDICTS:
            result = deepcopy(self.stub)
            next(r for r in result['reviews'] if r['id']=='description.1')['verdict'] = verdict
            self.assertEqual(review.judge(self.units,result),verdict=='SUPPORTED')

    def test_fail_closed(self):
        for mutation in [lambda rows:rows.pop(), lambda rows:rows.append(rows[0]),
                         lambda rows:rows[0].update(id='unknown'),lambda rows:rows[0].update(reason=''),
                         lambda rows:rows[0].update(verdict='OK'),lambda rows:rows[0].update(claims=['C0002'])]:
            result = deepcopy(self.stub)
            mutation(result['reviews'])
            with self.assertRaises(ValueError):
                review.judge(self.units,result)

    def test_no_fallback(self):
        with patch.dict('os.environ',ORACLE_SCRIPT_PROVIDER='openai'), patch.object(review.script_agent,'ask') as ask:
            with self.assertRaisesRegex(ValueError,'only Hermes'):
                review.evaluate(self.root,self.binding,self.packet)
            ask.assert_not_called()
        with patch.dict('os.environ',ORACLE_SCRIPT_PROVIDER='hermes'), patch.object(review.script_agent,'ask',side_effect=ValueError('offline')) as ask:
            with self.assertRaisesRegex(ValueError,'offline'):
                review.evaluate(self.root,self.binding,self.packet)
            ask.assert_called_once()

    def test_stale(self):
        with patch.dict('os.environ',ORACLE_SCRIPT_PROVIDER='hermes'), patch.object(review.script_agent,'ask',return_value=self.stub):
            saved, _ = review.evaluate(self.root,self.binding,self.packet)
        self.assertTrue(review.evaluate(self.root,self.binding,self.packet,saved)[1])
        damaged = deepcopy(saved)
        damaged['result']['reviews'][0]['reason'] = 'edited'
        with self.assertRaisesRegex(ValueError,'damaged'):
            review.evaluate(self.root,self.binding,self.packet,damaged)
        for file in ('episode.json','graph.json','out/short/short.mp4','out/short/metadata.json',
                     'out/short/description.txt','out/short/transcript.txt','out/short/captions.srt'):
            path = self.root/file
            original = path.read_bytes()
            try:
                path.write_bytes(original+b' ')
                with self.assertRaisesRegex(ValueError,'changed'):
                    review.evaluate(self.root,self.binding,self.packet,saved)
            finally:
                path.write_bytes(original)
        with self.assertRaisesRegex(ValueError,'stale'):
            review.evaluate(self.root,dict(self.binding,review_basis='changed'),self.packet,saved)


if __name__ == '__main__':
    unittest.main()
