# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "pymupdf",
#     "pillow",
# ]
# ///

import io
import re
import argparse
from pathlib import Path

import fitz  # PyMuPDF 套件
from PIL import Image, ImageChops, ImageDraw


def trim_white_borders(image_bytes, padding=10):
    """
    接收圖片位元組，自動偵測並裁切掉四周多餘的純白背景，最後加上自訂邊距
    """
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    bg = Image.new(img.mode, img.size, (255, 255, 255))
    diff = ImageChops.difference(img, bg)
    bbox = diff.getbbox()

    if bbox:
        left = max(0, bbox[0] - padding)
        upper = max(0, bbox[1] - padding)
        right = min(img.width, bbox[2] + padding)
        lower = min(img.height, bbox[3] + padding)
        return img.crop((left, upper, right, lower))

    return img


def auto_crop_pdf_questions(pdf_path: str):
    doc = fitz.open(pdf_path)
    question_counter = 1
    total_questions = 40

    print(f"盤點 PDF 成功，開始執行【題組與題目自動分離】與【智能去白邊】...")

    for page_num in range(len(doc)):
        page = doc[page_num]
        matches = []

        # ==========================================
        # 1. 抓取一般「題目」（精準視覺定位）
        # ==========================================
        while question_counter <= total_questions:
            instances = page.search_for(f"{question_counter}. ")
            if not instances:
                instances = page.search_for(f"{question_counter}.")

            if instances:
                instances.sort(key=lambda inst: inst.y0)
                matches.append(
                    {
                        "type": "question",
                        "num": f"第_{question_counter:02d}_題",
                        "y0": instances[0].y0,
                        "x0": instances[0].x0,
                    }
                )
                question_counter += 1
            else:
                break

        # ==========================================
        # 2. 抓取「題組」區塊（視覺搜尋 + 局部範圍文字辨識）
        # ==========================================
        group_instances = page.search_for("題組")
        for inst in group_instances:
            rect = fitz.Rect(
                0, max(0, inst.y0 - 5), page.rect.x1, min(page.rect.y1, inst.y1 + 15)
            )
            text_in_rect = (
                page.get_text("text", clip=rect).replace(" ", "").replace("\n", "")
            )

            m = re.search(r"第(\d+)[-~至－—～](\d+)題", text_in_rect)
            group_name = None
            if m:
                group_name = f"題組_{m.group(1)}-{m.group(2)}"
            elif text_in_rect.startswith("題組:") or text_in_rect.startswith("題組："):
                group_name = f"題組_未知_{int(inst.y0)}"

            if group_name and not any(
                abs(existing["y0"] - inst.y0) < 10 for existing in matches
            ):
                matches.append(
                    {
                        "type": "group",
                        "num": group_name,
                        "y0": inst.y0,
                        "x0": inst.x0,
                    }
                )

        # ==========================================
        # 3. 獨立偵測「頁尾邊界」（終極版：拆解到單字層級）
        # ==========================================
        page_bottom_limit = page.rect.y1 - 5

        for marker in ["作答完畢", "試題結束", "請翻頁", "請繼續作答"]:
            for inst in page.search_for(marker):
                if inst.y0 > page.rect.y1 * 0.7:
                    page_bottom_limit = min(page_bottom_limit, inst.y0)

        words = page.get_text("words")
        for w in words:
            x0, y0, x1, y1, text, *_ = w
            if y0 > page.rect.y1 * 0.85:
                clean_w = text.replace("-", "").replace(" ", "")
                if clean_w.isdigit() and len(clean_w) <= 3:
                    page_bottom_limit = min(page_bottom_limit, y0)

        if not matches:
            continue

        # ==========================================
        # 4. 智能動態分欄處理
        # ==========================================
        mid_x = page.rect.x1 / 2
        is_double_column = any(m["x0"] > (page.rect.x1 * 0.45) for m in matches)

        columns_to_process = []

        if is_double_column:
            left_matches = [m for m in matches if m["x0"] < (page.rect.x1 * 0.45)]
            right_matches = [m for m in matches if m["x0"] >= (page.rect.x1 * 0.45)]
            left_matches.sort(key=lambda x: x["y0"])
            right_matches.sort(key=lambda x: x["y0"])
            if left_matches:
                columns_to_process.append(
                    {"matches": left_matches, "x_range": (0, mid_x)}
                )
            if right_matches:
                columns_to_process.append(
                    {"matches": right_matches, "x_range": (mid_x, page.rect.x1)}
                )
        else:
            matches.sort(key=lambda x: x["y0"])
            columns_to_process.append(
                {"matches": matches, "x_range": (0, page.rect.x1)}
            )

        # ==========================================
        # 5. 分欄式千層糕切圖
        # ==========================================
        for col in columns_to_process:
            col_matches = col["matches"]
            x0_bound, x1_bound = col["x_range"]

            for i, match in enumerate(col_matches):
                item_name = match["num"]
                current_y0 = match["y0"]

                y0 = max(0, current_y0 - 12)

                if i + 1 < len(col_matches):
                    y1 = col_matches[i + 1]["y0"] - 12
                else:
                    y1 = page_bottom_limit - 5

                if y1 <= y0:
                    y1 = current_y0 + 150

                crop_rect = fitz.Rect(x0_bound, y0, x1_bound, y1)
                mat = fitz.Matrix(2.5, 2.5)
                pix = page.get_pixmap(matrix=mat, clip=crop_rect)

                img_bytes = pix.tobytes("png")
                final_img = trim_white_borders(img_bytes, padding=10)

                output_filename = f"{item_name}.png"
                final_img.save(output_filename)
                print(f" [完美分離] -> {output_filename}")


def crop_math_questions(pdf_path, output_dir, expected_count=25):
    """裁切單欄數學題本；以字元位置移除題號，保留題幹與選項。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    found = {}
    with fitz.open(pdf_path) as doc:
        for page_index, page in enumerate(doc):
            starts = []
            for block in page.get_text('rawdict')['blocks']:
                for line in block.get('lines', []):
                    chars = [c for span in line['spans'] for c in span['chars']]
                    text = ''.join(c['c'] for c in chars)
                    match = re.match(r'^\s*(\d{1,2})\.', text)
                    if not match or line['bbox'][0] >= page.rect.width * 0.14:
                        continue
                    n = int(match.group(1))
                    number_chars = chars[match.start(1):match.end()]
                    starts.append((n, line['bbox'][1], number_chars))
            starts.sort(key=lambda item: item[1])
            for i, (n, y, chars) in enumerate(starts):
                if n in found or not 1 <= n <= expected_count:
                    raise ValueError(f'第 {page_index + 1} 頁的題號 {n} 重複或超出範圍')
                footer = min((r.y0 for marker in ('請繼續作答', '作答完畢', '試題結束', '請翻頁')
                              for r in page.search_for(marker) if r.y0 > page.rect.height * .7),
                             default=page.rect.height - 15)
                bottom = starts[i + 1][1] - 8 if i + 1 < len(starts) else footer - 5
                if i + 1 < len(starts):
                    next_y = starts[i + 1][1]
                    for block in page.get_text('dict')['blocks']:
                        for line in block.get('lines', []):
                            top, end = line['bbox'][1], line['bbox'][3]
                            # 下一題的分子、上標或根號可能伸入前一題底部。
                            if next_y - 30 <= top < next_y - 8 and end > bottom:
                                bottom = min(bottom, top - 2)
                # 公式中的根號、分子或上標可能高於題號一行。
                clip = fitz.Rect(0, max(0, y - 30), page.rect.width, bottom)
                # 字框跨越截圖邊界時，提醒人工比對；符號也可能是向量圖形，
                # 沒有警告並不代表圖片已通過視覺檢查。
                crossing = []
                for block in page.get_text('dict')['blocks']:
                    for line in block.get('lines', []):
                        box = fitz.Rect(line['bbox'])
                        if box.y0 < clip.y0 < box.y1 or box.y0 < clip.y1 < box.y1:
                            crossing.append(''.join(s['text'] for s in line['spans'])[:30])
                if crossing:
                    print(f'注意：第 {n} 題截圖邊界與文字字框相交，請檢查：{crossing}')
                scale = 2.5
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False)
                img = Image.open(io.BytesIO(pix.tobytes('png'))).convert('RGB')
                # 題號與題幹的字框偶爾重疊；句點字框最右側包含空白，
                # 略縮遮蓋區以保留緊接其後的引號。
                x0 = min(c['bbox'][0] for c in chars) - 1
                x1 = chars[-1]['bbox'][2] - 1
                y0 = min(c['bbox'][1] for c in chars) - 2
                y1 = max(c['bbox'][3] for c in chars) + 2
                ImageDraw.Draw(img).rectangle((int(x0 * scale), int((y0 - clip.y0) * scale),
                                               int(x1 * scale), int((y1 - clip.y0) * scale)), fill='white')
                buf = io.BytesIO()
                img.save(buf, format='PNG')
                final = trim_white_borders(buf.getvalue(), padding=10)
                final.save(output_dir / f'第_{n:02d}_題.png')
                found[n] = page_index + 1
    missing = sorted(set(range(1, expected_count + 1)) - found.keys())
    if missing:
        raise ValueError(f'題號未完整辨識：{missing}；請檢查版面是否跨頁或分欄')
    return found


def main():
    parser = argparse.ArgumentParser(description='題本試題截圖')
    parser.add_argument('--math-pdf', help='單欄數學題本 PDF 路徑')
    parser.add_argument('--output-dir', default='.', help='輸出資料夾')
    parser.add_argument('--count', type=int, default=25, help='預期題數')
    args = parser.parse_args()
    if args.math_pdf:
        pages = crop_math_questions(args.math_pdf, args.output_dir, args.count)
        print(f'已輸出 {len(pages)} 題（不含題號）至 {args.output_dir}')
        return
    pdf_file_name = "115年縣市學習能力檢測題本三年級國語科題本.pdf"
    try:
        auto_crop_pdf_questions(pdf_file_name)
        print("\n🎉 所有題組與題目已成功分離裁切！")
    except Exception as e:
        print(f"❌ 發生錯誤：{e}")


if __name__ == "__main__":
    main()
