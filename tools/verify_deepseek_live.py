"""Live DeepSeek API + MAR full-pipeline verification script."""

from __future__ import annotations

import sys
from pathlib import Path
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.config import get_config
from engine.mar_engine import MAREngine, VerificationRequest


def main():
    cfg = get_config()
    print("Loaded MAR Config:", cfg.public_dict(), flush=True)
    if not cfg.has_live_llm:
        raise SystemExit("DEEPSEEK_API_KEY not configured!")

    client = OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=15)
    resp = client.chat.completions.create(
        model=cfg.model,
        messages=[{"role": "user", "content": "请只回复OK"}],
        max_tokens=8,
        temperature=0,
    )
    print("Direct DeepSeek Ping:", resp.choices[0].message.content.strip(), flush=True)

    eng = MAREngine()
    cases_dir = ROOT / "demo" / "cases"

    def progress(phase, info):
        print(f"  [{phase} {info.get('progress')}%] {info.get('detail')}", flush=True)

    print("\n=== TEST 1: Open-Domain Watch Voice Check (隔夜白开水致癌) ===", flush=True)
    r1 = eng.verify(
        VerificationRequest(
            event_id="live-open-1",
            task_id="t-live-1",
            version=1,
            title="隔夜白开水致癌？",
            inputs=[
                {
                    "input_id": "i1",
                    "type": "voice_text",
                    "device_type": "watch",
                    "text": "饭局听亲戚说隔夜白开水放置超过12小时亚硝酸盐严重超标会致癌，绝对不能喝！",
                }
            ],
            asset_resolver=lambda x: None,
            mode="fast",
        ),
        on_progress=progress,
    )
    print("Engine:", r1["engine"], "| Model:", r1["model"])
    print("Verdict:", r1["verdict"], "| Distortion:", r1["distortion_type"], "| Sufficiency:", r1["evidence_sufficiency"])
    print("Watch:", r1["watch_headline"], "/", r1["watch_brief"], "| Alert:", r1["watch_alert_level"])
    print("Watch Chips:", [(c.get("label"), c.get("action_type")) for c in r1["watch_prompts"]])
    print("Domains:", r1["mar_trace"]["domain_tags"], "| Role:", r1["mar_trace"]["role_title"])
    print("Summary:", r1["summary"])
    print("Metrics:", r1["metrics"], flush=True)

    print("\n=== TEST 2: Multimodal Lego Dragon Case (DeepSeek + RapidOCR + ELA + pHash) ===", flush=True)
    r2 = eng.verify(
        VerificationRequest(
            event_id="live-lego-1",
            task_id="t-live-2",
            version=1,
            title="布莱顿海滩乐高龙",
            inputs=[
                {
                    "input_id": "i1",
                    "type": "text",
                    "device_type": "phone",
                    "text": "艺术家 Ella Robinson 在英国布莱顿海滩捡到一只漂流乐高龙，并拍摄了配图。",
                },
                {
                    "input_id": "i2",
                    "type": "image",
                    "device_type": "phone",
                    "asset_id": "case_lego_dragon.png",
                },
            ],
            asset_resolver=lambda aid: cases_dir / aid,
            ela_output_dir=cases_dir / "ela",
            mode="fast",
        ),
        on_progress=progress,
    )
    print("Engine:", r2["engine"], "| Verdict:", r2["verdict"], "| Distortion:", r2["distortion_type"])
    print("Watch:", r2["watch_headline"], "/", r2["watch_brief"])
    print("Watch Chips:", [(c.get("label"), c.get("action_type")) for c in r2["watch_prompts"]])
    print("Debate Round 1 Believer Critique:", r2["mar_trace"]["debate_rounds"][0]["believer"]["self_critique"])
    print("Debate Round 1 Skeptic Critique:", r2["mar_trace"]["debate_rounds"][0]["skeptic"]["self_critique"])
    print("Summary:", r2["summary"])
    print("Metrics:", r2["metrics"], flush=True)


if __name__ == "__main__":
    main()
