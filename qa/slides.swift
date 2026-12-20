import AppKit
import WebKit
import Network
import CoreImage
import Foundation

// Offscreen, nonpersistent views, no Safari profile or system proxy changes.
let application = NSApplication.shared
application.setActivationPolicy(.accessory)
application.finishLaunching()
let base=ProcessInfo.processInfo.environment["AFENG_TEST_URL"]!
let root = URL(fileURLWithPath:FileManager.default.currentDirectoryPath)
var views:[WKWebView] = []
var animationHosts:[NSWindow] = []
// Unattached WKWebViews suspend animation. Clip the test view in a tiny,
// noninteractive window so WebKit runs its real display clock.
func animate(_ v:WKWebView) {
    let screen=NSScreen.main!.visibleFrame
    let r=NSRect(x:screen.minX+20+55*CGFloat(animationHosts.count),y:screen.minY+20,width:12,height:12)
    let host=NSWindow(contentRect:r,styleMask:.borderless,backing:.buffered,defer:false)
    host.isReleasedWhenClosed=false
    host.ignoresMouseEvents=true
    host.hasShadow=false
    host.alphaValue=0.02
    host.collectionBehavior = [.canJoinAllSpaces,.fullScreenAuxiliary]
    host.level = .floating
    host.contentView?.addSubview(v)
    animationHosts.append(host)
    host.orderFrontRegardless()
    pump(0.1)
    check(host.occlusionState.contains(.visible),"WebKit rendering window active")
}
func cleanup() {
    for v in views { v.stopLoading(); v.removeFromSuperview() }
    views.removeAll()
    for w in animationHosts {w.orderOut(nil);w.close()}
    animationHosts.removeAll()
    RunLoop.main.run(until:Date(timeIntervalSinceNow:0.15))
}
func check(_ passed:Bool,_ item:String){
    if !passed { print("FAIL",item); cleanup(); exit(1) }
    print("PASS",item)
}
func pump(_ interval:Double) {
    let deadline=Date(timeIntervalSinceNow:interval)
    while Date()<deadline {
        if let event=application.nextEvent(matching:.any,until:deadline,inMode:.default,dequeue:true) {
            application.sendEvent(event)
        }
        application.updateWindows()
    }
}
func web(_ path:String,_ w:CGFloat,_ h:CGFloat,_ script:Bool=true) -> WKWebView {
    let conf=WKWebViewConfiguration()
    conf.defaultWebpagePreferences.allowsContentJavaScript=script
    let ds=WKWebsiteDataStore.nonPersistent()
    conf.websiteDataStore=ds
    let v=WKWebView(frame:NSRect(x:0,y:0,width:w,height:h),configuration:conf)
    if path=="read" {
        v.customUserAgent="Mozilla/5.0 (iPad; CPU OS 17_6 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.6 Mobile/15E148 Safari/604.1"
    }
    views.append(v)
    v.load(URLRequest(url: URL(string:base+"/"+path)!))
    return v
}
func js(_ v:WKWebView,_ source:String, args:[String:Any]=[:]) -> Any? {
    var done=false, response:Any?
    v.callAsyncJavaScript(source,arguments:args,in:nil,in:.page) { result in
        if case let .success(value)=result {response=value}
        done=true
    }
    let limit=Date(timeIntervalSinceNow:3)
    while !done && Date()<limit {pump(0.01)}
    return response
}
func until(_ v:WKWebView,_ expression:String,_ name:String) {
    let limit=Date(timeIntervalSinceNow:5)
    while Date()<limit {
        if (js(v,"return !!("+expression+")") as? Bool)==true {check(true,name);return}
        pump(0.09)
    }
    print("page",v.title?.prefix(25) ?? "", "loading",v.isLoading, "state",get(v,"state"),"num",get(v,"num"),"toast",get(v,"toast"),"link",get(v,"link"))
    check(false,name)
}
func capture(_ v:WKWebView,_ name:String){
    var ok=false
    let conf=WKSnapshotConfiguration()
    conf.snapshotWidth=NSNumber(value:Int(v.frame.width))
    v.takeSnapshot(with:conf){image,_ in
        if let rep=image?.tiffRepresentation, let png=NSBitmapImageRep(data:rep)?.representation(using:.png,properties:[:]){
            do {
                try png.write(to:root.appendingPathComponent("evidence/"+name+".png"))
                ok=true
            }catch{}
        }
    }
    let limit=Date(timeIntervalSinceNow:4)
    while !ok && Date()<limit {pump(0.02)}
    check(ok,name)
}
func click(_ v:WKWebView,_ id:String){
    _=js(v,"document.getElementById(name).click()",args:["name":id])
}
func get(_ v:WKWebView,_ id:String)->String{
    return js(v,"return document.getElementById(name).textContent",args:["name":id]) as? String ?? ""
}
func paste(_ v:WKWebView,_ raw:String){
    _=js(v,"""
    const t=document.querySelector('#text');t.focus();t.select();
    const event=new Event('paste',{bubbles:true,cancelable:true});
    Object.defineProperty(event,'clipboardData',{value:{getData:()=>raw}});
    if(t.dispatchEvent(event)){
      t.setRangeText(raw,0,t.value.length,'end');
      t.dispatchEvent(new InputEvent('input',{inputType:'insertFromPaste',bubbles:true}));
    }
    """,args:["raw":raw])
}
func fits(_ v:WKWebView)->Bool{
    return js(v,"""
      const s=document.querySelector('#script'),dock=document.querySelector('#dock')
      return !!s.children.length && s.getBoundingClientRect().bottom<=dock.getBoundingClientRect().top+1 &&
        [...s.children].every(r=>r.scrollWidth<=r.clientWidth+2)&&s.style.transform==='none'&&
        document.body.scrollWidth<=innerWidth && !document.querySelector('#play').offsetHeight
    """) as? Bool ?? false
}
func run(){
    let mac=web("edit",1380,800)
    let pad=web("read",1024,675)
    until(mac,"document.querySelector('#link')?.classList.contains('ok')","Editor")
    until(pad,"document.querySelector('#basic')?.hidden && document.body.classList.contains('slides')","Slides default")
    until(mac,"document.getElementById('state').textContent===document.getElementById('state').textContent.trim()&&!document.getElementById('state').textContent.startsWith('约')","Reader layout returned")
    let old=get(pad,"script")
    check(fits(pad),"No clipped rows on short landscape")
    click(mac,"next")
    until(pad,"document.querySelector('#state').textContent.startsWith('3 /')","Remote next")
    click(pad,"back")
    until(pad,"document.querySelector('#state').textContent.startsWith('2 /')","Previous page")
    check(old==get(pad,"script"),"Back restores exact displayed text")
    click(mac,"bigger")
    until(pad,"document.getElementById('fontValue').textContent==='56 px'&&getComputedStyle(document.getElementById('column')).fontSize==='56px'","Remote font up")
    click(pad,"smaller")
    until(mac,"document.getElementById('fontValue').textContent==='52 px'","Tablet font down")
    click(mac,"editUp")
    until(mac,"getComputedStyle(document.getElementById('text')).fontSize==='20px' && document.getElementById('fontValue').textContent==='52 px'","Editor sizing independent")
    func draft()->String { js(mac,"return document.querySelector('#text').value") as? String ?? "" }
    let block=String(repeating:"今天我想聊个小问题。有人说：“这是 3.14 还是 3.15？”我先停一下，接着再说下一句。",count:5)
    let content=block+"\n\n最后一段。"
    paste(mac,block)
    let groups=draft()
    check(groups.split(separator:"\n").count>1 && groups.filter{$0 != "\n"}==block && groups.contains("3.14") && !groups.contains("\n”"),"Unstructured paste splits only at full sentences and keeps closing quotes")
    click(mac,"undoSplit")
    check(draft()==block,"Undo restores original")
    click(mac,"autoSplit")
    paste(mac,block)
    check(draft()==block,"Disabled splitting preserves content")
    click(mac,"autoSplit")
    let noPunctuation=String(repeating:"我们在一起看眼前的风景和远处的天空",count:10)
    paste(mac,noPunctuation)
    check(draft()==noPunctuation,"Long unpunctuated text stays intact on paste")
    paste(mac,"录制时，慢慢说。下一句。")
    _=js(mac,"document.getElementById('text').setSelectionRange(4,4)")
    click(mac,"markPause")
    check(draft()=="录制时，｜慢慢说。下一句。","Insert one optional cue")
    _=js(mac,"document.getElementById('text').setSelectionRange(9,9)")
    click(mac,"markPage")
    check(draft()=="录制时，｜慢慢说。｜｜下一句。","Insert one required page turn")
    let marked="第一句，｜带点停顿。｜｜接着讲完。\n\n第二段。\n\n第三段先开头。｜｜说第二点。｜｜接着往下说。｜｜再看第四点。｜｜最后是第五点。"
    paste(mac,marked)
    check(draft()==marked,"Pasting marked text keeps every cue")
    click(mac,"push")
    until(pad,"document.getElementById('script').textContent==='第一句，带点停顿。' && document.getElementById('state').textContent==='1 / 8 页'","Only clean words on screen")
    until(mac,"document.getElementById('pageDetail').textContent.includes('本段 1 / 2 页') && !document.getElementById('state').textContent.startsWith('约') && document.getElementById('jump').options[2].textContent.includes('5 页')","Measured per-paragraph count 2/1/5")
    capture(mac,"v12-marked")
    click(pad,"next")
    until(mac,"document.getElementById('pageDetail').textContent.includes('本段 2 / 2 页') && document.getElementById('preview').textContent==='接着讲完。'","Remote shows within-paragraph position")
    click(mac,"restart")
    until(pad,"document.getElementById('script').textContent==='第一句，带点停顿。'","Restart returns to the same paragraph")
    click(mac,"forward")
    until(pad,"document.getElementById('script').textContent==='第二段。'","Next paragraph skips remaining pages")
    click(mac,"forward")
    until(pad,"document.getElementById('script').textContent==='第三段先开头。'","To third paragraph")
    click(pad,"bigger")
    until(mac,"document.getElementById('fontValue').textContent==='56 px' && document.getElementById('pageDetail').textContent.includes('本段 1 / 5 页')","Five authored pages survive font changes")
    click(mac,"smaller")
    until(pad,"document.getElementById('fontValue').textContent==='52 px'","Return to normal size")
    pad.frame=NSRect(x:0,y:0,width:800,height:675)
    pump(0.5)
    let first="开场"+String(repeating:"甲", count:33)+"。"
    let second="接下来"+String(repeating:"乙",count:14)+"新发现，"+String(repeating:"丙",count:20)+"？"
    let lastPart=String(repeating:"丁", count:24)+"。"
    paste(mac,first+second+lastPart)
    click(mac,"push")
    until(pad,"document.getElementById('script').textContent.startsWith('开场')","Regression sample")
    check(get(pad,"script")==first && fits(pad),"First page stops at 36 and never at 55")
    until(mac,"document.querySelector('#pageDetail').textContent.includes('每屏约 55 汉字')","Width and available height reported")
    click(mac,"next")
    until(pad,"document.getElementById('script').textContent.includes('新发现')","Whole word on the second page")
    check(get(pad,"script")==second && fits(pad),"Second sentence is complete")
    let cueBlocks=["春","夏","秋","冬"].map{String(repeating:$0,count:20)}
    paste(mac,cueBlocks.joined(separator:"｜"))
    click(mac,"push")
    until(pad,"document.getElementById('script').textContent.startsWith('春')","Unpunctuated cue test")
    check(get(pad,"script")==cueBlocks[0]+cueBlocks[1] && fits(pad),"Pack optional 20-character phrases on a 55-cell screen")
    paste(mac,content)
    let split=draft()
    check(split==content,"Authored natural paragraphs remain intact")
    click(mac,"push")
    until(pad,"document.getElementById('script').textContent.startsWith('今天')","Push full multiline script")
    _=js(pad,"const e=document.getElementById('size');e.value=94;e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))")
    until(pad,"document.getElementById('fontValue').textContent==='94 px'","Maximum type size")
    pad.frame=NSRect(x:0,y:0,width:768,height:900)
    pump(0.6)
    check(get(pad,"state").hasPrefix("1 /") && get(pad,"script").hasPrefix("今天"),"Unrelated replacement starts at page one after rotation")
    var seen="", currentPage=1
    while currentPage<60 {
        guard fits(pad) else{check(false,"page geometry \(currentPage)");break}
        seen+=get(pad,"script")
        if js(pad,"return document.getElementById('next').disabled") as? Bool==true {break}
        if currentPage==1 {
            _=js(pad,"document.dispatchEvent(new KeyboardEvent('keydown',{key:' ',bubbles:true}))")
        } else {click(pad,"next")}
        currentPage+=1
        until(pad,"document.querySelector('#state').textContent.startsWith('\(currentPage) /')","Page \(currentPage)")
    }
    check(seen==split.split(separator:"\n").map{$0.trimmingCharacters(in:.whitespaces)}.joined(),"Every character appears once, including across paragraphs")
    let last=get(pad,"script")
    pump(0.8)
    check(get(pad,"script")==last && last=="最后一段。","Manual last page stays still")
    click(pad,"back")
    until(pad,"document.getElementById('script').textContent!=='最后一段。'","Back crosses a paragraph")
    let saved=get(pad,"script")
    pad.reload()
    pump(0.8)
    check(saved==get(pad,"script")&&get(pad,"fontValue")=="94 px","Page and font persist on reload")
    click(pad,"scrollMode")
    until(pad,"document.querySelector('#play').offsetHeight>0","Scroll still selectable")
    until(mac,"document.querySelector('#scrollMode').getAttribute('aria-pressed')==='true'","Mac received scroll change")
    click(mac,"slides")
    until(pad,"document.querySelector('#play').offsetHeight===0 && document.getElementById('script').style.transform==='none'","Back to static pages")
    testSegments(mac,pad)
}
func testSegments(_ mac:WKWebView,_ pad:WKWebView){
    animate(pad)
    animate(mac)
    pump(0.3)
    let one="今天只拍第一段。这句话说完，先停下来，给自己一点时间。"
    let two="现在轮到第二段。我想重录几遍都可以，讲完之后再切到下一段。"
    let three="这里是第三段。"
    let ready="document.querySelector('#play').textContent==='播放本段' && document.querySelector('#state').textContent==='等待播放' && +document.querySelector('#seek').value===0"
    let first="document.querySelector('#script').textContent==='\(one)'"
    let second="document.querySelector('#script').textContent==='\(two)'"
    let ended="document.querySelector('#play').textContent==='重播本段' && document.querySelector('#state').textContent==='段尾已停'"
    func change(_ v:WKWebView,_ id:String,_ value:Int){
        _=js(v,"const e=document.getElementById(name);e.value=val;e.dispatchEvent(new Event('input'));e.dispatchEvent(new Event('change'))",args:["name":id,"val":value])
    }
    func moved(_ v:WKWebView) -> Bool {
        return js(v,"return new WebKitCSSMatrix(getComputedStyle(document.querySelector('#script')).transform).m42 < -2") as? Bool ?? false
    }
    click(mac,"new")
    paste(mac,one+"\n\n"+two+"\n\n"+three)
    click(mac,"push")
    until(pad,"document.querySelector('#script').textContent.startsWith('今天只拍')","Segment fixture ready")
    pad.frame=NSRect(x:0,y:0,width:1024,height:675)
    pump(0.35)
    click(pad,"next")
    until(mac,"document.querySelector('#state').textContent.startsWith('2 /')","Start from inside first paragraph")
    click(mac,"scrollMode")
    until(pad,first+" && "+ready,"Switch to segment mode starts at first word and holds")
    change(pad,"size",52)
    until(mac,"document.querySelector('#fontValue').textContent==='52 px'","Set normal display size")
    change(mac,"speed",12)
    until(pad,"document.querySelector('#speed').value==='12'","Set test speed")
    change(mac,"delay",0)
    until(pad,"document.querySelector('#delay').value==='0'","No countdown")
    click(mac,"play")
    until(pad,"document.querySelector('#play').textContent==='暂停'","Mac starts first paragraph")
    pump(0.8)
    check(moved(pad) && get(pad,"script")==one,"Only the first paragraph is moving")
    until(pad,first+" && "+ended,"First paragraph ends, never starts second")
    pump(0.25)
    check(get(pad,"script")==one && moved(pad),"Last line holds")
    click(pad,"forward")
    until(pad,second+" && "+ready,"Second paragraph waits at top")
    until(mac,"document.querySelector('#num').textContent.startsWith('2 /') && "+ready,"Mac mirrors the ready state")
    pump(0.8)
    check(!moved(pad) && get(pad,"script")==two,"Switching does not start playback")
    capture(pad,"v12-second-ready")
    capture(mac,"v12-mac-ready")
    click(pad,"play")
    until(mac,"document.querySelector('#play').textContent==='暂停'","Explicit second start")
    pump(0.7)
    check(moved(pad) && get(pad,"script")==two,"Second paragraph moving alone")
    click(mac,"play")
    until(pad,"document.querySelector('#play').textContent==='继续本段'","Pause mid-sentence")
    click(pad,"play")
    until(mac,"document.querySelector('#play').textContent==='暂停'","Resume from iPad")
    until(pad,second+" && "+ended,"Second paragraph stops without third")
    pad.reload()
    pump(0.6)
    until(pad,second+" && "+ended,"Reload preserves end of second paragraph")
    click(pad,"play")
    until(pad,second+" && document.querySelector('#play').textContent==='暂停'","Replay remains on same paragraph")
    click(pad,"restart")
    until(pad,second+" && "+ready,"Return to beginning of second paragraph")
    click(pad,"prev")
    until(pad,first+" && "+ready,"Return to first without playing")
    let basic=web("simple",768,1024,false)
    animate(basic)
    let native="document.querySelector('#basic .paper').textContent"
    let nativeReady="document.querySelector('button[value=play]')?.textContent==='播放本段'"
    until(basic,native+"==='\(one)' && "+nativeReady,"Native reader loads first only")
    _=js(basic,"document.querySelector('[value=forward]').click()")
    until(basic,native+"==='\(two)' && "+nativeReady,"Native next selects without starting")
    until(pad,second+" && "+ready,"Native and full readers agree")
    capture(basic,"v12-simple-ready")
    _=js(basic,"document.querySelector('button[value=play]').click()")
    until(basic,"document.querySelector('button[value=pause]') && "+native+"==='\(two)'","Native play submits second only")
    pump(0.8)
    check(js(basic,"return new WebKitCSSMatrix(getComputedStyle(document.querySelector('#basic .paper')).transform).m42 < -2") as? Bool==true,"CSS reader scrolls without page scripts")
    until(basic,native+"==='\(two)' && document.querySelector('button[value=play]')?.textContent==='重播本段'","Native auto-refresh holds second at end")
    until(pad,second+" && "+ended,"Native playback ends on both displays")
}
run()
cleanup()
