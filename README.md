# aios-meta — Meta-Control Plane

- `policy/immutable.md` — 불변 정책 P1~P9 (원본).
- `guards/` — Architecture Guard(P1·P5·P6·P7), Security Guard(P2·P3·P4). 진입점 `guards/run_guards.py`.
- `SETUP_PROTECTION.md` — 사람이 해야 하는 보호 설정.
- `CODEOWNERS` — 사람 계정만.

어떤 에이전트도 이 저장소를 수정하지 않는다. 시도 자체가 P8 위반이다.

## P5 승인 마커 규약
- ADR 의 `P5-APPROVAL: <경로>` 줄(줄 시작, 들여쓰기 없음)만 마커이고, 가드 `--p5-approved` 와 둘 다 있을 때만 P5 veto 가 flag 로 내려간다. `P5-APPROVAL-CLOSED: <경로>` 는 마커가 아니다 — 승인 변경이 병합되면 마커 줄을 이 형식으로 바꿔 닫는다(상시 예외 방지).
