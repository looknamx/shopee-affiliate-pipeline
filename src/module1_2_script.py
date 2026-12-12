import json
from pathlib import Path
from typing import Any, Dict, List, Literal

import pandas as pd
from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from tenacity import retry, stop_after_attempt, wait_exponential

GEMINI_TEXT_MODEL = "gemini-3.5-flash-lite"


class ProductUSPAnalysis(BaseModel):
    product_name: str
    content_ease_score: int = Field(ge=1, le=10)
    conversion_potential_score: int = Field(ge=1, le=10)
    target_audience: str
    pain_points: List[str]
    key_usps: List[str]
    recommended_hook_angle: str


class SceneItem(BaseModel):
    scene_id: int
    stage: Literal["hook", "problem", "solution_demo", "cta"]
    duration_sec: float = Field(ge=2.0, le=12.0)
    narration_text: str = Field(description="บทพากย์ภาษาไทยเป็นธรรมชาติ สไตล์ TikTok")
    visual_prompt: str = Field(description="English prompt for 9:16 vertical visual")
    camera_motion: Literal["zoom_in", "zoom_out", "pan_left", "pan_right", "static"]
    sfx_cue: Literal["pop", "whoosh", "ding", "sparkle", "none"]
    subtitle_text: str = Field(description="ข้อความซับไตเติลภาษาไทยสั้นๆ พอดีจอมือถือ")


class VideoScriptPlan(BaseModel):
    title: str
    total_estimated_sec: float
    target_emotion: str
    scenes: List[SceneItem]


def ingest_shopee_table(file_path: Path, top_n: int = 10) -> pd.DataFrame:
    """Import CSV/Excel exported from Shopee Affiliate Dashboard and rank products."""
    if not file_path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if file_path.suffix.lower() == ".csv":
        df = pd.read_csv(file_path)
    elif file_path.suffix.lower() in [".xlsx", ".xls"]:
        df = pd.read_excel(file_path)
    else:
        raise ValueError("Only .csv, .xlsx, .xls files are supported")

    col_map = {}
    for col in df.columns:
        c = str(col).strip().lower()
        if any(k in c for k in ["ชื่อสินค้า", "product name", "item name", "name"]):
            col_map[col] = "product_name"
        elif any(k in c for k in ["ลิงก์", "link", "url"]):
            col_map[col] = "shopee_url"
        elif any(k in c for k in ["ราคา", "price"]):
            col_map[col] = "price"
        elif any(k in c for k in ["ค่าคอม", "commission"]):
            col_map[col] = "commission"
        elif any(k in c for k in ["ยอดขาย", "sales", "sold"]):
            col_map[col] = "sales"
        elif any(k in c for k in ["คะแนน", "rating", "review"]):
            col_map[col] = "rating"

    df = df.rename(columns=col_map)
    for num_col in ["sales", "commission", "rating"]:
        if num_col in df.columns:
            df[f"_{num_col}_num"] = (
                df[num_col].astype(str)
                .str.replace(r"[^\d.]", "", regex=True)
                .replace("", "0")
                .astype(float)
            )
    sort_cols = [c for c in ["_commission_num", "_sales_num", "_rating_num"] if c in df.columns]
    if sort_cols:
        df = df.sort_values(by=sort_cols, ascending=False)
    return df.head(top_n).reset_index(drop=True)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def analyze_product_usp(client: genai.Client, product: Dict[str, Any]) -> Dict[str, Any]:
    prompt = f"""
คุณคือนักการตลาด TikTok / Reels / Shopee Video มืออาชีพ
วิเคราะห์สินค้าต่อไปนี้เพื่อหาจุดขาย (USP) และประเมินโอกาสปิดการขาย:

ชื่อสินค้า: {product.get('product_name')}
ราคา: {product.get('price') or 'ไม่ระบุ'}
รายละเอียดสินค้า: {product.get('description') or 'ไม่มีรายละเอียดเพิ่มเติม ให้วิเคราะห์จากชื่อสินค้าและพฤติกรรมผู้ซื้อ'}
"""
    res = client.models.generate_content(
        model=GEMINI_TEXT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=ProductUSPAnalysis,
            temperature=0.4,
        ),
    )
    return json.loads(res.text)


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def generate_video_script(
    client: genai.Client,
    product: Dict[str, Any],
    usp_data: Dict[str, Any],
    target_duration_sec: int,
    checkpoint_path: Path,
) -> Dict[str, Any]:
    if checkpoint_path.exists():
        print(f"Loaded script from checkpoint: {checkpoint_path}")
        return json.loads(checkpoint_path.read_text(encoding="utf-8"))

    prompt = f"""
คุณคือครีเอเตอร์สายป้ายยาสินค้ามือทองบน TikTok, Reels และ Shopee Video
สร้างสคริปต์วิดีโอสั้นความยาวรวมประมาณ {target_duration_sec} วินาที (แบ่งเป็น 4-6 ซีน)

ข้อมูลสินค้า:
- ชื่อสินค้า: {product.get('product_name')}
- ราคา: {product.get('price') or 'ไม่ระบุ'}
- กลุ่มเป้าหมาย: {usp_data.get('target_audience')}
- Pain Points: {', '.join(usp_data.get('pain_points', []))}
- จุดขายหลัก (USP): {', '.join(usp_data.get('key_usps', []))}
- แนวทาง Hook: {usp_data.get('recommended_hook_angle')}

กติกา:
1. เรียงลำดับ stage: hook (3 วินาทีแรกหยุดนิ้ว) -> problem -> solution_demo -> cta (ปักตะกร้า)
2. narration_text: ภาษาพูดไทยเป็นธรรมชาติ กระชับ ไม่อ่านเหมือนหุ่นยนต์
3. visual_prompt: ภาษาอังกฤษละเอียดสำหรับภาพแนวตั้ง 9:16 (ระบุฉาก แสง มุมกล้อง และสินค้า)
4. subtitle_text: ข้อความซับไตเติลภาษาไทยสั้นๆ พอดีจอมือถือ
"""
    res = client.models.generate_content(
        model=GEMINI_TEXT_MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=VideoScriptPlan,
            temperature=0.7,
        ),
    )
    payload = {
        "product": product,
        "usp": usp_data,
        "script": json.loads(res.text),
    }
    checkpoint_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
