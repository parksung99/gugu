import os
import requests
from pathlib import Path
from fastapi import APIRouter, HTTPException, Form
from fastapi.responses import HTMLResponse, RedirectResponse
from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env")

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

META_APP_ID       = os.getenv("META_APP_ID")
META_APP_SECRET   = os.getenv("META_APP_SECRET")
META_REDIRECT_URI = os.getenv("META_REDIRECT_URI")
GRAPH_BASE        = "https://graph.facebook.com/v19.0"

router = APIRouter()


# ──────────────────────────────────────────────
# MVP — 토큰 직접 입력으로 계정 연결
# ──────────────────────────────────────────────

@router.get("/connect", response_class=HTMLResponse)
def connect_page():
    """인플루언서가 토큰 붙여넣는 페이지"""
    return """
    <html>
    <head>
      <meta charset="utf-8">
      <title>Instagram 연결</title>
      <style>
        body { font-family: sans-serif; max-width: 600px; margin: 60px auto; padding: 0 20px; }
        h2 { color: #333; }
        .step { background: #f8f8f8; border-left: 4px solid #405DE6; padding: 12px 16px; margin: 12px 0; border-radius: 4px; }
        .step a { color: #405DE6; }
        input, button { width: 100%; padding: 12px; margin: 8px 0; font-size: 15px; box-sizing: border-box; border-radius: 6px; border: 1px solid #ddd; }
        button { background: #405DE6; color: white; border: none; cursor: pointer; font-weight: bold; }
        button:hover { background: #2d46c7; }
      </style>
    </head>
    <body>
      <h2>📱 Instagram 팔로워 트래킹 연결</h2>

      <div class="step">
        <b>Step 1.</b> 아래 링크에서 토큰 발급<br>
        <a href="https://developers.facebook.com/tools/explorer/" target="_blank">
          👉 Graph API Explorer 열기
        </a>
      </div>
      <div class="step">
        <b>Step 2.</b> 오른쪽 상단 "Generate Access Token" 클릭 → 로그인
      </div>
      <div class="step">
        <b>Step 3.</b> 발급된 토큰을 아래에 붙여넣기
      </div>

      <form method="post" action="/instagram/connect">
        <input name="name" placeholder="이름 (예: 지민뷰티)" required />
        <input name="token" placeholder="Access Token 붙여넣기" required />
        <button type="submit">연결하기</button>
      </form>
    </body>
    </html>
    """

@router.post("/connect", response_class=HTMLResponse)
def connect_submit(name: str = Form(...), token: str = Form(...)):
    """토큰 받아서 장기 토큰으로 교환 후 Supabase 저장"""
    # 1) 장기 토큰으로 교환 (60일)
    try:
        long_resp = requests.get(
            f"{GRAPH_BASE}/oauth/access_token",
            params={
                "grant_type":        "fb_exchange_token",
                "client_id":         META_APP_ID,
                "client_secret":     META_APP_SECRET,
                "fb_exchange_token": token,
            },
            timeout=10,
        )
        long_resp.raise_for_status()
        long_token = long_resp.json()["access_token"]
    except Exception as e:
        return f"<html><body><h3>❌ 토큰 오류: {e}</h3><a href='/instagram/connect'>다시 시도</a></body></html>"

    # 2) Facebook 페이지 조회
    try:
        pages_resp = requests.get(
            f"{GRAPH_BASE}/me/accounts",
            params={"access_token": long_token},
            timeout=10,
        )
        pages_resp.raise_for_status()
        pages = pages_resp.json().get("data", [])
    except Exception as e:
        return f"<html><body><h3>❌ 페이지 조회 실패: {e}</h3><a href='/instagram/connect'>다시 시도</a></body></html>"

    if not pages:
        return """<html><body>
        <h3>❌ 연결된 Facebook 페이지가 없습니다</h3>
        <p>Instagram 계정이 Facebook 페이지에 연결되어 있어야 합니다.<br>
        Instagram → 설정 → 계정 → 프로페셔널 계정으로 전환 후 다시 시도해주세요.</p>
        <a href='/instagram/connect'>다시 시도</a>
        </body></html>"""

    saved = []
    for page in pages:
        page_id    = page["id"]
        page_token = page["access_token"]

        ig_resp = requests.get(
            f"{GRAPH_BASE}/{page_id}",
            params={"fields": "instagram_business_account", "access_token": page_token},
            timeout=10,
        )
        ig_data = ig_resp.json().get("instagram_business_account")
        if not ig_data:
            continue

        ig_id = ig_data["id"]

        profile_resp = requests.get(
            f"{GRAPH_BASE}/{ig_id}",
            params={"fields": "username,followers_count,follows_count,media_count", "access_token": page_token},
            timeout=10,
        )
        profile = profile_resp.json()

        supabase.table("influencer_accounts").upsert({
            "name":             name,
            "instagram_id":     ig_id,
            "instagram_handle": profile.get("username"),
            "access_token":     page_token,
        }, on_conflict="instagram_id").execute()

        db_row = supabase.table("influencer_accounts").select("id").eq("instagram_id", ig_id).single().execute()
        if db_row.data:
            supabase.table("follower_snapshots").insert({
                "influencer_id":   db_row.data["id"],
                "followers_count": profile.get("followers_count", 0),
                "follows_count":   profile.get("follows_count"),
                "media_count":     profile.get("media_count"),
            }).execute()

        saved.append({
            "handle":    profile.get("username"),
            "followers": profile.get("followers_count", 0),
        })

    if not saved:
        return """<html><body>
        <h3>❌ Instagram 비즈니스 계정을 찾을 수 없습니다</h3>
        <p>Instagram이 Facebook 페이지에 연결된 비즈니스/크리에이터 계정이어야 합니다.</p>
        <a href='/instagram/connect'>다시 시도</a>
        </body></html>"""

    rows = "".join(f"<li>@{a['handle']} — 팔로워 {a['followers']:,}명</li>" for a in saved)
    return f"""<html><body style="font-family:sans-serif;text-align:center;padding:60px">
      <h2>✅ 연결 완료!</h2>
      <ul style="list-style:none;padding:0">{rows}</ul>
      <p>이제 팔로워 수가 자동으로 수집됩니다.</p>
    </body></html>"""


# ──────────────────────────────────────────────
# OAuth — 인스타그램 계정 연결
# ──────────────────────────────────────────────

@router.get("/oauth/connect")
def oauth_connect():
    """
    이 URL로 접속하면 Meta 로그인 페이지로 이동.
    로그인 후 자동으로 /oauth/callback 으로 돌아옴.
    """
    scope = "pages_show_list,pages_read_engagement,instagram_manage_insights,business_management"
    url = (
        f"https://www.facebook.com/v19.0/dialog/oauth"
        f"?client_id={META_APP_ID}"
        f"&redirect_uri={META_REDIRECT_URI}"
        f"&scope={scope}"
        f"&response_type=code"
    )
    return RedirectResponse(url)


@router.get("/oauth/callback")
def oauth_callback(code: str | None = None, error: str | None = None):
    """Meta OAuth 콜백 — 토큰 발급 후 Supabase에 저장"""
    if error or not code:
        raise HTTPException(status_code=400, detail=f"OAuth 실패: {error}")

    # 1) 단기 토큰 발급
    token_resp = requests.get(
        f"{GRAPH_BASE}/oauth/access_token",
        params={
            "client_id":     META_APP_ID,
            "client_secret": META_APP_SECRET,
            "redirect_uri":  META_REDIRECT_URI,
            "code":          code,
        },
        timeout=10,
    )
    token_resp.raise_for_status()
    short_token = token_resp.json()["access_token"]

    # 2) 장기 토큰으로 교환 (60일)
    long_resp = requests.get(
        f"{GRAPH_BASE}/oauth/access_token",
        params={
            "grant_type":        "fb_exchange_token",
            "client_id":         META_APP_ID,
            "client_secret":     META_APP_SECRET,
            "fb_exchange_token": short_token,
        },
        timeout=10,
    )
    long_resp.raise_for_status()
    long_token = long_resp.json()["access_token"]

    # 3) Facebook 페이지 목록 조회
    pages_resp = requests.get(
        f"{GRAPH_BASE}/me/accounts",
        params={"access_token": long_token},
        timeout=10,
    )
    pages_resp.raise_for_status()
    pages = pages_resp.json().get("data", [])

    if not pages:
        raise HTTPException(status_code=400, detail="연결된 Facebook 페이지가 없습니다. 인스타그램 비즈니스/크리에이터 계정을 Facebook 페이지에 연결해주세요.")

    saved = []
    for page in pages:
        page_id    = page["id"]
        page_token = page["access_token"]

        # 4) 페이지에 연결된 Instagram 계정 조회
        ig_resp = requests.get(
            f"{GRAPH_BASE}/{page_id}",
            params={
                "fields":       "instagram_business_account",
                "access_token": page_token,
            },
            timeout=10,
        )
        ig_data = ig_resp.json().get("instagram_business_account")
        if not ig_data:
            continue

        ig_id = ig_data["id"]

        # 5) Instagram 프로필 조회
        profile_resp = requests.get(
            f"{GRAPH_BASE}/{ig_id}",
            params={
                "fields":       "name,username,followers_count,follows_count,media_count",
                "access_token": page_token,
            },
            timeout=10,
        )
        profile_resp.raise_for_status()
        profile = profile_resp.json()

        # 6) Supabase upsert (같은 instagram_id면 토큰만 갱신)
        supabase.table("influencer_accounts").upsert({
            "name":             profile.get("name") or profile.get("username", ig_id),
            "instagram_id":     ig_id,
            "instagram_handle": profile.get("username"),
            "access_token":     page_token,
        }, on_conflict="instagram_id").execute()

        # 7) 최초 스냅샷 즉시 저장
        db_row = supabase.table("influencer_accounts") \
            .select("id") \
            .eq("instagram_id", ig_id) \
            .single() \
            .execute()

        if db_row.data:
            supabase.table("follower_snapshots").insert({
                "influencer_id":  db_row.data["id"],
                "followers_count": profile.get("followers_count", 0),
                "follows_count":   profile.get("follows_count"),
                "media_count":     profile.get("media_count"),
            }).execute()

        saved.append({
            "name":     profile.get("name") or profile.get("username"),
            "handle":   profile.get("username"),
            "followers": profile.get("followers_count"),
        })

    return HTMLResponse(f"""
    <html><body style="font-family:sans-serif;text-align:center;padding:60px">
      <h2>✅ 인스타그램 연결 완료!</h2>
      <p>연결된 계정: {len(saved)}개</p>
      <ul style="list-style:none">
        {"".join(f"<li>@{a['handle']} — 팔로워 {a['followers']:,}명</li>" for a in saved)}
      </ul>
      <p>이 창을 닫아도 됩니다.</p>
    </body></html>
    """)


# ──────────────────────────────────────────────
# 디버그
# ──────────────────────────────────────────────

@router.get("/debug")
def debug_token(token: str):
    """토큰으로 페이지/Instagram 연결 상태 확인"""
    result = {}

    # 1) 유저 정보
    me = requests.get(f"{GRAPH_BASE}/me", params={"access_token": token}, timeout=10).json()
    result["me"] = me

    # 2) 실제 부여된 권한 확인
    perms = requests.get(f"{GRAPH_BASE}/me/permissions", params={"access_token": token}, timeout=10).json()
    result["granted_permissions"] = [p["permission"] for p in perms.get("data", []) if p.get("status") == "granted"]

    # 3) 페이지 목록
    pages_resp = requests.get(f"{GRAPH_BASE}/me/accounts", params={"access_token": token}, timeout=10).json()
    result["pages"] = pages_resp

    # 3) 각 페이지에 연결된 Instagram
    ig_list = []
    for page in pages_resp.get("data", []):
        ig = requests.get(
            f"{GRAPH_BASE}/{page['id']}",
            params={"fields": "instagram_business_account", "access_token": page["access_token"]},
            timeout=10,
        ).json()
        ig_list.append({"page_id": page["id"], "page_name": page.get("name"), "instagram": ig})
    result["instagram_accounts"] = ig_list

    return result


# ──────────────────────────────────────────────
# 스케줄러에서 호출하는 함수
# ──────────────────────────────────────────────

async def collect_all_influencers():
    """활성 인플루언서 전체 팔로워 수집 — 스케줄러가 주기적으로 호출"""
    result = supabase.table("influencer_accounts") \
        .select("id, name, instagram_id, access_token") \
        .eq("is_active", True) \
        .neq("access_token", "PENDING") \
        .execute()

    influencers = result.data or []
    print(f"[수집 시작] 대상 {len(influencers)}명")

    for inf in influencers:
        res = _collect_one(inf)
        if res["status"] == "success":
            print(f"  ✓ {inf['name']} — {res['followers_count']:,}명")
        else:
            print(f"  ✗ {inf['name']} — {res['message']}")

    print("[수집 완료]")


def _collect_one(influencer: dict) -> dict:
    inf_id = influencer["id"]
    try:
        resp = requests.get(
            f"{GRAPH_BASE}/{influencer['instagram_id']}",
            params={
                "fields":       "followers_count,follows_count,media_count",
                "access_token": influencer["access_token"],
            },
            timeout=10,
        )
        resp.raise_for_status()
        stats = resp.json()

        supabase.table("follower_snapshots").insert({
            "influencer_id":   inf_id,
            "followers_count": stats["followers_count"],
            "follows_count":   stats.get("follows_count"),
            "media_count":     stats.get("media_count"),
        }).execute()

        supabase.table("collection_logs").insert({
            "influencer_id": inf_id,
            "status":  "success",
            "message": f"팔로워 {stats['followers_count']:,}명",
        }).execute()

        return {"id": inf_id, "status": "success", "followers_count": stats["followers_count"]}

    except Exception as e:
        supabase.table("collection_logs").insert({
            "influencer_id": inf_id,
            "status":  "error",
            "message": str(e),
        }).execute()
        return {"id": inf_id, "status": "error", "message": str(e)}


# ──────────────────────────────────────────────
# 아임웹에서 호출할 공개 API
# ──────────────────────────────────────────────

@router.get("/stats")
def public_stats():
    """
    아임웹 위젯/스크립트에서 호출 → 최신 팔로워 수 반환
    예시: fetch('https://your-server/instagram/stats')
    """
    result = supabase.table("influencer_accounts") \
        .select("id, name, instagram_handle, is_active") \
        .eq("is_active", True) \
        .execute()

    stats = []
    for inf in (result.data or []):
        snap = supabase.table("follower_snapshots") \
            .select("followers_count, collected_at") \
            .eq("influencer_id", inf["id"]) \
            .order("collected_at", desc=True) \
            .limit(1) \
            .execute()

        latest = snap.data[0] if snap.data else None
        stats.append({
            "name":            inf["name"],
            "handle":          inf["instagram_handle"],
            "followers_count": latest["followers_count"] if latest else None,
            "collected_at":    latest["collected_at"] if latest else None,
        })

    return {"data": stats}


@router.get("/stats/widget", response_class=HTMLResponse)
def stats_widget():
    """
    아임웹 HTML 위젯으로 직접 embed 가능한 페이지
    <iframe src="https://your-server/instagram/stats/widget"></iframe>
    """
    result = supabase.table("influencer_accounts") \
        .select("id, name, instagram_handle") \
        .eq("is_active", True) \
        .execute()

    rows = ""
    for inf in (result.data or []):
        snap = supabase.table("follower_snapshots") \
            .select("followers_count") \
            .eq("influencer_id", inf["id"]) \
            .order("collected_at", desc=True) \
            .limit(1) \
            .execute()
        count = snap.data[0]["followers_count"] if snap.data else "-"
        rows += f"""
        <tr>
          <td>@{inf['instagram_handle']}</td>
          <td>{inf['name']}</td>
          <td><strong>{count:,}</strong></td>
        </tr>""" if isinstance(count, int) else f"""
        <tr>
          <td>@{inf['instagram_handle']}</td>
          <td>{inf['name']}</td>
          <td>-</td>
        </tr>"""

    return f"""
    <html>
    <head>
      <meta charset="utf-8">
      <style>
        body {{ font-family: sans-serif; margin: 0; padding: 16px; }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 8px 12px; border-bottom: 1px solid #eee; text-align: left; }}
        th {{ background: #f5f5f5; font-size: 12px; color: #888; }}
      </style>
    </head>
    <body>
      <table>
        <thead><tr><th>계정</th><th>이름</th><th>팔로워</th></tr></thead>
        <tbody>{rows}</tbody>
      </table>
    </body>
    </html>
    """


# ──────────────────────────────────────────────
# 관리용 엔드포인트
# ──────────────────────────────────────────────

@router.get("/")
def list_influencers():
    result = supabase.table("influencer_accounts") \
        .select("id, name, instagram_handle, is_active, created_at") \
        .order("created_at", desc=True) \
        .execute()
    return {"data": result.data}


@router.delete("/{influencer_id}")
def delete_influencer(influencer_id: str):
    supabase.table("influencer_accounts") \
        .update({"is_active": False}) \
        .eq("id", influencer_id) \
        .execute()
    return {"message": "비활성화 완료"}


@router.post("/collect")
async def trigger_collect():
    """수동으로 전체 수집 실행"""
    await collect_all_influencers()
    return {"message": "수집 완료"}


@router.get("/{influencer_id}/snapshots")
def get_snapshots(influencer_id: str, limit: int = 30):
    result = supabase.table("follower_snapshots") \
        .select("followers_count, follows_count, media_count, collected_at") \
        .eq("influencer_id", influencer_id) \
        .order("collected_at", desc=True) \
        .limit(limit) \
        .execute()
    return {"data": result.data}
