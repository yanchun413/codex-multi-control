"""Exercise the actual chat UI with synthetic data. Run with Python Playwright and Edge."""
from pathlib import Path
import struct
import zlib
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1] / 'web'
FILENAME = 'screenshot-' + 'a' * 105 + '.jpeg'
TABLE = '| ' + ' | '.join(['列标题'] * 18) + ' |\n|' + '---|' * 18 + '\n|' + '值|' * 18
EVENTS = [
    dict(role='user', text='查看这张截图', images=[dict(name=FILENAME, url='/api/uploads?id=test')]),
    dict(role='assistant', text='~~~\n' + 'ab' * 180 + '\n~~~\n\n' + TABLE),
    dict(role='user', text='收到'),
]

def png(w=540, h=1100):
    def chunk(kind, data):
        return struct.pack('>I',len(data))+kind+data+struct.pack('>I',zlib.crc32(kind+data))
    pixels = b''.join(b'\0'+bytes((60,110+row*110//h,220))*w for row in range(h))
    return (b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>2I5B',w,h,8,2,0,0,0))+
            chunk(b'IDAT',zlib.compress(pixels))+chunk(b'IEND',b''))

def route(request):
    path = urlsplit(request.request.url).path
    if path == '/api/session':
        return request.fulfill(json=dict(username='test', token='test'))
    if path == '/api/threads':
        return request.fulfill(json=dict(threads=[dict(id='t', title='附件排版')], panelPins=[]))
    if path == '/api/detail':
        return request.fulfill(json=dict(threadId='t', turns=[dict(id='1', mark='M', order=1, events=EVENTS)], manifest=[['1','M']]))
    if path == '/api/uploads':
        if request.request.method=='POST':
            return request.fulfill(json={'id':'posted'+request.request.post_data_json['requestId']})
        return request.fulfill(body=png(),content_type='image/png')
    if path == '/api/messages':
        return request.fulfill(json={'status':'queued'})
    file = WEB / ('index.html' if path == '/' else path.lstrip('/'))
    if file.parent == WEB and file.is_file():
        return request.fulfill(path=file,headers={'Content-Security-Policy':"default-src 'self'; img-src 'self'"})
    return request.abort()

def test_mobile_attachment_layout():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel='msedge', headless=True)
        p = browser.new_page(viewport=dict(width=384,height=820), is_mobile=True, has_touch=True)
        p.set_default_timeout(6000)
        errors,downloads=[],[]
        p.on('pageerror',lambda error: errors.append(str(error)))
        p.on('request',lambda r: downloads.append(r.url) if '/api/uploads?' in r.url else None)
        p.route('**/*', route)
        p.goto('https://test.invalid/')
        p.tap('#recent button')
        p.wait_for_selector('.image canvas')
        assert FILENAME not in p.inner_text('body')
        assert p.locator('.image canvas').evaluate('c=>c.width>0 && c.width<c.height')
        for w in [320,360,384,430,760,1200]:
            p.set_viewport_size(dict(width=w,height=820))
            assert p.evaluate("""()=>{
                const sc=document.querySelector('#scroll'),img=document.querySelector('.image')
                const bubble=img.closest('article').getBoundingClientRect()
                sc.scrollLeft=300
                return sc.scrollLeft===0 && sc.clientWidth===sc.scrollWidth &&
                    img.scrollWidth<=img.clientWidth && img.getBoundingClientRect().right<=bubble.right
            }"""), w
        p.set_viewport_size(dict(width=384,height=820))
        for selector in ['pre','.tableScroll']:
            assert p.locator(selector).evaluate('e=>{e.scrollLeft=80;return e.scrollLeft>0 && !document.querySelector("#scroll").scrollLeft}')
        p.tap('.image')
        p.wait_for_selector('#picture[open]')
        p.wait_for_selector('#picture canvas[height="1100"]')
        assert len(downloads)==1
        p.tap('#zoom')
        assert p.locator('#picture canvas').evaluate('c=>c.getBoundingClientRect().width>innerWidth')
        p.tap('#picture .cancel')
        p.tap('#sync')
        p.wait_for_selector('#sync:enabled')
        assert len(downloads)==1
        p.tap('#open')
        p.wait_for_selector('aside')
        p.tap('#close')
        p.wait_for_selector('aside',state='hidden')
        assert p.locator('#scroll').evaluate('e=>e.scrollLeft===0')
        p.fill('textarea','保留草稿')
        picks=[dict(name='draft'+str(i)+'.png',mimeType='image/png',buffer=png(620,310+i*100)) for i in range(4)]
        p.set_input_files('#picker',picks)
        p.wait_for_selector('#picture.reviewing #photoStage canvas[height="310"]')
        assert p.locator('#files .draftPhoto').count()==0
        p.tap('#checkPhoto')
        assert p.inner_text('#confirmPhotos')=='完成 (3)'
        cd=p.context.new_cdp_session(p)
        def fingers(typ,pts):
            cd.send('Input.dispatchTouchEvent',dict(type=typ,touchPoints=[dict(x=x,y=y,id=i) for i,(x,y) in enumerate(pts)]))
        fingers('touchStart',[(280,320)])
        fingers('touchMove',[(90,320)])
        fingers('touchEnd',[])
        p.wait_for_selector('#photoStage canvas[height="410"]')
        assert p.inner_text('#photoCount')=='2 / 4'
        fingers('touchStart',[(150,360),(210,360)])
        fingers('touchMove',[(30,360),(330,360)])
        fingers('touchEnd',[])
        assert p.locator('#photoStage canvas').bounding_box()['width']>500
        assert p.inner_text('#photoCount')=='2 / 4'
        p.tap('#photoStrip button:nth-child(3)')
        p.wait_for_selector('#photoStage canvas[height="510"]')
        p.tap('#editPhoto:enabled')
        p.tap('[data-tool=crop]')
        frame = p.locator('#photoEditor canvas').bounding_box()
        p.mouse.move(frame['x']+4,frame['y']+4)
        p.mouse.down()
        p.mouse.move(frame['x']+55,frame['y']+60,steps=5)
        p.mouse.up()
        p.tap('[data-tool=done]')
        p.wait_for_selector('#photoEditor',state='detached')
        p.wait_for_selector('#editPhoto:enabled')
        assert p.locator('#photoStage canvas').evaluate('c=>c.width<620 && c.height<510')
        p.tap('#editPhoto')
        assert p.evaluate('window.goBack()')
        p.wait_for_selector('#photoEditor',state='detached')
        assert p.locator('#picture[open]').count()==1
        assert p.evaluate('window.goBack()')
        assert p.input_value('textarea')=='保留草稿'
        assert p.locator('#files .draftPhoto').count()==0
        p.set_input_files('#picker',picks)
        p.tap('#confirmPhotos')
        p.wait_for_selector('#files .draftPhoto:nth-child(4) canvas')
        assert 'draft0.png' not in p.inner_text('#files')
        p.tap('#files .image')
        p.wait_for_selector('#picture[open]')
        p.tap('#checkPhoto')
        assert p.evaluate('window.goBack()')
        assert p.locator('#files .draftPhoto').count()==4
        p.fill('textarea','')
        p.tap('#files .draftPhoto button+button')
        assert p.locator('#files .draftPhoto').count()==3
        p.tap('#send')
        p.wait_for_selector('.photoOnly .image:nth-child(3) canvas')
        assert p.locator('.photoOnly .image canvas').count()==3
        assert len(downloads)==1
        assert p.locator('#scroll').evaluate('e=>e.scrollWidth===e.clientWidth')
        assert not errors,errors
        browser.close()

if __name__ == '__main__':
    test_mobile_attachment_layout()
    print('OK: chat width, wrapping, image preview, table/code scroll and drawer')
