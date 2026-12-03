"""Mocks and synthetic loopback only. No Google account or remote request is used."""
import json
import os
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import google_photos as g

PROJECT='a'*16
CLIENT={'client_id':'synthetic.apps.googleusercontent.com','client_secret':'synthetic-not-real'}

class GooglePhotosTests(unittest.TestCase):
    def manager(self, transport=None):
        self.now=10
        return g.PickerManager(lambda:CLIENT, transport or (lambda *a,**k:{}), lambda:self.now)
    def ready(self, transport=None):
        m=self.manager(transport);m.token='SYNTHETIC_TOKEN';m.token_until=1000
        return m
    def session(self,m,media=None):
        m.sessions['local']={'project_id':PROJECT,'google_id':'google-session','picker_uri':'https://photos.google.com/picker/session','expires':500,'next_poll':10,'ready':True,'media':media or {}}
    def item(self,kind='PHOTO',id='selected'):
        return {'id':id,'type':kind,'mediaFile':{'baseUrl':'https://lh3.googleusercontent.com/synthetic','filename':'clip.mov' if kind=='VIDEO' else 'photo.jpg','mimeType':'video/mp4' if kind=='VIDEO' else 'image/jpeg','mediaFileMetadata':{'videoMetadata':{'processingStatus':'READY'}}}}
    def test_unconfigured_and_private_config(self):
        m=g.PickerManager(lambda:None);self.assertFalse(m.status()['configured'])
        with self.assertRaises(ValueError):m.begin_auth()
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)/'client.json';p.write_text(json.dumps({'installed':CLIENT}));p.chmod(0o600)
            with patch.dict(os.environ,{'MOA_GOOGLE_PHOTOS_CLIENT_FILE':str(p)}):self.assertEqual(g._config(),CLIENT)
            p.chmod(0o644)
            with patch.dict(os.environ,{'MOA_GOOGLE_PHOTOS_CLIENT_FILE':str(p)}):
                with self.assertRaises(ValueError):g._config()
    def test_pkce_state_loopback_and_no_token_exposure(self):
        calls=[]
        def transport(*a,**k):calls.append((a,k));return {'access_token':'SYNTHETIC_TOKEN','scope':g.SCOPE,'token_type':'Bearer','expires_in':3600}
        m=self.manager(transport)
        try:
            result=m.begin_auth();query=parse_qs(urlsplit(result['authorization_url']).query)
            self.assertEqual(query['code_challenge_method'],['S256']);self.assertEqual(query['scope'],[g.SCOPE])
            self.assertEqual(urlsplit(query['redirect_uri'][0]).hostname,'127.0.0.1')
            self.assertNotIn('verifier',result);self.assertNotIn('token',json.dumps(m.status()))
            with self.assertRaises(ValueError):m.complete_auth('wrong','code')
            with self.assertRaises(ValueError):m.complete_auth('잘못된상태','code')
            self.assertEqual(calls,[])
            state=query['state'][0];verifier=m.pending['verifier'];m.complete_auth(state,'code')
            self.assertTrue(m.status()['connected'])
            self.assertEqual(parse_qs(calls[0][1]['data'].decode())['code_verifier'],[verifier])
            with self.assertRaises(ValueError):m.complete_auth(state,'code')
        finally:m.disconnect()
    def test_denied_and_expired_state_do_not_exchange(self):
        calls=[];m=self.manager(lambda *a,**k:calls.append(a))
        try:
            m.begin_auth();state=m.pending['state']
            with self.assertRaises(ValueError):m.complete_auth(state,'',True)
            self.assertFalse(m.status()['connected']);self.assertEqual(calls,[])
            m.begin_auth();state=m.pending['state'];self.now=1000
            with self.assertRaises(ValueError):m.complete_auth(state,'code')
            self.assertEqual(calls,[])
        finally:m.disconnect()
    def test_scope_is_required(self):
        m=self.manager(lambda *a,**k:{'access_token':'x','token_type':'Bearer','expires_in':3600,'scope':'unrelated'})
        try:
            m.begin_auth()
            with self.assertRaises(ValueError):m.complete_auth(m.pending['state'],'code')
            self.assertFalse(m.status()['connected'])
        finally:m.disconnect()
    def test_no_bearer_to_untrusted_urls(self):
        for url in ['http://lh3.googleusercontent.com/a','https://lh3.googleusercontent.com.evil.test/a','https://evil.test/a','https://user@lh3.googleusercontent.com/a','https://lh3.googleusercontent.com:444/a','https://storage.googleapis.com/a','https://127.0.0.1/a']:
            with self.assertRaises(ValueError):g._valid_url(url,media=True)
        self.assertEqual(g._valid_url('https://lh3.googleusercontent.com/a=d',True).hostname,'lh3.googleusercontent.com')
    def test_poll_interval_pagination_and_public_fields(self):
        calls=[]
        def transport(method,url,**k):
            calls.append(url)
            if url.endswith('/sessions'):return {'id':'google-session','pickerUri':'https://photos.google.com/picker/session','pollingConfig':{'pollInterval':'5s','timeoutIn':'100s'}}
            if '/sessions/' in url:return {'mediaItemsSet':True}
            if 'pageToken=' in url:return {'mediaItems':[self.item(id='second')]}
            return {'mediaItems':[self.item()],'nextPageToken':'next'}
        m=self.ready(transport);session=m.create_session(PROJECT);m.poll_session(session['session_id'],PROJECT)
        self.assertEqual(len(calls),1)
        self.now+=6;result=m.poll_session(session['session_id'],PROJECT)
        self.assertEqual(len(result['media']),2)
        self.assertNotIn('baseUrl',json.dumps(result));self.assertNotIn('SYNTHETIC_TOKEN',json.dumps(result))
        with self.assertRaises(ValueError):m.poll_session(session['session_id'],'b'*16)
    def test_only_selected_downloaded_and_no_url_persisted(self):
        calls=[];attached=[]
        def transport(method,url,**k):calls.append((url,k));return b'SYNTHETIC VIDEO BYTES'
        m=self.ready(transport);self.session(m,{'picked':self.item('VIDEO','picked')})
        with self.assertRaises(ValueError):m.import_selection('local',PROJECT,['not-picked'],lambda *a:None)
        report=m.import_selection('local',PROJECT,['picked'],lambda blob,name:attached.append((blob,name)))
        self.assertTrue(report['imported'][0]['transcoded_video']);self.assertEqual(attached[0][1],'clip.mp4')
        self.assertEqual(calls[0][0],'https://lh3.googleusercontent.com/synthetic=dv')
        self.assertNotIn('baseUrl',json.dumps(report));self.assertNotIn('SYNTHETIC_TOKEN',json.dumps(report))
        again=m.import_selection('local',PROJECT,['picked'],lambda *a:None)
        self.assertEqual(again['already_imported'],['picked']);self.assertEqual(len(calls),1)
    def test_processing_video_and_failed_attach_retry(self):
        calls=[]
        def transport(method,url,**kwargs):
            calls.append(url)
            return {'mediaItems':[self.item('VIDEO'),self.item(id='done')]} if '/mediaItems?' in url else b'synthetic'
        m=self.ready(transport);item=self.item('VIDEO');item['mediaFile']['mediaFileMetadata']['videoMetadata']['processingStatus']='PROCESSING';self.session(m,{'selected':item})
        self.assertEqual(len(m.import_selection('local',PROJECT,['selected'],lambda *a:None)['failed']),1)
        done=self.item(id='done');done['_imported']=True;m.sessions['local']['media']['done']=done
        m.sessions['local']['next_media_poll']=15
        m.poll_session('local',PROJECT);self.assertEqual(calls,[])
        self.now=15;m.poll_session('local',PROJECT)
        item=m.sessions['local']['media']['selected']
        self.assertEqual(item['mediaFile']['mediaFileMetadata']['videoMetadata']['processingStatus'],'READY')
        self.assertTrue(m.sessions['local']['media']['done']['_imported'])
        def failure(*a):raise ValueError('synthetic attachment failure')
        self.assertEqual(len(m.import_selection('local',PROJECT,['selected'],failure)['failed']),1)
        self.assertFalse(item.get('_imported'))
        self.assertEqual(len(m.import_selection('local',PROJECT,['selected'],lambda *a:None)['imported']),1)
    def test_long_poll_interval_is_not_shortened(self):
        calls=[]
        def transport(method,url,**kwargs):
            calls.append(url)
            return {'id':'google-session','pickerUri':'https://photos.google.com/picker/session','pollingConfig':{'pollInterval':'120s','timeoutIn':'500s'}}
        m=self.ready(transport);result=m.create_session(PROJECT)
        self.assertEqual(result['poll_after'],120)
        self.now=71;m.poll_session(result['session_id'],PROJECT)
        self.assertEqual(len(calls),1)
        self.now=130;m.poll_session(result['session_id'],PROJECT)
        self.assertEqual(len(calls),2)

    def test_concurrent_connect_closes_all_listeners(self):
        listeners=[];base=g.ThreadingHTTPServer;gate=threading.Barrier(2)
        class TrackingServer(base):
            def __init__(self,*a,**k):
                super().__init__(*a,**k);self.closed=threading.Event();listeners.append(self)
            def server_close(self):
                super().server_close();self.closed.set()
        m=self.manager()
        def connect():gate.wait(timeout=3);return m.begin_auth()
        try:
            with patch.object(g,'ThreadingHTTPServer',TrackingServer):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    futures=[pool.submit(connect) for _ in range(2)]
                    results=[f.result(timeout=5) for f in futures]
            self.assertEqual(len({r['attempt_id'] for r in results}),2)
            self.assertTrue(listeners[0].closed.wait(2))
            self.assertIs(m.listener,listeners[1])
            self.assertTrue(m.listener.daemon_threads)
        finally:m.disconnect()
        self.assertTrue(all(s.closed.wait(2) for s in listeners))

    def test_stalled_callback_does_not_prevent_listener_shutdown(self):
        import socket
        m=self.manager();connection=None
        try:
            m.begin_auth();listener=m.listener
            connection=socket.create_connection(listener.server_address,timeout=2)
            connection.sendall(b'GET /oauth/callback HTTP/1.1\r\n')
            # A partial request must not hold up serve_forever shutdown.
            stopped=threading.Event()
            def stop():listener.shutdown();listener.server_close();stopped.set()
            threading.Thread(target=stop,daemon=True).start()
            self.assertTrue(stopped.wait(2))
        finally:
            if connection:connection.close()
            m.disconnect()

    def test_disconnect_forgets_private_runtime_state(self):
        m=self.ready();self.session(m,{'selected':self.item()});m.disconnect()
        self.assertIsNone(m.token);self.assertEqual(m.sessions,{})
    def test_reconnect_discards_old_token_exchange(self):
        m=None
        def transport(*a,**k):m.disconnect();return {'access_token':'old','token_type':'Bearer','scope':g.SCOPE,'expires_in':3600}
        m=self.manager(transport)
        try:
            m.begin_auth()
            with self.assertRaises(ValueError):m.complete_auth(m.pending['state'],'code')
            self.assertFalse(m.status()['connected'])
        finally:m.disconnect()

if __name__=='__main__':unittest.main()
