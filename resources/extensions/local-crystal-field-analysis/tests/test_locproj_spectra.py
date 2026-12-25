import sys,tempfile,unittest
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from project_spectra import project,ORDER
from locproj_model import read_settings


class LocalSpectraTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.lp=self.root/'LOCPROJ'
        self.eig=self.root/'EIGENVAL'
        self.eig.write_text('header\n'*5+'2 2 1\n\n0 0 0 0.33333333\n1 -1 0 1 1\n\n.333 0 0 .66666667\n1 2 3 0 0\n')
        raw='2 3 1 5\n'+''.join(f'ISITE: 1 PAW projector : {label}\n' for label in ORDER)
        for spin in [1,2]:
            for k,e in enumerate([2,-1,2],1):
                raw+=f'orbital {spin} {k} 1 {e+spin-1} 0\n1 0 1\n2 0 1\n3 0 0\n4 0 0\n5 0 0\n'
        self.lp.write_text(raw)
        r=np.eye(5)
        r[:2,:2]=np.array([[1,1],[-1,1]])/np.sqrt(2)
        self.frames={1:r}

    def test_full_mesh_and_optional_ibz(self):
        grid,y,a=project(self.lp,self.eig,self.frames,.25)
        self.assertEqual((a['nk'],a['eigenval_nk']),(3,2))
        self.assertEqual(a['energy_source'],'LOCPROJ')
        np.testing.assert_allclose(y,project(self.lp,None,self.frames,.25)[1])
        np.testing.assert_allclose(y[1,0,0].sum(axis=-1)*.01,[2,0,0,0,0],atol=1e-12)
        self.assertAlmostEqual(np.dot(y[1,0,0,0],grid)*.01/2,.75)
        self.assertLess(a['max_centroid_error_ev'],1e-10)
        self.assertLess(a['state_trace_error'],1e-10)

    def test_mismatch_and_incomplete_projection(self):
        self.eig.write_text(self.eig.read_text().replace('1 2 3','1 3 3'))
        with self.assertRaisesRegex(ValueError,'加权能谱'):project(self.lp,self.eig,self.frames,0)
        old=self.lp.read_text()
        for raw in [old.replace('orbital 1 2','orbital 1 1'),old[:-7],old.replace('1 0 1\n2','1 0 nan\n2')]:
            self.lp.write_text(raw)
            with self.assertRaises(ValueError):project(self.lp,None,self.frames,0)

    def test_static_symmetry(self):
        path=self.root/'OUTCAR'
        for sym in [-1,0,2]:
            path.write_text(f'ISYM = {sym}\nNSW = 0\nISPIN = 2\naborting loop because EDIFF is reached\nGeneral timing and accounting informations\n')
            self.assertEqual(read_settings(path)['spin'],2)
        path.write_text(path.read_text()+'LSORBIT = T\n')
        with self.assertRaisesRegex(ValueError,'共线'):read_settings(path)
