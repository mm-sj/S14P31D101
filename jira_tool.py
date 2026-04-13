"""
Jira 읽기/쓰기 스크립트
사용법: python jira_tool.py [명령]

명령:
  list          - 내 이슈 목록 조회
  board         - 스프린트 보드 조회
  view KEY      - 이슈 상세 조회 (예: python jira_tool.py view S14P31D101-42)
  create        - 이슈 생성 (대화형)
  move KEY ST   - 이슈 상태 변경 (예: python jira_tool.py move S14P31D101-42 "진행 중")
  comment KEY   - 이슈에 코멘트 추가 (대화형)
"""

import os, sys, json
from base64 import b64encode

try:
    import httpx
except ImportError:
    print("httpx가 필요합니다: pip install httpx")
    sys.exit(1)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv 없으면 직접 파싱
    env_path = os.path.join(os.path.dirname(__file__), ".env")
    if os.path.exists(env_path):
        with open(env_path) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())

JIRA_URL = os.environ.get("JIRA_URL", "").rstrip("/")
JIRA_EMAIL = os.environ.get("JIRA_EMAIL", "")
JIRA_TOKEN = os.environ.get("JIRA_TOKEN", "")
PROJECT_KEY = os.environ.get("JIRA_PROJECT_KEY", "S14P31D101")

if not all([JIRA_URL, JIRA_EMAIL, JIRA_TOKEN]):
    print(".env 파일에 JIRA_URL, JIRA_EMAIL, JIRA_TOKEN을 설정하세요.")
    sys.exit(1)

AUTH = b64encode(f"{JIRA_EMAIL}:{JIRA_TOKEN}".encode()).decode()
HEADERS = {
    "Authorization": f"Basic {AUTH}",
    "Content-Type": "application/json",
    "Accept": "application/json",
}
client = httpx.Client(base_url=JIRA_URL, headers=HEADERS, timeout=30.0)


def list_my_issues():
    """내게 할당된 이슈 조회"""
    jql = f"project={PROJECT_KEY} AND assignee=currentUser() ORDER BY updated DESC"
    r = client.get("/rest/api/3/search", params={"jql": jql, "maxResults": 20})
    r.raise_for_status()
    issues = r.json()["issues"]
    if not issues:
        print("할당된 이슈가 없습니다.")
        return
    for issue in issues:
        key = issue["key"]
        summary = issue["fields"]["summary"]
        status = issue["fields"]["status"]["name"]
        print(f"  [{status:10s}] {key} - {summary}")


def list_board():
    """프로젝트 이슈 전체 조회 (스프린트 보드)"""
    jql = f"project={PROJECT_KEY} AND sprint in openSprints() ORDER BY status ASC, priority DESC"
    r = client.get("/rest/api/3/search", params={"jql": jql, "maxResults": 50})
    r.raise_for_status()
    issues = r.json()["issues"]
    if not issues:
        print("현재 스프린트에 이슈가 없습니다.")
        return
    for issue in issues:
        key = issue["key"]
        summary = issue["fields"]["summary"]
        status = issue["fields"]["status"]["name"]
        assignee = issue["fields"].get("assignee")
        name = assignee["displayName"] if assignee else "미배정"
        print(f"  [{status:10s}] {key} - {summary} ({name})")


def view_issue(issue_key):
    """이슈 상세 조회"""
    r = client.get(f"/rest/api/3/issue/{issue_key}")
    r.raise_for_status()
    data = r.json()
    f = data["fields"]
    print(f"제목: {f['summary']}")
    print(f"상태: {f['status']['name']}")
    print(f"유형: {f['issuetype']['name']}")
    assignee = f.get("assignee")
    print(f"담당: {assignee['displayName'] if assignee else '미배정'}")
    print(f"우선순위: {f.get('priority', {}).get('name', '-')}")
    desc = f.get("description")
    if desc:
        # ADF → 텍스트 간단 추출
        texts = []
        for block in desc.get("content", []):
            for item in block.get("content", []):
                if item.get("text"):
                    texts.append(item["text"])
        if texts:
            print(f"설명:\n  {'  '.join(texts)}")
    # 코멘트
    comments = f.get("comment", {}).get("comments", [])
    if comments:
        print(f"\n코멘트 ({len(comments)}개):")
        for c in comments[-5:]:
            author = c["author"]["displayName"]
            body_texts = []
            for block in c.get("body", {}).get("content", []):
                for item in block.get("content", []):
                    if item.get("text"):
                        body_texts.append(item["text"])
            print(f"  [{author}] {''.join(body_texts)}")


def create_issue():
    """이슈 생성 (대화형)"""
    print("--- 이슈 생성 ---")
    summary = input("제목: ").strip()
    if not summary:
        print("취소됨")
        return
    issue_type = input("유형 (Story/Task/Bug) [Task]: ").strip() or "Task"
    description = input("설명 (선택): ").strip()

    payload = {
        "fields": {
            "project": {"key": PROJECT_KEY},
            "summary": summary,
            "issuetype": {"name": issue_type},
        }
    }
    if description:
        payload["fields"]["description"] = {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": description}]}],
        }

    r = client.post("/rest/api/3/issue", json=payload)
    r.raise_for_status()
    key = r.json()["key"]
    print(f"생성 완료: {key} ({JIRA_URL}/browse/{key})")


def move_issue(issue_key, target_status):
    """이슈 상태 변경"""
    r = client.get(f"/rest/api/3/issue/{issue_key}/transitions")
    r.raise_for_status()
    transitions = r.json()["transitions"]
    matched = [t for t in transitions if target_status.lower() in t["name"].lower()]
    if not matched:
        names = [t["name"] for t in transitions]
        print(f"'{target_status}'에 맞는 상태가 없습니다. 가능한 상태: {names}")
        return
    tid = matched[0]["id"]
    r = client.post(f"/rest/api/3/issue/{issue_key}/transitions", json={"transition": {"id": tid}})
    r.raise_for_status()
    print(f"{issue_key} → {matched[0]['name']} 변경 완료")


def add_comment(issue_key):
    """이슈에 코멘트 추가"""
    text = input("코멘트 내용: ").strip()
    if not text:
        print("취소됨")
        return
    payload = {
        "body": {
            "type": "doc",
            "version": 1,
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}],
        }
    }
    r = client.post(f"/rest/api/3/issue/{issue_key}/comment", json=payload)
    r.raise_for_status()
    print("코멘트 추가 완료")


if __name__ == "__main__":
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        sys.exit(0)

    cmd = args[0]
    if cmd == "list":
        list_my_issues()
    elif cmd == "board":
        list_board()
    elif cmd == "view" and len(args) >= 2:
        view_issue(args[1])
    elif cmd == "create":
        create_issue()
    elif cmd == "move" and len(args) >= 3:
        move_issue(args[1], " ".join(args[2:]))
    elif cmd == "comment" and len(args) >= 2:
        add_comment(args[1])
    else:
        print(__doc__)
