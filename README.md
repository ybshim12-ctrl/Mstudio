# MStudio 0.1.3

원작 분석(서사·연출)부터 이미지·보이스·레퍼런스 비디오 에셋 제작, MiniMax H3 Ref2V 클립 생성, 합본·검수팩 내보내기까지 한 화면에서 관리하는 로컬 웹 기반 AI 영상 제작 보드입니다.

## 주요 기능
- **작품 관리 · 외부 챗봇 연동**: 4단계(분석 → 에셋 → 클립 → 합본) 및 고속 2액션(`분석+에셋`, `클립+합본`) 복사·붙여넣기, 에셋/클립 버전 히스토리(`◀ vN/M ▶`), 4×3 검수팩 내보내기.
- **이미지 에셋 (Ideogram 4.6 · 2MP)**: `1920×1088` T2I / 다중 참조 I2I, 캐릭터 3분할 시트, 대표 스틸 합성(Snapback 자동 우회).
- **비디오·보이스·OST (MiniMax H3 Ref2V / ACE Music / RelayVSR)**: 0.2MP Draft → 0.5MP 2× HD 본영상, 목소리 FLAC 에셋, 레퍼런스 비디오 첫 프레임 I2I + Depth 모션 전이.
- **로컬 ComfyUI ↔ RunningHub 완전 격리**: 로컬 ComfyUI 실패 시 유료 클라우드(RunningHub)로 자동 페일오버되지 않으며, 에셋·클립 탭에서 실행 서버를 명시적으로 선택합니다.
- **에이전트 자동 탐색**: `GET /llms.txt`, `GET /agents.md`에서 전체 HTTP API 규격(`AGENTS.md`) 제공.

## 요구 사항
- **Python 3.10 이상** (Windows 기준)
- **필수 패키지** (시스템 트레이 아이콘):
  ```powershell
  pip install pystray pillow
  ```
- **선택 도구**: `ffmpeg` (레퍼런스 비디오 첫 프레임 추출, 오디오 유지, 검수팩 MP4 내보내기용 — PATH 등록 권장)

## 실행 방법
- **일반 실행 (트레이 아이콘 + 브라우저 자동 열기)**:
  - `Mstudio.cmd` 더블클릭 → 로컬 포트 `8823` (`127.0.0.1:8823`)
- **백그라운드 / 에이전트 CLI 제어**:
  ```powershell
  python app\agent.py start
  python app\agent.py status
  python app\agent.py restart
  python app\agent.py stop
  ```

## 서버 설정 (`data/resources.json`)
최초 실행 시 `config/resources.json` 템플릿이 `data/resources.json`으로 자동 복사됩니다. 개인 서버 주소와 API 키는 `data/resources.json`에만 저장되므로 업데이트나 Git 관리 시 분리 유지됩니다.

- **로컬 ComfyUI**: 기본 로컬 포트 `8001` (`127.0.0.1:8001`) 등록 (웹 UI **설정** 탭에서 포트·추가 서버 변경 가능)
- **RunningHub 클라우드 (선택)**: 웹 UI **설정** 탭에서 본인 API 키를 입력하고 활성화하면 내장된 공개 워크플로우 8종(Ideogram 4.6 T2I/Edit, H3 R2V HD/Draft/Voice, Depth, ACE Music, RelayVSR)을 바로 실행할 수 있습니다.
