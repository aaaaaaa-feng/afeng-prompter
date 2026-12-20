'use strict'
const $=id=>document.getElementById(id)
const role=document.body.dataset.role, edit=role==='editor'
const get=k=>{try{return localStorage.getItem(k)}catch{return null}}
const put=(k,v)=>{try{v?localStorage.setItem(k,v):localStorage.removeItem(k)}catch{}}
const on=(id,fn)=>$(id).addEventListener('click',fn)
function say(id,str){if($(id).textContent!==str) $(id).textContent=str}
let toastTimeout
function toast(text){
  say('toast',text); $('toast').hidden=false
  clearTimeout(toastTimeout)
  toastTimeout=setTimeout(()=>$('toast').hidden=true,2700)
}
if(location.hash) history.replaceState(null,'',location.pathname)
let state,chars=[],zero=0,anim,watcher,watchId=0,connected=false
let moving=false,seekHeld=false,locked=false,requestQueue=Promise.resolve()
let liveKey='',prevLive='',firstLoad=true,optionKey=''
const initialPage=window.afengInitial
let pageSession=window.afengSession||(initialPage&&initialPage.session)
let failed=0
$('transport').innerHTML='<div class="modebar"><div class="switch"><button id="slides">翻页</button><button id="scrollMode" title="每次只滚动所选段落，段尾自动停止">分段滚动</button></div>'+
  '<div class="scale" aria-label="提词屏字号"><button id="smaller" title="缩小提词屏字体">A−</button><output id="fontValue"></output><button id="bigger" title="放大提词屏字体">A＋</button></div></div>'+
  '<label class="choose"><select id="jump" aria-label="定位段落"></select></label>'+
  '<input type="range" id="seek" min="0" max="100" step="1" value="0" aria-label="段内进度">'+
  '<div class="group"><button id="back">上页</button><button id="play" class="primary">播放本段</button><button id="next">下页</button></div>'+
  '<div class="group"><button id="prev">上一段</button><button id="restart">本段重来</button><button id="forward">下一段</button></div>'
function slider(id,name,min,max,step,unit){
  return '<label class="adjust">'+name+'<input id="'+id+'" type="range" min="'+min+'" max="'+max+'" step="'+step+'"><output id="'+id+'Out" data-unit="'+unit+'"></output></label>'
}
function update(id,val){
  const output=$(id+'Out')
  $(id).value=val
  output.textContent=val+output.dataset.unit
}
$('tuning').innerHTML=slider('speed','滚动速度',1,12,.5,' 字/秒')+slider('delay','倒计时',0,10,1,' 秒')
$('shortcuts').innerHTML=[
  ['空格 / Enter','下一页或播放、暂停'],['← → / PgUp PgDn','上一页、下一页'],
  ['↑ ↓','切段并停在段首'],['R / Home','回到本段开头'],['− / +','调整提词字号'],
  ...(edit?[['⌘ S / Ctrl S','保存草稿']]:[['轻点中央 / H','收起、显示控制'],['点左右侧或横滑','上一页、下一页'],['长按解锁','恢复触控']])
].map(([a,b])=>'<div class="group"><span>'+a+'</span><b>'+b+'</b></div>').join('')

async function api(path,body={},controller=null){
  const ctrl=controller||new AbortController()
  const timeout=setTimeout(()=>ctrl.abort(),7000)
  try{
    const res=await fetch('/api/'+path,{method:'POST',cache:'no-store',credentials:'omit',
      headers:{'Content-Type':'application/json','X-Afeng':role,'X-Afeng-Page':pageSession||''},body:JSON.stringify(body),signal:ctrl.signal})
    if(!res.ok){
      const e=await res.json().catch(()=>({}))
      const err=new Error(e.error||'操作未完成')
      err.status=res.status
      throw err
    }
    return await res.json()
  }finally{clearTimeout(timeout)}
}
function connection(ok){
  connected=ok
  say('link',ok?(edit?'局域网已连接':'已连接'):'正在重连')
  $('link').classList.toggle('ok',ok)
  if(!edit) $('offline').hidden=ok
}
async function watch(){
  const id=++watchId
  if(watcher) watcher.abort()
  let initial=true
  try{
    watcher=new AbortController()
    while(id===watchId){
      const data=initial ? await api('state',{},watcher)
        : await api('poll',{session:state.session,version:state.version,
          shown:!edit?[state.live?state.live.updated:0,state.idx]:undefined},watcher)
      if(id!==watchId) return
      if(data){
        pageSession=data.session
        connection(true)
        $('studio').hidden=false
        accept(data,initial)
        if(!edit) $('basic').hidden=true
        $('gate').hidden=true
      }
      failed=0
      initial=false
    }
  }catch(e){
    if(id!==watchId) return
    if(e.status===409 && !edit) return location.reload()
    if(!edit && ++failed>=2 && (!$('basic').hidden||e.status===403||typeof AbortController==='undefined'||typeof fetch==='undefined')) return location.replace('/simple')
    if(edit&&!$('gate').hidden) say('error','连接失败，正在重试 · '+(e.status||e.message))
  }
  if(id===watchId){
    connection(false)
    setTimeout(()=>{if(id===watchId) watch()},1300)
  }
}
function reconnect(){
    connection(false)
    watch()
}
window.addEventListener('online',reconnect)
window.addEventListener('offline',()=>{connection(false); if(watcher) watcher.abort()})
window.addEventListener('pageshow',e=>{if(e.persisted) reconnect()})
document.addEventListener('visibilitychange',()=>{
  if(!document.hidden){reconnect();if(!edit&&keepAwake) wakeScreen()}
})
function action(name,more={},after){
  requestQueue=requestQueue.then(async()=>{
    if(!connected) return toast('连接恢复后再试')
    const s=state
    try{
      const result=await api('action',{action:name,rev:s.rev,...more})
      if(result.state) accept(result.state)
      if(after) after(result)
    }catch(e){
      toast(e.status?e.message:'连接中断，请核对当前进度')
      if(!e.status||[401,409].includes(e.status)) reconnect()
    }
  })
  return requestQueue
}
function accept(s,reconnect=false){
  if(state&&s.session===state.session&&(s.version<state.version||(!reconnect&&s.version===state.version&&s.now<state.now))) return
  const changed=!state||state.session!==s.session||state.rev!==s.rev
  const reflow=!state||state.mode!==s.mode||state.fontSize!==s.fontSize
  state=s
  if(reflow||reconnect){
    lastSent=''
    renderKey=''
    opts.size=s.fontSize
    document.body.classList.toggle('slides',s.mode==='slides')
    $('slides').setAttribute('aria-pressed',String(s.mode==='slides'))
    $('scrollMode').setAttribute('aria-pressed',String(s.mode==='scroll'))
    say('restart',s.mode==='scroll'?'回到段首':'本段重来')
    say('fontValue',s.fontSize+' px')
    if(!edit) showSettings()
    else $('preview').style.fontSize=''
  }
  zero=performance.now()
  const title=s.live?.title||'等待推送'
  const ver=String(s.live?.updated||0)
  liveKey=ver+':'+s.idx
  if(prevLive!==liveKey||reconnect||reflow){
    seekHeld=false
    chars=Array.from(s.live?.parts[s.idx]||'')
  }
  const options=ver+':'+(s.page?.perParagraph||[]).join(',')+':'+!!s.page?.measured
  if(options!==optionKey||reconnect){
      optionKey=options
      $('jump').textContent=''
      for(const [idx,part] of (s.live?.parts||[]).entries()){
        const count=s.page?.perParagraph?.[idx]
        const pages=count?' · '+(s.page.measured?'':'约')+count+' 页 · ':'   '
        $('jump').add(new Option(String(idx+1).padStart(2,'0')+pages+Array.from(part).slice(0,26).join(''),idx))
      }
      if(!s.live) $('jump').add(new Option('等待推送',''))
  }
  if(prevLive!==liveKey||reconnect||reflow||$('jump').value!==String(s.idx)){
    $('jump').value=s.live?s.idx:''
    $('seek').max=chars.length||1
    prevLive=liveKey
  }
  if(edit){
    if(!$('pairbox').hidden&&s.screens>pairReaders){ closeSheet(); toast('提词屏已连接') }
    say('online',s.shown?'提词屏已同步':s.simple?'简洁版已连接':s.screens?'正在同步':s.readers?'仅本机预览':'提词屏未连接')
    say('onTitle',title)
    $('clear').disabled=!s.live
    if(firstLoad){
      firstLoad=false
      let draft
      try{draft=JSON.parse(get('afeng.draft'))}catch{}
      choose(draft||null,!!draft)
    }
    library()
  }
  say('num',s.live?(s.idx+1)+' / '+s.live.parts.length+' 段':'')
  if(changed){
    for(const el of document.querySelectorAll('#transport button,#transport input,#transport select,#tuning input')) el.disabled=!s.live
    $('prev').disabled=!s.live||s.idx===0
    $('forward').disabled=!s.live||s.idx===s.live.parts.length-1
    update('speed',s.speed)
    update('delay',s.delay)
    $('smaller').disabled=s.fontSize<=26
    $('bigger').disabled=s.fontSize>=94
    $('slides').disabled=$('scrollMode').disabled=false
  }
  if(!edit && (reflow||reconnect||layoutKey!==liveKey)){
    layoutKey=liveKey
    layout()
  }
  paint()
}
function fitPreview(){
  if(!edit||state?.mode!=='slides') return
  const node=$('preview')
  let small=11,big=26
  while(small<big){
    const mid=Math.ceil((small+big)/2)
    node.style.fontSize=mid+'px'
    if(node.scrollHeight>node.clientHeight) big=mid-1
    else small=mid
  }
  node.style.fontSize=small+'px'
}
if(edit) window.addEventListener('resize',fitPreview)
function paint(){
  cancelAnimationFrame(anim)
  if(!state) return
  const s=state
  if(s.mode==='slides'){
    moving=false
    $('count').hidden=true
    const page=edit?s.page:showSlide()
    say('state',page?((page.measured?'':'约 ')+page.index+' / '+page.count+' 页'):'未上屏')
    $('next').disabled=!page||page.index===page.count
    $('back').disabled=!page||page.index===1
    if(edit){
      say('preview',page?chars.slice(page.start,page.end).join(''):'选择稿件，推送到提词屏')
      const detail=page?.perParagraph
      say('pageDetail',detail?'本段 '+page.within+' / '+detail[s.idx]+' 页 · 本页 '+(page.end-page.start)+' 字'+
          (page.capacity?' · 每屏约 '+page.capacity+' 汉字':''):'')
      $('preview').scrollTop=0
      fitPreview()
    }
    return
  }
  const now=s.now+(performance.now()-zero)/1000
  const pos=Math.min(chars.length,s.pos+(s.started?Math.max(0,now-s.started)*s.speed:0))
  const done=pos>=chars.length
  moving=!!s.started&&!done
  const countdown=moving&&now<s.started
  $('count').hidden=!countdown
  if(countdown) say('count',String(Math.ceil(s.started-now)))
  say('state',!s.live?'未上屏':done?'段尾已停':countdown?'准备播放':moving?'本段滚动中':pos?'已暂停':'等待播放')
  say('play',moving?'暂停':!s.live?'播放本段':done?'重播本段':pos?'继续本段':'播放本段')
  $('next').disabled=done
  $('back').disabled=pos<=0
  if(!seekHeld) $('seek').value=Math.floor(pos)
  if(edit){
    const i=Math.min(Math.floor(pos),Math.max(0,chars.length-15))
    say('preview',chars.slice(i,i+85).join('')||'选择稿件，推送到提词屏')
    say('pageDetail',!s.live?'':done?(s.idx+1===s.live.parts.length?'最后一段已结束':'可重播，或选下一段后再播放'):
      (moving?'本段剩余约 '+Math.ceil((chars.length-pos)/s.speed)+' 秒 · 段尾自动停':'仅播放当前段 · 切段后等待播放'))
  }else position(pos)
  if(moving) anim=requestAnimationFrame(paint)
}
function turn(delta){
  if(!edit && state.mode==='slides'){
    const page=deck[pageIndex+delta]
    if(page) action('jump',{value:page.idx,offset:page.start})
  }else action(delta>0?'next':'back')
}
function adjustFont(delta){
  action('font',{value:Math.min(94,Math.max(26,state.fontSize+delta))})
}
on('slides',()=>{if(state.mode!=='slides') action('mode',{value:'slides'})})
on('scrollMode',()=>{if(state.mode!=='scroll') action('mode',{value:'scroll'})})
on('smaller',()=>adjustFont(-4))
on('bigger',()=>adjustFont(4))
function jump(index){
  if(!state?.live||index<0||index>=state.live.parts.length) return
  action('jump',{value:index})
}
on('play',()=>{
  if(!state?.live||state.mode!=='scroll') return
  // A queued tap must never start a different take after a remote jump.
  action(moving?'pause':'play',{target:[state.live.updated,state.idx]})
})
on('back',()=>turn(-1))
on('next',()=>turn(1))
on('restart',()=>action('seek',{value:0}))
on('prev',()=>jump(state.idx-1))
on('forward',()=>jump(state.idx+1))
$('jump').onchange=e=>{jump(+e.target.value);e.target.blur()}
$('seek').oninput=()=>seekHeld=true
$('seek').onchange=e=>{seekHeld=false;action('seek',{value:+e.target.value});e.target.blur()}
for(const id of ['speed','delay']){
  $(id).oninput=e=>update(id,+e.target.value)
  $(id).onchange=e=>{action(id,{value:+e.target.value});e.target.blur()}
}
function closeSheet(){
  for(const el of document.querySelectorAll('.shade')) el.hidden=true
  if(edit){
    $('qr').width=0
  }
}
for(const el of document.querySelectorAll('[data-close],.shade')) el.onclick=e=>{
  if(e.target===el) closeSheet()
}
document.addEventListener('keydown',e=>{
  if(e.isComposing||!state||!$('gate').hidden) return
  if(e.key==='Escape') return closeSheet()
  if(document.querySelector('.shade:not([hidden])')) return
  if(edit&&(e.metaKey||e.ctrlKey)&&e.key.toLowerCase()==='s'){
    e.preventDefault(); save(false); return
  }
  if(e.metaKey||e.ctrlKey||e.altKey||/INPUT|TEXTAREA|SELECT/.test(e.target.tagName)) return
  const space=state.mode==='slides'?'next':'play'
  const op={' ':space,Enter:space,ArrowRight:'next',PageDown:'next',ArrowLeft:'back',PageUp:'back',
    ArrowUp:'prev',ArrowDown:'forward',r:'restart',R:'restart',Home:'restart',h:'hide',H:'hide'}[e.key]
  if(op&&$(op)){
    e.preventDefault()
    if(!e.repeat&&(!locked||op!=='hide')) $(op).click()
  }
  if(['-','=','+'].includes(e.key)&&!e.repeat) adjustFont(e.key==='-'?-4:4)
})

let docId='',updated=0,dirty=false,editNo=0,pairReaders=0
const example="我把提词器放在了镜头旁边。只要眼睛稍微往下一看，就知道下一句该说什么。\n\n以前录一条视频，最让我头疼的，是说错了一个词，后面的字却还在往上跑。等我把话捋顺，屏幕已经翻过去两三句了。今天我想试一个小办法，把长稿拆成一段一段，每次只读眼前这一小段。讲到这里，我可以先停十秒，喝口水，想想这句话还能怎么说。等我准备好了，再回到刚才停下的地方，把这句话重新说一遍。哪怕中途有人敲门，或者我想换个更自然的说法，也不用从第一句开始。说完这一段，屏幕就停在这里，等我亲手翻到下一段。\n\n你看，停顿也可以是讲话的一部分。下一次录视频，试试给自己留一点空白。"
function sortedDocs(){return [...state.docs].sort((a,b)=>b.updated-a.updated)}
function canLeave(){return !dirty||confirm('还没有保存。放弃当前修改？')}
function draftData(){return {id:docId,updated,title:$('title').value,text:$('text').value}}
function choose(doc,modified=false){
  clearUndo()
  editNo++
  docId=doc?.id||''
  updated=doc?.updated||0
  $('title').value=doc?.title||''
  $('text').value=doc?.text||''
  $('text').scrollTop=0
  dirty=modified
  put('afeng.last',docId)
  put('afeng.draft',modified?JSON.stringify(draftData()):null)
  stats()
  library()
}
function stats(){
  const raw=$('text').value
  const parts=raw.split(/\r?\n/).filter(x=>x.trim())
  say('stats',[...raw.replace(/[\s｜]/g,'')].length+' 字 · '+parts.length+' 段')
  say('saved',dirty?'未保存':docId?'已保存':'新稿件')
}
function modified(){
  clearUndo()
  dirty=true
  editNo++
  put('afeng.draft',JSON.stringify(draftData()))
  stats()
}
function library(){
  const list=$('library')
  const filter=$('search').value.trim().toLowerCase()
  const docs=sortedDocs().filter(d=>(d.title+d.text).toLowerCase().includes(filter))
  say('total',String(state.docs.length))
  const scroll=list.scrollTop
  list.textContent=''
  for(const d of docs){
    const b=document.createElement('button')
    if(docId===d.id) b.className='active'
    const name=document.createElement('b')
    name.textContent=d.title
    const info=document.createElement('span')
    const live=d.id===state.live?.id
    const when=new Date(d.updated/1000)
    b.title=when.toLocaleString('zh-CN')
    info.textContent=(live?(d.updated===state.live.updated?'上屏中 · ':'有新版本 · '):'')+
      (when.getMonth()+1)+'/'+when.getDate()+' · '+[...d.text.replace(/[\s｜]/g,'')].length+' 字'
    b.append(name,info)
    b.onclick=()=>{if(docId!==d.id&&canLeave()) choose(d)}
    list.append(b)
  }
  list.scrollTop=scroll
  if(!docs.length){
    const p=document.createElement('p')
    p.textContent=filter?'没有找到稿件':'保存后，稿件会出现在这里。'
    list.append(p)
  }
  const same=!!docId&&docId===state.live?.id
  $('copy').hidden=!docId
  $('remove').disabled=!docId||same
  $('remove').title=same?'请先下屏':'删除当前稿件'
  say('push',same?'更新上屏':'推送上屏')
}
async function save(push,asNew=false){
  if(!$('text').value.trim()) return toast('请先粘贴正文')
  if($('save').disabled) return
  const serial=editNo, oldId=docId
  $('save').disabled=$('push').disabled=true
  try{
    await action(push?'push':'save',asNew?{...draftData(),id:'',updated:0}:draftData(),result=>{
      const doc=result.state.docs.find(d=>d.id===result.id)
      if(serial===editNo){
        docId=doc.id; updated=doc.updated
        $('title').value=doc.title
        dirty=false
        put('afeng.last',docId)
        put('afeng.draft',null)
        stats(); library()
      }else if(oldId===docId&&dirty){
        docId=doc.id; updated=doc.updated; modified(); library()
      }
      toast(push?(result.state.screens?'已推送到提词屏':'已推送，打开提词屏即可阅读'):'已保存到稿库')
    })
  }finally{$('save').disabled=$('push').disabled=false}
}
function issue(){
  pairReaders=state.screens
  $('pairbox').hidden=false
  const url=state.readerURL
  say('simpleURL',url.replace(/read$/,'simple'))
  say('url',url)
  drawCode($('qr'),url)
}
// Keep authored paragraphs and cue positions. Never turn a character limit into a newline.
function paragraphs(raw,each=false){
  if(raw.includes('｜') || !each && raw.split('\n').filter(x=>x.trim()).length>1) return raw
  const result=[]
  for(const line of raw.split('\n')){
    if(!line.trim()){result.push(line);continue}
    const pieces=line.split(/([。！？!?；]+[”’」』）】]*|\.+[”’"’)]*(?=\s|$))/)
    let chunk=''
    for(let i=0;i<pieces.length;i+=2){
      const piece=pieces[i]+(pieces[i+1]||'')
      if(!piece) continue
      if(chunk.trim()&&piece.trim()&&(each||Array.from(chunk+piece).length>110)){
        result.push(chunk)
        chunk=''
      }
      chunk+=piece
    }
    if(chunk) result.push(chunk)
  }
  return result.join('\n')
}
function addCue(mark){
  const input=$('text'),pos=input.selectionEnd
  const left=input.value.slice(0,pos),right=input.value.slice(pos)
  if(!left||/[\s｜「『“‘（《【〔(]$/.test(left)||!right.split('\n')[0].trim()||/^[｜，。！？：；、…,.!?;:）》」』”’】〕％%]/.test(right)){
    input.focus()
    return toast('把光标放在段内的停顿处，标点之后')
  }
  if(input.value.length+mark.length>60000) return toast('稿件已达长度上限')
  input.focus()
  input.setRangeText(mark,pos,pos,'end')
  modified()
}
let originalPaste=null
function clearUndo(){
  originalPaste=null
  $('undoSplit').hidden=true
}
function splitText(original,start,end,each=false){
  const text=$('text')
  const added=paragraphs(original.slice(start,end),each)
  const value=original.slice(0,start)+added+original.slice(end)
  if(value===original) return
  if(value.length>60000||value.split('\n').filter(x=>x.trim()).length>1200){
    toast('分段后超过稿库限制，已保留粘贴原文')
    return
  }
  text.setRangeText(added,start,end,'end')
  modified()
  originalPaste=original
  $('undoSplit').hidden=false
}
function pasteText(e){
  const raw=e.clipboardData?.getData('text/plain')?.replace(/\r\n?/g,'\n')
  if(!raw) return
  const t=$('text'),a=t.selectionStart,b=t.selectionEnd
  if(t.value.length-b+a+raw.length>60000){
    e.preventDefault()
    return toast('超过 6 万字，请分成几篇粘贴')
  }
  if(!$('autoSplit').checked) return
  const before=t.value.slice(0,a),after=t.value.slice(b)
  // Let the browser perform its native paste, then change only the inserted selection.
  const inserted=()=>{
    const end=t.value.length-after.length
    if(end>a&&t.value.startsWith(before)&&t.value.endsWith(after)) splitText(t.value,a,end)
  }
  t.addEventListener('input',inserted,{once:true})
  setTimeout(()=>t.removeEventListener('input',inserted),0)
}

if(edit){
  let editorSize=Number(get('afeng.editorSize'))||18
  function changeEditorSize(delta){
    editorSize=Math.min(40,Math.max(14,editorSize+delta))
    $('text').style.fontSize=editorSize+'px'
    put('afeng.editorSize',String(editorSize))
  }
  changeEditorSize(0)
  on('editDown',()=>changeEditorSize(-2))
  on('editUp',()=>changeEditorSize(2))
  $('autoSplit').checked=get('afeng.autoSplit')!=='off'
  $('autoSplit').onchange=()=>put('afeng.autoSplit',$('autoSplit').checked?'on':'off')
  $('text').onpaste=pasteText
  on('undoSplit',()=>{
    if(originalPaste!==null){$('text').value=originalPaste;modified()}
  })
  $('text').oninput=$('title').oninput=modified
  $('search').oninput=library
  on('new',()=>{if(canLeave()){choose(null);$('text').focus()}})
  on('sample',()=>{if(canLeave()) choose({title:'给停顿留一点时间',text:example},true)})
  on('save',()=>save(false))
  on('copy',()=>save(false,true))
  on('push',()=>save(true))
  on('remove',()=>{
    if(confirm('删除当前稿件和未保存的改动？'))
      action('delete',{id:docId,updated},()=>choose(sortedDocs()[0]))
  })
  on('clear',()=>{if(confirm('清空提词屏？已保存的稿件会保留。')) action('clear')})
  on('markPause',()=>addCue('｜'))
  on('markPage',()=>addCue('｜｜'))
  on('split',()=>{
    const raw=$('text').value
    if(raw.includes('｜')) return toast('已标注停顿，保留原有段落')
    splitText(raw,0,raw.length,true)
  })
  on('pair',issue)
  on('help',()=>$('helpbox').hidden=false)
}

const defaults={size:52,space:1.55,width:80,side:50,top:6,mirror:false,color:'#fffdf6'}
let opts={...defaults},lines=[],lineHeight=80,lit=-1,pointer,touchTimer
let keepAwake=false,wakeLock
try{opts={...defaults,...JSON.parse(get('afeng.layout'))}}catch{}
// Page boundaries are code-point offsets, so they survive rotation, zoom and a reload.
let deck=[],renderKey='',lastSent='',deckKey='',pageIndex=0
// UTF-16 is used by Intl.Segmenter. The server and the reader use code points.
let wordSegmenter
function wordEnds(text){
  const ends=new Set()
  try{
    if(!wordSegmenter) wordSegmenter=new Intl.Segmenter('zh',{granularity:'word'})
    let n=0
    for(const item of wordSegmenter.segment(text)){
      n+=Array.from(item.segment).length
      ends.add(n)
    }
  }catch{} // Older Safari still has the server's sentence, phrase and cue positions.
  return ends
}
function upper(points,x){
  let lo=0,hi=points.length
  while(lo<hi){
    const mid=(lo+hi)>>>1
    if(points[mid]<=x) lo=mid+1
    else hi=mid
  }
  return lo
}
function pageCut(points,start,limit,length,wordCut){
  const forced=points.force[upper(points.force,start)]
  if(forced<=limit) return forced
  if(limit===length) return limit
  for(const kind of ['end','soft','pause','link']){
    const choices=points[kind]
    const cut=choices[upper(choices,limit)-1]
    if(cut>start&&(kind!=='link'||cut-start>=5)) return cut
  }
  return wordCut(start,limit)
}
function fitParagraph(text,width,measure,rows=Infinity,points=null){
  const a=Array.from(text)
  const close='，。！？：；、…,.!?;:）》」』”’】〕％%)]'
  const open='「『“‘（《【〔(['
  const latin=/[a-zA-Z0-9]/
  const result=[]
  let words
  function safe(k){
    if(k===a.length) return true
    const x=a[k-1],y=a[k]
    if(close.includes(y)||open.includes(x)||/[\u0300-\u036f\ufe00-\ufe0f\u200d]/.test(y)||x==='\u200d') return false
    if(latin.test(x)&&latin.test(y)||/[.,:]/.test(x)&&/\d/.test(a[k-2]||'')&&/\d/.test(y)) return false
    return true
  }
  function wordCut(start,end,line=false){
    if(end===a.length) return end
    let bound=end
    if(!line && a.length-end<3 && end-start>5) bound=a.length-3
    const floor=line?Math.max(start+1,end-Math.min(3,Math.floor((end-start)/3))):start+1
    if(!words) words=wordEnds(text)
    for(let k=bound;k>=floor;k--) if(safe(k)&&words.has(k)) return k
    for(let k=bound;k>start;k--) if(safe(k)) return k
    return end
  }
  let begin=0
  while(begin<a.length){
    let j=begin
    const breaks=[]
    for(let r=0;r<rows&&j<a.length;r++){
      const start=j
      breaks.push(start)
      let sum=0
      while(j<a.length && sum+measure(a[j])<=width-2) sum+=measure(a[j++])
      if(j===start) j++
      j=wordCut(start,j,true)
      while(j<a.length && (/[\u0300-\u036f\ufe00-\ufe0f\u200d]/.test(a[j])||a[j-1]==='\u200d')) j++
    }
    // Scrolling uses the same word-aware line breaks, with no page cuts.
    const end=points?pageCut(points,begin,j,a.length,wordCut):j
    const offsets=breaks.filter(x=>x<end)
    result.push({start:begin,end,lines:offsets.map((x,i)=>a.slice(x,offsets[i+1]||end).join(''))})
    begin=end
  }
  return result
}
function showSlide(){
  if(!state.live||!deck.length) return
  let n=0
  while(n+1<deck.length){
    const d=deck[n+1]
    if(d.idx>state.idx||d.idx===state.idx&&d.start>state.pos) break
    n++
  }
  pageIndex=n
  const page=deck[n]
  const key=deckKey+':'+n
  if(key!==renderKey){
    renderKey=key
    const script=$('script')
    script.style.transform='none'
    script.textContent=''
    for(const line of page.lines){
      const row=document.createElement('div')
      row.textContent=line
      row.style.height=lineHeight+'px'
      script.append(row)
    }
  }
  return {index:n+1,count:deck.length,start:page.start,end:page.end,measured:true}
}
function prepareSlides(width,rows,size,measure){
  const key=[state.live.updated,width,rows,size,lineHeight].join(':')
  if(deckKey!==key){
    deckKey=key
    deck=[]
    for(const [idx,text] of state.live.parts.entries()){
      for(const page of fitParagraph(text,width,measure,rows,state.breaks[idx])) deck.push({...page,idx})
    }
    renderKey=''
  }
  if(connected&&lastSent!==key){
    lastSent=key
    const pages=state.live.parts.map(()=>[])
    for(const page of deck) pages[page.idx].push(page.start)
    const capacity=Math.max(1,Math.floor((width-2)/measure('汉')))*rows
    api('action',{action:'pages',updated:state.live.updated,size:state.fontSize,pages,capacity})
      .catch(()=>{if(lastSent===key) lastSent=''})
  }
}
function tapStage(x){
  if(locked) return
  const fraction=x/$('stage').clientWidth
  if(state?.mode==='slides' && (fraction<.36||fraction>.64)) $(fraction<.36?'back':'next').click()
  else toggleDock()
}

let layoutKey=''
function layout(){
  if(edit||!state||$('studio').hidden) return
  const stage=$('stage'),col=$('column'),script=$('script')
  $('empty').hidden=!!state.live
  col.hidden=!state.live
  if(!state.live){script.textContent='';lines=[];deck=[];deckKey='';return}
  const w=stage.clientWidth,h=stage.clientHeight
  const dock=$('dock').offsetHeight
  stage.style.setProperty('--dock',dock+'px')
  const top=Math.min((h-dock)*.3,h*opts.top/100)
  if(!w||!h) return
  const width=Math.max(1,(w-56)*opts.width/100)
  const size=Math.max(18,Math.min(state.fontSize,Math.floor(width/3),Math.floor((h-dock-top-6)/opts.space)))
  lineHeight=size*opts.space
  const rows=Math.max(1,Math.floor((h-dock-top-10)/lineHeight))
  Object.assign(col.style,{width:width+'px',top:top+'px',left:(28+(w-56-width)*opts.side/100)+'px',
    fontSize:size+'px',lineHeight:lineHeight+'px',color:opts.color,transform:opts.mirror?'scaleX(-1)':'none'})
  $('cue').style.top=(lineHeight/2)+'px'
  // Measure the selected font, then keep closing punctuation off the next line.
  const ctx=document.createElement('canvas').getContext('2d')
  const font=getComputedStyle(col)
  if(ctx) ctx.font=font.fontWeight+' '+size+'px '+font.fontFamily
  const cache=new Map()
  function measure(ch){
    if(!cache.has(ch)) cache.set(ch,ctx?ctx.measureText(ch).width:size)
    return cache.get(ch)
  }
  if(state.mode==='slides'){
    prepareSlides(width,rows,size,measure)
    paint()
    return
  }
  renderKey=''
  const [take]=fitParagraph(state.live.parts[state.idx],width,measure)
  lines=[]
  script.textContent=''
  let start=0
  for(const line of take.lines){
    lines.push(start)
    start+=Array.from(line).length
    const row=document.createElement('div')
    row.textContent=line
    row.style.height=lineHeight+'px'
    script.append(row)
  }
  lit=-1
  if(connected){
    const rev=state.rev
    api('action',{action:'layout',lines,rows,rev,updated:state.live.updated,idx:state.idx})
      .catch(e=>{ if(!e.status&&connected) reconnect() })
  }
  paint()
}
function position(at){
  if(!lines.length) return
  let i=0
  while(i+1<lines.length&&lines[i+1]<=at) i++
  const fraction=i===lines.length-1?0:(at-lines[i])/(lines[i+1]-lines[i])
  const script=$('script')
  script.style.transform='translate3d(0,'+(-(i+fraction)*lineHeight)+'px,0)'
  const target=i+Math.round(fraction)
  if(target!==lit){
    lit=target
    Array.from(script.children).forEach((row,j)=>row.className=j===lit?'focus':j<lit?'past':'')
  }
}
function showSettings(){
  for(const k of ['size','space','width','side','top']) update(k,opts[k])
  $('tone').value=opts.color
  $('mirror').setAttribute('aria-pressed',String(opts.mirror))
}
function adjust(changes){
  opts={...opts,...changes}
  put('afeng.layout',JSON.stringify(opts))
  showSettings()
  layout()
}
function toggleDock(){
  if(locked) return
  $('dock').hidden=!$('dock').hidden
  layout()
}
async function wakeScreen(){
  if(!navigator.wakeLock||!window.isSecureContext) return toast('请在 iPad 设置里延长自动锁定时间')
  try{
    if(!wakeLock||wakeLock.released) wakeLock=await navigator.wakeLock.request('screen')
    keepAwake=true; say('wake','关闭常亮')
    wakeLock.addEventListener('release',()=>say('wake','保持亮屏'),{once:true})
  }catch{toast('无法常亮，请在系统设置里调整自动锁定')}
}
if(!edit){
  $('display').innerHTML=slider('size','字号',26,94,2,' px')+slider('space','行距',1.1,2,.05,' 倍')+
    slider('width','行宽',42,100,1,'%')+slider('side','左右移',0,100,1,'%')+slider('top','上边距',0,28,1,'%')+
    '<label class="group">文字颜色<select id="tone"><option value="#fffdf6">暖白</option><option value="#ffffff">纯白</option>'+
    '<option value="#ffdf93">浅黄</option><option value="#a5edcc">薄荷绿</option></select></label>'
  showSettings()
  let frame
  const deferred=()=>{clearTimeout(frame);frame=setTimeout(layout,65)}
  for(const k of ['size','space','width','side','top']){
    $(k).oninput=e=>{
      opts[k]=+e.target.value
      update(k,opts[k])
    }
    $(k).onchange=()=>k==='size'?action('font',{value:+$('size').value}):adjust({})
  }
  $('tone').onchange=e=>adjust({color:e.target.value})
  on('mirror',()=>adjust({mirror:!opts.mirror}))
  on('reset',()=>{
    adjust(defaults)
    if(state.fontSize!==defaults.size) action('font',{value:defaults.size})
  })
  on('settings',()=>$('controls').hidden=false)
  on('hide',()=>{toast('轻点中央恢复操作栏');toggleDock()})
  on('lock',()=>{
    locked=true
    $('dock').hidden=true; $('unlock').hidden=false
    layout()
  })
  $('unlock').onpointerdown=e=>{
    $('unlock').setPointerCapture(e.pointerId)
    touchTimer=setTimeout(()=>{
      locked=false; $('dock').hidden=false; $('unlock').hidden=true
      layout()
    },850)
  }
  $('unlock').onpointerup=$('unlock').onpointercancel=()=>clearTimeout(touchTimer)
  if(!window.PointerEvent){
    $('stage').onclick=e=>tapStage(e.clientX)
    $('unlock').onclick=()=>{locked=false;$('dock').hidden=false;$('unlock').hidden=true;layout()}
  }
  $('stage').onpointerdown=e=>{
    if(locked||!e.isPrimary) return
    $('stage').setPointerCapture(e.pointerId)
    pointer=[e.clientX,e.clientY]
  }
  $('stage').onpointercancel=()=>pointer=null
  $('stage').onpointerup=e=>{
    if(!pointer||locked||!e.isPrimary) return
    const dx=e.clientX-pointer[0],dy=e.clientY-pointer[1]
    pointer=null
    if(Math.abs(dx)>48&&Math.abs(dx)>Math.abs(dy)) $(dx<0?'next':'back').click()
    else if(Math.hypot(dx,dy)<14) tapStage(e.clientX)
  }
  window.addEventListener('resize',deferred)
  if(window.visualViewport) window.visualViewport.addEventListener('resize',deferred)
  document.fonts?.ready.then(deferred)
  const doc=document.documentElement
  const full=doc.requestFullscreen||doc.webkitRequestFullscreen
  const fallback='在 Safari 可添加到主屏幕，或收起工具栏。'
  say('tips',(full?'':fallback)+(!navigator.wakeLock||!window.isSecureContext?'局域网 HTTP 下请手动延长自动锁定。录完后恢复。':'轻点「保持亮屏」可防止休眠。'))
  on('full',async()=>{
    try{
      if(document.fullscreenElement||document.webkitFullscreenElement)
        await (document.exitFullscreen||document.webkitExitFullscreen).call(document)
      else if(full) await full.call(doc)
      else toast(fallback)
    }catch{toast(fallback)}
  })
  on('wake',async()=>{
    if(wakeLock&&!wakeLock.released){keepAwake=false;await wakeLock.release()}
    else await wakeScreen()
  })
}

if(!edit&&initialPage){
  // Paint the snapshot packaged with the document before starting any network work.
  $('studio').hidden=false
  accept(initialPage,true)
  window.afengInitial=null
}
watch()
