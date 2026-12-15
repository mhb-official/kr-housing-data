# 배포 안내 (관리자용)

PyPI 배포는 [Trusted Publishing](https://docs.pypi.org/trusted-publishers/)으로 합니다.
GitHub Actions가 PyPI에 직접 신원을 증명하므로, API 토큰을 만들거나 저장소에 넣지 않습니다.
배포 워크플로는 [.github/workflows/release.yml](../.github/workflows/release.yml)이고, `v0.1.0` 같은 태그를 올릴 때만 돕니다.

## 처음 한 번: PyPI 준비 (관리자가 직접)

1. **PyPI 계정 만들기**: https://pypi.org/account/register/ 에서 가입하고, 메일 인증을 마칩니다.
2. **2단계 인증 켜기**: Account settings → Two factor authentication에서 인증 앱(TOTP)이나 보안 키를 등록합니다.
   PyPI는 모든 계정에 2단계 인증을 요구합니다. 켜기 전에는 배포 설정을 할 수 없습니다. 복구 코드는 따로 보관합니다.
3. **pending publisher 등록**: 아직 PyPI에 없는 프로젝트라서 "미리 등록"을 합니다.
   - https://pypi.org/manage/account/publishing/ → "Add a new pending publisher" → GitHub 탭
   - 입력값

     | 칸 | 값 |
     |---|---|
     | PyPI Project Name | `kr-housing-data` |
     | Owner | `mhb-official` |
     | Repository name | `kr-housing-data` |
     | Workflow name | `release.yml` |
     | Environment name | `pypi` |

   - 첫 배포가 성공하면 이 등록이 실제 프로젝트에 붙습니다. 그 전에 다른 사람이 같은 이름을 먼저 쓰면 등록이 무효가 되니, 등록하고 너무 오래 두지 않습니다.
4. **(권장) GitHub 환경 보호**: 저장소 Settings → Environments → `pypi`(없으면 New environment로 만듦)
   → Required reviewers에 관리자 계정을 넣습니다. 그러면 태그를 올려도 관리자가 승인해야 PyPI에 올라갑니다.

## 배포할 때마다

1. `python scripts/bump_version.py X.Y.Z`로 `__init__.py`와 `server.json`의 버전을 함께 바꾸고, `CHANGELOG.md`를 고쳐 main에 올립니다. CI가 통과해야 합니다.
2. 태그를 올립니다(버전과 같아야 합니다. 다르면 워크플로가 멈춥니다).

   ```bash
   git tag -a v0.1.0 -m "v0.1.0"
   git push origin v0.1.0
   ```

3. GitHub Actions의 Release 실행을 봅니다. 환경 보호를 켰다면 "Review deployments"에서 승인합니다.
   워크플로는 PyPI 배포 뒤 `registry` 작업에서 공식 MCP Registry도 갱신합니다(GitHub OIDC 로그인이라 따로 할 일은 없습니다).
4. https://pypi.org/p/kr-housing-data 에서 새 버전을 확인하고, 새 가상환경에서 설치해 봅니다.

   ```bash
   python3 -m venv /tmp/krh && /tmp/krh/bin/pip install kr-housing-data && /tmp/krh/bin/krhousing --version
   ```

5. GitHub에서 같은 태그로 Release를 만들고 CHANGELOG 내용을 붙입니다.

PyPI는 같은 버전 번호를 다시 올릴 수 없습니다. 잘못 올렸으면 그 버전을 yank하고 다음 번호(예: 0.1.1)로 올립니다.
