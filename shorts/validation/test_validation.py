"""Only new temporary synthetic inputs. No network, agents, speech or upload."""
import json
from pathlib import Path
import tempfile
import unittest

from fixture import build, movie, save
from validate import inspect


class Consistency(unittest.TestCase):
    def test_synthetic(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)/'synthetic'
            build(root)
            rev, units, claims = inspect(root)
            self.assertEqual(set(units), {'question','1.heading','1.caption','1.diagram','description.1','description.2'})
            self.assertEqual(set(claims), {'C0001','C0002'})
            self.assertEqual(units['1.caption']['allowed_support'], ['C0001'])
            self.assertEqual(units['1.diagram']['allowed_support'], ['C0002'])
            # Deliberate corruptions, one at a time.
            for file, old, new, error in [
                ('graph.json', '2116237', '2116238', 'export mismatch'),
                ('graph.json', 'A large open reading frame', 'No reading frame', 'quote mismatch'),
                ('episode.json', '2485', '9999', 'unmatched numbers'),
                ('episode.json', 'HOMOLOGOUS_TO', 'ENCODES', 'diagram edge'),
                ('out/short/captions.srt', '2485', '9999', 'cue'),
                ('out/short/transcript.txt', '2485', '9999', 'transcript'),
                ('out/short/metadata.json', '2485', '9999', 'metadata'),
                ('out/short/description.txt', rev, '0'*40, 'description')]:
                with self.subTest(file=file, error=error):
                    path = root/file
                    original = path.read_text()
                    try:
                        path.write_text(original.replace(old,new))
                        with self.assertRaisesRegex(ValueError,error):
                            inspect(root)
                    finally:
                        path.write_text(original)
            for region in ('caption','citation'):
                with self.subTest(region=region):
                    movie(root,region)
                    with self.assertRaisesRegex(ValueError,region+' mismatch'):
                        inspect(root)


if __name__ == '__main__':
    unittest.main()
