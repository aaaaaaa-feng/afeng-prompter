import AppKit
import WebKit
import Network
import CoreImage
import Foundation

// Offscreen, nonpersistent views, no Safari profile or system proxy changes.
let application = NSApplication.shared
application.setActivationPolicy(.prohibited)
let base=ProcessInfo.processInfo.environment["AFENG_TEST_URL"]!
let root = URL(fileURLWithPath:FileManager.default.currentDirectoryPath)
var views:[WKWebView] = []
func cleanup() {
    for v in views { v.stopLoading(); v.removeFromSuperview() }
    views.removeAll()
    RunLoop.main.run(until:Date(timeIntervalSinceNow:0.15))
}
func check(_ passed:Bool,_ item:String){
    if !passed { print("FAIL",item); cleanup(); exit(1) }
    print("PASS",item)
}
func pump(_ interval:Double) {
    RunLoop.main.run(until:Date(timeIntervalSinceNow:interval))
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
    print("page",v.title?.prefix(25) ?? "", "loading",v.isLoading)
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
func test(){
    let mac=web("edit",1440,900)
    let pad=web("read",768,1024)
    let basic=web("read",1024,768,false)
    until(mac,"document.querySelector('#link')?.classList.contains('ok')","Mac editor ready")
    until(pad,"document.querySelector('#basic')?.hidden && document.querySelector('#script')?.textContent.includes('阳台')","Reader typeset")
    until(basic,"document.querySelector('#basic .paper')?.textContent.includes('阳台') && !document.querySelector('#basic').hidden","JavaScript OFF, first request contains text")
    capture(basic,"v12-simple")
    capture(pad,"v12-portrait")
    capture(mac,"v12-editor")
    _=js(basic,"document.querySelector('[value=forward]').click()")
    until(mac,"document.querySelector('#num').textContent.startsWith('3 /')","Native form changes paragraph")
    until(pad,"document.querySelector('#script').textContent==='最后一段。'","Full reader follows plain controls")
    _=js(mac,"document.getElementById('prev').click()")
    until(pad,"document.getElementById('num').textContent.startsWith('2 /')","Mac controls tablet")
    pad.frame=NSRect(x:0,y:0,width:1024,height:768)
    pump(0.5)
    until(pad,"[...document.getElementById('script').children].every(r=>! /^[，。！？]/.test(r.textContent) && r.scrollWidth<=r.clientWidth+2)","Landscape fits")
    capture(pad,"v12-landscape")
    _=js(mac,"document.getElementById('pair').click()")
    let encoded=js(mac,"return document.getElementById('qr').toDataURL().split(',')[1]") as? String
    if let data=Data(base64Encoded:encoded ?? ""),let image=CIImage(data:data),
       let detector=CIDetector(ofType:CIDetectorTypeQRCode,context:nil,options:[CIDetectorAccuracy:CIDetectorAccuracyHigh]){
        let features=detector.features(in:image)
        check((features.first as? CIQRCodeFeature)?.messageString==base+"/read","QR URL round trip")
    }else{check(false,"QR input")}
    _=js(mac,"document.querySelector('#pairbox [data-close]').click()")
    until(mac,"document.querySelector('#pairbox').hidden","Close QR dialog")
    _=js(mac,"const t=document.getElementById('text');t.value='第一段。\\n\\n第二段。';t.dispatchEvent(new Event('input'));document.getElementById('push').click()")
    until(pad,"document.getElementById('script').textContent==='第一段。'","Paste and push")
    until(mac,"document.getElementById('total').textContent==='2'","Earlier draft preserved")
    until(basic,"document.querySelector('#basic .paper')?.textContent==='第一段。'","Plain reader auto sync")
    _=js(pad,"document.getElementById('forward').click()")
    until(mac,"document.getElementById('num').textContent.startsWith('2 /')","Tablet controls Mac")
    pad.reload()
    pump(0.5)
    until(pad,"document.getElementById('script')?.textContent==='第二段。'","Reload resumes paragraph")
    _=js(pad,"window.originalFetch=window.fetch;window.fetch=function(){return Promise.reject(new Error('test disconnect'))};window.dispatchEvent(new Event('offline'))")
    until(pad,"!document.querySelector('#offline').hidden","Reader shows loss of connection")
    _=js(mac,"document.getElementById('prev').click()")
    until(mac,"document.getElementById('num').textContent.startsWith('1 /')","Mac can move while reader is offline")
    until(pad,"document.getElementById('script').textContent==='第二段。'","Last readable frame survives disconnect")
    _=js(pad,"window.fetch=window.originalFetch;window.dispatchEvent(new Event('online'))")
    until(pad,"document.querySelector('#offline').hidden && document.getElementById('script').textContent==='第一段。'","Reconnect follows server")
    _=js(pad,"document.querySelector('.shelf').click()")
    until(pad,"document.querySelectorAll('.history button').length===2","Saved scripts available without editor")
    _=js(pad,"document.querySelectorAll('.history button')[1].click()")
    until(pad,"document.getElementById('script')?.textContent==='先把这一段讲好。'","Reader recalls old draft via native form")
    until(mac,"document.getElementById('num').textContent.startsWith('1 / 3')","Mac observes recall at first paragraph")
    let old=web("read",768,1024,false)
    until(old,"document.querySelector('#basic .paper')?.textContent==='先把这一段讲好。'","Read page works before any script")
    pump(4.6)
    until(old,"location.pathname==='/simple' && !!document.querySelector('#basic .go')","Script-disabled reader automatically enters simple mode")

}
test()
cleanup()
