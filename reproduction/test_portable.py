"""Portable offline engineering checks with frozen realistic inputs."""
from pathlib import Path
import sys,json,unittest
ROOT=Path(sys.argv.pop())
sys.path.insert(0,str(ROOT))
from qtm.store import Store,schemas
from qtm.common import encode,sha
from qtm.tokens import tokens
from qtm_v2.agent import dispatch
from qtm_v2.scoring import parse
from qtm_v2.feedback import initial
class Tests(unittest.TestCase):
    def setUp(self):
        self.obs=json.loads(next((ROOT/'state/formal_snapshots').glob('*-2K.json')).read_text())
        self.db=Store(self.obs)
    def tearDown(self):self.db.db.close()
    def test_permissions(self):
        for arm in ('R0','T0','S0'):
            self.assertEqual([x['function']['name'] for x in schemas(arm)],['calculate'])
            with self.assertRaises(ValueError):self.db.call(arm,'describe_obs',{'handle_id':self.obs[0]['handle_id']})
    def test_bounds(self):
        h=self.obs[0];self.assertLessEqual(tokens(encode(self.db.call('H','read_page',{'handle_id':h['handle_id'],'offset':0,'limit':20}))),1000)
        with self.assertRaises(ValueError):self.db.call('H','read_page',{'handle_id':h['handle_id'],'offset':0,'limit':21})
        with self.assertRaises((ValueError,KeyError)):self.db.call('H','describe_obs',{'handle_id':'external_handle'})
    def test_renderer(self):
        for a,b in [('R0','R+'),('T0','T+')]:self.assertEqual(initial(self.obs,a),initial(self.obs,b))
        self.assertLessEqual(tokens(initial(self.obs,'T+')),1200)
    def test_scores(self):
        self.assertEqual(parse('Data. {"answer":5}')[:2],(None,5));self.assertEqual(parse('{"answer":5}')[:2],(5,5))
        self.assertIsNone(parse('5')[1])
    def test_round_limits(self):
        cmd={'id':'a','function':{'name':'calculate','arguments':'{"op":"sum","numbers":[2,3]}'}}
        self.assertEqual(sum(t['attempted'] for t in dispatch(self.db,'T0',[cmd]*3,0)),2)
        self.assertEqual(sum(t['attempted'] for t in dispatch(self.db,'T0',[cmd]*3,9)),1)
if __name__=='__main__':unittest.main()
