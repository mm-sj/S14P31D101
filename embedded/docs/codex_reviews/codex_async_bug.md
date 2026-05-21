# Codex 비동기 review/rescue 호출 결과 유실 이슈

작성: 2026-05-11
환경: Linux x86_64 (gunho-960XFH), Claude Code Opus 4.7, codex-cli 0.128.0,
codex-companion `/home/gunho/.claude/plugins/cache/openai-codex/codex/1.0.4/scripts/codex-companion.mjs`

## 증상

Claude Code에서 Codex review/rescue를 비동기로 띄우면 결과가 회수되지 않는다.

1. `Agent(subagent_type="codex:codex-rescue", run_in_background=true)` 호출 → agent id가 반환되지만,
   몇 분~수십 분 뒤 `TaskOutput`/`SendMessage`로 회수 시도 시 `No task found with ID: ...`로 사라져 있음.
2. 명시적으로 `run_in_background`를 켜지 않아도 `codex:codex-rescue` subagent는 시스템이
   자동으로 비동기 task로 분리하는 것으로 보임 (호출 결과 메시지가 "백그라운드에서 실행 중입니다"로 통일됨).
3. 사용자 측에서 알람(notification) 도착도 관측되지 않음 — 30분 이상 대기해도 결과 없음.
4. 같은 프롬프트로 두 차례 호출했지만 둘 다 동일하게 사라짐.
   - agent ids (잃어버린): `a9153e3f107230ac8`, `a91445cc7f1c5a646`

## 추가 정황

- codex CLI 자체는 정상 (`codex --version` → `codex-cli 0.128.0`).
- companion 스크립트도 존재 (`scripts/codex-companion.mjs`, `app-server-broker.mjs`,
  `session-lifecycle-hook.mjs`, `stop-review-gate-hook.mjs`).
- `/codex:review`는 focus text를 받지 않고 작업 트리를 리뷰. 인자 텍스트 주면 거부하며
  `/codex:adversarial-review` 안내.
- 동기(포그라운드) 호출 자체는 정상으로 추정 (이번 세션에서 검증 미실시).

## 원인 검증 (2026-05-12)

2026-05-12 진단 task `task-mp1tim43-ryjn1n` 25분 분석 + 플러그인 코드 직접 확인으로
"백그라운드 세션이 사라진다"는 사용자 가설의 **3가지 시나리오 중 어느 것이 맞는지**가 분리됨.

| 시나리오 | 실제 동작 | 사용자가 보는 현상 |
| --- | --- | --- |
| ① Claude 세션 살아있고 wrapper Bash만 종료 | codex thread는 계속 진행 (25분+ 관측). Claude 추적만 끊김 | 잠시 사라진 듯하지만 `/codex:status`로 회수 가능 |
| ② 같은 시스템, 다른 sessionId/cwd에서 status 조회 | `CODEX_COMPANION_SESSION_ID` 환경변수가 `/codex:status`를 자동 필터링. `--all`로도 안 풀림 | 디스크엔 살아있는데 안 보이는 "유령" 상태 |
| ③ **Claude 세션 종료 (SessionEnd hook 발화)** | **`session-lifecycle-hook.mjs:cleanupSessionJobs`가 (a) `terminateProcessTree(job.pid)` 강제 종료 + (b) state.jobs에서 레코드 삭제** | **진짜 사라짐 — 회수 경로 없음** |

근거 코드 (`/home/gunho/.claude/plugins/cache/openai-codex/codex/1.0.4/scripts/session-lifecycle-hook.mjs`):

- L19 `export const SESSION_ID_ENV = "CODEX_COMPANION_SESSION_ID";`
- L41-74 `cleanupSessionJobs(cwd, sessionId)` — 같은 sessionId의 job에 `terminateProcessTree` 호출 후 state에서 제거
- L118-124 dispatcher — `SessionEnd` 이벤트가 들어오면 `handleSessionEnd` → `cleanupSessionJobs`

`CODEX_COMPANION_SESSION_ID` 필터링 확인 (codex가 진단 중 발견):

- `--all`은 "표시 개수"만 늘리고 세션 필터를 끄지 않는다.
- 세션 격리를 우회하려면 `env -u CODEX_COMPANION_SESSION_ID node codex-companion.mjs status --all`.

## 새 워크어라운드

기존 메모리(`feedback_codex_foreground.md`)의 "`Bash(run_in_background)` + `.output` 회수"
패턴은 **시나리오 ①에 한정해서만 유효**하다. 시나리오 ③ (Claude Code 종료/세션 정리) 에서는
codex 프로세스 자체가 죽고 state도 청소되므로 그 패턴으로도 회수 불가능.

운영 가이드:

- **시나리오 ① 회수**: 현 세션에서 codex 진행 중이면 `node codex-companion.mjs status <job-id>` 또는 `result <job-id>`. wrapper Bash가 exit 0 떠도 codex는 살아있을 수 있으니, exit code만 보고 끝났다고 단정하지 말 것.
- **시나리오 ② 회수**: 다른 cwd/세션에서 옛 job 찾을 땐 `env -u CODEX_COMPANION_SESSION_ID node codex-companion.mjs status --all`.
- **시나리오 ③ 완전 차단은 불가**: Claude Code 세션이 끝나는 순간 `SessionEnd` hook이 항상 발화. codex 작업을 보존하려면:
  - 긴 작업은 **codex 자체에 짧은 호흡으로 결과를 디스크에 flush**시키는 프롬프트로 구성 (중간 산출물이라도 남게).
  - 진짜 분리가 필요하면 `codex` CLI를 codex-companion 우회해서 직접 호출 (단 `/codex:*` 슬래시 명령 흐름은 못 씀).
  - 또는 Claude 세션을 끄지 않고 유지 (현실적 회피).
- **알람 미도달 가설 (이전 #3)**: 가능성 낮음. 실제 원인은 SessionEnd 청소라 알람이 갈 대상 자체가 사라진 것.

## 후속 액션 (갱신)

- [x] 사라지는 시점/원인 규명 — `SessionEnd → cleanupSessionJobs`로 확정 (2026-05-12).
- [x] 회수 가능한 비동기 패턴을 슬래시 명령으로 표준화 — `~/.claude/commands/codex-bg.md` (`/codex-bg <prompt>`). 시나리오 ①·②는 회수 가능, ③(Claude 세션 종료)은 회피 불가임을 명령 본문에 명시.
- [x] feedback 메모리(`feedback_codex_foreground.md`) 갱신 — SessionEnd 한계와 회수 절차 (`status <id>`, `result <id>`) 반영.
- [ ] codex job state를 SessionEnd 청소 범위 밖으로 백업하는 헬퍼 (예: `state.jobs` 삭제 직전에 별도 디렉토리로 사본 보존하는 후처리 스크립트) — 검토만, 미구현. **플러그인 내부 수정은 업데이트 시 깨질 위험이 커서 권장하지 않음**. 차선책: `SessionEnd` hook 발화 직전에 외부에서 `state.json` + `jobs/*.log`를 별도 archive 경로로 복사하는 사용자 측 hook(`stop` 이벤트 등) 추가.
- [ ] upstream(`openai/codex-plugin-cc`)에 이슈 등록 — 본문 초안은 아래 "Upstream 이슈 초안" 참고. 등록은 사용자가 직접 실행.

## Upstream 이슈 초안

> 등록 대상: `https://github.com/openai/codex-plugin-cc`
> 명령 예시 (사용자가 직접 실행):
> ```bash
> gh issue create --repo openai/codex-plugin-cc --title "SessionEnd hook kills long-running codex jobs and wipes their state" --body-file /tmp/codex_plugin_issue.md
> ```

```markdown
### Summary

`session-lifecycle-hook.mjs:cleanupSessionJobs` terminates the process tree of
any `running`/`queued` codex job when the owning Claude Code session ends, and
then deletes those job records from `state.json`. For long-running background
codex tasks (e.g. `/codex:rescue --background`, `/codex:review --background`,
or any wrapper invoking `codex-companion.mjs task`), this means:

- If the user closes Claude Code (intentionally or via reboot/compaction),
  the job is killed mid-flight.
- After the cleanup, the job's `state.jobs` entry and `jobs/<id>.{json,log}`
  files are gone, so `/codex:status <id>` and `/codex:result <id>` cannot
  recover anything — not even partial output.

Observed in plugin version 1.0.4 (`codex@openai-codex`).

### Reproduction

1. Launch a long codex task in the background, e.g.
   `node codex-companion.mjs task "<long analysis prompt>"` via
   `Bash(run_in_background=true)`.
2. Confirm it is running with `node codex-companion.mjs status <id>`.
3. Close the Claude Code session (or reboot the machine).
4. Reopen Claude Code and check `node codex-companion.mjs status --all`.
5. Expected: the job is still visible, completed or still running.
6. Actual: the job is gone. The corresponding `jobs/<id>.json` and
   `jobs/<id>.log` files have been removed from the workspace state dir.

### Relevant code

`scripts/session-lifecycle-hook.mjs`:

- L19: `export const SESSION_ID_ENV = "CODEX_COMPANION_SESSION_ID";`
- L41–74: `cleanupSessionJobs(cwd, sessionId)` — calls
  `terminateProcessTree(job.pid)` then `state.jobs.filter(j => j.sessionId !== sessionId)`.
- L118–124: dispatcher routes `SessionEnd` to `handleSessionEnd` →
  `cleanupSessionJobs`.

### Questions

1. Is the SessionEnd-driven termination + state wipe intentional for
   long-running background jobs, or is it intended only for short-lived
   foreground review jobs?
2. If intentional: could the plugin support an opt-in "detach from session"
   flag (e.g. `--detach` on `task`/`review`) that:
   - Excludes the job's PID from `cleanupSessionJobs`'s `terminateProcessTree` step
   - Preserves the job's record (and log) in `state.json` past SessionEnd
   This would let users start long codex tasks and reconnect from a later
   Claude Code session.
3. Even without changing termination behavior, would it be acceptable to
   archive the removed `jobs/<id>.{json,log}` files to a `state/<key>/archive/`
   directory rather than `unlink`ing them? This would at least preserve
   partial output for post-mortem recovery.

### Workaround (current)

- Keep the Claude Code session alive for the entire codex job lifetime.
- Use `Bash(run_in_background=true)` + `codex-companion.mjs result <id>` for
  recoverable invocation (recoverable only while the session is alive — once
  it ends, this stops working).
- Prompt long codex tasks to flush intermediate findings to disk via tool calls
  inside the task, so a SessionEnd kill still leaves partial artifacts.

### Environment

- codex-cli 0.128.0
- codex-plugin-cc 1.0.4
- Claude Code Opus 4.7 on Linux x86_64
```

## 잃어버린 진단 task 정보 (보관)

- Job id: `task-mp1tim43-ryjn1n` (소실 — reboot 시 SessionEnd hook이 청소)
- Codex thread session: `019e1951-32b7-7e92-a4c1-895cee0842fe`
- Resume 시도 가능: `codex resume 019e1951-32b7-7e92-a4c1-895cee0842fe` (codex CLI가 thread 자체는 별도 보관할 수도 있음 — 미검증)
