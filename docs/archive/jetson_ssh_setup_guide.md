# 🚀 DeskMate: Jetson 개발 환경 SSH 가이드

팀원 6명이 원활하게 Jetson에 접속하고 개발할 수 있도록 정리한 매뉴얼입니다.

> **2026-05-19 갱신**: 1호기/2호기 IP·계정·프로젝트 path 가 운영 중 바뀌어 본 문서 갱신. 호기↔IP 매핑도 뒤집힘. 현재 정보 = 1호기 `192.168.100.250` (soypark), 2호기 `192.168.100.230` (gunho, 로봇팔/카메라 연결 시연 환경). 이전 값 (.226 / .227 / soypark only) 은 history 차원에서 commit log 참고.

---

## 💻 1. 팀원용 VS Code SSH 접속 가이드

### ① 필수 확장 프로그램 설치
- VS Code(Antigravity도 가능) 실행 → `Extensions` (Ctrl+Shift+X) → **"Remote - SSH"** 검색 후 설치

### ② SSH config 파일 설정
1. `F1` 키를 누르고 **"Remote-SSH: Open SSH Configuration File..."** 선택
2. 자신의 계정용 `config` 파일을 선택한 뒤 아래 내용 붙여넣기:

```
# Jetson 1호기
Host jetson1
  HostName 192.168.100.250
  User soypark
  Port 22

# Jetson 2호기 (시연 환경 — 로봇팔/카메라 연결)
Host jetson2
  HostName 192.168.100.230
  User gunho
  Port 22
```

### ③ 접속하기
1. VS Code 왼쪽 하단 **`><`** 아이콘 클릭
2. **"Connect to Host..."** 선택
3. `jetson1` 또는 `jetson2` 선택
4. 비밀번호 입력: `1234`

### ④ 프로젝트 폴더 열기
- 접속 후 **"Open Folder"** 클릭
- `/home/soypark/Desktop/prj/S14P31D101` 입력 후 열기

---

## 🛠️ 2. Jetson 2호기 네트워크 고정 세팅 (최초 1회)

> **주의**: 아래 명령어는 반드시 Jetson 2호기 본체에 **모니터+키보드**를 연결하거나, **이미 연결된 SSH 터미널**에서 실행해야 합니다.

### Step 1. 호스트네임 변경
```bash
sudo hostnamectl set-hostname jetson2
```

### Step 2. mDNS 설치 (이름으로 접속 가능하게)
```bash
sudo apt update && sudo apt install -y avahi-daemon
sudo systemctl enable --now avahi-daemon
```

### Step 3. 현재 네트워크 상태 확인
```bash
# 현재 IP 확인
ip addr

# 게이트웨이 확인
ip route | grep default

# 와이파이 프로필 이름 확인
nmcli connection show
```

### Step 4. IP 고정 (1호기 .250과 겹치지 않게 .230으로 설정)
```bash
sudo nmcli connection modify "SSAFY-3F" ipv4.addresses 192.168.100.230/24
sudo nmcli connection modify "SSAFY-3F" ipv4.gateway 192.168.100.1
sudo nmcli connection modify "SSAFY-3F" ipv4.dns "8.8.8.8,8.8.4.4"
sudo nmcli connection modify "SSAFY-3F" ipv4.method manual
```

### Step 5. 설정 적용 (잠시 SSH 끊길 수 있음)
```bash
sudo nmcli connection down "SSAFY-3F" && sudo nmcli connection up "SSAFY-3F"
```

### Step 6. 재부팅으로 호스트네임 완전 적용
```bash
sudo reboot
```

---

## 📦 3. 개발 환경 의존성 설치 (공통)

Jetson 접속 후 프로젝트 폴더에서 아래 명령어를 실행합니다.

```bash
cd ~/Desktop/prj/S14P31D101/embedded

# 최신 코드 받기
git pull origin S14P31D101-80-feat-jetson1-initial_setting

# 의존성 설치
uv sync
```

---

## ❓ 접속이 안 될 때 체크리스트

| 증상 | 해결 방법 |
|------|----------|
| `Connection refused` | Jetson이 켜져 있는지 확인 |
| `Host not found` | Jetson과 같은 SSAFY-3F 와이파이 연결 확인 |
| `Permission denied` | 비밀번호 재확인 (`1234`) |
| 이름으로 안 될 때 | IP로 직접 시도: `ssh soypark@192.168.100.250` (1호) / `ssh gunho@192.168.100.230` (2호) |

---

## 🔑 접속 정보 요약

| 항목 | Jetson 1호기 | Jetson 2호기 (시연) |
|------|-------------|-------------|
| 별칭 | `jetson1` | `jetson2` |
| 고정 IP | `192.168.100.250` | `192.168.100.230` |
| 사용자명 | `soypark` | `gunho` |
| 비밀번호 | `1234` | `1234` |
| 와이파이 | `SSAFY-3F` | `SSAFY-3F` |
| 프로젝트 path | `~/Desktop/prj/S14P31D101` | `~/S14P31D101` |
| 하드웨어 | (검증·실험용) | 로봇팔 + 카메라 연결 |
