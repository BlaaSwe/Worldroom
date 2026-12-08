import json, threading, functools, re
from pathlib import Path
from urllib.parse import urlsplit, unquote
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
public = root / "public"
(public / "index.html").write_text(
    '<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="/probe.css"><style>#sheet{height:680px}body{margin:0}</style><div id="sheet"></div><script src="/offline.js"></script><script type="module" src="/probe.js"></script>',
    encoding="utf-8",
)
(public / "offline.js").write_text(
    'window.EXCALIDRAW_ASSET_PATH="/local/";window.cspIssues=[];document.addEventListener("securitypolicyviolation",e=>cspIssues.push({directive:e.violatedDirective,blocked:e.blockedURI.replace(/https?:\\/\\/[^/]+/,"host")}));',
    encoding="utf-8",
)


class Handler(SimpleHTTPRequestHandler):
    def translate_path(self, path):
        if path.startswith("/local/"):
            package = (root / "node_modules/@excalidraw/excalidraw/dist/prod").resolve()
            target = (package / unquote(urlsplit(path).path[7:])).resolve()
            return str(
                target if target.is_relative_to(package) else public / "unavailable"
            )
        return super().translate_path(path)

    def end_headers(self):
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
        )
        super().end_headers()

    def log_message(self, *a):
        pass


server = ThreadingHTTPServer(
    ("127.0.0.1", 0), functools.partial(Handler, directory=str(public))
)
threading.Thread(target=server.serve_forever, daemon=True).start()
try:
    with sync_playwright() as pw:
        br = pw.chromium.launch()
        page = br.new_page(viewport={"width": 1000, "height": 700})
        page.set_default_timeout(12000)
        errors = []
        blocked = []
        bad = []
        page.on(
            "pageerror", lambda e: errors.append(getattr(e, "stack", None) or str(e))
        )

        page.on(
            "response",
            lambda r: (
                bad.append([r.url.split("/")[-1], r.status])
                if r.status >= 400
                else None
            ),
        )
        url = f"http://127.0.0.1:{server.server_port}"

        def route(r):
            if r.request.url.startswith((url, "data:", "blob:")):
                r.continue_()
            else:
                blocked.append(r.request.url.split("/")[2])
                r.abort()

        page.route("**/*", route)
        page.goto(url + "/index.html")

        def until(test):
            for _ in range(90):
                if page.evaluate(test):
                    return
                page.wait_for_timeout(100)
            raise AssertionError(
                (test, errors, page.locator("body").inner_text()[:100])
            )

        until("Boolean(window.api && document.querySelectorAll('canvas').length > 0)")
        # Exercise real shape construction through the editor, keyboard undo, redo.
        page.locator('[data-testid="toolbar-rectangle"]').locator("..").click()
        page.mouse.move(350, 230)
        page.mouse.down()
        page.mouse.move(482, 300, steps=6)
        page.mouse.up()
        until("api.getSceneElements().length===1")
        first = page.evaluate("api.getSceneElements()[0].id")
        page.keyboard.press("Control+z")
        until("api.getSceneElements().length===0")
        page.keyboard.press("Control+Shift+z")
        until("api.getSceneElements().length===1")
        identity_after_redo = page.evaluate("api.getSceneElements()[0].id") == first
        res = page.evaluate(
            """async()=>{const {convert,serializeAsJSON,loadFromBlob,exportToSvg}=editorTest;
   const before=api.getSceneElements();const c=convert([{type:'text',x:10,y:15,text:'Local font, original wording.'},{type:'rectangle',x:60,y:70,width:30,height:30}],{regenerateIds:false});
   c[1].customData={worldRef:'quay'};api.updateScene({elements:c,captureUpdate:capture.IMMEDIATELY});
   const src=serializeAsJSON(api.getSceneElements(),api.getAppState(),api.getFiles(),'local');const loaded=await loadFromBlob(new Blob([src],{type:'application/json'}),null,null);let svgStatus;
   try{const svg=await exportToSvg({elements:c,appState:{...api.getAppState(),exportEmbedScene:false},files:api.getFiles()});svgStatus={ok:true,length:svg.outerHTML.length};}catch(e){svgStatus={ok:false,error:String(e)}}
   const file="d1857a4abc9b506d4ee633a70020b56b898500d9",png="data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9ZlWQAAAAASUVORK5CYII=";
   api.addFiles([{id:file,mimeType:'image/png',dataURL:png,created:1,lastRetrieved:1}]);const im=convert([{type:'image',id:'local-image',x:4,y:4,width:30,height:30,fileId:file}],{regenerateIds:false});
   const data=serializeAsJSON([...c,...im],api.getAppState(),api.getFiles(),'local'), round=await loadFromBlob(new Blob([data],{type:'application/json'}),null,null);
   return {fileSurvived:round.files?.[file]?.dataURL===png,customBindingSurvived:loaded.elements.some(e=>e.customData?.worldRef==='quay'),svgStatus,externalLink:loaded.elements.some(e=>e.type==='embeddable')};}"""
        )
        # Pasting a plain pointer is data. Observe behavior of document paste handler.
        paste = page.evaluate(
            """async()=>{const box=document.querySelector('.excalidraw');const ev=new DataTransfer();ev.setData('text/plain','Pasted provenance note');box.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:ev}));await new Promise(r=>setTimeout(r,300));return api.getSceneElements().some(e=>e.text==='Pasted provenance note');}"""
        )
        # Import a private layer and an external embeddable. Upstream serialization preserves private payload;
        # publication must go through the application's audience projection.
        protected = page.evaluate(
            """async()=>{const {convert,serializeAsJSON,loadFromBlob}=editorTest;const elems=convert([{type:'rectangle',x:10,y:15,width:40,height:30}]);elems[0].customData={layer:'author only',source:'hidden-courier-provenance'};const payload=serializeAsJSON(elems,api.getAppState(),api.getFiles(),'local');const injected={type:'excalidraw',version:2,elements:[{...elems[0],type:'embeddable',link:'https://remote.invalid/note'}],appState:{},files:{}};const accepted=await loadFromBlob(new Blob([JSON.stringify(injected)],{type:'application/json'}),null,null);api.updateScene({elements:accepted.elements});await new Promise(r=>setTimeout(r,200));return {privateMetadataInGenericExport:payload.includes('hidden-courier-provenance'),embeddableRoundTripped:accepted.elements[0].type==='embeddable',liveFrames:document.querySelectorAll('iframe').length,loadedFontFamilies:Array.from(document.fonts).filter(f=>f.status==='loaded').map(f=>f.family).filter((v,i,a)=>a.indexOf(v)===i),blockedExamples:cspIssues.slice(0,3)}}"""
        )
        report = {
            "disclosure": protected,
            "browser": br.version,
            "package": "@excalidraw/excalidraw@0.18.1",
            "react": "18.3.1",
            "localOnly": True,
            "strokeUndoRedoID": identity_after_redo,
            "importAndExport": res,
            "pasteText": paste,
            "externalRequests": blocked,
            "errors": [re.sub(r"http://127\.0\.0\.1:\d+", "local", e) for e in errors],
            "httpErrors": bad,
            "csp": page.evaluate(
                "cspIssues.reduce((m,x)=>(m[x.directive]=(m[x.directive]||0)+1,m),{})"
            ),
            "bundleBytes": sum(
                f.stat().st_size for f in public.glob("*") if f.is_file()
            ),
            "packagedFontBytes": sum(
                f.stat().st_size
                for f in (
                    root / "node_modules/@excalidraw/excalidraw/dist/prod/fonts"
                ).rglob("*")
                if f.is_file()
            ),
        }
        (root / "receipt.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report))
        br.close()
finally:
    server.shutdown()
