"""Public APK-only publishing gate. No source or signing secret ever enters this repo."""
import base64, hashlib, json, os, pathlib, re, subprocess, tempfile, zipfile

REPO='jmpark0859/travelview-download'
APP='kr.travelview.walknew'
SIGNER='f34bb1161d93e3ad35874a91ff6d2e9d1e5a82c75aa18ae341fa2c0be1df1f30'
MAX=100*1024*1024
NOTES="""**🌿 TRAVEL VIEW 산책여권**

건강한 걷기, 즐거운 여행, 재미있는 일상!

👟 만보기와 운동 기록  
📍 내 주변 관광지와 산책 장소 찾기  
🎁 포인트 모으기  
📕 나만의 여행 여권  
🎮 다양한 게임  
🐶 귀여운 캐릭터 키우기

매일 반복되는 산책을 특별한 여행으로 만들어 보세요.  
오늘부터 산책여권과 함께 걸어보세요!

#산책여권 #만보기 #걷기운동 #국내여행 #앱테크 #건강관리 #산책

📱 안드로이드 무료 앱 다운로드  
 apk 파일만 다운받아 설치하세요. ^^
"""
def check(ok, msg):
    if not ok: raise RuntimeError(msg)
def call(*a, capture=True):
    return subprocess.run(a, check=True, text=True, stdout=subprocess.PIPE if capture else None).stdout
def api(path):return json.loads(call('gh','api',path))
def sha(b):return hashlib.sha256(b).hexdigest()
def digest(v):check(isinstance(v,str) and re.fullmatch('[0-9a-f]{64}',v),'invalid SHA256');return v
def parse_version(v):
    check(isinstance(v,str) and re.fullmatch(r'[3-9][0-9]?\.[0-9]{2}',v),'invalid version')
    major,minor=map(int,v.split('.'));return 100*major+minor+100
def apkname(v):return f'TravelView_Walk_NEW_V{v}.apk'
def tag(v):return f'new-v{v}'
def release(v):
    return json.loads(call('gh','release','view',tag(v),'-R',REPO,'--json','tagName,isDraft,isPrerelease,assets'))
def latest():return api(f'repos/{REPO}/releases/latest')['tag_name']
def download(v,path):
    call('curl','--fail','--location','--silent','--show-error','--retry','3','--max-time','120',f'https://github.com/{REPO}/releases/download/{tag(v)}/{apkname(v)}','-o',str(path))
def fileinfo(v,file,expected,amount=None):
    b=file.read_bytes();check(0<len(b)<=MAX and sha(b)==digest(expected),'APK SHA/size mismatch')
    if amount is not None:check(len(b)==amount,'APK byte count mismatch')
    with zipfile.ZipFile(file) as z:check(z.testzip() is None,'APK zip integrity')
    sdk=pathlib.Path(os.environ.get('ANDROID_HOME') or os.environ.get('ANDROID_SDK_ROOT','/usr/local/lib/android/sdk'))
    dirs=sorted((sdk/'build-tools').iterdir(),key=lambda p:tuple(map(int,re.findall(r'\d+',p.name))))
    bt=next((p for p in reversed(dirs) if (p/'apksigner').is_file() and (p/'aapt').is_file()),None)
    check(bt is not None,'Android build tools missing')
    sign=call(str(bt/'apksigner'),'verify','--verbose','--print-certs',str(file))
    certs={s.lower() for s in re.findall(r'^.*certificate SHA-256 digest: ([0-9A-Fa-f]{64})$',sign,re.M)}
    check(certs=={SIGNER},'APK signer mismatch')
    call(str(bt/'zipalign'),'-c','4',str(file))
    badging=call(str(bt/'aapt'),'dump','badging',str(file))
    check(f"package: name='{APP}' versionCode='{parse_version(v)}' versionName='{v}'" in badging,'APK ID/version mismatch')
    print(f'PASS {v}: SHA256, zip integrity, certificate, Android ID/version and alignment',flush=True)
def exact_asset(v, expected, path, draft=None):
    rel=release(v)
    check(not rel['isPrerelease'] and len(rel['assets'])==1 and rel['assets'][0]['name']==apkname(v),'release assets mismatch')
    if draft is not None:check(rel['isDraft']==draft,'release state mismatch')
    saved=path/apkname(v);path.mkdir(exist_ok=True)
    call('gh','release','download',tag(v),'-R',REPO,'--pattern',apkname(v),'-D',str(path))
    check(sha(saved.read_bytes())==expected,'uploaded asset bytes mismatch')
def restore(base, patch, dest, want, size):
    old=base.read_bytes()
    with zipfile.ZipFile(patch) as z:
        check(len(z.infolist())==2 and set(z.namelist())=={'manifest.json','literal.bin'},'invalid delta')
        check(all(x.file_size<=MAX for x in z.infolist()),'delta too large')
        m=json.loads(z.read('manifest.json'));lit=z.read('literal.bin')
    check(m['format']==1 and sha(old)==m['baseSha256'] and m['targetSha256']==want and len(lit)==m['literalBytes'] and 0<size<=MAX and m['targetBytes']==size,'delta manifest mismatch')
    out=bytearray()
    for k,i,n in m['ops']:
        check(k in ('base','literal') and type(i)==int and type(n)==int,'invalid delta op')
        a=old if k=='base' else lit
        check(0<=i<=i+n<=len(a) and len(out)+n<=size,'invalid delta span')
        out.extend(a[i:i+n])
    check(len(out)==size and sha(out)==want,'delta target mismatch')
    dest.write_bytes(out)
def main():
    check(os.environ.get('GITHUB_REPOSITORY')==REPO and not api(f'repos/{REPO}')['private'],'wrong/paid repository')
    commit=os.environ['GITHUB_SHA'];check(bool(re.fullmatch('[a-f0-9]{40}',commit)),'invalid commit')
    m=json.loads(base64.b64decode(api(f'repos/{REPO}/contents/automation/candidate.json?ref={commit}')['content']))
    check(m['schema']==1 and m['mode'] in ('audit','publish'),'unknown manifest format')
    b=m['base'];v=b['version'];code=parse_version(v);bh=digest(b['sha256'])
    current=latest()
    if m['mode']=='audit':
        check(current==tag(v),'audit baseline is stale')
    else:
        t=m['target'];nv=t['version'];nc=parse_version(nv);nh=digest(t['sha256'])
        check(nc==code+1 and nh!=bh,'not next distinct version')
        check(type(t['bytes'])==int and 0<t['bytes']<=MAX,'invalid size')
        check(current in (tag(v),tag(nv)),'newer/unknown public version; stop')
        check(m['gate']=='passed-core-automated-regression','candidate verification not certified')
        digest(t['sourceSha256']);digest(t['qaSha256']);digest(t['deltaSha256'])
        check(isinstance(t['blobs'],list) and 0<len(t['blobs'])<=128 and all(re.fullmatch('[a-f0-9]{40}',x) for x in t['blobs']),'invalid delta blobs')
        raw=call('gh','api','--paginate','--slurp',f'repos/{REPO}/releases?per_page=100')
        for page in json.loads(raw):
            for rel in page:
                if rel['draft'] or rel['prerelease']:continue
                match=re.fullmatch(r'(?:new-v|v)?(\d+)\.(\d{1,2})',rel['tag_name'])
                check(match is not None,'unrecognized existing release tag')
                n=int(match[1])*100+int(match[2])+100
                check(n<nc or (n==nc and rel['tag_name']==tag(nv)),'downgrade or duplicate numeric release')
    with tempfile.TemporaryDirectory() as td:
        w=pathlib.Path(td);base=w/'base.apk';download(v,base);fileinfo(v,base,bh,b.get('bytes'))
        if m['mode']=='audit':
            exact_asset(v,bh,w/'audit',False)
            print('PASS: read-only public release audit; no release edited')
            return
        if current==tag(nv):
            dest=w/apkname(nv);download(nv,dest);fileinfo(nv,dest,nh,t['bytes'])
            exact_asset(nv,nh,w/'existing',False)
            print('PASS: already published verified; no release edited');return
        patch=w/'delta.zip'
        with patch.open('wb') as f:
            for blob in t['blobs']:
                data=api(f'repos/{REPO}/git/blobs/{blob}')
                z=base64.b64decode(data['content']);check(len(z)==data['size'] and f.tell()+len(z)<=MAX,'delta blob size')
                check(hashlib.sha1(b'blob '+str(len(z)).encode()+b'\0'+z).hexdigest()==blob,'delta Git blob mismatch')
                f.write(z)
        check(sha(patch.read_bytes())==t['deltaSha256'],'delta SHA mismatch')
        dest=w/apkname(nv);restore(base,patch,dest,nh,t['bytes']);fileinfo(nv,dest,nh,t['bytes'])
        notes=w/'notes.md';notes.write_text(NOTES)
        check(latest()==tag(v),'baseline moved; refuse')
        found=subprocess.run(['gh','release','view',tag(nv),'-R',REPO,'--json','isDraft'],capture_output=True,text=True)
        if found.returncode:
            check('release not found' in found.stderr.lower(),'release lookup failed; refuse creation')
            call('gh','release','create',tag(nv),'-R',REPO,'--draft','--target',commit,'--title',f'TRAVEL VIEW 산책여권 NEW V{nv}','--notes-file',str(notes),capture=False)
        rel=release(nv);check(rel['isDraft'] and not rel['isPrerelease'],'unexpected existing target state')
        if not rel['assets']:call('gh','release','upload',tag(nv),str(dest),'-R',REPO,capture=False)
        exact_asset(nv,nh,w/'staged',True)
        check(latest()==tag(v),'baseline moved before publish')
        call('gh','release','edit',tag(nv),'-R',REPO,'--draft=false','--latest','--notes-file',str(notes),capture=False)
        try:
            pub=w/'public.apk';download(nv,pub);fileinfo(nv,pub,nh,t['bytes'])
            check(latest()==tag(nv),'latest pointer mismatch')
        except Exception:
            try:call('gh','release','edit',tag(nv),'-R',REPO,'--draft=true','--latest=false',capture=False)
            except subprocess.CalledProcessError:call('gh','release','delete',tag(nv),'-R',REPO,'--yes',capture=False)
            call('gh','release','edit',tag(v),'-R',REPO,'--latest',capture=False)
            raise
        print(f'PASS: published and anonymously verified {tag(nv)} SHA256={nh}',flush=True)
if __name__=='__main__':main()
