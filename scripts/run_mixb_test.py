# 起動 → 短い質問・画像・200 字の説明で応答と速さを見る → 止める。下の 4 つの場所を自分の PC に合わせて直す
import subprocess, time, json, urllib.request, os, base64, struct, zlib, datetime
BIN=r'D:\build\llama.cpp-inkling-fast\build\bin'          # inkling-fast の llama-server.exe のあるフォルダ
CUDA_BIN=r'D:\build\cuda\12.9\bin'                         # CUDA の DLL のあるフォルダ（BIN に DLL を置いたなら空でよい）
W=r'D:\models\inkling-mixB'                                # mixB と src\mmproj のあるフォルダ
LOG=os.path.join(W,'run_mixb_test.server.log')
env=dict(os.environ); env['PATH']=CUDA_BIN+';'+BIN+';'+env['PATH']
args=[BIN+r'\llama-server.exe','-m',W+r'\Inkling-2-Mini-Unbound-mixB.gguf','--mmproj',W+r'\src\mmproj-Inkling-2-Mini-BF16.gguf','--no-mmproj-offload','-ngl','99','-fa','on','--jinja','-c','65536','-b','512','-ub','512','-ctk','q8_0','-ctv','q8_0','-t','8','-np','1','-ot',r'blk\.(22|23)\.ffn_.*_exps=CPU','--host','127.0.0.1','--port','8340']
log=open(LOG,'w',encoding='utf-8')
def now(): return datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
def vram(): return subprocess.run(['nvidia-smi','--query-gpu=memory.used','--format=csv,noheader,nounits'],capture_output=True,text=True).stdout.strip()
print(now(),'start  VRAM(before)=',vram(),'MiB')
t0=time.time(); p=subprocess.Popen(args,stdout=log,stderr=subprocess.STDOUT,env=env)
try:
    while True:
        try:
            if json.load(urllib.request.urlopen('http://127.0.0.1:8340/health',timeout=2)).get('status')=='ok': break
        except Exception: pass
        if p.poll() is not None: raise SystemExit('server exited '+str(p.returncode))
        if time.time()-t0>300: raise SystemExit('timeout')
        time.sleep(1)
    print(now(),f'ready {time.time()-t0:.1f}s  VRAM=',vram(),'MiB')
    def chat(content, max_tokens=1024):
        body={'messages':[{'role':'user','content':content}],'max_tokens':max_tokens,'temperature':0}
        r=urllib.request.Request('http://127.0.0.1:8340/v1/chat/completions',data=json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        t=time.time(); j=json.load(urllib.request.urlopen(r,timeout=600)); return j,time.time()-t
    j,dt=chat('12×12は？数字だけ答えて。')
    m=j['choices'][0]['message']; tm=j.get('timings',{})
    print(now(),'Q1 answer=',repr(m.get('content'))[:80],'| reasoning chars=',len(m.get('reasoning_content') or ''),f'| {dt:.1f}s gen={tm.get("predicted_per_second",0):.1f}tok/s prompt={tm.get("prompt_per_second",0):.1f}tok/s n={tm.get("predicted_n")}')
    # 64x64 PNG: blue background, red circle
    W=64; rows=b''
    for y in range(W):
        row=b'\x00'
        for x in range(W):
            row+= b'\xff\x00\x00' if (x-32)**2+(y-32)**2<18**2 else b'\x00\x00\xff'
        rows+=row
    def chunk(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d)&0xffffffff)
    png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',W,W,8,2,0,0,0))+chunk(b'IDAT',zlib.compress(rows))+chunk(b'IEND',b'')
    img='data:image/png;base64,'+base64.b64encode(png).decode()
    j,dt=chat([{'type':'text','text':'この画像に何が写っていますか？色と形を一文で。'},{'type':'image_url','image_url':{'url':img}}])
    m=j['choices'][0]['message']; tm=j.get('timings',{})
    print(now(),'Q2 answer=',repr(m.get('content'))[:120],f'| {dt:.1f}s gen={tm.get("predicted_per_second",0):.1f}tok/s')
    j,dt=chat('日本の四季について、それぞれの特徴を200字程度で説明してください。',max_tokens=1500)
    tm=j.get('timings',{}); print(now(),f'Q3 {dt:.1f}s gen={tm.get("predicted_per_second",0):.1f}tok/s n={tm.get("predicted_n")} prompt={tm.get("prompt_per_second",0):.1f}tok/s  VRAM=',vram(),'MiB')
finally:
    p.terminate()
    try: p.wait(15)
    except Exception: p.kill()
    time.sleep(2); print(now(),'stopped  VRAM(after)=',vram(),'MiB')
