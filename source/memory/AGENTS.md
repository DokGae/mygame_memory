# 공용 메모리 작업 지침

이 폴더는 모니터와 `D:/Ion/waypoint_keyboard`의 공용 메모리 운영 원본이다. 상위 `../AGENTS.md`, `../docs/SHARED_MEMORY.md`, `../docs/MEMORY_MAINTENANCE.md`, `../docs/MEMORY_UPDATES.md`를 함께 따른다. 패치 대응에는 웨이포인트의 모든 메모리 의존 기능을 포함한다. 모니터 연결 성공만으로 전체 완료 처리하지 않는다.

## 웨이포인트 필수 조사·검증 범위

- 실제 구현: `source/python/ion_navigation/{memory_client,memory_config,waypoint_player,diagnostics}.py`. 주소·서명·배치는 `build_layouts.json`의 공통 `layouts` 및 별도 `navigation`에서 관리한다. 웨이포인트 app에 별도 주소표나 판독 구현을 추가하지 않는다.
- 실행 중 Aion2.exe의 실제 경로·PID·모듈 base/size·SHA-256을 새로 확인한다. 해시는 기록과 후보 우선순위이며, 해시만 바꾸거나 검사 제거로 지원 처리하지 않는다.
- 객체 chunks/count, root handle → context → manager → 내 캐릭터 handle의 전체 연결을 확인한다. 대상/전투 대상 좌표를 내 캐릭터 대신 쓰지 않는다.
- 내 캐릭터 actor 신원, component의 XYZ, controller 포인터/vtable/등록 객체/flags/serial, 커서 모드 bit를 확인한다. 이 값들은 이동 방향 계산·캐릭터 변경 중단·마우스 모드 중단에 사용된다.
- 카메라 포인터, 정확한 카메라 클래스/vtable, 객체 등록/flags/serial 및 controller owner, yaw/pitch의 자료형·범위·오프셋·재읽기를 확인한다. 일반 CameraManager와 PlayerCameraManager를 혼동하지 않는다.
- 탑승 RideMesh 포인터/vtable/객체 등록/flags/serial, active 상태 및 hidden bit의 관계와 재읽기를 확인한다. mounted=false와 mounted=None/읽기 실패를 구분한다. mount_detail도 기록한다.
- 공통·추가 코드 서명, module_vtables 및 base_layout 참조를 실제 현재 프로세스와 검증한다. 과거 절대주소·과거 빌드의 오프셋을 추측으로 재사용하지 않는다. 기존 신원/serial/owner/범위/재읽기 검사는 유지한다.
- 운영 Live()/player_state()로 여러 번 읽고 owner.actor/position/yaw/pitch/cursor/mounted/mount_detail/validation 및 선택 layout을 기록한다. 핸들은 finally에서 닫는다. 프로세스가 없거나 여러 개면 그 조건과 미검증 범위를 명시한다.
- 웨이포인트의 새 메모리 의존 필드가 생기면 이 목록, 실제 읽기, navigation 레지스트리, 진단 및 소스 색인을 같은 작업에서 갱신한다. 세부 주소는 이 문서에 중복 고정하지 않는다.

## 메모리 관리 화면·보고서

- 설정 → 메모리 관리 및 Codex 점검 보고서에서 navigation과 mount를 반드시 점검한다. 실제 소비자와 동일한 ion_navigation Live/player_state를 호출하는 diagnostics.wrap 경로까지 확인한다. native PatchCheck 단독 성공은 웨이포인트 검증이 아니다.
- 현재값에 내 캐릭터 신원/좌표, yaw/pitch, cursor, mounted와 판독 상세, camera/mount 검증 범위, layout/layout_verified/known_hash 및 실패 원인을 포함한다. 기존 필드/API 계약은 유지한다.
- 서명/구조/현재값 성공과 실제 이동·카메라 복원·탑승/하차 전환 성공은 구분한다. 관측하지 않은 동작은 structure_only/behavior_verified=false 등으로 명시하고 성공 표시로 숨기지 않는다.
- 새 필드/실패 원인은 진단 기능 목록·현재값·GUI 상세·JSON 보고서·소스 색인에 누락 없이 반영한다. 기존 보고서에 없는 항목도 미확인으로 식별한다.

## 배포 완료 조건 — 이전 주소표 재배포 방지

2026-12-09에는 원본에 e516eb 대응이 있었지만 2026.12.09.1 배포 패키지의 공통/navigation 레지스트리는 d4ce3f로 되돌아가 WaypointKeyboard가 연결 대기에 머물렀다. 버전명·manifest 무결성 통과만으로 최신 대응을 보장하지 않는다.

1. 검증한 현재 운영 원본으로 새 전체 패키지를 별도 staging에 만든다. 과거 release 폴더/온라인 패키지를 최신 원본으로 착각해 재사용하지 않는다. 레지스트리 한 파일만 교체하거나 manifest 해시만 맞추지 않는다.
2. 원본과 staging의 build_layouts.json 전체 바이트/해시를 대조하고 공통 layouts 및 navigation의 현재 검증 행과 base_layout 연결이 모두 포함됐는지 확인한다. 읽기 Python 소스와 source_inventory도 원본과 일치해야 한다. 네이티브 모듈은 해당 원본으로 빌드한 산출물을 사용한다.
3. staging의 전체 manifest 크기/SHA-256/API를 검증한다. 실제 staging 패키지를 불러와 Live/player_state 및 navigation/mount 진단을 다시 실행한다. 개발 원본에서만 성공한 결과로 대체하지 않는다.
4. 사용 중인 호스트를 강제 종료하지 않는다. 교체 전 전체 memory를 백업하고 프로그램 종료 상태에서 동일 패키지 전체를 모니터와 WaypointKeyboard.exe 옆에 배포한다. 실행 중이면 교체 대기로 명시한다. routes/setting/프로필/라이선스는 보존한다. TPM은 상위 최신 배포 정책을 따르며 외부 memory를 임의 복사하지 않는다.
5. 배포 후 manifest뿐 아니라 각 실제 파일의 무결성과 staging 동일성을 확인한다. D:/Ion/waypoint_keyboard/runtime/python.exe로 전체 tests를 실행하고, 적용된 폴더의 Live/player_state를 반복 검증한다. 호환 API의 주소/읽기 패키지만 바뀌면 EXE 재빌드는 불필요하며 앱 로직/API 변경 시 필요한 EXE를 빌드한다.
6. 사용자 데이터를 먼저 백업하고 실제 루트 WaypointKeyboard.exe의 --smoke-seconds 3 --smoke-report 절대경로로 읽기 전용 GUI 검사를 한다. ok=true, 게임 연결됨, 좌표/카메라/탑승 현재값 및 UI 오류 없음과 사용자 데이터 보존을 확인한다. 게임 미실행 등으로 못 했으면 완료 범위를 제한해 기록한다.
7. 패치 기록에 원본/staging/실제 배포의 지문·선택 layout·테스트·라이브 및 GUI 결과·미검증 동작을 남긴다. 온라인 게시 요청이 있을 때만 별도 게시 절차를 수행하며 게시 후보도 위 소비자 검사를 통과해야 한다.

게임 조사에는 읽기 전용 접근만 사용한다. 이 점검을 위해 자동 이동·키 입력·마우스 조작을 실행하지 않는다. 실제 동작 검증은 별도로 명시적으로 허용된 범위에서만 수행한다.
