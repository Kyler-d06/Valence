"""New synthetic public smoke. No real chooser, model, server, network or target execution."""
from pathlib import Path
import os,sys,tempfile,json,unittest
from unittest.mock import patch
from contextlib import closing
from hashlib import sha256

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/'Valence Shell Orchestrator'/'valence_v1'))
import command_center as cc
import selected_input as inp
import selected_members as members
import discovery,capacity,resources,guided_review,result_shelf

class PublicReview(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='valence-review-')
        self.addCleanup(self.temp.cleanup)
        self.base=Path(self.temp.name).resolve();self.ledger=self.base/'ledger';self.docs=self.base/'project'
        self.ledger.mkdir();self.docs.mkdir()
        (self.ledger/'workspaces.json').write_text(json.dumps({'sample':str(self.docs)}),encoding='utf8')
        self.prompts=[];self.reads=[];self.approve=True
        self.addCleanup(guided_review._PENDING.clear);self.addCleanup(result_shelf._ACTIVE.clear)
        for mod,name,value in ((resources,'readings',lambda _:dict(ram=9000,disk=20000,vram=None)),
                               (inp,'confirm_review',self.consent)):
            p=patch.object(mod,name,value);p.start();self.addCleanup(p.stop)
    def consent(self,msg):
        self.prompts.append(msg);return self.approve
    def call(self,op,**kw):
        return cc.command(self.ledger,dict(op=op,workspace='sample',thread='main',**kw))
    def select(self,path,kind):
        def choose(k,w,root):return inp.Choice(str(path),inp.selection_identity(str(path),k,root))
        with patch.object(inp,'choose_native',choose):
            r=self.call('input-select-'+kind)
        self.assertEqual(r['status'],'selected');return r['selection']['id']
    def select_members(self,paths):
        token=self.select(self.docs,'folder')
        def choose(w,root):return tuple(inp.Choice(str(p),members.member_identity(p,root)) for p in paths)
        with patch.object(members,'choose_native',choose):
            r=self.call('input-add-members',folder_selection_id=token,expected_revision=0)
        self.assertEqual(r['status'],'added');return token,r['member_set']['revision']
    def ask(self,text,token=None,rev=None):
        data=dict(text=text,model='CPU',seconds=90,priority=80)
        if token:data['input_selection_id']=token
        if rev is not None:data['member_set_revision']=rev
        return self.call('chat',**data)
    def check_no_jobs(self):
        with closing(cc.c.coordinator(self.ledger).connect()) as db:
            self.assertEqual(db.execute('select count(*) from jobs').fetchone()[0],0)
            self.assertEqual(db.execute('select count(*) from pending_project_lessons').fetchone()[0],0)
    def test_loopback_http_contract_without_socket(self):
        import io,types,server
        class LocalRequest:
            def __init__(self,path,body=None,host='127.0.0.1:63101',origin='http://127.0.0.1:63101'):
                raw=json.dumps(body).encode() if body is not None else b''
                self.path=path;self.headers={'Host':host,'Origin':origin,'Content-Type':'application/json','X-Valence':'1','Content-Length':str(len(raw))}
                self.rfile=io.BytesIO(raw);self.connection=types.SimpleNamespace(settimeout=lambda _:None)
                self.server=types.SimpleNamespace(server_port=63101,engine=types.SimpleNamespace(root=self_outer.base))
                self.output=None
            def send(self,status,value,mime='application/json'):self.output=(status,value,mime)
        self_outer=self
        for path in ('/api/action','/api/repository','/var/autonomy/work.sqlite','/../README.md'):
            q=LocalRequest(path,{});server.Handler.handle_api(q,True);self.assertEqual(q.output[0],404)
        q=LocalRequest('/center',host='example.test');server.Handler.handle_api(q,False);self.assertEqual(q.output[0],403)
        q=LocalRequest('/api/center',{'op':'state'},origin='https://example.test');server.Handler.handle_api(q,True);self.assertEqual(q.output[0],403)
        q=LocalRequest('/center');server.Handler.handle_api(q,False);self.assertEqual(q.output[0],200);self.assertIn(b'Command center',q.output[1])
        q=LocalRequest('/api/center',{'op':'state','thread':'main'});server.Handler.handle_api(q,True);self.assertEqual(q.output[0],200);self.assertEqual(q.output[1]['history'],[])
        q=types.SimpleNamespace(wfile=io.BytesIO(),response=[],headers={})
        q.send_response=q.response.append;q.send_header=lambda k,v:q.headers.__setitem__(k,v);q.end_headers=lambda:None
        server.Handler.send(q,200,{'status':'ok'});self.assertEqual(q.headers['Referrer-Policy'],'no-referrer');self.assertIn("connect-src 'self'",q.headers['Content-Security-Policy'])
    def test_explicit_workspace_setup_no_overwrite(self):
        import open_center
        root=self.base/'first-start'
        with patch.object(open_center,'ROOT',root):
            open_center.setup_workspace(str(self.docs),'Example')
            mapping=root/'workspaces.json';original=mapping.read_bytes()
            self.assertEqual(inp.workspace_scope(root,'Example')[0],self.docs)
            with self.assertRaises(ValueError):open_center.setup_workspace(str(self.docs),'Different')
            self.assertEqual(mapping.read_bytes(),original)
    def test_generic_teacher_provenance_is_not_authority(self):
        self.call('state')  # initialize native ledger schema before zero-effect assertions
        import learning,transfer_student
        from goal_engine import digest
        sample=learning.demo('grid','local-teacher',[[1,2]],[[[1,2]]],'a'*64)
        self.assertEqual(learning.gateway(sample,{digest(sample):'local-teacher'}),'grid')
        with self.assertRaises(ValueError):learning.gateway(sample,{})
        other=dict(sample,teacher='unknown-teacher')
        with self.assertRaises(ValueError):learning.gateway(other,{digest(other):'unknown-teacher'})
        with self.assertRaises(ValueError):transfer_student.teach(self.ledger,self.docs/'unapproved.txt',origin='local-teacher')
        self.check_no_jobs()
    def test_clean_state_and_models_held(self):
        state=self.call('state');self.assertEqual(state['history'],[]);self.assertEqual(state['jobs'],[])
        self.assertEqual(state['models'],{})
        self.assertFalse(state['routing_available']);self.assertFalse(state['femto_trial_available'])
        self.assertTrue(all(not x['present'] for x in capacity.inventory().values()))
        self.assertEqual(set(state['capabilities']),{'analysis.measure.v1','report.markdown.v1','reasoning.trace','experimenter.allocate','review.table_steps'})
        self.assertIsNone(capacity.choose('intent',{},'auto'))
        with self.assertRaises(resources.Occupied):capacity.admit(self.ledger,True)
    def test_cited_document_comparison_and_denial(self):
        a=self.docs/'version-a.txt';b=self.docs/'version-b.txt'
        a.write_text('Capacity: 41\nLabel: Copper\n',encoding='utf8');b.write_text('Capacity: 58\nLabel: Bronze\n',encoding='utf8')
        token,rev=self.select_members((a,b));real=discovery.read
        def read(p,n):
            if Path(p) in (a,b):
                self.assertTrue(self.approve);self.assertGreaterEqual(len(self.prompts),3);self.reads.append(Path(p).name)
            return real(p,n)
        text='knowledge selected sources 1,2 compare field "Capacity" governing 2'
        with patch.object(discovery,'read',read):
            self.approve=False;held=self.ask(text,token,rev)['project_review'];self.assertEqual(held['status'],'held');self.assertEqual(self.reads,[])
            self.approve=True;self.prompts.clear();r=self.ask(text,token,rev)['project_review']
        self.assertEqual(r['status'],'review');self.assertTrue(r['result']['verification']['matched'])
        k=r['result']['knowledge'];self.assertEqual(k['finding']['governing']['value'],'58');self.assertEqual(len(k['citations']),2)
        self.assertEqual(len(self.reads),4);self.check_no_jobs()
    def test_csv_independent_values(self):
        a=self.docs/'stock.csv';b=self.docs/'prices.csv'
        a.write_text('item,qty\na,4\nb,7\n',encoding='utf8');b.write_text('item,cost\na,3\nb,2\n',encoding='utf8')
        token,rev=self.select_members((a,b));real=discovery.read
        def read(p,n):
            if Path(p) in (a,b):self.assertGreaterEqual(len(self.prompts),3);self.reads.append(Path(p).name)
            return real(p,n)
        with patch.object(discovery,'read',read):r=self.ask('study selected sources 1,2 join item as text one-to-one sum qty * cost',token,rev)['project_review']
        self.assertEqual(r['status'],'review');self.assertEqual(r['result']['values'],{'total':'26'});self.assertTrue(r['result']['verification']['matched']);self.assertEqual(len(self.reads),4);self.check_no_jobs()
    @unittest.skipUnless(os.name=='nt','Verified working-copy implementation requires Windows fixed disk')
    def test_constant_copy_and_withdraw(self):
        path=self.docs/'sample.py';raw=b'CRATES = 12\nBINS = 4\n';path.write_bytes(raw);token=self.select(path,'file')
        data=dict(input_selection_id=token);text='change CRATES from 12 to 16 and check CRATES equals 16'
        g=self.call('guided-begin',request_text=text,**data)['guided_review'];self.assertTrue(g['can_prepare'])
        def ev(g):return dict(proposal_id=g['id'],proposal_revision=g['revision'],proposal_sha=g['proposal_sha'],**data)
        g=self.call('guided-prepare',**ev(g))['guided_review'];self.assertEqual(g['stage'],'ready');self.assertEqual(self.prompts,[])
        r=self.call('guided-confirm',plan_sha=g['plan']['plan_sha'],**ev(g))['project_review'];self.assertEqual(r['status'],'review')
        self.prompts.clear();p=self.call('copy-prepare',ticket=r['working_copy'],**data);self.assertEqual(p['status'],'prepared');self.assertEqual(self.prompts,[])
        result=self.call('copy-confirm',plan=p['plan'],**data);self.assertEqual(result['status'],'created')
        target=Path(result['target']);self.assertEqual(target.parent,self.ledger);self.assertEqual(target.read_bytes(),b'CRATES = 16\nBINS = 4\n');self.assertEqual(path.read_bytes(),raw)
        receipt=result['receipt_id'];self.assertEqual(self.call('copy-open',receipt_id=receipt,**data)['status'],'verified')
        self.assertEqual(self.call('copy-withdraw',receipt_id=receipt,**data)['status'],'withdrawn');self.assertFalse(target.exists());self.assertEqual(path.read_bytes(),raw);self.check_no_jobs()

if __name__=='__main__':unittest.main(verbosity=2)