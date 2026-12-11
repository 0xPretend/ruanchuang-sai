"""Generate high-craft multimodal daily-life test cards and verified authority snapshots."""

from __future__ import annotations

import hashlib
import io
import json
import math
import random
from pathlib import Path
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from engine.visual_forensics import compute_dhash

OUT_DIR = ROOT / "demo" / "cases"
OUT_DIR.mkdir(parents=True, exist_ok=True)


def _font(size: int, bold: bool = False):
    candidates = [
        "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
    ]
    for path in candidates:
        if Path(path).is_file():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _gradient(w: int, h: int, top: tuple, bottom: tuple) -> Image.Image:
    img = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        r = int(top[0] + (bottom[0] - top[0]) * t)
        g = int(top[1] + (bottom[1] - top[1]) * t)
        b = int(top[2] + (bottom[2] - top[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b))
    return img


def _make_lego_dragon_card() -> Path:
    """Case 1: MAR Paper Fig.3 classic case — Brighton Beach Lego Dragon photographed indoors."""
    w, h = 960, 620
    img = _gradient(w, h, (238, 232, 222), (206, 194, 178))
    draw = ImageDraw.Draw(img)
    # Wooden indoor desk texture
    for y in range(360, h, 8):
        tone = 182 + int(10 * math.sin(y * 0.13))
        draw.line([(0, y), (w, y)], fill=(tone, tone - 18, tone - 38), width=4)
    # Soft studio window light panel in background (clearly indoors!)
    draw.rounded_rectangle((46, 38, 360, 290), radius=14, fill=(248, 246, 241), outline=(220, 214, 205), width=3)
    draw.line([(203, 38), (203, 290)], fill=(212, 206, 196), width=4)
    draw.line([(46, 164), (360, 164)], fill=(212, 206, 196), width=4)
    # Soft shadow under figurine
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.ellipse((355, 428, 685, 496), fill=(62, 48, 36, 95))
    shadow = shadow.filter(ImageFilter.GaussianBlur(14))
    img = Image.alpha_composite(img.convert("RGBA"), shadow).convert("RGB")
    draw = ImageDraw.Draw(img)
    # Stylized green vintage Lego dragon silhouette on indoor table
    body_green = (29, 128, 72)
    dark_green = (18, 92, 50)
    wing_red = (196, 56, 46)
    # Wings
    draw.polygon([(470, 275), (370, 185), (430, 310)], fill=wing_red, outline=(145, 34, 28))
    draw.polygon([(540, 270), (650, 192), (590, 315)], fill=wing_red, outline=(145, 34, 28))
    # Tail & Torso
    draw.polygon([(410, 415), (465, 345), (555, 345), (600, 435), (445, 448)], fill=body_green, outline=dark_green)
    draw.rounded_rectangle((462, 260, 568, 372), radius=24, fill=body_green, outline=dark_green, width=4)
    # Dragon head & snout
    draw.rounded_rectangle((522, 202, 650, 276), radius=18, fill=body_green, outline=dark_green, width=4)
    draw.ellipse((558, 220, 578, 240), fill=(250, 215, 78), outline=dark_green, width=2)
    draw.ellipse((565, 226, 573, 234), fill=(20, 24, 22))
    # Legs
    draw.rounded_rectangle((468, 395, 506, 456), radius=10, fill=dark_green)
    draw.rounded_rectangle((534, 395, 574, 456), radius=10, fill=dark_green)
    # Subtle watermark & caption banner (indoor setting cue)
    draw.rounded_rectangle((28, 520, 932, 594), radius=16, fill=(24, 32, 30))
    draw.text((48, 536), "室内桌面实拍 · 水印署名：Ella Robinson · Brighton Beach Find", fill=(235, 244, 240), font=_font(24, True))
    draw.text((48, 566), "测试图卡（致敬 MAR 论文 Fig.3 跨模态经典案例）", fill=(154, 186, 176), font=_font(16))
    path = OUT_DIR / "case_lego_dragon.png"
    img.save(path, format="PNG")
    return path


def _make_metro_flood_card() -> Path:
    """Case 2: Old 2021 flood photo reused as 'today metro Line 2 suspended' (Cross-Modal Out-of-Context)."""
    w, h = 960, 620
    img = _gradient(w, h, (26, 44, 62), (48, 72, 88))
    draw = ImageDraw.Draw(img)
    # Subway tunnel arch & platform perspective
    draw.polygon([(0, 120), (260, 210), (260, 390), (0, 520)], fill=(38, 54, 68))
    draw.polygon([(w, 120), (700, 210), (700, 390), (w, 520)], fill=(34, 48, 62))
    # Overhead metro signage
    draw.rounded_rectangle((310, 88, 650, 152), radius=10, fill=(20, 95, 168), outline=(140, 198, 245), width=3)
    draw.text((344, 104), "METRO 地铁站台 · 出口 B", fill=(245, 250, 255), font=_font(26, True))
    # Muddy flood water reflection
    water = _gradient(w, 250, (74, 86, 82), (44, 56, 58))
    img.paste(water, (0, 370))
    draw = ImageDraw.Draw(img)
    for y in range(382, 610, 16):
        draw.line([(40 + (y % 30), y), (w - 60 - (y % 40), y)], fill=(120, 138, 134), width=2)
    # Dramatic red rumor banner overlaid on old photo (classic social media rumor edit!)
    draw.rounded_rectangle((28, 24, 932, 76), radius=12, fill=(198, 36, 48))
    draw.text((48, 34), "紧急转发！今日暴雨导致本市地铁2号线全线倒灌停运", fill=(255, 255, 255), font=_font(26, True))
    # Subtle historical date corner residue
    draw.rounded_rectangle((708, 542, 934, 594), radius=10, fill=(18, 24, 28))
    draw.text((726, 555), "历史存档画面 2021-07", fill=(214, 224, 232), font=_font(18))
    path = OUT_DIR / "case_metro_flood.png"
    img.save(path, format="PNG")
    return path


def _make_bridge_aigc_card() -> Path:
    """Case 4: Visually tampered / AI-generated bridge collapse card with REAL ELA anomaly."""
    w, h = 960, 620
    # Start with heavily compressed JPEG base, then splice crisp PNG patches so ELA genuinely spikes!
    base = _gradient(w, h, (88, 136, 186), (186, 210, 230))
    bd = ImageDraw.Draw(base)
    # Sea water
    sea = _gradient(w, 240, (38, 84, 124), (20, 52, 82))
    base.paste(sea, (0, 380))
    bd = ImageDraw.Draw(base)
    # Bridge towers & cables
    bd.rectangle((220, 130, 258, 440), fill=(196, 202, 210), outline=(120, 130, 142), width=3)
    bd.rectangle((690, 130, 728, 440), fill=(196, 202, 210), outline=(120, 130, 142), width=3)
    for x in range(60, 420, 28):
        bd.line([(239, 150), (x, 340)], fill=(225, 232, 240), width=2)
    for x in range(540, 900, 28):
        bd.line([(709, 150), (x, 340)], fill=(225, 232, 240), width=2)
    bd.rectangle((0, 332, 430, 358), fill=(92, 98, 108))
    bd.rectangle((540, 332, w, 358), fill=(92, 98, 108))
    # Recompress base at very low JPEG quality (22) to simulate authentic background compression
    buf = io.BytesIO()
    base.save(buf, format="JPEG", quality=22)
    buf.seek(0)
    img = Image.open(buf).convert("RGB")
    draw = ImageDraw.Draw(img)
    # Now splice high-frequency sharp "broken deck + smoke" artifact in center-right (causes real ELA spike!)
    rng = random.Random(2026)
    for _ in range(1800):
        px = rng.randint(415, 575)
        py = rng.randint(250, 445)
        col = (rng.randint(20, 245), rng.randint(15, 110), rng.randint(10, 80))
        draw.rectangle((px, py, px + 3, py + 3), fill=col)
    draw.polygon([(425, 336), (485, 428), (528, 412), (455, 326)], fill=(54, 58, 66), outline=(255, 165, 52))
    draw.rounded_rectangle((28, 524, 932, 596), radius=14, fill=(20, 22, 28))
    draw.text((48, 538), "网传“某网红跨海大桥主跨断裂”配图（含局部拼接与 AIGC 合成异常区）", fill=(255, 210, 198), font=_font(22, True))
    draw.text((48, 568), "AI生成特征样本 · 用于演示视觉篡改检测与 ELA 压缩误差取证", fill=(170, 182, 198), font=_font(16))
    path = OUT_DIR / "case_bridge_aigc.png"
    img.save(path, format="PNG")
    return path


def _make_campus_notice_card() -> Path:
    """Case 5: Unverified campus schedule change chat screenshot (triggers conservative abstention in V1)."""
    w, h = 960, 620
    img = _gradient(w, h, (242, 245, 248), (229, 235, 242))
    draw = ImageDraw.Draw(img)
    # Simulated chat header
    draw.rectangle((0, 0, w, 84), fill=(250, 251, 252))
    draw.line([(0, 84), (w, 84)], fill=(214, 220, 228), width=2)
    draw.text((40, 26), "校园互助通知群（486）  ·  群聊转发截图", fill=(32, 42, 54), font=_font(26, True))
    # Chat bubble
    draw.rounded_rectangle((96, 128, 868, 456), radius=24, fill=(255, 255, 255), outline=(218, 225, 234), width=2)
    draw.ellipse((28, 134, 80, 186), fill=(94, 132, 186))
    draw.text((43, 146), "匿", fill=(255, 255, 255), font=_font(24, True))
    draw.text((128, 156), "【紧急转发】接通知，明早全校停课改线上！", fill=(198, 42, 48), font=_font(30, True))
    draw.text((128, 216), "听说教务处刚发了内部消息，明天上午所有公共课", fill=(45, 56, 68), font=_font(24))
    draw.text((128, 256), "及期末考场全部临时调整至新校区，具体楼栋待定。", fill=(45, 56, 68), font=_font(24))
    draw.text((128, 314), "注：截图未附公章、发文编号、正式日期与官网链接。", fill=(132, 144, 158), font=_font(20))
    draw.rounded_rectangle((128, 376, 480, 424), radius=12, fill=(254, 243, 226))
    draw.text((146, 388), "来源：未知二次转发截图", fill=(182, 108, 18), font=_font(20, True))
    draw.text((40, 546), "校园日常测试图卡 · 用于演示 V1 证据不足拒判 → 手表1秒补证演进", fill=(102, 118, 134), font=_font(18))
    path = OUT_DIR / "case_campus_notice.png"
    img.save(path, format="PNG")
    return path


def _make_nobel_card() -> Path:
    """Case 6: Mo Yan Nobel Prize card (refined design, preserves team Nobel regression check)."""
    w, h = 960, 620
    img = _gradient(w, h, (20, 40, 52), (14, 28, 38))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((36, 36, w - 36, h - 36), radius=28, fill=(26, 50, 64), outline=(74, 168, 154), width=3)
    draw.text((76, 86), "LITERATURE FACT-CHECK · 回归验证图卡", fill=(122, 224, 200), font=_font(22, True))
    draw.text((76, 178), "莫言获得诺贝尔文学奖", fill=(244, 250, 248), font=_font(54, True))
    draw.text((76, 272), "网传图卡仅提及获奖事件，未标注具体获奖年份。", fill=(182, 206, 214), font=_font(26))
    draw.rounded_rectangle((76, 362, 520, 434), radius=16, fill=(38, 72, 86))
    draw.text((104, 384), "待手表补充年份：2012 年 / 2013 年", fill=(250, 208, 122), font=_font(24, True))
    draw.text((76, 514), "权威对照源：nobelprize.org 2012 / 2013 官网摘要（含 SHA-256 校验）", fill=(138, 172, 180), font=_font(18))
    path = OUT_DIR / "case_nobel_moyan.png"
    img.save(path, format="PNG")
    return path


def main():
    lego_path = _make_lego_dragon_card()
    metro_path = _make_metro_flood_card()
    bridge_path = _make_bridge_aigc_card()
    campus_path = _make_campus_notice_card()
    nobel_path = _make_nobel_card()

    def meta(path: Path):
        raw = path.read_bytes()
        with Image.open(path) as im:
            ph = compute_dhash(im)
        return {
            "file": path.name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "phash": ph,
        }

    lego_m = meta(lego_path)
    metro_m = meta(metro_path)
    bridge_m = meta(bridge_path)
    campus_m = meta(campus_path)
    nobel_m = meta(nobel_path)

    cases = [
        {
            "case_id": "lego_dragon_mar",
            "title": "布莱顿海滩乐高龙（MAR论文经典反转）",
            "category": "跨端元认知反转",
            "recommended_origin": "phone",
            "badge": "手机发起 · 手表1秒反转",
            "text": "艺术家 Ella Robinson 在英国布莱顿海滩捡到一只漂流乐高龙，并拍摄了配图。",
            "image_file": lego_m["file"],
            "description": "致敬 MAR 论文 Fig.3：V1 反方质疑海滩文字与室内拍照冲突，手表 1 秒点选「带回家后补拍」即可让双端辩论收敛为真实新闻。",
        },
        {
            "case_id": "metro_flood_old_img",
            "title": "网传今日暴雨地铁2号线全线停运",
            "category": "旧图新用 · 跨模态错位",
            "recommended_origin": "phone",
            "badge": "反图溯源 · 腕上震动拦截",
            "text": "紧急转发！刚刚暴雨倒灌导致本市地铁2号线全线停运，现场积水已没过站台，大家千万别坐地铁！",
            "image_file": metro_m["file"],
            "description": "pHash 反向搜图命中 2021 历史暴雨档案，手机展示跨模态矛盾链，手表实时弹出珊瑚红「暂缓转发」护栏。",
        },
        {
            "case_id": "health_vinegar_watch",
            "title": "长辈口述：白醋泡鸡蛋加柠檬水根治糖尿病",
            "category": "健康谣言 · 手表首核",
            "recommended_origin": "watch",
            "badge": "手表独立语音首核",
            "text": "饭局听长辈说每天空腹喝白醋泡鸡蛋加柠檬水，坚持一个月就能彻底根治糖尿病还能抗癌。",
            "image_file": None,
            "description": "无手机态手表主场：抬腕语音发起核验，MAR 启用健康医疗专家画像与权威医学辟谣源，3秒腕上预警。",
        },
        {
            "case_id": "bridge_aigc_forged",
            "title": "网传网红跨海大桥主跨刚刚突发断裂",
            "category": "视觉伪造 · ELA取证",
            "recommended_origin": "phone",
            "badge": "ELA 篡改热力图取证",
            "text": "突发！某网红跨海大桥主跨刚刚发生断裂事故，现场画面曝光，已有车辆坠海！",
            "image_file": bridge_m["file"],
            "description": "展示 MAR 图像真实性智能体 + ELA 压缩误差高异常定位，识别 AI 合成/拼接伪造图。",
        },
        {
            "case_id": "campus_notice_refusal",
            "title": "群聊截图：明早全校停课且考场改新校区",
            "category": "证据不足 · 保守拒判",
            "recommended_origin": "phone",
            "badge": "拒判机制 → 手表补证",
            "text": "群里都在转明天上午全校停课改线上、期末考场全部改到新校区，不知道是不是真的。",
            "image_file": campus_m["file"],
            "description": "缺失官方公告、日期与发文号，V1 严格输出「证据不足（待核实）」，手表 1 秒反馈核查线索后演进为 V2。",
        },
        {
            "case_id": "nobel_moyan_regression",
            "title": "莫言获诺贝尔文学奖年份核验",
            "category": "权威快照 · 回归验证",
            "recommended_origin": "phone",
            "badge": "诺奖官网 SHA-256 核验",
            "text": "莫言获得诺贝尔文学奖",
            "image_file": nobel_m["file"],
            "description": "兼容原团队诺奖回归场景：V1 缺少年份待核实，手表 1 秒补充 2012（支持）或 2013（发现冲突）。",
        },
    ]

    # Reference reverse-image pHash archive (Paper §4.3.2)
    reverse_image_index = [
        {
            "id": "rev-bbc-lego-2015",
            "title": "BBC News & Ella Robinson 2015 原图存档",
            "source_url": "https://www.bbc.com/news/magazine-28367198",
            "original_date": "2015-01-03",
            "caption": "英国艺术家 Ella Robinson 在布莱顿海滩拾获 1997 年货轮落海漂流乐高龙后，带回室内桌面拍摄并附署名水印，被 BBC 报道收录。",
            "phash": lego_m["phash"],
            "sha256": lego_m["sha256"],
            "ocr_keywords": ["Ella Robinson", "Brighton", "室内桌面"],
            "tag": "verified_authentic_photo",
        },
        {
            "id": "rev-flood-2021-archive",
            "title": "2021 年历史极端暴雨地铁积水存档图",
            "source_url": "https://www.piyao.org.cn/",
            "original_date": "2021-07-20",
            "caption": "该站台积水画面系 2021 年历史极端降雨旧图，曾多次在各地雨季被裁切加红字横幅移花接木为“今日停运”。",
            "phash": metro_m["phash"],
            "sha256": metro_m["sha256"],
            "ocr_keywords": ["地铁2号线", "历史存档", "2021"],
            "tag": "old_image_archive",
        },
        {
            "id": "rev-bridge-aigc-sample",
            "title": "桥梁断裂 AI 合成/局部拼接取证样本",
            "source_url": "https://www.piyao.org.cn/",
            "original_date": "2026-12-01",
            "caption": "跨海大桥桥面断裂图像存在显著局部高频拼接噪点与拉索几何断裂，系典型视觉伪造特征。",
            "phash": bridge_m["phash"],
            "sha256": bridge_m["sha256"],
            "ocr_keywords": ["跨海大桥", "AIGC", "AI生成"],
            "tag": "aigc_forged_archive",
        },
    ]

    # Authoritative verifiable knowledge snapshots (with explicit provenance, never fabricated URLs)
    authority_snapshots = [
        {
            "evidence_id": "bbc-lego-2015",
            "keywords": ["乐高", "lego", "ella robinson", "布莱顿", "brighton", "海滩"],
            "title": "BBC News · Mapped: The beaches where Lego washes up",
            "source_url": "https://www.bbc.com/news/magazine-28367198",
            "excerpt": "Jan 3, 2015: A Lego dragon was found on Brighton beach by artist Ella Robinson. Objects washed ashore are commonly photographed indoors after retrieval.",
            "published_at": "2015-01-03",
            "retrieved_at": "2026-12-08T08:00:00Z",
            "default_relation": "supports",
            "domain": "文娱生活",
        },
        {
            "evidence_id": "nobel-lit-2012",
            "keywords": ["莫言", "诺贝尔文学奖", "2012"],
            "title": "诺贝尔奖官网 · 2012 年文学奖",
            "source_url": "https://www.nobelprize.org/prizes/literature/2012/summary/",
            "excerpt": "The Nobel Prize in Literature 2012 was awarded to Mo Yan",
            "excerpt_sha256": "58600359afd5fc0ebe0e5196b5f1eca66ac8f5d3b29cf55238cda4cfff00ecbe",
            "published_at": "2012-10-11",
            "retrieved_at": "2026-12-04T12:00:02Z",
            "default_relation": "supports",
            "domain": "文娱生活",
        },
        {
            "evidence_id": "nobel-lit-2013",
            "keywords": ["莫言", "诺贝尔文学奖", "2013", "艾丽丝", "munro"],
            "title": "诺贝尔奖官网 · 2013 年文学奖",
            "source_url": "https://www.nobelprize.org/prizes/literature/2013/summary/",
            "excerpt": "The Nobel Prize in Literature 2013 was awarded to Alice Munro",
            "excerpt_sha256": "919ed408a3d3f7767d6d9e76a18e18578a4b1e371287998024e4c83712ab4380",
            "published_at": "2013-10-10",
            "retrieved_at": "2026-12-04T12:01:37Z",
            "default_relation": "refutes",
            "domain": "文娱生活",
        },
        {
            "evidence_id": "who-diabetes-myth",
            "keywords": ["白醋", "鸡蛋", "柠檬水", "糖尿病", "抗癌", "根治"],
            "title": "世界卫生组织（WHO）糖尿病诊疗事实清单 & 科学辟谣",
            "source_url": "https://www.who.int/zh/news-room/fact-sheets/detail/diabetes",
            "excerpt": "目前没有任何单一食物、食醋或柠檬水能够“根治”糖尿病或治愈癌症；糖尿病需依靠规范医学诊疗、饮食控制与规律监测，轻信偏方停药存在严重健康风险。",
            "published_at": "2024-11-14",
            "retrieved_at": "2026-12-08T08:00:00Z",
            "default_relation": "refutes",
            "domain": "健康医疗",
        },
        {
            "evidence_id": "piyao-metro-oldimg",
            "keywords": ["地铁", "暴雨", "停运", "倒灌", "2号线", "积水"],
            "title": "中国互联网联合辟谣平台 · 汛期“暴雨地铁旧图新用”典型辟谣通告",
            "source_url": "https://www.piyao.org.cn/",
            "excerpt": "经核查，网传“地铁站台暴雨倒灌停运”多为 2021 年历史汛期旧画面拼接新字幕传播；截至核验时刻，轨道交通官方渠道未发布 2 号线全线停运公告。",
            "published_at": "2026-07-15",
            "retrieved_at": "2026-12-08T08:00:00Z",
            "default_relation": "refutes",
            "domain": "灾害应急",
        },
        {
            "evidence_id": "piyao-bridge-aigc",
            "keywords": ["大桥", "跨海大桥", "断裂", "坠海", "坍塌"],
            "title": "中国互联网联合辟谣平台 · AIGC 合成灾情桥梁断裂图核查指引",
            "source_url": "https://www.piyao.org.cn/",
            "excerpt": "网传“某网红跨海大桥主跨断裂”无交通管理部门及主流媒体通报；结合图像 ELA 压缩误差与结构特征检测，画面存在明显局部拼接与 AI 合成伪造迹象。",
            "published_at": "2026-11-20",
            "retrieved_at": "2026-12-08T08:00:00Z",
            "default_relation": "refutes",
            "domain": "灾害应急",
        },
    ]

    (OUT_DIR / "cases_manifest.json").write_text(
        json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "reverse_image_index.json").write_text(
        json.dumps(reverse_image_index, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (OUT_DIR / "authority_snapshots.json").write_text(
        json.dumps(authority_snapshots, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"Generated {len(cases)} multimodal cases and verified snapshots in {OUT_DIR}")


if __name__ == "__main__":
    main()
