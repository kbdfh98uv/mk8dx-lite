# SPDX-License-Identifier: GPL-3.0-or-later
import json
import hashlib
import struct
from pathlib import Path
import tempfile
import unittest
from build_bundle import build
from certify_candidate import certify,open_candidate
from inspect_image import ImageError
from test_audit_exefs import nso_with_exception_landing_pad
from test_candidate_system_events import OPS

class CandidateCertificateTests(unittest.TestCase):
    def test_native_certificate_and_manifest_fail_closed(self):
        raw=nso_with_exception_landing_pad();header=bytearray(raw[:0x100])
        tail=(*OPS,0xd61f0020,0xd63f03c0,0xd65f03c0,0,
              0xc85f7c23,0xc8047c22,0xc8dffc23,0xc89ffc22,0xc87f1023,0xc8251023,
              0xd5033f5f,0xd5033bbf,0x085ffc3f,0x081ffc22,
              0x485fffe1,0x4804ffe1,0x88dffc21,0x889ffc3f,0xd65f03c0)
        text=raw[0x100:0x118]+struct.pack(f'<{len(tail)}I',*tail)
        for off,val in ((0x18,len(text)),(0x60,len(text)),(0x20,0x100+len(text)),(0x30,0x200+len(text))):
            struct.pack_into('<I',header,off,val)
        header[0xa0:0xc0]=hashlib.sha256(text).digest();payload=header+text+raw[0x118:]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);exefs=root/'exefs';exefs.mkdir();out=root/'bundle'
            for name in ('rtld','main'):(exefs/name).write_bytes(payload)
            build(exefs,out,candidate=('candidate-cert','4.0.1',('rtld','main')),
                  guest_cpu='cortex-a57',embedded_roots=True,full_text_candidates=True,
                  candidate_system_events=True,unit_source_bytes=65536,
                  certification_build=True,relative_entries=True)
            result=certify(exefs,out,('rtld','main'))
            self.assertEqual(result['entries'],2*(len(text)//4))
            self.assertEqual(sum(m['undefined_events'] for m in result['modules']),4)
            self.assertEqual([(m['atomic_sites'], m['atomic_cases']) for m in result['modules']],
                             [(12, 25)] * 2)
            self.assertEqual(result['cross_module'],8)
            self.assertEqual([m['alignment_events'] for m in result['modules']],
                             [{'8':3,'9':3,'10':2,'11':2}]*2)
            self.assertEqual(result['invalid_targets'],12)
            self.assertFalse(result['production_ready'])
            with self.assertRaisesRegex(ImageError,'inventory mismatch'):
                open_candidate(exefs,out,('main',))
            path=out/'bundle.candidate.json';manifest=json.loads(path.read_text())
            manifest['required_features']|=1<<31;path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ImageError,'negotiation failed'):
                certify(exefs,out,('rtld','main'))
            with (out/'main'/'image.c').open('a') as f:f.write('\n/* changed */\n')
            with self.assertRaisesRegex(ImageError,'artifact hash mismatch'):
                open_candidate(exefs,out,('rtld','main'))

if __name__=='__main__':unittest.main()
