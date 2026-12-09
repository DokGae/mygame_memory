"""Produce a complete memory folder; recipients do not need Rust or Python."""
import hashlib
import json
from pathlib import Path
import shutil


def package(native, destination, *, program_version, cube_native=None):
    from gui.memory_runtime import MEMORY_API, NATIVE_FILE, validate_package
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / NATIVE_FILE
    shutil.copy2(native, target)
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root/'memory/build_layouts.json', destination/'build_layouts.json')
    shutil.copy2(root/'memory/source_inventory.json', destination/'source_inventory.json')
    source = root/'memory/source/python/ion_navigation'
    shutil.copytree(source, destination/'python/ion_navigation', dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    files = [target, destination/'build_layouts.json', destination/'source_inventory.json',
             *sorted((destination/'python/ion_navigation').glob('*.py'))]
    features = {'monitor': 1, 'navigation': 1}
    if cube_native is not None:
        cube_target = destination/'_cube_tpm.pyd'
        shutil.copy2(cube_native, cube_target)
        files.append(cube_target)
        features['cube_tpm'] = 1
    manifest = {'schema': 1, 'api': MEMORY_API, 'built_for_program': program_version,
                'features': features, 'files': {
                    file.relative_to(destination).as_posix(): {
                        'size': file.stat().st_size, 'sha256': hashlib.sha256(file.read_bytes()).hexdigest()}
                    for file in files}}
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    (destination / 'README.txt').write_text(
        'Shared AION2 memory module\n'
        '사용 중인 프로그램을 종료한 뒤 이 memory 폴더 전체를 각 EXE 옆에 복사하고 다시 실행하세요.\n'
        '최초 1회는 외부 memory 폴더를 지원하는 새 EXE도 함께 받아야 합니다.\n'
        '이 폴더에는 메모리 주소와 읽기 구현을 포함하는 컴파일된 Rust 엔진이 들어 있습니다.\n', encoding='utf-8')
    validate_package(destination)
    return destination
