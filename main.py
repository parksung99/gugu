import os
from pathlib import Path
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from supabase import create_client, Client
from dotenv import load_dotenv

# ✅ .env 로드 (main.py 기준 상대경로)
load_dotenv(dotenv_path=Path(__file__).parent / ".env")

# ✅ .env 키 이름과 똑같이!
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
COLLECT_INTERVAL_MINUTES = int(os.getenv("COLLECT_INTERVAL_MINUTES", "60"))

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
scheduler = AsyncIOScheduler(timezone="Asia/Seoul")

from routers import instagram, delivery

@asynccontextmanager
async def lifespan(app: FastAPI):
    scheduler.add_job(
        instagram.collect_all_influencers,
        trigger=IntervalTrigger(minutes=COLLECT_INTERVAL_MINUTES),
        id="collect_followers",
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc),
    )
    scheduler.start()
    print(f"✓ 스케줄러 시작 — {COLLECT_INTERVAL_MINUTES}분마다 수집")
    yield
    scheduler.shutdown()

app = FastAPI(title="GONGU API Server", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(instagram.router, prefix="/instagram", tags=["Instagram"])
app.include_router(delivery.router, prefix="/delivery", tags=["Delivery"])

# 정적 파일 마운트 (HTML 페이지들)
static_dir = Path(__file__).parent / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

@app.get("/", response_class=HTMLResponse)
async def serve_index():
    """홈페이지 서빙"""
    index_path = Path(__file__).parent / "static" / "index.html"
    if index_path.exists():
        with open(index_path, "r", encoding="utf-8") as f:
            return f.read()
    return {"status": "running", "service": "GUGU - 인플루언서 마켓"}

@app.get("/health")
async def health():
    next_run = scheduler.get_job("collect_followers").next_run_time
    return {
        "status": "ok",
        "next_collection": next_run.isoformat() if next_run else None,
    }

@app.get("/{page}", response_class=HTMLResponse)
async def serve_page(page: str):
    """동적 페이지 서빙 (정적 HTML 파일)"""
    static_dir = Path(__file__).parent / "static"
    page_file = static_dir / f"{page}.html"

    # .html 확장자가 없으면 추가
    if not page_file.exists():
        page_file = static_dir / f"{page}.html"

    if page_file.exists():
        with open(page_file, "r", encoding="utf-8") as f:
            return f.read()

    # 404 페이지
    not_found = static_dir / "404.html"
    if not_found.exists():
        with open(not_found, "r", encoding="utf-8") as f:
            return f.read()

    return "<html><body><h1>404 - 페이지를 찾을 수 없습니다</h1></body></html>"

@app.get("/privacy", response_class=HTMLResponse)
async def privacy():
    return """
    <html><head><meta charset="utf-8"><title>개인정보처리방침</title></head>
    <body style="font-family:sans-serif;max-width:800px;margin:60px auto;padding:0 20px">
      <h1>개인정보처리방침</h1>
      <p>본 서비스(GONGU)는 Instagram Graph API를 통해 공개된 팔로워 수 데이터만 수집합니다.</p>
      <h2>수집 항목</h2>
      <ul>
        <li>Instagram 계정 ID, 사용자명</li>
        <li>팔로워 수, 팔로잉 수, 게시물 수 (공개 데이터)</li>
      </ul>
      <h2>수집 목적</h2>
      <p>인플루언서 팔로워 현황 모니터링</p>
      <h2>보유 기간</h2>
      <p>서비스 해지 시까지</p>
      <h2>문의</h2>
      <p>pkcompany0304@gmail.com</p>
    </body></html>
    """

@app.get("/data-deletion", response_class=HTMLResponse)
async def data_deletion():
    return """
    <html><head><meta charset="utf-8"><title>데이터 삭제</title></head>
    <body style="font-family:sans-serif;max-width:800px;margin:60px auto;padding:0 20px">
      <h1>데이터 삭제 요청</h1>
      <p>수집된 데이터 삭제를 원하시면 아래 이메일로 요청해주세요.</p>
      <p><strong>pkcompany0304@gmail.com</strong></p>
      <p>요청 후 7일 이내에 모든 데이터를 삭제합니다.</p>
    </body></html>
    """