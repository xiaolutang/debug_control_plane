import json
import unittest
from concurrent.futures import ThreadPoolExecutor
import protocol as p

MAX_SAFE=9007199254740991
INSTANCE='a'*32

def changed(**changes):
    return dict({'type':'capabilitiesChanged','hubProtocol':2,'instanceId':INSTANCE,'generation':1,'registryRevision':0},**changes)

def hello(version):
    return {'type':'hello','hubProtocol':version,'instanceId':INSTANCE,'deviceId':'d','deviceName':'D','appId':'a','appName':'A'}

def snapshot(version,revision):
    return {'type':'snapshotResult','hubProtocol':version,'instanceId':INSTANCE,'generation':1,'requestId':'r','registryRevision':revision,'capabilities':[]}

class ProtocolV2Tests(unittest.TestCase):
    def assert_error(self,frame,code='invalid_frame',versions=(1,2)):
        with self.assertRaises(p.FrameError) as e:
            p.decode_frame(json.dumps(frame),accepted_versions=versions)
        self.assertEqual(code,e.exception.code)
        with self.assertRaises(p.FrameError) as e:
            p.encode_frame(frame,accepted_versions=versions)
        self.assertEqual(code,e.exception.code)

    def test_v1_default_kept_and_v2_is_explicit(self):
        self.assertEqual(p.decode_frame(p.encode_frame(hello(1))),hello(1))
        self.assert_error(hello(2),'protocol_incompatible',versions=(1,))
        with self.assertRaises(p.FrameError) as e: p.decode_frame(json.dumps(hello(2)))
        self.assertEqual('protocol_incompatible',e.exception.code)

    def test_transition_and_final_modes_version_matrix(self):
        for version in (1,2):
            frame=hello(version)
            with self.subTest(version=version):
                self.assertEqual(p.decode_frame(p.encode_frame(frame,accepted_versions=(1,2)),accepted_versions=(1,2)),frame)
        self.assertEqual(p.decode_frame(p.encode_frame(hello(2),accepted_versions=(2,)),accepted_versions=(2,)),hello(2))
        self.assert_error(hello(1),'protocol_incompatible',versions=(2,))

    def test_changed_roundtrip_at_revision_boundaries(self):
        for revision in (0,1,MAX_SAFE):
            frame=changed(registryRevision=revision)
            with self.subTest(revision=revision):
                self.assertEqual(p.decode_frame(p.encode_frame(frame,accepted_versions=(2,)),accepted_versions=(2,)),frame)

    def test_changed_requires_exact_fields_and_valid_id(self):
        frame=changed()
        cases=[{k:v for k,v in frame.items() if k!=key} for key in frame]
        cases.extend([dict(frame,extra=1),changed(instanceId='A'*32),changed(instanceId=''),changed(type='unknown')])
        for bad in cases:
            with self.subTest(case=bad): self.assert_error(bad)

    def test_changed_revision_invalid_values(self):
        for value in (-1,MAX_SAFE+1,1.0,True,None,'1'):
            with self.subTest(value=value): self.assert_error(changed(registryRevision=value))

    def test_v2_snapshot_uses_same_revision_boundary(self):
        for value in (0,MAX_SAFE):
            frame=snapshot(2,value)
            self.assertEqual(p.decode_frame(p.encode_frame(frame,accepted_versions=(2,)),accepted_versions=(2,)),frame)
        for value in (-1,MAX_SAFE+1,1.0,True,None):
            with self.subTest(value=value): self.assert_error(snapshot(2,value))

    def test_invalid_generation_is_rejected(self):
        for value in (0,-1,True,None,1.0,'1'):
            with self.subTest(value=value): self.assert_error(changed(generation=value))

    def test_changed_never_accepted_as_v1(self):
        self.assert_error(changed(hubProtocol=1))

    def test_protocol_type_validation_and_unknown_versions(self):
        for value in (True,1.0,'2',None):
            with self.subTest(value=value): self.assert_error(changed(hubProtocol=value))
        for value in (0,3,-1):
            with self.subTest(value=value): self.assert_error(changed(hubProtocol=value),'protocol_incompatible')

    def test_duplicate_keys_rejected(self):
        raw='{"hubProtocol":2,"type":"capabilitiesChanged","instanceId":"' + INSTANCE + '","generation":1,"registryRevision":1,"registryRevision":2}'
        with self.assertRaises(p.FrameError) as e: p.decode_frame(raw,accepted_versions=(2,))
        self.assertEqual('invalid_frame',e.exception.code)

    def test_v1_legacy_revision_limit_unchanged_in_transition(self):
        frame=snapshot(1,MAX_SAFE+1)
        self.assertEqual(p.decode_frame(p.encode_frame(frame,accepted_versions=(1,2)),accepted_versions=(1,2)),frame)

    def test_explicit_version_selection_has_no_cross_thread_state(self):
        def worker(index):
            version = (index % 2) + 1
            raw = json.dumps(hello(version))
            accepted = (version,)
            frame = p.decode_frame(raw, accepted_versions=accepted)
            try:
                p.decode_frame(json.dumps(hello(3-version)), accepted_versions=accepted)
            except p.FrameError as exc:
                return frame['hubProtocol'] == version and exc.code == 'protocol_incompatible'
            return False
        with ThreadPoolExecutor(max_workers=8) as executor:
            self.assertTrue(all(executor.map(worker, range(1000))))

    def test_v2_fields_do_not_change_v1_schema_registry(self):
        self.assertNotIn('capabilitiesChanged',p.FIELDS)
        self.assertIn('capabilitiesChanged',p.FIELDS_V2)

    def test_version_selection_configuration_rejects_invalid(self):
        for versions in ((),(True,), (1,3), '12', (1,1), None):
            with self.subTest(versions=versions):
                with self.assertRaises(ValueError): p.decode_frame(json.dumps(hello(1)),accepted_versions=versions)

if __name__=='__main__': unittest.main()
