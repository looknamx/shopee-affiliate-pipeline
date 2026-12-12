import csv
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Dict, List

from google import genai
from google.genai import types
from pydantic import BaseModel
from pythainlp.tokenize import word_tokenize


class PlatformCaptions(BaseModel):
    tiktok_caption: str
    tiktok_hashtags: List[str]
    reels_caption: str
    reels_hashtags: List[str]
    shopee_video_caption: str
    shopee_video_hashtags: List[str]


def wrap_thai_text(text: str, max_chars_per_line: int = 20) -> str:
    """Wrap Thai text using pythainlp word boundaries to prevent mid-word breaks."""
    words = word_tokenize(text.strip(), engine="newmm")
    lines = []
    current = ""
    for w in words:
        if len(current) + len(w) <= max_chars_per_line:
            current += w
        else:
            if current:
                lines.append(current)
            current = w
    if current:
        lines.append(current)
    return r"\N".join(lines)


def _format_ass_time(seconds: float) -> str:
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def generate_ass_subtitles(
    scenes: list,
    scene_durations: Dict[int, float],
    ass_path: Path,
    font_name: str = "Noto Sans Thai",
) -> Path:
    """Generate .ass subtitle file for 1080x1920 vertical video."""
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},64,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,2,2,60,60,340,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    events = []
    t = 0.0
    for scene in scenes:
        sid = scene["scene_id"]
        dur = scene_durations[sid]
        start_s = _format_ass_time(t)
        end_s = _format_ass_time(t + dur - 0.05)
        wrapped = wrap_thai_text(scene["subtitle_text"], max_chars_per_line=22)
        events.append(f"Dialogue: 0,{start_s},{end_s},Default,,0,0,0,,{wrapped}")
        t += dur

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path


def render_final_video(
    scenes: list,
    clips: Dict[int, Path],
    mixed_audio_path: Path,
    ass_path: Path,
    fonts_dir: Path,
    out_video_path: Path,
) -> Path:
    """Concatenate scenes, attach mixed audio, and burn in Thai subtitles (1080x1920 H.264 30fps)."""
    concat_file = out_video_path.parent / "video_concat.txt"
    ordered_clips = [clips[s["scene_id"]] for s in scenes]
    concat_file.write_text("\n".join([f"file '{p.resolve()}'" for p in ordered_clips]), encoding="utf-8")

    ass_escaped = str(ass_path.resolve()).replace("\\", "/").replace(":", r"\:")
    fonts_escaped = str(fonts_dir.resolve()).replace("\\", "/").replace(":", r"\:")
    vf = f"ass='{ass_escaped}':fontsdir='{fonts_escaped}'"

    cmd = [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-i", str(mixed_audio_path),
        "-vf", vf,
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-r", "30", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart",
        "-shortest",
        str(out_video_path),
    ]
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Final Render Error:\n{res.stderr[-1000:]}")
    return out_video_path


def generate_platform_captions(
    client: genai.Client,
    product: dict,
    script_data: dict,
    out_json_path: Path,
) -> dict:
    prompt = f"""
สร้างแคปชันป้ายยา + แฮชแท็กสำหรับลงคลิปสั้นขายสินค้านี้ แยกตามแพลตฟอร์ม:
- TikTok
- Instagram Reels
- Shopee Video

สินค้า: {product.get('product_name')}
ราคา: {product.get('price', '')}
ลิงก์สินค้า: {product.get('shopee_url', '')}
สรุปสคริปต์: {script_data.get('title', '')}
"""
    res = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=PlatformCaptions,
            temperature=0.7,
        ),
    )
    data = json.loads(res.text)
    out_json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def append_render_log(
    log_csv_path: Path,
    job_id: str,
    product: dict,
    video_mode: str,
    tts_mode: str,
    drive_link: str,
) -> None:
    file_exists = log_csv_path.exists()
    with open(log_csv_path, "a", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        if not file_exists:
            writer.writerow(["timestamp", "job_id", "product_name", "shopee_url", "video_mode", "tts_mode", "drive_link"])
        writer.writerow([
            datetime.now().isoformat(timespec="seconds"),
            job_id,
            product.get("product_name", ""),
            product.get("shopee_url", ""),
            video_mode,
            tts_mode,
            drive_link,
        ])
