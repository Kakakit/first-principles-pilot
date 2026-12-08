import csv,json,math,subprocess,sys,tempfile,unittest
from fractions import Fraction
from pathlib import Path
import numpy as np
import spglib
from pymatgen.io.vasp import Poscar
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'scripts'))
from scan import settings,sample_scan,change_flags,summarize,analyze_scan
from group_info import hall_reference,verified_generators,xyz_expression
from symmetry import analyze,parse_structure
from presentation import render

def row(number=1,hall=1,groups=((1,),(2,))):
    return {'space_group_number':number,'space_group_symbol':str(number),'hall_number':hall,'choice':'','equivalent_groups':[{'representative_1based':g[0],'site_indices_1based':list(g)} for g in groups]}

class ScanTests(unittest.TestCase):
    def test_config(self):
        self.assertEqual(settings({})['sample_count'],41)
        for change in [{'symprec_min_angstrom':.2},{'sample_count':2},{'sample_count':True},{'symprec_max_angstrom':float('nan')},{'angle_tolerance_degree':0}]:
            with self.assertRaises(ValueError):settings(change)
    def test_nonmonotonic_and_third_group(self):
        def evaluate(t):return row(1 if t<.002 else 2 if t<.006 else 3 if t<.02 else 1)
        result=sample_scan(evaluate,1e-3,.1,5)
        self.assertEqual([t['lower_number'] for t in result['transitions']],[1,2,3])
        self.assertTrue(all(t['ratio']<=1.01 for t in result['transitions']))
        self.assertLessEqual(result['scan']['calls'],120)
    def test_third_label_discovered_in_refinement(self):
        result=sample_scan(lambda t:row(1 if t<.003 else 2 if t<.007 else 3),.001,.1,3)
        self.assertEqual([s['space_group_number'] for s in result['stable_segments']],[1,2,3])
    def test_setting_and_partition(self):
        a=row(2,2);b=row(2,3)
        self.assertEqual(change_flags(a,b),['setting'])
        b=row(2,2,((1,2),));self.assertEqual(change_flags(a,b),['equivalent_atoms'])
        b=row(2,2,((2,),(1,)));self.assertEqual(change_flags(a,b),[])
        result=sample_scan(lambda t:row(2,2 if t<.01 else 3),.001,.1,3)
        self.assertEqual(result['scan']['calls'],3)
    def test_failure_is_gap(self):
        def ev(t):
            if .009<t<.011:raise RuntimeError('识别失败')
            return row()
        result=sample_scan(ev,.001,.1,3)
        self.assertEqual(len(result['stable_segments']),2)
        self.assertEqual(result['scan']['failed_sample_count'],1)
        self.assertNotIn('space_group_number',result['results'][1])
    def test_failed_midpoint_retains_unresolved_bracket(self):
        def ev(t):
            if .0031<t<.0032:raise RuntimeError('失败')
            return row(1 if t<.004 else 2)
        result=sample_scan(ev,.001,.1,3)
        self.assertTrue(result['transitions'][0]['contains_failed_samples'])
        self.assertFalse(result['transitions'][0]['resolution_met'])
        self.assertEqual(result['scan']['unresolved_number_changes'],1)
    def test_budget(self):
        result=sample_scan(lambda t:row(1 if t<.00101 else 2),.001,.1,3,limit=5)
        self.assertEqual(result['scan']['calls'],5)
        self.assertTrue(result['scan']['budget_exhausted'])
        self.assertEqual(result['scan']['unresolved_number_changes'],1)
    def test_hall_changes_break_segment(self):
        rows=[{**row(2,h),'symprec_angstrom':t} for h,t in [(2,.001),(3,.01),(3,.1)]]
        segments,transitions=summarize(rows);self.assertEqual(len(segments),2);self.assertEqual(transitions[0]['flags'],['setting'])

class ScientificTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.ideal=analyze_scan(ROOT/'fixtures/POSCAR','POSCAR',{})
    def test_ideal_and_legacy_fields(self):
        self.assertEqual(len(self.ideal['results']),41)
        self.assertEqual({r['space_group_number'] for r in self.ideal['results']},{227})
        old=analyze(ROOT/'fixtures/POSCAR','POSCAR',5)
        self.assertEqual(len(old['results']),3)
        for before in old['results']:
            after=min(self.ideal['results'],key=lambda r:abs(r['symprec_angstrom']-before['symprec_angstrom']))
            for key,value in before.items():
                if key=='equivalent_groups':
                    for old_group,new_group in zip(value,after[key]):
                        for field,item in old_group.items():self.assertEqual(new_group[field],item)
                elif key!='symprec_angstrom':self.assertEqual(after[key],value)
    def test_distorted_real_structure_and_input_operation_mapping(self):
        _,s=parse_structure(ROOT/'fixtures/POSCAR');s.translate_sites([0],[.0003,.0002,.0001],frac_coords=True)
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'POSCAR';Poscar(s).write_file(path);result=analyze_scan(path,'POSCAR',{})
        self.assertGreater(len({r.get('space_group_number') for r in result['results']}),1)
        self.assertTrue(result['transitions'])
        for r in self.ideal['results'][:1]:
            _,ideal=parse_structure(ROOT/'fixtures/POSCAR')
            for op in r['input_operations']:
                mapped=ideal.frac_coords@np.array(op['rotation']).T+op['translation']
                for coords in mapped:
                    delta=ideal.frac_coords-coords;delta-=np.rint(delta)
                    self.assertLess(np.linalg.norm(delta,axis=1).min(),1e-7)
    def test_all_530_hall_independent_fraction_closure(self):
        for h in range(1,531):
            ref=hall_reference(h);g=ref['generators'];self.assertEqual(g['status'],'VERIFIED',h)
            raw=spglib.get_symmetry_from_database(h)
            def key(r,t):return (tuple(int(v) for row in r for v in row),tuple(Fraction(float(v)).limit_denominator(96)%1 for v in t))
            expected={key(r,t) for r,t in zip(raw['rotations'],raw['translations'])}
            generators=[key(raw['rotations'][i-1],raw['translations'][i-1]) for i in g['operation_ids']]
            identity=((1,0,0,0,1,0,0,0,1),(Fraction(0),)*3);seen={identity};todo=[identity]
            while todo:
                a,at=todo.pop()
                for b,bt in generators:
                    r=tuple(sum(a[3*i+k]*b[3*k+j] for k in range(3)) for i in range(3) for j in range(3))
                    t=tuple((at[i]+sum(a[3*i+k]*bt[k] for k in range(3)))%1 for i in range(3));value=(r,t)
                    self.assertIn(value,expected,h)
                    if value not in seen:seen.add(value);todo.append(value)
            self.assertEqual(seen,expected,h)
            self.assertEqual(g['cell_translation_generators'],[[1,0,0],[0,1,0],[0,0,1]])
    def test_screw_glide_centering_and_origins(self):
        for h in [6,9,21,81,90,292,458,525,526]:
            ref=hall_reference(h);self.assertIn('不是输入晶胞',ref['basis']);self.assertEqual(ref['generators']['status'],'VERIFIED')
        self.assertNotEqual(hall_reference(525)['choice'],hall_reference(526)['choice'])
        self.assertEqual(xyz_expression([[0,-1,0],[1,0,0],[0,0,1]],[0,.5,1/3]),'-y, x+1/2, z+1/3')
    def test_invalid_reference_not_verified(self):
        eye=np.eye(3,dtype=int)
        for r,t in [([eye,eye],[[0,0,0],[0,0,0]]),([eye,eye],[[0,0,0],[.1234567,0,0]]),([eye,eye],[[0,0,0],[1/3,0,0]])]:
            with self.assertRaises(ValueError):verified_generators(r,t)
    def test_new_and_legacy_presentations_frozen_only(self):
        for data in [self.ideal,analyze(ROOT/'fixtures/POSCAR','POSCAR',5)]:
            with tempfile.TemporaryDirectory() as d:
                source=Path(d)/'source';out=Path(d)/'view';source.mkdir();(source/'symmetry.json').write_text(json.dumps(data))
                manifest=render({'source_dir':str(source),'output_dir':str(out)});index=json.loads((out/'data.json').read_text())
                self.assertEqual(index['legacy'],'scan' not in data)
                self.assertEqual(len(index['results']),len(data['results']))
                self.assertNotIn('/* MAIN */',(out/'index.html').read_text())
                for asset in manifest['assets']:self.assertLess((out/asset['path']).stat().st_size,9*1024*1024)
                if index['legacy']:
                    self.assertNotIn('stable_segments',index);self.assertEqual(index['hall_references'],{})
                    self.assertNotIn('input_operations',json.loads((out/'sample-0.json').read_text()))
    def test_protocol_check_run_csv(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);request={'schema':'fpilot.extension-request.v2','inputs':{'structure':[{'path':str(ROOT/'fixtures/POSCAR'),'name':'POSCAR'}]},'options':{'angle_tolerance_degree':5,'sample_count':3},'sources':[],'output_dir':d,'result_file':str(out/'result.json')}
            path=out/'request.json';path.write_text(json.dumps(request))
            for action in ['doctor','check','run']:
                run=subprocess.run([sys.executable,str(ROOT/'scripts/cli.py'),action,'--request',str(path)],capture_output=True,text=True)
                self.assertEqual(run.returncode,0,run.stderr)
                answer=json.loads(run.stdout)
                if action=='doctor':self.assertTrue(answer['ready'])
                if action=='check':self.assertEqual(answer['status'],'APPLICABLE')
            result=json.loads((out/'result.json').read_text());self.assertEqual(result['scientific_validation'],'INSUFFICIENT')
            with (out/'symmetry.csv').open(encoding='utf-8-sig') as stream:rows=list(csv.DictReader(stream))
            self.assertEqual(len(rows),3);self.assertEqual(rows[0]['space_group_number'],'227')

if __name__=='__main__':unittest.main()
