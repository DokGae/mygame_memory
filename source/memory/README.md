# 메모리 작업은 이 폴더에서 시작합니다

| 위치 | 용도 |
| --- | --- |
| `source/` | 게임 메모리 읽기 원본 |
| `build_layouts.json` | 게임 빌드별 주소와 검증 서명 |
| `source_inventory.json` | 자동 생성하는 소스 색인 |
| `updater/` | 업데이트 다운로드·검증·복구 코드와 공개 인증서 |
| `tools/` | 메모리 빌드·패키징·게시 도구 |
| `release/` | GitHub `DokGae/mygame_memory`에 연결된 배포 저장소. 직접 수정하지 않음 |
| `메모리업데이트파일빌드.cmd` | 수정한 메모리 모듈을 빌드·검증해 `dist/memory` 생성. 게시하지 않음 |
| `커밋게시.cmd` | 현재 원본 memory만 mygame_memory의 source/memory에 커밋·푸시. 빌드·패키징·Release 게시 없음 |

실행용 결과는 `../dist/memory`에 생성합니다. 각 프로그램 옆의 memory는 이 결과를 사용하는 복사본이며 개발 원본이 아닙니다. 상대방은 기존처럼 메모리 업데이트 버튼을 사용합니다.

원본 수정·저장은 `커밋게시.cmd`만 실행합니다. 빌드가 필요할 때 별도로 `메모리업데이트파일빌드.cmd`를 사용합니다. 원본은 mygame_memory 저장소의 `source/memory`에 보관하며 기존 사용자 배포 패키지와 latest는 변경하지 않습니다. 원본 커밋만으로 사용자 업데이터에 새 버전이 배포되지는 않습니다. 사용자용 Release 배포는 명시적인 별도 요청으로 처리합니다. `MemoryUpdater.exe` 자체는 두 버튼에서 다시 빌드하지 않습니다.

이전 memory_updates와 루트의 memory_update_launcher.py는 updater/로 모았습니다. 별도 배포 저장소는 release/로 이동했습니다. Git 이력과 origin은 유지됩니다. 기존 tools 명령은 호환용 진입점이며 실제 구현은 이 폴더 안에 있습니다.

자세한 운영 절차: [게시·업데이트](../docs/MEMORY_UPDATES.md), [메모리 유지보수](../docs/MEMORY_MAINTENANCE.md), [공용화 구조](../docs/SHARED_MEMORY.md).

---

# 메모리 패치 폴더

이 폴더에는 게임 주소와 메모리를 읽는 구현을 모은다.

- `build_layouts.json`: 두 Rust 구현과 Python 조사 도구가 공유하는 빌드별 RVA·검증 서명.
- `source/engine`: 프로세스 연결, 메모리 구조, HUD 읽기와 호환성 검사.
- `source/cube_overlay`: 큐브 스캐너, 미니맵, 프로세스 연결과 읽기.
- `source/python`: 기존 조사 도구에서 사용하는 Python 읽기 구현. `vendor`에는 import 호환 로더만 남아 있다.

패치 조사 절차는 [유지보수 안내](../docs/MEMORY_MAINTENANCE.md)를 따른다. 주소뿐 아니라 구조·해시 제한·서명·serial·owner 검사도 이곳에서 수정한다. JSON은 Rust 빌드 시 포함된다.

개발 환경에서 `python -m memory.tools.build_memory`를 실행하면 `dist/memory`에 실행용 모듈과 manifest가 생성된다. 수신자에게는 **dist/memory 전체**를 전달한다. 이 소스 폴더만 전달해서는 실행할 수 없다. 받는 사람은 Rust나 Python을 설치할 필요가 없다.

최초 한 번은 새 `dist/LeeSangJinMonitor.exe`와 `dist/memory`를 함께 전달한다. 이후 같은 API 버전의 패치는 모니터를 완전히 종료한 뒤 EXE 옆 `memory` 폴더 전체를 교체하고 다시 실행한다. 설정은 EXE 옆 `setting`에 별도로 유지한다.

현재 실행용 모듈은 메모리 읽기를 포함한 Rust 엔진 전체다. 따라서 주소뿐 아니라 읽기 알고리즘이 바뀌어도 이 모듈을 교체할 수 있다. GUI와 엔진 사이 API가 달라지는 기능 업데이트는 새 EXE도 필요하며, 변경 시 `MEMORY_API`를 함께 올린다.


## 2026-12-05 세 프로그램 공용화

[공용 메모리 운영·기능 추가·검증 범위](../docs/SHARED_MEMORY.md)를 따른다. 동일한 배포용 dist/memory를 모니터·경유지·TPM 큐브 EXE 옆에 사용한다. 새 필드 추가는 기존 API를 보존하고, 새 화면이나 API 변경은 EXE 갱신이 필요할 수 있다. 경유지 카메라·탑승은 별도 검증 범위이며 모니터 빌드 호환만으로 지원하지 않는다. 관리 화면/보고서는 navigation/mount를 추가한 23개 항목이다.
