"""Build and publish signed, immutable memory releases. No personal settings are copied."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from gui.github_releases import ReleaseService,ReleaseConnection
from gui.memory_runtime import validate_package
from memory.updater.core import REPOSITORY,version
from memory.updater.signing import sign,verify


def git(directory,*args,check=True):
    env=dict(os.environ,GIT_TERMINAL_PROMPT='0')
    return subprocess.run(['git',*args],cwd=directory,env=env,check=check,capture_output=True,text=True,encoding='utf-8')


def verify_current_source(folder):
    """Do not publish an older downloaded package under a new version."""
    folder=Path(folder)
    for name in ('build_layouts.json','source_inventory.json'):
        if (folder/name).read_bytes()!=(ROOT/'memory'/name).read_bytes():
            raise ValueError('배포 memory가 현재 원본과 다릅니다. 원본에서 메모리 빌드를 다시 실행하세요: '+name)
    inventory=json.loads((ROOT/'memory/source_inventory.json').read_text(encoding='utf-8'))
    for item in inventory['sources']:
        source=ROOT/item['path']
        if hashlib.sha256(source.read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('빌드 이후 원본 소스가 변경되었습니다. 다시 빌드하세요: '+item['path'])
    for source in (ROOT/'memory/source/python/ion_navigation').glob('*.py'):
        if source.read_bytes()!=(folder/'python/ion_navigation'/source.name).read_bytes():
            raise ValueError('배포 경유지 소스가 현재 원본과 다릅니다: '+source.name)


def prepare(number,repository):
    version(number);validate_package(ROOT/'dist/memory')
    verify_current_source(ROOT/'dist/memory')
    stage=ROOT/'build/memory-releases'/number
    stage.mkdir(parents=True,exist_ok=False)
    folder=stage/'memory';folder.mkdir()
    manifest=json.loads((ROOT/'dist/memory/manifest.json').read_text(encoding='utf-8'))
    manifest['version']=number
    for name in [*manifest['files'],'README.txt']:
        destination=folder/name;destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(ROOT/'dist/memory'/name,destination)
    (folder/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    validate_package(folder)
    archive=stage/'memory.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=6) as bundle:
        for file in sorted(folder.rglob('*')):
            if file.is_file():bundle.write(file,'memory/'+file.relative_to(folder).as_posix())
    release={'schema':1,'repository':REPOSITORY,'prepared_at':datetime.now(timezone.utc).isoformat(),'version':number,'api':1,'features':manifest['features'],
             'manifest_sha256':hashlib.sha256((folder/'manifest.json').read_bytes()).hexdigest(),
             'archive':{'url':'https://github.com/'+REPOSITORY+'/releases/download/memory-v'+number+'/memory.zip',
                        'size':archive.stat().st_size,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}}
    raw=(json.dumps(release,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    trust=json.loads((ROOT/'memory/updater/trust.json').read_text(encoding='utf-8'))
    signature=sign(raw,trust);verify(raw,signature,trust)
    (stage/'latest.json').write_bytes(raw);(stage/'latest.json.sig').write_bytes(signature+b'\n')
    repository.mkdir(parents=True,exist_ok=True)
    if not (repository/'.git').exists():
        git(repository,'init','-b','main')
        git(repository,'remote','add','origin','https://github.com/'+REPOSITORY+'.git')
    remote=git(repository,'remote','get-url','origin').stdout.strip()
    if remote!='https://github.com/'+REPOSITORY+'.git':raise ValueError('배포 저장소 origin 불일치')
    if (repository/'memory').exists():
        old=repository/'memory'
        if old.is_symlink() or old.resolve().parent!=repository.resolve():raise ValueError('배포 폴더 경로 오류')
        old.rename(stage/'previous-repository-memory')
    shutil.copytree(folder,repository/'memory')
    for name in ['latest.json','latest.json.sig']:shutil.copy2(stage/name,repository/name)
    (repository/'README.md').write_text('# mygame_memory\n\n모니터·경유지·TPM 큐브의 공용 메모리 배포 저장소입니다.\n\n실행파일 옆 MemoryUpdater.exe 또는 프로그램의 메모리 업데이트 버튼을 사용하세요. Git/Python/Rust 설치는 필요 없습니다.\n\n이 저장소의 memory는 빌드 결과입니다. 개발 원본은 rust_monitor/memory이며 여기서 직접 코드를 수정하지 않습니다. 서명된 latest.json이 검증된 Release의 memory.zip을 가리킵니다. 배포 서명 비밀키·게임 설정·라이선스·인증정보는 포함하지 않습니다.\n\n실제 게임 동작 검증 범위: 공용화/업데이터 검증과 별개입니다. 게임 파일 해시 일치만으로 차단하지 않으며 코드 서명·vtable·객체·소유자·재읽기를 검사합니다. d4ce3f 경유지 좌표·카메라·탑승 현재값과 구조를 확인했으며, 실제 자동 이동·카메라 복원·탑승/하차 전환은 미검증입니다. 상대 보호막 신규 판독은 포함하지 않습니다.\n',encoding='utf-8')
    return stage,release


def publish(stage,release,repository):
    service=ReleaseService(ReleaseConnection(REPOSITORY))
    tag='memory-v'+release['version']
    if git(repository,'rev-parse','--verify','HEAD',check=False).returncode:
        git(repository,'add','README.md');git(repository,'commit','-m','Initialize memory distribution')
        git(repository,'-c','url.git@github.com:.insteadOf=https://github.com/','-c','core.sshCommand=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes','push','-u','origin','main')
    # Existing tags are immutable: never replace or edit a published release.
    existing=service.json('/releases?per_page=100')
    if any(row['tag_name']==tag for row in existing):raise ValueError('이미 존재하는 배포 버전입니다.')
    item=service.json('/releases','POST',{'tag_name':tag,'name':'공용 메모리 '+release['version'],'draft':True,
        'body':'공용 메모리 패키지. 서명·파일 무결성·API 검증 후 적용합니다. 실제 게임 기능 검증 범위는 저장소 README를 확인하세요.'})
    archive=stage/'memory.zip';service.upload(item,archive,'memory.zip',release['archive']['sha256'])
    updater=ROOT/'dist/MemoryUpdater.exe'
    if updater.is_file():service.upload(item,updater,'MemoryUpdater.exe',hashlib.sha256(updater.read_bytes()).hexdigest())
    # The immutable archive is available before main advertises it.
    service.json('/releases/'+str(item['id']),'PATCH',{'draft':False})
    git(repository,'add','README.md','latest.json','latest.json.sig','memory')
    git(repository,'commit','-m','Publish shared memory '+release['version'])
    pushed=git(repository,'-c','url.git@github.com:.insteadOf=https://github.com/','-c','core.sshCommand=ssh -o BatchMode=yes -o StrictHostKeyChecking=yes','push','-u','origin','main')
    print('Published:',REPOSITORY,release['version'])


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--version');parser.add_argument('--repository-dir',type=Path,default=ROOT/'memory/release')
    parser.add_argument('--build',action='store_true');parser.add_argument('--publish',action='store_true');args=parser.parse_args()
    repository=args.repository_dir.resolve()
    if args.build:subprocess.run([sys.executable,str(ROOT/'memory/tools/build_memory.py')],check=True,cwd=ROOT)
    number=args.version
    if not number:
        prefix=datetime.now().strftime('%Y.%m.%d')
        previous=None
        if (repository/'latest.json').exists():previous=json.loads((repository/'latest.json').read_text())['version']
        index=version(previous)[-1]+1 if previous and previous.rsplit('.',1)[0]==prefix else 1
        number=prefix+'.'+str(index)
    stage,release=prepare(number,repository)
    print('Prepared:',stage)
    if args.publish:publish(stage,release,repository)


if __name__=='__main__':main()
