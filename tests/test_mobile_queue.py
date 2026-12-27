"""Verify progress refresh and read-only questions in the Android web UI."""
from urllib.parse import urlsplit
import pytest
from playwright.sync_api import sync_playwright
from test_mobile_attachment_layout import route


@pytest.mark.parametrize("android", [False, True])
def test_mobile_queue(android):
    sends = []
    questions = dict(id='call',role='assistant',text='位置？',
                     questions=[dict(title='位置？',options=['底部','标题'])])

    def handle(req):
        path = urlsplit(req.request.url).path
        if path == '/api/messages':
            sends.append(req.request.post_data_json)
            return req.fulfill(json=dict(status='queued', clientId='same'))
        if path == '/api/detail':
            events=[questions,dict(id='earlier',role='user',clientId='other', text='同样的文字')]
            if sends:
                events.extend([dict(id='later',role='user',clientId='same',text='同样的文字'),
                               dict(id='response',role='assistant',text='已经执行')])
            mark=str(len(events))
            return req.fulfill(json=dict(threadId='t', turns=[dict(id='1',mark=mark,order=1,events=events)],manifest=[['1',mark]]))
        return route(req)

    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        ua = 'Mozilla/5.0' + (' CodexDeskAndroid/2.1.2 AppUpdate/1' if android else '')
        p=browser.new_page(viewport=dict(width=384,height=820),is_mobile=True,has_touch=True,user_agent=ua)
        p.set_default_timeout(9000)
        p.route('**/*',handle)
        p.goto('https://test.invalid/')
        p.tap('#recent button')
        p.wait_for_selector('.answeredQuestion')
        assert '请在电脑端' in p.inner_text('.answeredQuestion')
        assert p.locator('.answeredQuestion button,.answerChoice,.sendAnswer,.answerInput').count()==0
        assert not sends
        p.fill('#composer textarea','同样的文字')
        p.tap('#send')
        p.get_by_text('已经执行').wait_for()
        assert len(sends)==1 and 'questionReply' not in sends[0]
        assert sends[0]['text']=='同样的文字' and sends[0].get('remoteApp', False) is android
        assert p.locator('article.user').count()==2
        browser.close()

@pytest.mark.parametrize("outcome", ["success", "failed", "new", "image"])
def test_switch_during_send(outcome):
    held = []
    calls = []
    def handle(req):
        u = urlsplit(req.request.url)
        if u.path == '/api/threads':
            if req.request.method == 'POST':
                held.append(req)
                return
            return req.fulfill(json=dict(threads=[dict(id=i,title='Chat '+i) for i in 'AB'],panelPins=[]))
        if u.path == '/api/uploads' and req.request.method=='POST':
            held.append(req)
            return
        if u.path == '/api/messages':
            calls.append(req.request.post_data_json)
            if len(calls)==1 and outcome in ('success','failed'):
                held.append(req)
                return
            return req.fulfill(json=dict(status='queued',clientId='id-'+calls[-1]['threadId']))
        if u.path == '/api/detail':
            from urllib.parse import parse_qs
            i = parse_qs(u.query)['id'][0]
            return req.fulfill(json=dict(threadId=i,turns=[dict(id='1',mark='M',order=1,events=[
                dict(id='1',role='assistant',text='Body '+i)])],manifest=[['1','M']]))
        return route(req)

    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        p=browser.new_page(viewport=dict(width=384,height=820),is_mobile=True,has_touch=True,
                           user_agent='Mozilla/5.0 CodexDeskAndroid/2.1.2 AppUpdate/1')
        p.set_default_timeout(3500)
        p.route('**/*',handle)
        p.goto('https://test.invalid/')
        p.locator('#recent button').first.wait_for()
        if outcome!='new':
            p.locator('#recent button').first.tap()
            p.get_by_text('Body A').wait_for()
        if outcome=='image':
            from test_mobile_attachment_layout import png
            p.set_input_files('#picker',dict(name='a.png',mimeType='image/png',buffer=png()))
            p.tap('#confirmPhotos')
        p.fill('textarea','first outgoing')
        p.tap('#send')
        p.tap('#open')
        p.locator('nav').get_by_text('Chat B').tap()
        p.get_by_text('Body B').wait_for()
        assert len(held)==1
        p.fill('textarea','second outgoing')
        p.tap('#send')
        p.get_by_text('second outgoing').wait_for()
        p.fill('textarea','draft B')
        if outcome=='new':
            held[0].fulfill(json=dict(status='created',threadId='C'))
            p.locator('nav').get_by_text('新对话').wait_for(state='attached')
        elif outcome=='image':
            assert held[0].request.post_data_json['threadId']=='A'
            held[0].fulfill(json=dict(id='photo-id'))
        elif outcome=='failed':
            held[0].fulfill(status=400,json=dict(error='模拟投递失败'))
        else:
            held[0].fulfill(json=dict(status='queued',clientId='id-A'))
        p.wait_for_timeout(250)
        assert p.inner_text('#title')=='Chat B'
        assert p.input_value('textarea')=='draft B'
        assert 'first outgoing' not in p.inner_text('#feed')
        if outcome=='image':
            assert [(d['threadId'],d['imageIds']) for d in calls]==[('B',[]),('A',['photo-id'])]
        else:
            assert [(d['threadId'],d['text']) for d in calls] == (
                [('B','second outgoing'),('C','first outgoing')] if outcome=='new'
                else [('A','first outgoing'),('B','second outgoing')])
        p.tap('#open')
        p.locator('nav').get_by_text('新对话' if outcome=='new' else 'Chat A').tap()
        p.get_by_text('Body C' if outcome=='new' else 'Body A').wait_for()
        if outcome=='failed':
            assert p.input_value('textarea')=='first outgoing'
            assert '模拟投递失败' in p.inner_text('#notice')
        else:
            assert p.locator('article.user').all_text_contents()==['first outgoing']
        browser.close()
