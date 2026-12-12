import os
import shlex
import time
import uuid
from pathlib import Path

import discord
import requests
from discord.ext import commands


def _load_local_env() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_local_env()

DISCORD_BOT_TOKEN = os.environ["DISCORD_BOT_TOKEN"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
GITHUB_REPO = os.environ["GITHUB_REPO"]
WORKFLOW_FILE = "video_pipeline.yml"

intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix="!", intents=intents)


def trigger_github_workflow(inputs: dict) -> None:
    url = f"https://api.github.com/repos/{GITHUB_REPO}/actions/workflows/{WORKFLOW_FILE}/dispatches"
    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
    }
    res = requests.post(url, headers=headers, json={"ref": "main", "inputs": inputs}, timeout=20)
    res.raise_for_status()


@bot.event
async def on_ready():
    print(f"Bot is online as {bot.user}")


@bot.command(name="review")
async def create_review_video(ctx: commands.Context, *, args_text: str):
    """
    Usage in Discord (attach product image + send command):
    !review "พัดลมพกพา 100 ระดับ" --price "259 บาท" --url "https://shope.ee/xxx" --desc "ลมแรง แบตอึด" --mode ken_burns --tts edge_tts
    """
    tokens = shlex.split(args_text)
    if not tokens:
        await ctx.reply("❌ กรุณาระบุชื่อสินค้า เช่น `!review \"พัดลมพกพา\" --price \"259 บาท\"`")
        return

    product_name = tokens[0]
    opts = {"price": "", "url": "", "desc": "", "mode": "ken_burns", "tts": "edge_tts", "dur": "25"}
    i = 1
    while i < len(tokens):
        key = tokens[i].lstrip("-")
        if key in opts and i + 1 < len(tokens):
            opts[key] = tokens[i + 1]
            i += 2
        else:
            i += 1

    image_url = ctx.message.attachments[0].url if ctx.message.attachments else ""
    job_id = f"dc_{int(time.time())}_{uuid.uuid4().hex[:5]}"

    payload = {
        "job_id": job_id,
        "product_name": product_name,
        "shopee_url": opts["url"],
        "description": opts["desc"],
        "price": opts["price"],
        "image_url": image_url,
        "video_mode": opts["mode"],
        "tts_mode": opts["tts"],
        "duration_sec": opts["dur"],
        "discord_channel_id": str(ctx.channel.id),
    }

    try:
        trigger_github_workflow(payload)
        await ctx.reply(
            f"✅ รับงานแล้ว! กำลังสั่ง GitHub Actions สร้างคลิป...\n"
            f"🆔 **Job ID:** `{job_id}`\n"
            f"📦 **สินค้า:** {product_name} | 🎬 **Mode:** `{opts['mode']}` | 🎙️ **TTS:** `{opts['tts']}`\n"
            f"⏳ รอสักครู่ (ประมาณ 2–4 นาที) เดี๋ยวบอทส่งคลิปกลับมาในห้องนี้ครับ!"
        )
    except Exception as e:
        await ctx.reply(f"❌ สั่ง GitHub Actions ไม่สำเร็จ: `{e}`")


bot.run(DISCORD_BOT_TOKEN)
