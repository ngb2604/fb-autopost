"""Test cho phần parse/validate JSON caption và các quy tắc an toàn."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from worker.caption import (
    CaptionError,
    build_prompt,
    enforce_shop_address,
    enforce_shop_contact,
    needs_manual_review,
    normalize_hashtags,
    parse_caption_json,
    prepare_image,
    shop_address,
    shop_phone,
)

GOOD = """
{
  "product_type": "áo thun",
  "caption": "Áo thun trắng basic\\nChất vải mềm, dễ phối đồ 😊\\nInbox shop để chọn size nhé!",
  "hashtags": ["ao thun", "#thoi trang", "#ÁO"],
  "confidence": 0.86,
  "warnings": []
}
"""


def test_parse_hop_le():
    r = parse_caption_json(GOOD)
    assert r["product_type"] == "áo thun"
    assert r["confidence"] == pytest.approx(0.86)
    assert r["hashtags"] == ["#aothun", "#thoitrang", "#ao"]


def test_parse_bo_code_fence():
    r = parse_caption_json("```json\n" + GOOD + "\n```")
    assert "Inbox" in r["caption"]


def test_json_hong_bi_tu_choi():
    with pytest.raises(CaptionError):
        parse_caption_json("{khong phai json")
    with pytest.raises(CaptionError):
        parse_caption_json("")
    with pytest.raises(CaptionError):
        parse_caption_json('{"product_type":"x","hashtags":[]}')


def test_confidence_bi_gioi_han():
    r = parse_caption_json(
        '{"caption":"a","hashtags":[],"confidence":9,"warnings":[],"product_type":""}'
    )
    assert r["confidence"] == 1.0
    r = parse_caption_json(
        '{"caption":"a","hashtags":[],"confidence":"x","warnings":[],"product_type":""}'
    )
    assert r["confidence"] == 0.0


def test_hashtag_mac_dinh_duoc_gop_va_gioi_han_6():
    tags = normalize_hashtags(["#a", "b"], defaults=["#c", "#a", "#d", "#e", "#f", "#g"])
    assert len(tags) == 6
    assert tags[0] == "#a"


def test_hashtag_bo_dau_tieng_viet():
    tags = normalize_hashtags(["#ghế văn phòng", "Đồ gỗ cũ", "#thanh-ly"])
    assert tags == ["#ghevanphong", "#dogocu", "#thanhly"]


def test_buoc_duyet_tay_khi_tin_cay_thap():
    assert needs_manual_review({"confidence": 0.3, "warnings": []})[0] is True
    assert needs_manual_review({"confidence": 0.9, "warnings": ["ảnh mờ"]})[0] is True
    ok, reason = needs_manual_review({"confidence": 0.9, "warnings": []})
    assert ok is False and reason == ""


def test_prompt_co_du_thong_tin_shop_va_bai_mau():
    p = build_prompt(
        tone="thân thiện",
        shop_info="Shop A, 0912",
        sample_posts=["Bài mẫu 1"],
        recent_captions=["Caption cũ"],
    )
    assert "Shop A" in p and "Bài mẫu 1" in p and "Caption cũ" in p
    assert "KHÔNG bịa giá" in p


def test_prompt_nhan_nhieu_bai_mau_de_da_dang():
    p = build_prompt(
        tone="thân thiện",
        shop_info="Shop A",
        sample_posts=["Bài mẫu 1", "Bài mẫu 2", "Bài mẫu 3"],
        recent_captions=None,
    )
    assert "Bài mẫu 1" in p and "Bài mẫu 2" in p and "Bài mẫu 3" in p
    assert "Bài mẫu 1\n---\nBài mẫu 2\n---\nBài mẫu 3" in p
    assert "nhiều bài mẫu" in p and "đa dạng" in p


def test_prompt_co_phan_loai_va_kieu_bai():
    p = build_prompt(
        tone="thân thiện",
        shop_info="",
        sample_posts=None,
        recent_captions=None,
        category_name="Ghế văn phòng",
        category_hint="Ghế lưới còn tốt",
        style="single",
    )
    assert "Ghế văn phòng" in p
    assert "Ghế lưới còn tốt" in p
    assert "Bài một ảnh" in p


def test_prompt_mac_dinh_la_album():
    p = build_prompt(
        tone="", shop_info="", sample_posts=None, recent_captions=None
    )
    assert "lô nhiều ảnh" in p


def test_prompt_sang_tao_khong_khuon_mau_cu():
    p = build_prompt(
        tone="", shop_info="", sample_posts=None, recent_captions=None,
        category_name="Ghế văn phòng", style="album", angle_hint="Góc thử nghiệm",
    )
    assert "hook" in p.lower()
    assert "sản phẩm" in p and "vấn đề" in p
    assert "số điện thoại" in p and "địa chỉ" in p
    assert "Không theo khuôn mẫu cố định" in p
    assert "BỐ CỤC BẮT BUỘC" not in p
    assert "🔥 <TÊN NHÓM HÀNG>" not in p
    assert "Góc thử nghiệm" in p
    assert "TRÁNH VĂN MẪU KIỂU AI" in p


def test_prompt_co_nhieu_goc_tiep_can_khac_nhau():
    p = build_prompt(
        tone="thân thiện", shop_info="Shop A", sample_posts=None,
        recent_captions=["Bài cũ"], category_name="Ghế văn phòng",
    )
    assert "GÓC TIẾP CẬN" in p
    assert "Bài cũ" in p
    assert "KHÔNG được mở đầu" in p


def test_prompt_bao_vi_tri_bai_khi_chia_2():
    p = build_prompt(
        tone="", shop_info="", sample_posts=None, recent_captions=None,
        style="album", part=2, parts=2,
    )
    assert "bài 2/2" in p


def test_caption_duoc_chuan_hoa_xuong_dong():
    raw = (
        '{"caption":"Dòng 1\\r\\n\\r\\n  Dòng 2  \\n\\nDòng 3",'
        '"hashtags":[],"confidence":0.9,"warnings":[],"product_type":""}'
    )
    assert parse_caption_json(raw)["caption"] == "Dòng 1\nDòng 2\nDòng 3"


def test_shop_address_lay_tu_dong_kho():
    assert shop_address("Kho: 34B Đại Từ, Hà Nội\nZalo/Hotline: 0973807223") == "34B Đại Từ, Hà Nội"
    assert shop_address("Shop A, 0912") == ""


def test_enforce_shop_address_thay_dia_chi_cu():
    caption = "\n".join(
        [
            "🔥 GHẾ VĂN PHÒNG THANH LÝ 🔥",
            "💥 Ghé kho xem ngay!",
            "✅ Hàng còn đẹp.",
            "💼 Địa chỉ: Kho 34b Đại Từ",
            "📍 Zalo/Hotline: 0973807223",
            "👉 LIÊN HỆ NGAY!",
        ]
    )
    out = enforce_shop_address(caption, "Kho: 34B Đại Từ, Hà Nội\nZalo/Hotline: 0973807223")
    assert "💼 Địa chỉ: 34B Đại Từ, Hà Nội" in out
    assert "34b Đại Từ" not in out
    assert out.count("💼 Địa chỉ:") == 1


def test_enforce_shop_address_chen_neu_thieu():
    caption = "🔥 TIÊU ĐỀ 🔥\n💥 Mở bài\n✅ Đặc điểm\n📍 Zalo/Hotline: 0973807223\n👉 LIÊN HỆ NGAY!"
    out = enforce_shop_address(caption, "Kho: 34B Đại Từ, Hà Nội")
    lines = out.splitlines()
    assert "💼 Địa chỉ: 34B Đại Từ, Hà Nội" in lines
    assert lines.index("💼 Địa chỉ: 34B Đại Từ, Hà Nội") == 3


def test_enforce_shop_address_giu_nguyen_khi_khong_co_dia_chi():
    caption = "🔥 TIÊU ĐỀ 🔥\n💼 Địa chỉ: chỗ cũ"
    assert enforce_shop_address(caption, "Shop A, 0912") == caption


def test_enforce_shop_address_khong_nhan_doi_khi_da_viet_trong_cau():
    caption = "Ghé 34B Đại Từ, Hà Nội xem thử nhé.\n📞 0973807223"
    out = enforce_shop_address(caption, "Kho: 34B Đại Từ, Hà Nội")
    assert out == caption


def test_shop_phone_lay_tu_shop_info():
    info = "Kho: 34B Đại Từ, Hà Nội\nZalo/Hotline: 0973807223 — hỗ trợ gọi xe"
    assert shop_phone(info) == "0973807223"
    assert shop_phone("Không có số") == ""


def test_enforce_shop_contact_them_sdt_neu_thieu():
    info = "Kho: 34B Đại Từ, Hà Nội\nZalo/Hotline: 0973807223"
    out = enforce_shop_contact("Ghế xoay còn đẹp, ghé kho xem thử.", info)
    assert "34B Đại Từ, Hà Nội" in out
    assert "0973807223" in out


def test_enforce_shop_contact_giu_nguyen_khi_du_thong_tin():
    info = "Kho: 34B Đại Từ, Hà Nội\nZalo/Hotline: 0973807223"
    caption = "Ghé 34B Đại Từ, Hà Nội xem thử nhé.\nZalo: 0973 807 223"
    assert enforce_shop_contact(caption, info) == caption


def test_prepare_image_resize_va_xoay():
    img = Image.new("RGB", (3000, 1200), "white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    out = prepare_image(buf.getvalue(), max_edge=1600)
    with Image.open(io.BytesIO(out)) as resized:
        assert resized.format == "JPEG"
        assert max(resized.size) <= 1600
