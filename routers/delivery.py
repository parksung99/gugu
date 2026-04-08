import os
import requests
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
from supabase import create_client, Client
from dotenv import load_dotenv

# ✅ .env 로드
load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env")

# ✅ .env 키 이름과 똑같이!
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

IAMWEB_TOKEN = os.getenv("IAMWEB_ACCESS_TOKEN")
SWEETTRACKER_KEY = os.getenv("SWEETTRACKER_API_KEY")

router = APIRouter()

COURIER_CODES = {
    "CJ대한통운": "04",
    "한진택배": "05",
    "롯데택배": "08",
    "우체국택배": "01",
    "로젠택배": "06",
    "카카오": "90",
}

class UpdateTrackingRequest(BaseModel):
    tracking_number: str
    courier_code: str
    courier_name: str

class UpdateStatusRequest(BaseModel):
    status: str

@router.get("/")
def get_orders():
    result = supabase.table("orders") \
        .select("*") \
        .order("created_at", desc=True) \
        .execute()
    return {"data": result.data}

@router.get("/user/{email}")
def get_orders_by_email(email: str):
    result = supabase.table("orders") \
        .select("*") \
        .eq("user_email", email) \
        .order("created_at", desc=True) \
        .execute()
    return {"data": result.data}

@router.get("/{order_id}")
def get_order(order_id: str):
    result = supabase.table("orders") \
        .select("*") \
        .eq("id", order_id) \
        .single() \
        .execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")
    return {"data": result.data}

@router.post("/sync")
def sync_orders_from_iamweb():
    response = requests.get(
        "https://api.iamweb.co.kr/v2/order/list",
        headers={"access_token": IAMWEB_TOKEN}
    )
    if response.status_code != 200:
        raise HTTPException(status_code=400, detail="아임웹 API 오류")

    iamweb_orders = response.json().get("list", [])
    saved = 0
    skipped = 0

    for order in iamweb_orders:
        iamweb_order_id = str(order.get("order_no"))
        existing = supabase.table("orders") \
            .select("id") \
            .eq("iamweb_order_id", iamweb_order_id) \
            .execute()
        if existing.data:
            skipped += 1
            continue
        supabase.table("orders").insert({
            "iamweb_order_id": iamweb_order_id,
            "user_email": order.get("buyer_email"),
            "product_name": order.get("product_name"),
            "status": "주문접수",
        }).execute()
        saved += 1

    return {"message": "동기화 완료", "saved": saved, "skipped": skipped}

@router.patch("/{order_id}/tracking")
def update_tracking(order_id: str, req: UpdateTrackingRequest):
    result = supabase.table("orders").update({
        "tracking_number": req.tracking_number,
        "courier_code": req.courier_code,
        "courier_name": req.courier_name,
        "status": "배송중",
    }).eq("id", order_id).execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")
    return {"message": "송장번호 등록 완료", "data": result.data[0]}

@router.patch("/{order_id}/status")
def update_status(order_id: str, req: UpdateStatusRequest):
    allowed = ["주문접수", "배송준비", "배송중", "배송완료"]
    if req.status not in allowed:
        raise HTTPException(status_code=400, detail=f"허용된 상태값: {allowed}")
    result = supabase.table("orders").update({
        "status": req.status,
    }).eq("id", order_id).execute()
    return {"message": f"상태 변경 완료 → {req.status}", "data": result.data[0]}

@router.get("/{order_id}/tracking")
def get_tracking(order_id: str):
    result = supabase.table("orders") \
        .select("tracking_number, courier_code, courier_name, status") \
        .eq("id", order_id) \
        .single() \
        .execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")

    order = result.data
    tracking_number = order.get("tracking_number")
    courier_code = order.get("courier_code")

    if not tracking_number:
        raise HTTPException(status_code=400, detail="아직 송장번호가 없습니다")

    response = requests.get(
        "https://info.sweettracker.co.kr/api/v1/trackingInfo",
        params={
            "t_key": SWEETTRACKER_KEY,
            "t_code": courier_code,
            "t_invoice": tracking_number,
        }
    )
    if response.status_code != 200:
        raise HTTPException(status_code=400, detail="배송 추적 API 오류")

    tracking_data = response.json()
    return {
        "order_id": order_id,
        "courier_name": order.get("courier_name"),
        "tracking_number": tracking_number,
        "current_status": order.get("status"),
        "tracking_details": tracking_data.get("trackingDetails", []),
        "is_complete": tracking_data.get("complete", False),
    }


class CreateTestOrderRequest(BaseModel):
    product_name: str = "테스트 상품"
    user_email: str = "test@example.com"
    tracking_number: str = ""
    courier_code: str = "04"
    courier_name: str = "CJ대한통운"

@router.get("/test", response_class=HTMLResponse)
def test_dashboard():
    api_base = os.getenv("PUBLIC_URL", "")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <title>배송 파이프라인 테스트</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Apple SD Gothic Neo', sans-serif; background: #f5f5f5; padding: 30px; }}
    h1 {{ font-size: 22px; margin-bottom: 24px; color: #111; }}
    h2 {{ font-size: 16px; margin-bottom: 12px; color: #333; }}
    .section {{ background: #fff; border-radius: 12px; padding: 20px; margin-bottom: 20px; box-shadow: 0 1px 4px rgba(0,0,0,.08); }}
    .status-row {{ display: flex; align-items: center; gap: 10px; padding: 8px 0; border-bottom: 1px solid #f0f0f0; font-size: 14px; }}
    .status-row:last-child {{ border-bottom: none; }}
    .dot {{ width: 10px; height: 10px; border-radius: 50%; flex-shrink: 0; }}
    .dot.ok {{ background: #22c55e; }}
    .dot.err {{ background: #ef4444; }}
    .dot.loading {{ background: #d1d5db; animation: pulse 1s infinite; }}
    @keyframes pulse {{ 0%,100%{{opacity:1}} 50%{{opacity:.3}} }}
    label {{ font-size: 13px; color: #555; display: block; margin-bottom: 4px; margin-top: 12px; }}
    input, select {{ width: 100%; padding: 8px 10px; border: 1px solid #ddd; border-radius: 6px; font-size: 14px; outline: none; }}
    input:focus, select:focus {{ border-color: #111; }}
    .btn {{ margin-top: 12px; padding: 9px 18px; border: none; border-radius: 6px; font-size: 14px; font-weight: bold; cursor: pointer; }}
    .btn-dark {{ background: #111; color: #fff; }}
    .btn-red {{ background: #ef4444; color: #fff; }}
    .btn-blue {{ background: #2563eb; color: #fff; }}
    .result {{ margin-top: 12px; padding: 12px; background: #f8f9fa; border-radius: 6px; font-size: 13px; font-family: monospace; white-space: pre-wrap; max-height: 250px; overflow-y: auto; }}
    .order-row {{ padding: 10px; border: 1px solid #eee; border-radius: 8px; margin-top: 8px; font-size: 13px; }}
    .order-row strong {{ font-size: 14px; }}
    .badge {{ display: inline-block; font-size: 11px; padding: 2px 8px; border-radius: 20px; font-weight: bold; margin-left: 6px; }}
    .badge-배송중 {{ background:#cfe2ff; color:#0a58ca; }}
    .badge-주문접수 {{ background:#f0f0f0; color:#555; }}
    .badge-배송완료 {{ background:#d1e7dd; color:#0a3622; }}
    iframe {{ width: 100%; height: 400px; border: 1px solid #eee; border-radius: 8px; margin-top: 12px; }}
    .row {{ display: flex; gap: 10px; }}
    .row input {{ flex: 1; }}
  </style>
</head>
<body>
  <h1>🚚 배송 파이프라인 테스트</h1>

  <!-- 1. API 연결 상태 -->
  <div class="section">
    <h2>① API 연결 상태</h2>
    <div id="status-list">
      <div class="status-row"><div class="dot loading" id="dot-supabase"></div><span id="txt-supabase">Supabase 확인 중...</span></div>
      <div class="status-row"><div class="dot loading" id="dot-sweettracker"></div><span id="txt-sweettracker">Sweettracker 확인 중...</span></div>
      <div class="status-row"><div class="dot loading" id="dot-iamweb"></div><span id="txt-iamweb">아임웹 확인 중...</span></div>
    </div>
  </div>

  <!-- 2. Sweettracker 직접 테스트 -->
  <div class="section">
    <h2>② Sweettracker 직접 테스트 (실제 송장번호)</h2>
    <label>택배사</label>
    <select id="st-courier">
      <option value="04">CJ대한통운 (04)</option>
      <option value="05">한진택배 (05)</option>
      <option value="08">롯데택배 (08)</option>
      <option value="01">우체국택배 (01)</option>
      <option value="06">로젠택배 (06)</option>
    </select>
    <label>송장번호</label>
    <input id="st-invoice" placeholder="예: 582031234567" />
    <button class="btn btn-blue" onclick="testSweettracker()">조회</button>
    <div id="st-result" class="result" style="display:none"></div>
  </div>

  <!-- 3. 테스트 주문 생성 -->
  <div class="section">
    <h2>③ 가짜 주문 생성 (Supabase 직접 삽입)</h2>
    <label>이메일</label>
    <input id="order-email" value="test@test.com" />
    <label>상품명</label>
    <input id="order-product" value="테스트 상품" />
    <label>송장번호 (있으면 배송중으로 생성, 없으면 주문접수)</label>
    <div class="row">
      <input id="order-invoice" placeholder="송장번호 (선택)" />
      <select id="order-courier">
        <option value="04">CJ대한통운</option>
        <option value="05">한진택배</option>
        <option value="08">롯데택배</option>
        <option value="01">우체국택배</option>
        <option value="06">로젠택배</option>
      </select>
    </div>
    <button class="btn btn-dark" onclick="createTestOrder()">주문 생성</button>
    <div id="create-result" class="result" style="display:none"></div>
  </div>

  <!-- 4. DB 주문 목록 -->
  <div class="section">
    <h2>④ DB 주문 목록</h2>
    <button class="btn btn-dark" onclick="loadOrders()" style="margin-bottom:10px">새로고침</button>
    <div id="order-list"><div style="color:#999;font-size:13px">로딩 중...</div></div>
  </div>

  <!-- 5. 위젯 미리보기 -->
  <div class="section">
    <h2>⑤ 아임웹 위젯 미리보기</h2>
    <label>이메일로 위젯 테스트</label>
    <div class="row">
      <input id="widget-email" value="test@test.com" />
      <button class="btn btn-dark" onclick="loadWidget()" style="margin-top:0;flex-shrink:0">미리보기</button>
    </div>
    <iframe id="widget-frame" src="{api_base}/delivery/widget/orders?email=test@test.com"></iframe>
  </div>

  <script>
    const API = "{api_base}";
    const COURIER_NAMES = {{"04":"CJ대한통운","05":"한진택배","08":"롯데택배","01":"우체국택배","06":"로젠택배"}};

    // ① API 상태 체크
    async function checkStatus() {{
      // Supabase
      try {{
        const r = await fetch(API + '/delivery/');
        if (r.ok) {{ setDot('supabase', true, 'Supabase ✅ 연결됨'); }}
        else throw new Error(r.status);
      }} catch(e) {{ setDot('supabase', false, 'Supabase ❌ 연결 실패: ' + e.message); }}

      // Sweettracker (빈 송장번호로 API 키 유효성만 확인)
      try {{
        const r = await fetch(`${{API}}/delivery/test/sweettracker-ping`);
        const j = await r.json();
        if (j.key_valid) setDot('sweettracker', true, 'Sweettracker ✅ API 키 유효');
        else setDot('sweettracker', false, 'Sweettracker ❌ API 키 오류: ' + j.detail);
      }} catch(e) {{ setDot('sweettracker', false, 'Sweettracker ❌ 연결 실패'); }}

      // 아임웹
      try {{
        const r = await fetch(`${{API}}/delivery/test/iamweb-ping`);
        const j = await r.json();
        if (j.ok) setDot('iamweb', true, `아임웹 ✅ 연결됨 (주문 ${{j.count}}건)`);
        else setDot('iamweb', false, '아임웹 ❌ 토큰 오류: ' + j.detail);
      }} catch(e) {{ setDot('iamweb', false, '아임웹 ❌ 연결 실패'); }}
    }}

    function setDot(name, ok, text) {{
      document.getElementById('dot-' + name).className = 'dot ' + (ok ? 'ok' : 'err');
      document.getElementById('txt-' + name).textContent = text;
    }}

    // ② Sweettracker 테스트
    async function testSweettracker() {{
      const code = document.getElementById('st-courier').value;
      const invoice = document.getElementById('st-invoice').value.trim();
      if (!invoice) {{ alert('송장번호를 입력하세요'); return; }}
      const el = document.getElementById('st-result');
      el.style.display = 'block';
      el.textContent = '조회 중...';
      try {{
        const r = await fetch(`${{API}}/delivery/test/track?courier_code=${{code}}&tracking_number=${{invoice}}`);
        const j = await r.json();
        el.textContent = JSON.stringify(j, null, 2);
      }} catch(e) {{ el.textContent = '오류: ' + e.message; }}
    }}

    // ③ 테스트 주문 생성
    async function createTestOrder() {{
      const email = document.getElementById('order-email').value.trim();
      const product = document.getElementById('order-product').value.trim();
      const invoice = document.getElementById('order-invoice').value.trim();
      const courierCode = document.getElementById('order-courier').value;
      const courierName = COURIER_NAMES[courierCode];
      const el = document.getElementById('create-result');
      el.style.display = 'block';
      el.textContent = '생성 중...';
      try {{
        const r = await fetch(API + '/delivery/test/create-order', {{
          method: 'POST',
          headers: {{'Content-Type': 'application/json'}},
          body: JSON.stringify({{
            user_email: email,
            product_name: product,
            tracking_number: invoice,
            courier_code: invoice ? courierCode : '',
            courier_name: invoice ? courierName : '',
          }})
        }});
        const j = await r.json();
        el.textContent = JSON.stringify(j, null, 2);
        loadOrders();
      }} catch(e) {{ el.textContent = '오류: ' + e.message; }}
    }}

    // ④ 주문 목록
    async function loadOrders() {{
      const el = document.getElementById('order-list');
      try {{
        const r = await fetch(API + '/delivery/');
        const j = await r.json();
        const orders = j.data || [];
        if (!orders.length) {{ el.innerHTML = '<div style="color:#999;font-size:13px">주문 없음</div>'; return; }}
        el.innerHTML = orders.slice(0, 20).map(o => `
          <div class="order-row">
            <strong>${{o.product_name || '(상품명 없음)'}}</strong>
            <span class="badge badge-${{o.status}}">${{o.status}}</span><br>
            <span style="color:#888">ID: ${{o.id}} | 이메일: ${{o.user_email}}</span><br>
            ${{o.tracking_number
              ? `<span style="color:#2563eb">[${{o.courier_name}}] ${{o.tracking_number}}</span>
                 <a href="https://info.sweettracker.co.kr/tracking/5?t_key=RnW6TkzNPmqt1AkcSS7yMA&t_code=${{o.courier_code}}&t_invoice=${{o.tracking_number}}" target="_blank" style="margin-left:8px;font-size:12px;color:#2563eb">추적 링크 ↗</a>`
              : '<span style="color:#999">송장 없음</span>'
            }}
            <button onclick="deleteOrder('${{o.id}}')" style="float:right;background:none;border:none;color:#ef4444;cursor:pointer;font-size:12px">삭제</button>
          </div>
        `).join('');
      }} catch(e) {{ el.innerHTML = '<div style="color:#ef4444;font-size:13px">불러오기 실패</div>'; }}
    }}

    async function deleteOrder(id) {{
      if (!confirm('삭제할까요?')) return;
      await fetch(API + '/delivery/test/order/' + id, {{method: 'DELETE'}});
      loadOrders();
    }}

    // ⑤ 위젯 미리보기
    function loadWidget() {{
      const email = document.getElementById('widget-email').value.trim();
      document.getElementById('widget-frame').src = API + '/delivery/widget/orders?email=' + encodeURIComponent(email);
    }}

    checkStatus();
    loadOrders();
  </script>
</body>
</html>"""

@router.get("/test/sweettracker-ping")
def test_sweettracker_ping():
    """Sweettracker API 키 유효성 확인 (빈 송장번호로 응답 형태 체크)"""
    try:
        response = requests.get(
            "https://info.sweettracker.co.kr/api/v1/trackingInfo",
            params={"t_key": SWEETTRACKER_KEY, "t_code": "04", "t_invoice": "000000000000"},
            timeout=5,
        )
        data = response.json()
        # 잘못된 키면 status가 "400" 또는 msg에 특정 오류
        if response.status_code == 200 and "msg" in data:
            msg = data.get("msg", "")
            if "인증" in msg or "API" in msg or "key" in msg.lower():
                return {"key_valid": False, "detail": msg}
        return {"key_valid": True, "raw": data}
    except Exception as e:
        return {"key_valid": False, "detail": str(e)}

@router.get("/test/iamweb-ping")
def test_iamweb_ping():
    """아임웹 토큰 유효성 확인"""
    try:
        response = requests.get(
            "https://api.iamweb.co.kr/v2/order/list",
            headers={"access_token": IAMWEB_TOKEN},
            params={"limit": 1},
            timeout=5,
        )
        if response.status_code == 200:
            data = response.json()
            count = data.get("totalCount", len(data.get("list", [])))
            return {"ok": True, "count": count}
        return {"ok": False, "detail": f"HTTP {response.status_code}: {response.text[:200]}"}
    except Exception as e:
        return {"ok": False, "detail": str(e)}

@router.get("/test/track")
def test_track_direct(courier_code: str, tracking_number: str):
    """Sweettracker로 송장번호 직접 조회 (DB 없이)"""
    response = requests.get(
        "https://info.sweettracker.co.kr/api/v1/trackingInfo",
        params={"t_key": SWEETTRACKER_KEY, "t_code": courier_code, "t_invoice": tracking_number},
        timeout=10,
    )
    return response.json()

@router.post("/test/create-order")
def test_create_order(req: CreateTestOrderRequest):
    """테스트용 가짜 주문을 Supabase에 직접 삽입"""
    import uuid
    data = {
        "iamweb_order_id": f"TEST-{uuid.uuid4().hex[:8].upper()}",
        "user_email": req.user_email,
        "product_name": req.product_name,
        "status": "배송중" if req.tracking_number else "주문접수",
    }
    if req.tracking_number:
        data["tracking_number"] = req.tracking_number
        data["courier_code"] = req.courier_code
        data["courier_name"] = req.courier_name
    result = supabase.table("orders").insert(data).execute()
    return {"message": "테스트 주문 생성 완료", "data": result.data[0] if result.data else {}}

@router.delete("/test/order/{order_id}")
def test_delete_order(order_id: str):
    """테스트 주문 삭제"""
    supabase.table("orders").delete().eq("id", order_id).execute()
    return {"message": f"주문 {order_id} 삭제 완료"}

@router.get("/widget/order/{order_id}", response_class=HTMLResponse)
def order_tracking_widget(order_id: str):
    """
    개별 주문의 배송 추적 위젯 (아임웹 주문 상세 페이지에 삽입).
    아임웹 주문 상세 페이지 → HTML 커스터마이징 → 아래 코드 삽입:
    <iframe src="https://your-server/delivery/widget/order/[주문ID]" style="width:100%;border:none;min-height:450px;"></iframe>
    """
    try:
        order_result = supabase.table("orders") \
            .select("*") \
            .eq("id", order_id) \
            .single() \
            .execute()

        if not order_result.data:
            return "<html><head><meta charset=\"utf-8\"></head><body style=\"font-family:sans-serif;padding:20px;color:#999;background:#0f0f0f;min-height:200px;display:flex;align-items:center;justify-content:center\">주문을 찾을 수 없습니다</body></html>"

        order = order_result.data
        tracking_data = {}
        if order.get("tracking_number"):
            try:
                response = requests.get(
                    "https://info.sweettracker.co.kr/api/v1/trackingInfo",
                    params={
                        "t_key": SWEETTRACKER_KEY,
                        "t_code": order.get("courier_code"),
                        "t_invoice": order.get("tracking_number"),
                    },
                    timeout=5,
                )
                if response.status_code == 200:
                    tracking_data = response.json()
            except:
                pass

        status = order.get("status", "주문접수")
        status_list = ["주문접수", "배송준비", "배송중", "배송완료"]
        try:
            current_step = status_list.index(status)
        except:
            current_step = 0

        tracking_details = tracking_data.get("trackingDetails", [])
        order_id_display = order.get('iamweb_order_id', order.get('id', 'N/A'))[:16]
        order_date = order.get('created_at', '').split('T')[0] if order.get('created_at') else ''
        tracking_link = f"https://info.sweettracker.co.kr/tracking/5?t_key=RnW6TkzNPmqt1AkcSS7yMA&t_code={order.get('courier_code','04')}&t_invoice={order.get('tracking_number','')}"

        # 진행 단계 HTML 생성
        progress_steps = ""
        for i in range(len(status_list)):
            dot_class = "done" if i < current_step else "active" if i == current_step else ""
            dot_text = "✓" if i < current_step else "●" if i == current_step else str(i + 1)
            progress_steps += f'<div class="progress-step"><div class="progress-dot {dot_class}">{dot_text}</div><div class="progress-label-step">{status_list[i]}</div></div>'

        # 추적 상세 HTML 생성
        tracking_html = ""
        if tracking_details:
            for d in tracking_details[-5:]:
                tracking_html += f'<div class="tracking-detail"><div class="tracking-detail-time">{d.get("timeString", "N/A")}</div><div class="tracking-detail-status">{d.get("kind", "N/A")}</div><div class="tracking-detail-place">{d.get("where", "N/A")}</div></div>'
        else:
            tracking_html = '<div class="empty-tracking">아직 배송 정보가 없습니다</div>'

        action_button = f'<a href="{tracking_link}" target="_blank" class="btn btn-primary">배송조회</a>' if order.get('tracking_number') else '<button class="btn btn-secondary" disabled>배송준비중</button>'
        tracking_link_badge = f'<a href="{tracking_link}" target="_blank" class="tracking-link">배송추적 ↗</a>' if order.get('tracking_number') else ''

        html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>배송 추적</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{ font-family: 'Apple SD Gothic Neo', 'Segoe UI', sans-serif; background: #0f0f0f; padding: 20px; color: #fff; }}
    .container {{ max-width: 500px; }}

    .header {{ display: flex; justify-content: space-between; align-items: flex-start; margin-bottom: 20px; padding-bottom: 16px; border-bottom: 1px solid #333; gap: 16px; }}
    .header-left {{ flex: 1; }}
    .header-left h2 {{ font-size: 12px; color: #999; margin-bottom: 4px; text-transform: uppercase; letter-spacing: 0.5px; }}
    .header-left .order-id {{ font-size: 14px; color: #fff; font-weight: 500; }}
    .header-left .order-date {{ font-size: 12px; color: #666; margin-top: 4px; }}
    .header-right {{ text-align: right; }}
    .status-badge {{ display: inline-block; background: #ef4444; color: #fff; padding: 6px 12px; border-radius: 4px; font-size: 12px; font-weight: bold; margin-bottom: 8px; }}
    .tracking-link {{ font-size: 12px; color: #2563eb; text-decoration: none; }}
    .tracking-link:hover {{ text-decoration: underline; }}

    .product-section {{ background: #1a1a1a; border-radius: 8px; padding: 16px; margin-bottom: 20px; }}
    .product {{ display: flex; gap: 12px; }}
    .product-image {{ width: 60px; height: 60px; background: linear-gradient(135deg, #333 0%, #222 100%); border-radius: 6px; flex-shrink: 0; }}
    .product-info {{ flex: 1; min-width: 0; }}
    .product-name {{ font-size: 14px; font-weight: 500; margin-bottom: 4px; word-break: break-word; }}
    .product-detail {{ font-size: 12px; color: #999; margin-bottom: 2px; }}
    .product-tracking {{ font-size: 12px; color: #2563eb; margin-top: 6px; }}

    .progress-section {{ margin-bottom: 24px; }}
    .progress-label {{ font-size: 12px; color: #999; margin-bottom: 12px; text-transform: uppercase; letter-spacing: 0.5px; }}

    .progress-bar {{ display: flex; justify-content: space-between; position: relative; margin-bottom: 20px; }}
    .progress-line {{ position: absolute; top: 14px; left: 30px; right: 30px; height: 2px; background: #333; }}
    .progress-step {{ display: flex; flex-direction: column; align-items: center; gap: 8px; position: relative; z-index: 1; flex: 1; }}
    .progress-dot {{ width: 30px; height: 30px; border-radius: 50%; background: #333; border: 2px solid #333; display: flex; align-items: center; justify-content: center; font-weight: bold; font-size: 11px; flex-shrink: 0; }}
    .progress-dot.active {{ background: #ef4444; border-color: #ef4444; color: #fff; }}
    .progress-dot.done {{ background: #22c55e; border-color: #22c55e; color: #fff; }}
    .progress-label-step {{ font-size: 10px; color: #666; text-align: center; width: 55px; word-break: break-word; }}

    .tracking-detail {{ background: #1a1a1a; border-radius: 6px; padding: 12px; margin-bottom: 10px; font-size: 12px; border-left: 3px solid #2563eb; }}
    .tracking-detail-time {{ color: #999; margin-bottom: 4px; font-size: 11px; }}
    .tracking-detail-status {{ color: #fff; font-weight: 500; margin-bottom: 4px; }}
    .tracking-detail-place {{ color: #ccc; font-size: 11px; }}

    .action-buttons {{ display: flex; gap: 8px; }}
    .btn {{ flex: 1; padding: 10px; border: none; border-radius: 6px; font-size: 13px; font-weight: 500; cursor: pointer; text-decoration: none; text-align: center; transition: opacity 0.2s; }}
    .btn-primary {{ background: #ef4444; color: #fff; }}
    .btn-primary:hover {{ opacity: 0.9; }}
    .btn-secondary {{ background: #333; color: #999; border: 1px solid #555; }}
    .btn-secondary:hover {{ background: #444; }}
    .btn:disabled {{ opacity: 0.5; cursor: not-allowed; }}

    .empty-tracking {{ text-align: center; padding: 20px; color: #999; font-size: 13px; background: #1a1a1a; border-radius: 6px; margin-bottom: 20px; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div class="header-left">
        <h2>주문번호</h2>
        <div class="order-id">{order_id_display}</div>
        <div class="order-date">{order_date}</div>
      </div>
      <div class="header-right">
        <div class="status-badge">{status}</div>
        {tracking_link_badge}
      </div>
    </div>

    <div class="product-section">
      <div class="product">
        <div class="product-image"></div>
        <div class="product-info">
          <div class="product-name">{order.get('product_name', '상품명 없음')}</div>
          {f'<div class="product-detail">{order.get("courier_name", "")}</div>' if order.get('courier_name') else ''}
          {f'<div class="product-tracking">📦 {order.get("tracking_number", "")}</div>' if order.get('tracking_number') else '<div class="product-detail" style="color:#666">송장번호 미등록</div>'}
        </div>
      </div>
    </div>

    <div class="progress-section">
      <div class="progress-label">배송 진행률</div>
      <div class="progress-bar">
        <div class="progress-line"></div>
        {progress_steps}
      </div>
    </div>

    <div>
      <div class="progress-label">배송 상세</div>
      {tracking_html}
    </div>

    <div class="action-buttons">
      {action_button}
      <button class="btn btn-secondary" onclick="window.parent.postMessage({{'action':'support'}}, '*')">고객센터</button>
    </div>
  </div>
</body>
</html>"""
        return html

    except Exception as e:
        return f"<html><head><meta charset=\"utf-8\"></head><body style=\"font-family:sans-serif;padding:20px;color:#ef4444;background:#0f0f0f\">오류: {str(e)[:100]}</body></html>"

@router.get("/widget/orders", response_class=HTMLResponse)
def orders_widget():
    """
    아임웹 마이페이지에 삽입할 위젯.
    아임웹 로그인 회원 이메일을 자동으로 가져와서 주문 현황을 표시함.

    아임웹 HTML 위젯에 아래 코드 삽입:
    <iframe src="https://your-server/delivery/widget/orders" style="width:100%;border:none;min-height:400px"></iframe>
    """
    api_base = os.getenv("PUBLIC_URL", "")
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <meta charset="utf-8">
      <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{ font-family: 'Apple SD Gothic Neo', sans-serif; padding: 20px; background: #fff; }}
        h3 {{ font-size: 16px; margin-bottom: 16px; color: #111; }}
        .order-card {{
          border: 1px solid #eee; border-radius: 10px;
          padding: 16px; margin-bottom: 12px;
        }}
        .order-header {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }}
        .product-name {{ font-weight: bold; font-size: 14px; }}
        .badge {{
          font-size: 12px; padding: 3px 10px; border-radius: 20px;
          font-weight: bold;
        }}
        .badge-주문접수 {{ background:#f0f0f0; color:#555; }}
        .badge-배송준비 {{ background:#fff3cd; color:#856404; }}
        .badge-배송중  {{ background:#cfe2ff; color:#0a58ca; }}
        .badge-배송완료 {{ background:#d1e7dd; color:#0a3622; }}
        .order-info {{ font-size: 13px; color: #666; margin-top: 6px; }}
        .tracking-btn {{
          margin-top: 10px; padding: 7px 14px; font-size: 13px;
          background: #111; color: #fff; border: none; border-radius: 6px;
          cursor: pointer; text-decoration: none; display: inline-block;
        }}
        .empty {{ text-align: center; color: #999; padding: 40px 0; font-size: 14px; }}
        #login-msg {{ text-align: center; color: #999; padding: 40px 0; font-size: 14px; }}
      </style>
    </head>
    <body>
      <h3>📦 나의 주문 현황</h3>
      <div id="content"><div class="empty">로딩 중...</div></div>

      <script>
        const API = "{api_base}";

        // 아임웹 로그인 회원 이메일 가져오기
        function getIamwebEmail() {{
          try {{
            // 아임웹 회원 정보 전역 변수
            if (window.parent && window.parent.document) {{
              const emailEl = window.parent.document.querySelector('[data-member-email]');
              if (emailEl) return emailEl.dataset.memberEmail;
            }}
            // 아임웹 쿠키에서 추출
            const match = document.cookie.match(/member_email=([^;]+)/);
            if (match) return decodeURIComponent(match[1]);
            // URL 파라미터로 전달된 경우
            const params = new URLSearchParams(window.location.search);
            if (params.get('email')) return params.get('email');
          }} catch(e) {{}}
          return null;
        }}

        async function loadOrders(email) {{
          const res = await fetch(API + '/delivery/user/' + encodeURIComponent(email));
          const json = await res.json();
          return json.data || [];
        }}

        function statusBadge(status) {{
          return `<span class="badge badge-${{status}}">${{status}}</span>`;
        }}

        function renderOrders(orders) {{
          if (!orders.length) {{
            return '<div class="empty">주문 내역이 없습니다.</div>';
          }}
          return orders.map(o => `
            <div class="order-card">
              <div class="order-header">
                <span class="product-name">${{o.product_name || '상품명 없음'}}</span>
                ${{statusBadge(o.status)}}
              </div>
              <div class="order-info">
                주문번호: ${{o.iamweb_order_id || o.id}}<br>
                ${{o.courier_name ? `택배사: ${{o.courier_name}} | 송장: ${{o.tracking_number}}` : '송장번호 미등록'}}
              </div>
              ${{o.tracking_number ? `<a class="tracking-btn" href="https://info.sweettracker.co.kr/tracking/5?t_key=RnW6TkzNPmqt1AkcSS7yMA&t_code=${{o.courier_code}}&t_invoice=${{o.tracking_number}}" target="_blank">배송 추적</a>` : ''}}
            </div>
          `).join('');
        }}

        async function init() {{
          const email = getIamwebEmail();
          if (!email) {{
            document.getElementById('content').innerHTML =
              '<div id="login-msg">로그인 후 주문 현황을 확인할 수 있습니다.</div>';
            return;
          }}
          try {{
            const orders = await loadOrders(email);
            document.getElementById('content').innerHTML = renderOrders(orders);
          }} catch(e) {{
            document.getElementById('content').innerHTML =
              '<div class="empty">주문 정보를 불러올 수 없습니다.</div>';
          }}
        }}

        init();
      </script>
    </body>
    </html>
    """

@router.get("/track", response_class=HTMLResponse)
def track_search():
    """
    고객용 배송 추적 페이지
    이메일과 주문번호로 배송을 조회
    URL: /delivery/track?email=customer@gmail.com&order_no=GG-001
    """
    api_base = os.getenv("PUBLIC_URL", "")
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>배송 추적</title>
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: 'Apple SD Gothic Neo', 'Segoe UI', sans-serif;
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }}
    .navbar {{
      position: absolute;
      top: 0;
      left: 0;
      right: 0;
      background: rgba(0,0,0,0.1);
      padding: 16px 20px;
      backdrop-filter: blur(10px);
      border-bottom: 1px solid rgba(255,255,255,0.1);
    }}
    .navbar-text {{
      max-width: 1200px;
      margin: 0 auto;
      color: #fff;
      font-size: 14px;
    }}
    .container {{
      max-width: 500px;
      width: 100%;
      margin-top: 40px;
    }}
    .card {{
      background: #fff;
      border-radius: 16px;
      padding: 40px 30px;
      box-shadow: 0 20px 60px rgba(0,0,0,0.3);
    }}
    .logo {{
      text-align: center;
      margin-bottom: 24px;
    }}
    .logo-text {{
      font-size: 28px;
      font-weight: bold;
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      margin-bottom: 8px;
    }}
    .logo-subtitle {{
      font-size: 13px;
      color: #999;
    }}
    h1 {{
      font-size: 18px;
      margin-bottom: 24px;
      color: #111;
      text-align: center;
    }}
    .form-group {{
      margin-bottom: 16px;
    }}
    label {{
      display: block;
      font-size: 13px;
      color: #555;
      margin-bottom: 6px;
      font-weight: 500;
    }}
    input {{
      width: 100%;
      padding: 11px 14px;
      border: 1px solid #ddd;
      border-radius: 8px;
      font-size: 14px;
      outline: none;
      transition: all 0.2s;
    }}
    input:focus {{
      border-color: #667eea;
      box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
    }}
    .btn {{
      width: 100%;
      padding: 12px;
      background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
      color: #fff;
      border: none;
      border-radius: 8px;
      font-size: 14px;
      font-weight: 600;
      cursor: pointer;
      margin-top: 20px;
      transition: all 0.2s;
    }}
    .btn:hover {{
      transform: translateY(-2px);
      box-shadow: 0 10px 20px rgba(102, 126, 234, 0.3);
    }}
    .btn:active {{
      transform: translateY(0);
    }}
    .btn:disabled {{
      opacity: 0.6;
      cursor: not-allowed;
    }}
    .loading {{
      display: none;
      text-align: center;
      padding: 20px;
      color: #667eea;
      font-size: 13px;
    }}
    .spinner {{
      display: inline-block;
      width: 16px;
      height: 16px;
      border: 2px solid rgba(102, 126, 234, 0.2);
      border-top-color: #667eea;
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
      margin-right: 8px;
    }}
    @keyframes spin {{
      to {{ transform: rotate(360deg); }}
    }}
    .error {{
      background: #fee;
      color: #c33;
      padding: 12px;
      border-radius: 8px;
      margin-top: 16px;
      font-size: 13px;
      display: none;
    }}
    .result {{
      margin-top: 24px;
      padding-top: 24px;
      border-top: 1px solid #eee;
      display: none;
    }}
    #tracking-widget {{
      margin-top: 20px;
    }}
  </style>
</head>
<body>
  <div class="navbar">
    <div class="navbar-text">🚚 GUGU 배송 추적 센터</div>
  </div>

  <div class="container">
    <div class="card">
      <div class="logo">
        <div class="logo-text">GUGU</div>
        <div class="logo-subtitle">배송 추적 서비스</div>
      </div>

      <h1>📦 배송 현황을 확인하세요</h1>

      <div class="form-group">
        <label for="email">주문 이메일</label>
        <input
          type="email"
          id="email"
          placeholder="your-email@example.com"
          autocomplete="email"
        />
      </div>

      <div class="form-group">
        <label for="order-no">주문번호</label>
        <input
          type="text"
          id="order-no"
          placeholder="예: GG-20240408 또는 2026040888868450"
          autocomplete="off"
        />
      </div>

      <button class="btn" id="search-btn" onclick="searchOrder()">배송 추적하기</button>

      <div class="loading" id="loading">
        <div class="spinner"></div>조회 중...
      </div>

      <div class="error" id="error"></div>

      <div class="result" id="result">
        <div id="tracking-widget"></div>
      </div>
    </div>
  </div>

  <script>
    const API = "{api_base}";
    const urlParams = new URLSearchParams(window.location.search);
    const email = urlParams.get('email');
    const orderNo = urlParams.get('order_no');

    if (email && orderNo) {{
      document.getElementById('email').value = email;
      document.getElementById('order-no').value = orderNo;
      setTimeout(searchOrder, 500);
    }}

    async function searchOrder() {{
      const email = document.getElementById('email').value.trim();
      const orderNo = document.getElementById('order-no').value.trim();

      if (!email || !orderNo) {{
        showError('이메일과 주문번호를 입력해주세요');
        return;
      }}

      document.getElementById('loading').style.display = 'block';
      document.getElementById('error').style.display = 'none';
      document.getElementById('result').style.display = 'none';
      document.getElementById('search-btn').disabled = true;

      try {{
        const response = await fetch(
          API + '/delivery/api/track?email=' + encodeURIComponent(email) +
          '&order_no=' + encodeURIComponent(orderNo)
        );
        const data = await response.json();

        if (data.error) {{
          showError(data.error);
          return;
        }}

        if (data.order_id) {{
          // 배송 위젯 직접 로드
          const widgetResponse = await fetch(API + '/delivery/widget/order/' + data.order_id);
          const widgetHTML = await widgetResponse.text();
          document.getElementById('tracking-widget').innerHTML = widgetHTML;
          document.getElementById('result').style.display = 'block';
        }} else {{
          showError('주문을 찾을 수 없습니다');
        }}
      }} catch (e) {{
        showError('조회 중 오류가 발생했습니다: ' + e.message);
      }} finally {{
        document.getElementById('loading').style.display = 'none';
        document.getElementById('search-btn').disabled = false;
      }}
    }}

    function showError(msg) {{
      document.getElementById('error').textContent = msg;
      document.getElementById('error').style.display = 'block';
    }}

    // Enter 키로 검색
    document.getElementById('order-no').addEventListener('keypress', (e) => {{
      if (e.key === 'Enter') searchOrder();
    }});
  </script>
</body>
</html>"""

@router.get("/api/track")
def api_track(email: str, order_no: str):
    """
    배송 추적 API
    이메일과 주문번호로 order_id를 찾음
    """
    try:
        result = supabase.table("orders") \
            .select("id") \
            .eq("user_email", email) \
            .or_(f"iamweb_order_id.eq.\"{order_no}\",id.eq.\"{order_no}\"") \
            .single() \
            .execute()

        if result.data:
            return {"order_id": result.data["id"]}
        return {"error": "주문을 찾을 수 없습니다"}

    except Exception as e:
        return {"error": str(e)}