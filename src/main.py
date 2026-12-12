from pathlib import Path

import requests
from google import genai

from src.config import load_config_from_env
from src.gdrive_client import GoogleDriveClient
from src.module1_2_script import analyze_product_usp, generate_video_script
from src.module3_visual import download_reference_image, prepare_scene_images
from src.module4_video import render_all_scenes
from src.module5_audio import build_mixed_audio, synthesize_voiceovers
from src.module6_editor import (
    append_render_log,
    generate_ass_subtitles,
    generate_platform_captions,
    render_final_video,
)


def send_result_to_discord(
    bot_token: str,
    channel_id: str,
    webhook_url: str,
    message: str,
    video_path: Path,
) -> None:
    """Send rendered video back to Discord (direct attachment if <= 24MB, else Drive link)."""
    file_size_mb = video_path.stat().st_size / (1024 * 1024)
    attach_file = file_size_mb <= 24.0

    if bot_token and channel_id:
        url = f"https://discord.com/api/v10/channels/{channel_id}/messages"
        headers = {"Authorization": f"Bot {bot_token}"}
        if attach_file:
            with open(video_path, "rb") as f:
                res = requests.post(
                    url,
                    headers=headers,
                    data={"content": message[:1950]},
                    files={"file": (video_path.name, f, "video/mp4")},
                    timeout=120,
                )
        else:
            res = requests.post(
                url,
                headers={**headers, "Content-Type": "application/json"},
                json={"content": message[:1950]},
                timeout=30,
            )
        res.raise_for_status()
        print("Sent result to Discord Channel")
    elif webhook_url:
        if attach_file:
            with open(video_path, "rb") as f:
                res = requests.post(
                    webhook_url,
                    data={"content": message[:1950]},
                    files={"file": (video_path.name, f, "video/mp4")},
                    timeout=120,
                )
        else:
            res = requests.post(
                webhook_url,
                json={"content": message[:1950]},
                timeout=30,
            )
        res.raise_for_status()
        print("Sent result to Discord Webhook")


def run_pipeline() -> None:
    cfg = load_config_from_env()
    print(f"Starting Job ID: {cfg.job_id} | Product: {cfg.product_name}")

    gdrive = GoogleDriveClient()
    folders = gdrive.init_studio_folders()
    gdrive.download_folder_contents(folders["sfx"], cfg.sfx_dir)
    gdrive.download_folder_contents(folders["bgm"], cfg.bgm_dir)
    font_files = gdrive.download_folder_contents(folders["fonts"], cfg.fonts_dir)

    font_name = "Noto Sans Thai"
    has_custom_font = False
    for fp in font_files:
        if fp.suffix.lower() in [".ttf", ".otf"]:
            has_custom_font = True
            if "kanit" in fp.name.lower():
                font_name = "Kanit"
                break
            if "prompt" in fp.name.lower():
                font_name = "Prompt"
                break

    if not has_custom_font:
        try:
            kanit_path = cfg.fonts_dir / "Kanit-Bold.ttf"
            r = requests.get(
                "https://github.com/google/fonts/raw/main/ofl/kanit/Kanit-Bold.ttf",
                timeout=30,
            )
            if r.ok:
                kanit_path.write_bytes(r.content)
                font_name = "Kanit"
        except Exception:
            pass

    gemini_client = genai.Client(api_key=cfg.gemini_api_key)
    product = {
        "product_name": cfg.product_name,
        "shopee_url": cfg.shopee_url,
        "description": cfg.description,
        "price": cfg.price,
    }
    usp = analyze_product_usp(gemini_client, product)
    script_payload = generate_video_script(
        gemini_client,
        product,
        usp,
        cfg.duration_sec,
        cfg.job_dir / "script.json",
    )
    scenes = script_payload["script"]["scenes"]

    ref_img_path = None
    if cfg.image_url:
        ref_img_path = download_reference_image(cfg.image_url, cfg.job_dir / "ref_product.png")

    scene_images = prepare_scene_images(
        gemini_client,
        scenes,
        cfg.job_dir / "images",
        ref_image_path=ref_img_path,
        backend="nano_banana",
    )

    voice_paths, scene_durations = synthesize_voiceovers(
        scenes,
        cfg.job_dir / "audio",
        tts_mode=cfg.tts_mode,
        elevenlabs_api_key=cfg.elevenlabs_api_key,
    )
    mixed_audio = build_mixed_audio(
        scenes,
        voice_paths,
        scene_durations,
        cfg.sfx_dir,
        cfg.bgm_dir,
        cfg.job_dir / "audio" / "mixed_audio.wav",
    )

    clips = render_all_scenes(
        scenes=scenes,
        scene_images=scene_images,
        scene_durations=scene_durations,
        clips_dir=cfg.job_dir / "clips",
        video_mode=cfg.video_mode,
        gemini_client=gemini_client,
        minimax_api_key=cfg.minimax_api_key,
    )

    ass_path = generate_ass_subtitles(
        scenes,
        scene_durations,
        cfg.job_dir / "subtitles.ass",
        font_name=font_name,
    )
    final_video = render_final_video(
        scenes=scenes,
        clips=clips,
        mixed_audio_path=mixed_audio,
        ass_path=ass_path,
        fonts_dir=cfg.fonts_dir,
        out_video_path=cfg.output_dir / f"{cfg.job_id}_final.mp4",
    )
    captions = generate_platform_captions(
        gemini_client,
        product,
        script_payload["script"],
        cfg.output_dir / "captions.json",
    )

    job_out_folder = gdrive.ensure_folder(cfg.job_id, folders["outputs"])
    vid_meta = gdrive.upload_file(final_video, job_out_folder, make_public=True)
    gdrive.upload_file(cfg.output_dir / "captions.json", job_out_folder, make_public=False)
    drive_link = vid_meta.get("webViewLink", "")

    local_log = cfg.workdir / "render_log.csv"
    for f in gdrive.list_files(folders["inputs"]):
        if f["name"] == "render_log.csv":
            gdrive.download_file(f["id"], local_log)
            break
    append_render_log(local_log, cfg.job_id, product, cfg.video_mode, cfg.tts_mode, drive_link)
    gdrive.upload_file(local_log, folders["inputs"], make_public=False)

    msg = (
        f"🎬 **สร้างวิดีโอเสร็จแล้ว!** (`{cfg.job_id}`)\n"
        f"📦 **สินค้า:** {cfg.product_name}\n"
        f"🔗 **Google Drive:** {drive_link}\n\n"
        f"📱 **TikTok Caption:**\n{captions['tiktok_caption']}\n"
        f"{' '.join(captions['tiktok_hashtags'])}\n\n"
        f"🛒 **Shopee Video Caption:**\n{captions['shopee_video_caption']}\n"
        f"{' '.join(captions['shopee_video_hashtags'])}"
    )
    send_result_to_discord(
        bot_token=cfg.discord_bot_token,
        channel_id=cfg.discord_channel_id,
        webhook_url=cfg.discord_webhook_url,
        message=msg,
        video_path=final_video,
    )
    print("Pipeline complete!")


if __name__ == "__main__":
    run_pipeline()
