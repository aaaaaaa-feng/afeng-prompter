"""Functional test for qa/isolated.py only. No connections to production."""
import http.client, json, os, re, subprocess, sys, time, tempfile
from urllib.parse import urlsplit, urlencode
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

base=os.environ["AFENG_TEST_URL"]
url=urlsplit(base)
assert url.hostname=='127.0.0.1' and url.port>1024 and url.port!=8716
skill=Path(os.getenv('QA_SKILL_DIR',Path(__file__).resolve().parents[1]/'skills/afeng-prompter/scripts'))
assert (skill/'prompter.py').is_file()
def request(path,body=None,role='reader',expected=200,headers=None,form=False):
    c=http.client.HTTPConnection('127.0.0.1',url.port,timeout=7)
    opts={'Origin':base,'X-Afeng':role,'Content-Type':'application/json'}
    opts.update(headers or {})
    if form:
        opts['Content-Type']='application/x-www-form-urlencoded'
        data=urlencode(body)
    else:
        data=json.dumps(body).encode() if body is not None else None
    try:
        c.request('GET' if data is None else 'POST',path,data,opts)
        res=c.getresponse()
        raw=res.read().decode()
        assert res.status==expected,(path,res.status,raw[:100])
        return json.loads(raw) if path.startswith('/api/') else raw
    finally:
        c.close()
def state(role='reader'):
    return request('/api/state',{},role)
def act(action,**kw):
    return request('/api/action',dict(action=action,rev=state()['rev'],**kw))['state']
def agent(*params,data=None,bad=False):
    # Invoke the installed entry point with only its port redirected to the ephemeral test process.
    code="import sys;sys.path.insert(0,sys.argv.pop(1));import prompter;p=int(sys.argv.pop(1));assert p!=8716;prompter.PORT=p;sys.exit(prompter.main())"
    p=subprocess.run([sys.executable,'-B','-c',code,str(skill),str(url.port),*params],input=data,
                     text=True,capture_output=True,timeout=8)
    if bad:
        assert p.returncode!=0
        return
    assert p.returncode==0,p.stderr
    return json.loads(p.stdout)

def form(path,**values):
    body=state()
    request(path,dict(session=body['session'],rev=body['rev'],**values),form=True,expected=303,headers={'Origin':'null'})

orig=state('editor')
assert orig['mode']=='slides' and orig['fontSize']==52
assert 'value="bigger"' in request('/simple') and 'animation:linewalk' not in request('/simple')
form('/simple',op='bigger')
assert state()['fontSize']==56
form('/simple',op='next')
assert state()['pos']>0 and state()['idx']==1 and not state()['started']
form('/simple',op='back')
assert state()['pos']==0 and state()['idx']==1
form('/simple',op='smaller')
assert state()['fontSize']==52
form('/simple',op='scroll')
assert state()['mode']=='scroll'
form('/simple',op='slides')
assert state()['mode']=='slides' and not state()['started']
print('PASS no-script font controls, static next/back and mode switch')
orig=state('editor')
assert len(orig['docs'])==1 and orig['idx']==1
assert 'docs' not in state()
assert '阳台' in request('/') and '阳台' in request('/read?v=8')
plain=request('/simple')
assert '阳台' in plain and '<script' not in plain and 'refresh' in plain
assert '阳台' not in request('/edit')
assert state('editor')['screens']==0
print('PASS server-rendered HTML, empty app shell avoided, no preview counted as LAN')
request('/api/state',{},headers={'Origin':'http://other.invalid'},expected=403)
request('/api/state',{},headers={'Origin':'null'},expected=409)
request('/api/state',{},headers={'Origin':'null','X-Afeng-Page':orig['session']})
request('/api/action',{'action':'delete','id':'x'},expected=403)
request('/api/action',{'action':'jump','rev':-1,'value':0},expected=409)
request('/edit',headers={'Host':'other.invalid'},expected=403)
print('PASS host, role, stale control and page-session checks')
a=agent('status')
d=agent('save','-','--title','历史稿',data='只入库。\n\n不应上屏。')
assert d['library']==2 and d['live']==a['live'] and d['paragraph']==2
agent('push','-',data=' \n ',bad=True)
assert len(agent('list','历史稿'))==1
with ThreadPoolExecutor(max_workers=1) as pool:
    now=state()
    future=pool.submit(request,'/api/poll',dict(version=now['version'],session=now['session'],shown=[now['live']['updated'],now['idx']]))
    # Register reader once before timing a change.
    future.result()
    now=state()
    future=pool.submit(request,'/api/poll',dict(version=now['version'],session=now['session'],shown=[now['live']['updated'],now['idx']]))
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'test.txt'
        p.write_bytes('\ufeff第一。\r\n\r\n第二段可停顿。\n结尾。'.encode())
        start=time.monotonic()
        b=agent('push',str(p),'--title','测试推稿')
        change=future.result()
        assert change['live']['id']==b['live']['id'] and b['verified']['paragraphs']==3
        print('PASS skill save, push + reader sync, elapsed ms',round((time.monotonic()-start)*1000))
        act('jump',value=1)
        same=agent('push',str(p),'--title','测试推稿')
        assert same['paragraph']==2 and same['library']==3 and not same['changed']
assert not state()['started']
act('delay',value=0)
act('speed',value=12)
act('play')
time.sleep(.15)
paused=act('pause')
time.sleep(.2)
assert 0<paused['pos']<7 and state()['pos']==paused['pos']
act('seek',value=0)
act('play')
time.sleep(.85)
atend=state()
assert atend['idx']==1 and not atend['started'] and atend['pos']==len(atend['live']['parts'][1])
print('PASS idempotent push, pause, replay and end-of-paragraph hold')
form('/simple',op='prev')
assert state()['idx']==0
form('/simple',op='forward')
assert state()['idx']==1
form('/simple',op='play')
form('/simple',op='pause')
form('/simple',op='start')
assert state()['pos']==0 and not state()['started']
item=next(x for x in state('editor')['docs'] if x['id']==d['verified']['id'])
form('/read',pick=f'{item["id"]}-{item["updated"]}')
assert state()['live']['id']==item['id'] and not state()['started']
restored=agent('recall',b['verified']['id'])
assert restored['live']==b['verified'] and restored['paragraph']==1
print('PASS all plain controls, iPad history, skill recall')
probe='</script><b>例子</b> __BASIC__ & __FIRST__'
agent('push','-','--title','测试推稿',data=probe)
assert len(agent('list','测试推稿'))==2
for path in ['/read','/simple']:
    doc=request(path)
    assert probe not in doc and '&lt;/script&gt;&lt;b&gt;' in doc
s=state()
request('/api/action',dict(action='clear',rev=s['rev']),role='editor')
assert '等待上屏' in request('/simple') and '等待上屏' in request('/read')
assert len(agent('list'))==4
print('PASS text escaping, same-title preservation, clear keeps saved library')

# 55 cells used to cut a word just before character 56, skipping the stop at 36.
first='开场'+'甲'*33+'。'
second='接下来'+'乙'*14+'新发现，'+'丙'*20+'？'
last='丁'*24+'。'
assert list(map(len,[first,second,last]))==[36,42,25]
act('mode',value='slides')
sample=first+second+last
old=agent('push','-',data=sample)
assert old['page']['capacity']==55 and old['page']['perParagraph']==[3]
assert old['page']['end']==36 and first in request('/simple')
form('/simple',op='next')
assert state()['pos']==36 and second in request('/simple')
form('/simple',op='next')
assert state()['pos']==78 and last in request('/simple')
form('/simple',op='back')
assert state()['pos']==36
print('PASS 55-cell fallback keeps 36 / 42 / 25 sentence groups at actual regression lengths')

# Both natural splitting and deliberately authored page boundaries.
automatic='\n\n'.join(('短句'*15+'。')*n for n in (2,1,5))
assert agent('push','-',data=automatic)['page']['perParagraph']==[2,1,5]
cue='第一句，｜带点停顿。｜｜接着讲完。\n\n第二段。\n\n'+'｜｜'.join('第'+n+'个例子。' for n in '一二三四五')
with tempfile.TemporaryDirectory() as tmp:
    p=Path(tmp)/'source.txt'
    p.write_text(cue.replace('｜',''))
    review=agent('check','-','--source',str(p),data=cue)
    assert review['source_verified'] and review['pauses']==1 and review['page_turns']==5
    prev=state()['live']
    agent('push','-','--source',str(p),data=cue+'多了几个字',bad=True)
    for bad in ('｜句子','｜｜','结尾｜','这里｜，不好','三｜｜｜个','A｜I'):
        agent('check','-',data=bad,bad=True)
    assert state()['live']==prev
    saved=agent('save','-','--title','指定分页','--source',str(p),data=cue)
    assert saved['live']['id']==prev['id']
    sent=agent('push','-','--title','指定分页','--source',str(p),data=cue)
assert sent['verified']==saved['verified'] and sent['page']['perParagraph']==[2,1,5]
assert sent['page']['count']==8 and sent['page']['within']==1
assert '第一句，带点停顿。' in request('/simple') and '｜' not in request('/simple')
form('/simple',op='next')
assert '接着讲完。' in request('/simple') and state()['idx']==0
assert agent('status')['page']['within']==2
assert not agent('push','-','--title','指定分页',data=cue)['changed']
form('/simple',op='forward')
assert state()['idx']==1
form('/simple',op='back')
assert state()['idx']==0 and '接着讲完。' in request('/simple')
form('/simple',op='start')
assert state()['pos']==0
s=state()
request('/api/action',dict(action='pages',pages=[[0],[0],[0]],updated=s['live']['updated'],size=s['fontSize']),expected=400)
for bad in ('｜开头','空白｜ ｜空白','｜｜','结尾｜','标｜。点','过｜｜｜多','A｜I'):
    request('/api/action',dict(action='push',title='',text=bad,rev=state()['rev']),role='editor',expected=400)
assert state()['live']==s['live']
print('PASS automatic and marked 2/1/5 pages, clean script, edit preservation, CLI checks, history, safe rejection')
line='春'*20+'｜'+'夏'*20+'｜'+'秋'*20+'｜'+'冬'*20
d=agent('push','-',data=line)
assert d['page']['end']==40 and d['page']['count']==2
d=agent('push','-',data='他说：“画面里有 3.14 和 1,234.50。”'+('录制'*25)+'。')
assert d['page']['end']==len('他说：“画面里有 3.14 和 1,234.50。”')
d=agent('push','-',data='一二三四🎥先说。｜｜第二页继续。')
assert d['page']['end']==8 and d['page']['perParagraph']==[2]
assert '🎥先说。' in request('/simple')
print('PASS pause packing, decimals, close quotes and non-BMP offsets')

# Editing an earlier paragraph preserves a take in progress. Replacing the whole draft resets it.
def change(raw):
    s=state('editor')
    request('/api/action',dict(action='push',title='修改测试',text=raw,id=s['live']['id'],
            rev=s['rev'],updated=s['live']['updated']),role='editor')
agent('push','-',data='原开头。\n第一小节先停顿。｜｜第二小节继续说。')
act('jump',value=1,offset=8)
change('修改前面的段落。\n第一小节先停顿。｜｜第二小节继续说。')
assert state()['idx']==1 and state()['pos']==8
change('全新的长段落从此开始。'*14)
assert state()['idx']==state()['pos']==0
print('PASS progress preserved during edits and reset on unrelated replacement')

# Segment playback is a two-step operation, including on the HTML-only reader.
takes=['今天先拍第一段。','然后再录第二段，讲完就停。','第三段等手动切换。']
agent('push','-',data='\n\n'.join(takes))
act('jump',value=0,offset=4)
assert '分段滚动' in request('/simple')
form('/simple',op='scroll')
def ready(i):
    s=state()
    assert s['idx']==i and s['mode']=='scroll' and s['pos']==s['started']==0
    html=request('/simple')
    assert '等待播放' in html and '播放本段' in html and 'animation:linewalk' not in html
    assert all((part in html)==(i==j) for j,part in enumerate(takes))
ready(0)
act('speed',value=12)
act('delay',value=0)
form('/simple',op='play')
s=state()
assert s['started'] and 'animation:linewalk' in request('/simple')
time.sleep(len(takes[0])/12+.12)
end=state()
assert end['idx']==0 and end['started']==0 and end['pos']==len(takes[0])
assert end['version']>s['version'] and end['rev']==s['rev']
assert '段尾已停' in request('/simple') and '重播本段' in request('/simple')
form('/simple',op='forward')
ready(1)
time.sleep(.22)
ready(1)
old=[s['live']['updated'],0]
request('/api/action',dict(action='play',target=old,rev=state()['rev']),expected=409)
ready(1)
form('/simple',op='play')
time.sleep(.2)
form('/simple',op='pause')
paused=state()
assert 0<paused['pos']<len(takes[1]) and not paused['started'] and paused['idx']==1
assert '继续本段' in request('/simple')
form('/simple',op='play')
time.sleep(len(takes[1])/12+.10)
end=state()
assert end['idx']==1 and end['started']==0 and end['pos']==len(takes[1])
assert '重播本段' in request('/simple')
form('/simple',op='play')
assert state()['idx']==1 and state()['pos']==0 and state()['started']
form('/simple',op='start')
ready(1)
print('PASS two-step segment play, server end notification, plain controls, pause and replay remain in paragraph')
act('delay',value=1)
act('play')
act('jump',value=0,offset=3)
time.sleep(1.15)
ready(0)
act('delay',value=0)
act('play')
time.sleep(.1)
act('jump',value=1)
ready(1)
act('play')
time.sleep(.7)
assert state()['idx']==1 and state()['started']
act('jump',value=2)
time.sleep(.65)
ready(2)
assert 'value="forward" disabled' in request('/simple')
form('/simple',op='prev')
ready(1)
print('PASS countdown and in-flight take cancelled on switch, no stale timer or auto-advance')
