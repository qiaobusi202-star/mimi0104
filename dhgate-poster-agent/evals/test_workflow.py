import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('poster_agent', ROOT/'scripts/poster_agent.py')
agent = importlib.util.module_from_spec(spec); spec.loader.exec_module(agent)

def png(width, height):
    def chunk(kind, data):
        return struct.pack('>I', len(data))+kind+data+struct.pack('>I', zlib.crc32(kind+data)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(b''.join(b'\x00'+b'\xff\xff\xff'*width for _ in range(height))))+chunk(b'IEND',b'')

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name); self.job = self.base/'job'
        agent.init_job(self.job)
        self.brief = agent.read_json(ROOT/'templates/brief.example.json')
        self.brief['sizes'] = [{'width':8,'height':12,'cta':False}]
        agent.write_json(self.job/'brief.json',self.brief)

    def prepared_fixture(self):
        # Synthetic files exercise bookkeeping only, not native-editor validity.
        source=self.job/'sources/main.psd'; source.write_bytes(b'8BPS'+b'fixture-only-not-a-production-PSD')
        export=self.job/'exports/8x12.png'; export.write_bytes(png(8,12))
        evidence=self.job/'evidence/fixture.txt'; evidence.write_text('Synthetic attestation for unit tests only.',encoding='utf-8')
        digest=agent.sha256(source)
        manifest={'schema_version':1,'version':'test','source_files':[{'path':'sources/main.psd','sha256':digest}],'exports':[{'path':'exports/8x12.png','sha256':agent.sha256(export),'width':8,'height':12}],'support_files':[]}
        checks=[{'id':i,'status':'pass','method':'synthetic_fixture','observer':'unit-test','detail':'Bookkeeping test, not real visual QA.','evidence':['evidence/fixture.txt'],'artifact_sha256':digest} for i in agent.REQUIRED_CHECKS]
        agent.write_json(self.job/'manifest.json',manifest);agent.write_json(self.job/'verification.json',{'schema_version':1,'brief_sha256':agent.sha256(self.job/'brief.json'),'manifest_sha256':agent.sha256(self.job/'manifest.json'),'checks':checks})
        return source,export,manifest

    def test_init_does_not_invent_demand(self):
        job=self.base/'blank';agent.init_job(job)
        self.assertTrue(agent.validate_brief(agent.read_json(job/'brief.json')))

    def test_init_refuses_nonempty_folder(self):
        with self.assertRaises(ValueError):agent.init_job(self.job)

    def test_brief_accepts_custom_size(self):
        self.assertEqual(agent.validate_brief(self.brief),[])

    def test_duplicate_dimensions_rejected(self):
        self.brief['sizes']*=2
        self.assertTrue(any('duplicate' in x for x in agent.validate_brief(self.brief)))

    def test_boolean_dimension_rejected(self):
        self.brief['sizes'][0]['width']=True
        self.assertTrue(agent.validate_brief(self.brief))

    def test_cta_requires_explicit_value(self):
        del self.brief['sizes'][0]['cta']
        self.assertTrue(agent.validate_brief(self.brief))

    def test_planner_keeps_requested_sizes_only(self):
        p=agent.plan_job(self.job)
        self.assertEqual([b['id'] for b in p['artboards']],['8x12'])
        self.assertFalse(list((self.job/'sources').iterdir()))

    def test_paths_reject_traversal_absolute_and_windows_drive(self):
        for p in ('../x','/tmp/x','C:/outside','..\\outside'):
            with self.subTest(p=p),self.assertRaises(ValueError):agent.job_path(self.job,p)

    def test_unverified_does_not_pass_or_package(self):
        self.assertEqual(agent.qa_job(self.job)['status'],'failed')
        with self.assertRaises(ValueError):agent.package_job(self.job,self.base/'bad.zip')
        self.assertFalse((self.base/'bad.zip').exists())

    def test_draft_package_is_labelled(self):
        r=agent.package_job(self.job,self.base/'draft.zip',True)
        self.assertIn('WORKING-DRAFT',r['output'])
        with zipfile.ZipFile(r['output']) as z:self.assertIn('WORKING-DRAFT',z.read('PACKAGE-STATUS.txt').decode())

    def test_verified_bookkeeping_package_contains_only_manifest_and_evidence(self):
        self.prepared_fixture();(self.job/'inputs/private.txt').write_text('Do not package')
        self.assertEqual(agent.qa_job(self.job)['status'],'passed')
        r=agent.package_job(self.job,self.base/'verified.zip')
        with zipfile.ZipFile(r['output']) as z:
            self.assertNotIn('inputs/private.txt',z.namelist())
            self.assertIn('evidence/fixture.txt',z.namelist())

    def test_stale_native_source_hash_fails(self):
        source,_,_=self.prepared_fixture();source.write_bytes(source.read_bytes()+b'changed')
        r=agent.qa_job(self.job)
        self.assertEqual(r['status'],'failed');self.assertTrue(any('Hash mismatch' in x for x in r['errors']))

    def test_even_updated_manifest_needs_current_source_attestation(self):
        source,_,m=self.prepared_fixture();source.write_bytes(source.read_bytes()+b'changed');m['source_files'][0]['sha256']=agent.sha256(source);agent.write_json(self.job/'manifest.json',m)
        self.assertTrue(any('current-source' in x for x in agent.qa_job(self.job)['errors']))

    def test_wrong_export_dimensions_fail(self):
        _,export,m=self.prepared_fixture();export.write_bytes(png(9,12));m['exports'][0]['sha256']=agent.sha256(export);agent.write_json(self.job/'manifest.json',m)
        self.assertTrue(any('PNG size' in x for x in agent.qa_job(self.job)['errors']))

    def test_missing_evidence_fails(self):
        self.prepared_fixture();(self.job/'evidence/fixture.txt').unlink()
        self.assertEqual(agent.qa_job(self.job)['status'],'failed')

    def test_missing_cta_check_fails(self):
        self.prepared_fixture();v=agent.read_json(self.job/'verification.json');v['checks']=[c for c in v['checks'] if c['id']!='cta'];agent.write_json(self.job/'verification.json',v)
        self.assertTrue(any('cta' in x for x in agent.qa_job(self.job)['errors']))

    def test_brief_change_invalidates_evidence_even_when_size_unchanged(self):
        self.prepared_fixture();b=agent.read_json(self.job/'brief.json');b['copy'][0]['text']='New unverified headline';agent.write_json(self.job/'brief.json',b)
        self.assertTrue(any('stale: brief' in x for x in agent.qa_job(self.job)['errors']))

    def test_packaging_rejects_path_escape(self):
        self.prepared_fixture();m=agent.read_json(self.job/'manifest.json');m['support_files']=[{'path':'../secret.txt','sha256':'x'}];agent.write_json(self.job/'manifest.json',m)
        with self.assertRaises(ValueError):agent.package_job(self.job,self.base/'escape.zip',True)

    def test_layout_overlap_rejected(self):
        c=agent.read_json(ROOT/'templates/layout.example.json');c['artboards'][1]['origin']=[0,0]
        with self.assertRaises(ValueError):agent.validate_layout(c,self.base)

    def test_layout_rejects_invalid_numbers(self):
        c=agent.read_json(ROOT/'templates/layout.example.json');c['artboards'][0]['layers'][1]['size']=float('nan')
        with self.assertRaises(ValueError):agent.validate_layout(c,self.base)

    def test_emission_is_only_script_and_no_artwork(self):
        c=agent.read_json(ROOT/'templates/layout.example.json');c['output_dir']='native-out';agent.write_json(self.base/'layout.json',c)
        r=agent.emit_photoshop(self.base/'layout.json',self.base/'build.jsx')
        self.assertEqual(r['status'],'generated_not_executed');self.assertFalse((self.base/'native-out').exists())

    def test_safe_install_refuses_different_existing_version(self):
        r=agent.install('generic',self.base/'skills');p=Path(r['path']);(p/'SKILL.md').write_text('different')
        with self.assertRaises(ValueError):agent.install('generic',self.base/'skills')
        self.assertEqual((p/'SKILL.md').read_text(),'different')

if __name__=='__main__':unittest.main()
