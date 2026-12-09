"""Signed public-GitHub memory delivery. No game writes, credentials or forced shutdown."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
from .signing import verify
from gui.memory_runtime import validate_package

REPOSITORY = 'DokGae/mygame_memory'
RAW = 'https://raw.githubusercontent.com/'+REPOSITORY+'/main/'
MAX_ARCHIVE = 128*1024*1024
MAX_EXPANDED = 256*1024*1024


def version(value):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]+(?:\.[0-9]+){2,3}', value):
        raise ValueError('메모리 버전 형식 오류')
    return tuple(int(part) for part in value.split('.'))


def atomic_json(path, value):
    temporary = path.with_name(path.name+'.tmp')
    with temporary.open('w', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.flush();os.fsync(stream.fileno())
    os.replace(temporary, path)


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, newurl):
        from urllib.parse import urlparse
        parsed = urlparse(newurl)
        if parsed.scheme != 'https' or parsed.hostname not in ('github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com', 'raw.githubusercontent.com'):
            raise ValueError('허용되지 않은 다운로드 이동')
        return super().redirect_request(request, fp, code, msg, headers, newurl)


def emit(events, stage, percent=None, **data):
    if events is not None:
        events(dict(stage=stage, percent=percent, **data))


def download(url, destination=None, limit=2*1024*1024, expected=None, cancel=None, progress=lambda message: None, events=None):
    request = urllib.request.Request(url, headers={'User-Agent': 'MyGame-Memory-Updater', 'Cache-Control': 'no-cache'})
    checksum = hashlib.sha256();data=bytearray();total=0;started=time.monotonic()
    if destination:emit(events,"download",0,received=0,total=limit,speed=0,eta=None)
    opener=urllib.request.build_opener(Redirect())
    with opener.open(request, timeout=30) as response:
        stream = Path(destination).open('wb') if destination else None
        try:
            while block := response.read(256*1024):
                if cancel and cancel.is_set(): raise InterruptedError('취소했습니다.')
                total += len(block)
                if total>limit: raise ValueError('다운로드 크기 제한 초과')
                checksum.update(block)
                if stream: stream.write(block)
                else: data.extend(block)
                if destination:
                    progress(f'다운로드 {total//1024:,} KB / {limit//1024:,} KB')
                    elapsed=max(time.monotonic()-started,0.001);speed=total/elapsed
                    emit(events,'download',min(99,total*100/limit),received=total,total=limit,speed=speed,eta=max(0,(limit-total)/speed))
        finally:
            if stream: stream.close()
    if expected and (total != limit or checksum.hexdigest() != expected):
        raise ValueError('다운로드 크기 또는 SHA-256 불일치')
    if destination:emit(events,'download',100,received=total,total=limit,speed=total/max(time.monotonic()-started,.001),eta=0)
    return bytes(data) if destination is None else Path(destination)


def descriptor(raw, signature, trust):
    verify(raw, signature, trust)
    value=json.loads(raw)
    version(value.get('version'))
    if value.get('schema')!=1 or value.get('repository')!=REPOSITORY or value.get('api')!=1:
        raise ValueError('지원하지 않는 메모리 배포')
    if any(value.get('features',{}).get(name)!=1 for name in ('monitor','navigation','cube_tpm')):
        raise ValueError('메모리 기능 API 불일치')
    archive=value['archive']
    expected='https://github.com/'+REPOSITORY+'/releases/download/memory-v'+value['version']+'/memory.zip'
    if archive['url']!=expected or not isinstance(archive['size'],int) or not 0<archive['size']<=MAX_ARCHIVE:
        raise ValueError('메모리 배포 파일 정보 오류')
    for digest in (archive['sha256'],value['manifest_sha256']):
        if not isinstance(digest,str) or not re.fullmatch('[0-9a-f]{64}',digest):raise ValueError('배포 해시 오류')
    return value


def latest(trust):
    query='?t='+str(time.time_ns())
    raw=download(RAW+'latest.json'+query)
    signature=download(RAW+'latest.json.sig'+query,limit=16384)
    return descriptor(raw,signature,trust)


def release_date(release):
    """Display metadata only; payload authenticity is checked by descriptor()."""
    try:
        url='https://api.github.com/repos/'+REPOSITORY+'/releases/tags/memory-v'+release['version']
        metadata=json.loads(download(url))
        if metadata.get('tag_name')=='memory-v'+release['version'] and not metadata.get('draft') and metadata.get('published_at'):
            return {'timestamp':metadata['published_at'],'source':'github_release'}
    except (OSError,ValueError,KeyError):pass
    prepared=release.get('prepared_at') or release.get('released_at')
    return {'timestamp':prepared,'source':'signed_package'} if prepared else {'timestamp':None,'source':'unknown'}


def installed(directory):
    path=Path(directory)/'memory/manifest.json'
    try:
        data=json.loads(path.read_text(encoding='utf-8'))
        value=data.get('version') if isinstance(data,dict) else None
        if value is None:return None
        version(value)
        return value
    except (OSError,ValueError,TypeError):return None


def unpack(archive, staging, release, events=None):
    staging=Path(staging)
    seen=set();total=0;expanded=0
    emit(events,"verify",0,detail="압축 파일과 메모리 모듈을 검사합니다.")
    with zipfile.ZipFile(archive) as bundle:
        if len(bundle.infolist())>2000:raise ValueError('압축 파일 항목 제한 초과')
        expanded_total=sum(member.file_size for member in bundle.infolist())
        for member in bundle.infolist():
            name=member.filename;path=PurePosixPath(name)
            if ('\\' in name or ':' in name or path.is_absolute() or '..' in path.parts or
                not path.parts or path.parts[0]!='memory' or (member.external_attr>>16)&0o170000==0o120000):
                raise ValueError('허용되지 않은 압축 경로')
            normalized=name.casefold().rstrip('/')
            if normalized in seen:raise ValueError('중복 압축 경로')
            seen.add(normalized);total+=member.file_size
            if total>MAX_EXPANDED:raise ValueError('압축 해제 크기 제한 초과')
            target=staging.joinpath(*path.parts)
            if not target.resolve().is_relative_to(staging.resolve()):raise ValueError('압축 경로 이탈')
            if member.is_dir():target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True)
            with bundle.open(member) as source,target.open('xb') as out:
                while block:=source.read(256*1024):
                    out.write(block);expanded+=len(block)
                    emit(events,'verify',min(99,expanded*100/max(expanded_total,1)),detail='압축 해제 및 파일 무결성 검사')
    folder=staging/'memory'
    validate_release_folder(folder,release)
    emit(events,"verify",100,detail="파일 무결성과 프로그램 호환성 검사를 통과했습니다.")
    return folder


def validate_release_folder(folder,release):
    validate_package(folder,allow_updating=True)
    manifest_path=Path(folder)/'manifest.json'
    if hashlib.sha256(manifest_path.read_bytes()).hexdigest()!=release['manifest_sha256']:
        raise ValueError('패키지 매니페스트 불일치')
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest.get('version')!=release['version'] or manifest.get('features')!=release['features']:
        raise ValueError('패키지 버전/기능 불일치')
    declared=set(manifest['files'])|{'manifest.json','README.txt'}
    actual={p.relative_to(folder).as_posix() for p in Path(folder).rglob('*') if p.is_file()}
    if actual-declared:raise ValueError('등록되지 않은 패키지 파일')


def active_processes(folder):
    if os.name!='nt' or not Path(folder).exists():return []
    # Restart Manager identifies actual processes holding the native modules.
    library=ctypes.WinDLL('rstrtmgr',use_last_error=True)
    class Unique(ctypes.Structure):
        _fields_=[('pid',W.DWORD),('started',W.FILETIME)]
    class Info(ctypes.Structure):
        _fields_=[('process',Unique),('name',W.WCHAR*256),('service',W.WCHAR*64),('kind',ctypes.c_int),('status',W.ULONG),('session',W.DWORD),('restartable',W.BOOL)]
    library.RmStartSession.argtypes=[ctypes.POINTER(W.DWORD),W.DWORD,W.LPWSTR]
    library.RmRegisterResources.argtypes=[W.DWORD,W.UINT,ctypes.POINTER(W.LPCWSTR),W.UINT,ctypes.c_void_p,W.UINT,ctypes.c_void_p]
    library.RmGetList.argtypes=[W.DWORD,ctypes.POINTER(W.UINT),ctypes.POINTER(W.UINT),ctypes.POINTER(Info),ctypes.POINTER(W.DWORD)]
    library.RmEndSession.argtypes=[W.DWORD]
    handle=W.DWORD();key=ctypes.create_unicode_buffer(33)
    if library.RmStartSession(ctypes.byref(handle),0,key):raise OSError('실행 중인 프로그램 확인 실패')
    try:
        files=[str(p.resolve()) for p in Path(folder).glob('*.pyd')]
        if not files:return []
        array=(W.LPCWSTR*len(files))(*files)
        if library.RmRegisterResources(handle,len(files),array,0,None,0,None):raise OSError('메모리 사용 확인 실패')
        for _ in range(4):
            needed=W.UINT();count=W.UINT();reason=W.DWORD()
            code=library.RmGetList(handle,ctypes.byref(needed),ctypes.byref(count),None,ctypes.byref(reason))
            if code==0:return []
            if code!=234:raise OSError('메모리 사용 프로세스 확인 실패')
            rows=(Info*needed.value)();count.value=needed.value
            code=library.RmGetList(handle,ctypes.byref(needed),ctypes.byref(count),rows,ctypes.byref(reason))
            if code==0:return [{'pid':rows[i].process.pid,'name':rows[i].name} for i in range(count.value)]
            if code!=234:raise OSError('메모리 사용 프로세스 확인 실패')
        raise OSError('프로그램 상태가 변경 중입니다. 다시 시도하세요.')
    finally:library.RmEndSession(handle)


@contextmanager
def lock(directory):
    import msvcrt
    file=Path(directory)/'.memory-update.lock'
    try:stream_handle=file.open('r+b' if file.exists() else 'w+b')
    except OSError:raise RuntimeError('이 폴더의 메모리 업데이트가 이미 실행 중이거나 쓰기 권한이 없습니다.') from None
    with stream_handle as stream:
        if os.fstat(stream.fileno()).st_size==0:stream.write(b'0');stream.flush()
        stream.seek(0)
        try:msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:raise RuntimeError('이 폴더의 메모리 업데이트가 이미 실행 중입니다.') from None
        try:yield
        finally:stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)


def safe_child(directory,name,prefix):
    if not isinstance(name,str) or not name.startswith(prefix) or Path(name).name!=name or '/' in name or '\\' in name or ':' in name:
        raise ValueError('업데이트 복구 경로 오류')
    path=directory/name
    if path.resolve().parent!=directory.resolve():raise ValueError('업데이트 경로 이탈')
    return path


def recover(directory):
    directory=Path(directory).resolve();journal=directory/'.memory-update.json'
    if not journal.exists():return
    data=json.loads(journal.read_text(encoding='utf-8'))
    backup=safe_child(directory,data['backup'],'.memory-backup-')
    live=directory/'memory'
    if live.exists():
        try:
            validate_package(live,allow_updating=True)
            if hashlib.sha256((live/'manifest.json').read_bytes()).hexdigest()==data['manifest_sha256']:
                journal.unlink();return
        except Exception:pass
        # A prepared journal can precede the first rename: retain the original.
        if not backup.exists() and data.get('had_original',True):journal.unlink();return
        if active_processes(live):raise RuntimeError('복구를 위해 프로그램을 먼저 종료하세요.')
        live.rename(directory/('.memory-failed-'+uuid.uuid4().hex))
    if backup.exists():backup.rename(live)
    journal.unlink()


def install(directory,prepared,release,progress=lambda message:None,events=None):
    directory=Path(directory).resolve();prepared=Path(prepared).resolve();live=directory/'memory'
    if not prepared.is_relative_to(directory) or prepared==live:raise ValueError('임시 패키지 경로 오류')
    if live.is_symlink() or (os.name=='nt' and live.exists() and ctypes.windll.kernel32.GetFileAttributesW(str(live))&0x400):
        raise ValueError('memory 연결 폴더는 자동 교체할 수 없습니다.')
    validate_release_folder(prepared,release)
    if active_processes(live):raise RuntimeError('프로그램이 메모리를 사용 중입니다. 종료한 뒤 다시 시도하세요.')
    backup=directory/('.memory-backup-'+uuid.uuid4().hex)
    journal=directory/'.memory-update.json'
    atomic_json(journal,{'backup':backup.name,'manifest_sha256':release['manifest_sha256'],'had_original':live.exists()})
    progress('메모리 교체 중 · 이전 버전 보관')
    emit(events,'apply',0,detail='이전 버전을 보관합니다.')
    try:
        if live.exists():live.rename(backup)
        emit(events,'apply',33,detail='새 메모리 폴더를 적용합니다.')
        prepared.rename(live)
        emit(events,'apply',66,detail='적용된 파일을 마지막으로 확인합니다.')
        validate_release_folder(live,release)
        journal.unlink()
        emit(events,'apply',100,detail='메모리 교체와 최종 검증을 완료했습니다.')
    except Exception:
        recover(directory)
        raise
    return backup if backup.exists() else None


def update(directory,trust,progress=lambda message:None,cancel=None,release=None,archive=None,events=None):
    directory=Path(directory).resolve();cancel=cancel or threading.Event()
    if not directory.is_dir() or directory.parent==directory:raise ValueError('프로그램 폴더를 지정하세요.')
    with lock(directory):
        recover(directory)
        progress('최신 메모리 확인 중')
        emit(events,'check',None,detail='최신 배포와 설치된 파일을 확인합니다.')
        release=release or latest(trust)
        emit(events,'check',100,release=release,detail='서명된 배포 정보를 확인했습니다.')
        current=installed(directory)
        if current and version(current)>version(release['version']):
            emit(events,'done',100,status='newer_local')
            return {'status':'newer_local','version':current}
        if current==release['version']:
            try:
                validate_package(directory/'memory')
                if hashlib.sha256((directory/'memory/manifest.json').read_bytes()).hexdigest()==release['manifest_sha256']:
                    emit(events,'done',100,status='up_to_date')
                    return {'status':'up_to_date','version':current}
            except Exception:pass # Redownload a damaged same-version package.
        staging=Path(tempfile.mkdtemp(prefix='.memory-download-',dir=directory))
        # Only this freshly created, contained staging directory is removed.
        try:
            target=staging/'memory.zip'
            if archive:
                shutil.copy2(archive,target)
                if target.stat().st_size!=release['archive']['size'] or hashlib.sha256(target.read_bytes()).hexdigest()!=release['archive']['sha256']:
                    raise ValueError('오프라인 패키지 해시 불일치')
            else:download(release['archive']['url'],target,release['archive']['size'],release['archive']['sha256'],cancel,progress,events)
            prepared=unpack(target,staging,release,events)
            while users:=active_processes(directory/'memory'):
                if cancel.is_set():raise InterruptedError('취소했습니다.')
                emit(events,'waiting',None,detail='프로그램을 종료하면 자동으로 계속합니다.',users=users)
                progress('프로그램 종료를 기다립니다: '+', '.join(f"{row['name']} (PID {row['pid']})" for row in users))
                cancel.wait(1)
            if cancel.is_set():raise InterruptedError('취소했습니다.')
            backup=install(directory,prepared,release,progress,events)
            emit(events,"done",100,status="updated")
            return {'status':'updated','version':release['version'],'backup':str(backup) if backup else None}
        finally:
            if staging.resolve().parent==directory and staging.name.startswith('.memory-download-'):
                shutil.rmtree(staging)
