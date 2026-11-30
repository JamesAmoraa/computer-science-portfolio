from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from contract_guard import compare, read_contract, InputError

ROOT = Path(__file__).resolve().parent
def fixture(name): return json.loads((ROOT / 'fixtures' / (name + '.json')).read_text())
def cli(*args): return subprocess.run([sys.executable, str(ROOT / 'contract_guard.py'), *map(str,args)], cwd=ROOT, text=True, encoding='utf-8', capture_output=True)

class CompatibilityTest(unittest.TestCase):
    def setUp(self):
        self.base = fixture('baseline')
        self.next = deepcopy(self.base)

    def diff(self):
        return compare(read_contract(self.base), read_contract(self.next))

    def test_compatible_changes_have_exit_zero_and_machine_readable_output(self):
        result = cli('fixtures/baseline.json', 'fixtures/compatible.json', '--format', 'json')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout), {'status':'compatible', 'changes':[]})

    def test_six_regressions_have_exit_one_and_stable_finding_order(self):
        result = cli('fixtures/baseline.json', 'fixtures/breaking.json', '--format', 'json')
        self.assertEqual(result.returncode, 1)
        output = json.loads(result.stdout)
        self.assertEqual(output['status'],'breaking')
        findings = output['changes']
        self.assertEqual(len(findings),6)
        self.assertEqual({f['kind'] for f in findings}, {
            'INPUT_REQUIRED_ADDED','INPUT_ENUM_NARROWED','OUTPUT_REQUIRED_REMOVED',
            'OUTPUT_PROPERTY_REMOVED','OUTPUT_ENUM_EXPANDED','RESPONSE_STATUS_ADDED'})
        self.assertEqual(findings, sorted(findings, key=lambda f:(f['location'],f['kind'],f['detail'])))

    def test_removed_operations_and_parameters(self):
        op = self.base['paths']['/checks']['post']
        op['parameters'] = [{'name':'region','in':'query','schema':{'type':'string'}}]
        del self.next['paths']['/devices/{id}']
        self.assertEqual({c.kind for c in self.diff()}, {'OPERATION_REMOVED','PARAMETER_REMOVED'})

    def test_new_required_query_and_body_are_breaking(self):
        self.next['paths']['/devices/{id}']['get']['parameters'].append(
            {'name':'latest','in':'query','required':True,'schema':{'type':'boolean'}})
        del self.base['paths']['/checks']['post']['requestBody']
        self.assertEqual({c.kind for c in self.diff()}, {'PARAMETER_REQUIRED','REQUEST_BODY_REQUIRED'})

    def test_input_and_output_variance(self):
        safe = fixture('compatible')
        op = safe['paths']['/devices/{id}']['get']
        s = op['responses']['200']['content']['application/json']['schema']
        s['properties']['state']['enum'].remove('degraded')
        s['required'].append('notes')
        self.assertEqual(compare(read_contract(self.base),read_contract(safe)), [])
        s['properties']['extra'] = {'type':'boolean'}
        self.assertEqual(compare(read_contract(self.base),read_contract(safe))[0].kind, 'OUTPUT_PROPERTY_ADDED')

    def test_array_item_type_diff_and_escaped_property_pointer(self):
        a = self.base['paths']['/checks']['post']['requestBody']['content']['application/json']['schema']
        b = self.next['paths']['/checks']['post']['requestBody']['content']['application/json']['schema']
        a['properties']['routes/old~v1'] = {'type':'array','items':{'type':'integer'}}
        b['properties']['routes/old~v1'] = {'type':'array','items':{'type':'string'}}
        finding = self.diff()[0]
        self.assertEqual(finding.kind, 'TYPE_CHANGED')
        self.assertTrue(finding.location.endswith('/properties/routes~1old~0v1/items'))

    def test_default_open_object_and_reference_rejected(self):
        s = self.next['paths']['/checks']['post']['requestBody']['content']['application/json']['schema']
        del s['additionalProperties']
        with self.assertRaisesRegex(InputError, 'additionalProperties'):
            self.diff()
        s['additionalProperties'] = False
        s['properties']['device']['$ref'] = '#/components/schemas/Device'
        with self.assertRaisesRegex(InputError, r'\$ref'):
            self.diff()

    def test_unsupported_operation_security_fails_closed(self):
        self.next['paths']['/checks']['post']['security'] = []
        with self.assertRaisesRegex(InputError, 'security'):
            self.diff()

    def test_duplicate_malformed_and_missing_files_exit_two(self):
        with TemporaryDirectory() as d:
            bad = Path(d) / 'bad.json'
            for invalid in ('{"openapi":"3.0.3","openapi":"3.0.2"}', '[', b'\xff', 'NaN'):
                bad.write_bytes(invalid if isinstance(invalid, bytes) else invalid.encode())
                result = cli('fixtures/baseline.json', bad, '--format', 'json')
                self.assertEqual((result.returncode,json.loads(result.stdout)['status']), (2,'input_error'))
            bad.unlink()
            self.assertEqual(cli('fixtures/baseline.json',bad).returncode,2)

    def test_malformed_paths_and_required_names_rejected(self):
        self.next['paths']['/devices/{id}']['get']['parameters'] = []
        with self.assertRaisesRegex(InputError, 'missing path'):
            self.diff()
        s = self.base['paths']['/checks']['post']['requestBody']['content']['application/json']['schema']
        s['required'] = ['undefined']
        with self.assertRaisesRegex(InputError, 'required names'):
            self.diff()

if __name__ == '__main__':
    unittest.main()
