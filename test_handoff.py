import tempfile
import threading
import unittest
from pathlib import Path
from sharedqueue import Handoff

class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.file = Path(self.tmp.name)/'feed.json'
        self.q = Handoff(self.file,lease=1)
        self.body = dict(threadId='thread',text='Hi',requestId='test',imageIds=['image'])

    def test_wait_for_each_online_peer_before_codex(self):
        q = self.q
        base = q.poll('office','phone','')['revision']
        q.poll('office','desktop','')
        q.poll('home','other','')
        sent = threading.Event()
        def submit():
            sent.set()
            return {'status':202, 'data':{'status':'queued'}}
        job = threading.Thread(target=q.handoff,args=('office','sender',self.body,submit))
        job.start()
        data=q.poll('office','phone',base,0.4)
        self.assertEqual(data['rows'][0]['imageIds'], ['image'])
        q.poll('office','phone',data['revision'],0)
        self.assertFalse(sent.wait(0.05))
        self.assertEqual(q.poll('home','other','')['rows'],[])
        q.poll('office','desktop',data['revision'],0)
        self.assertTrue(sent.wait(0.3))
        job.join()
        restarted=Handoff(self.file)
        result=restarted.poll('office','late','')['rows'][0]
        self.assertEqual(result['phase'],'queued')
        restarted.reconcile('office',[{'events':[dict(role='user',clientId=result['clientId'])]}])
        self.assertEqual(restarted.poll('office','late','')['rows'],[])

    def test_stale_peer_and_rejected_message(self):
        q=Handoff(self.file,lease=.05)
        q.poll('office','old','')
        q.handoff('office','sender',self.body,lambda:dict(status=400,data={}))
        self.assertEqual(q.poll('office','sender','')['rows'],[])

    def test_idempotent_snapshot(self):
        for i in range(2):
            self.q.handoff('office','sender',self.body,lambda:dict(status=202,data={'status':'queued'}))
        self.assertEqual(len(self.q.poll('office','sender','')['rows']),1)
        with self.assertRaises(ValueError):
            self.q.handoff('office','sender',dict(self.body,text='different'),lambda:None)
