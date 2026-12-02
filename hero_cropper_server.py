import os
import json
import re
import csv
import urllib.parse
from http.server import HTTPServer, SimpleHTTPRequestHandler
from PIL import Image, ImageDraw

PORT = 8089
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RAW_DIR = os.path.join(BASE_DIR, "HERO_CROP_RAW")
SELECTION_DIR = os.path.join(BASE_DIR, "hero_selection")
BAN_DIR = os.path.join(BASE_DIR, "hero_ban")
AVATAR_DIR = os.path.join(BASE_DIR, "hero")
CSV_PATH = os.path.join(BASE_DIR, "mlbb_heroes_matrix.csv")

os.makedirs(BAN_DIR, exist_ok=True)
os.makedirs(SELECTION_DIR, exist_ok=True)
os.makedirs(AVATAR_DIR, exist_ok=True)

def load_heroes_matrix():
    matrix = {}
    if os.path.exists(CSV_PATH):
        try:
            with open(CSV_PATH, mode="r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    hid = row.get("HERO ID", "").strip()
                    hname = row.get("HERO NAME", "").strip()
                    if hid.isdigit():
                        matrix[int(hid)] = hname
        except Exception as e:
            print("Error reading mlbb_heroes_matrix.csv:", e)
    return matrix

HERO_NAME_MAP = load_heroes_matrix()

def parse_raw_hero(filename):
    # Match leading digits like '075-卡蒂塔...' or '12-布鲁诺...'
    m = re.match(r"^0*(\d+)", filename)
    if m:
        hero_id = int(m.group(1))
        hero_name = HERO_NAME_MAP.get(hero_id, f"Hero {hero_id}")
        return hero_id, hero_name
    return None, "Unknown"

def create_circle_avatar(crop_img, target_size=(100, 100)):
    img = crop_img.resize(target_size, Image.Resampling.LANCZOS).convert("RGBA")
    scale = 4
    mask_size = (target_size[0] * scale, target_size[1] * scale)
    mask = Image.new("L", mask_size, 0)
    draw = ImageDraw.Draw(mask)
    draw.ellipse((0, 0, mask_size[0], mask_size[1]), fill=255)
    mask = mask.resize(target_size, Image.Resampling.LANCZOS)
    img.putalpha(mask)
    return img

def parse_hero_info(filename):
    # Match pattern like "100_Brody_selection.png"
    match = re.match(r"^(\d+)_(.*)_selection\.png$", filename, re.IGNORECASE)
    if match:
        hero_id = int(match.group(1))
        hero_name = match.group(2).replace("_", " ")
        ban_filename = f"{match.group(1)}_{match.group(2)}_ban.png"
        return hero_id, hero_name, ban_filename
    return None, filename, filename.replace("_selection.png", "_ban.png")

def auto_crop_image(src_path, dst_path, y_offset_ratio=0.03, aspect_ratio=150/70):
    with Image.open(src_path) as img:
        img = img.convert("RGBA")
        w, h = img.size
        
        # Calculate crop box with requested aspect ratio (150:70)
        crop_w = w
        crop_h = int(w / aspect_ratio)
        if crop_h > h:
            crop_h = h
            crop_w = int(h * aspect_ratio)
            
        crop_x = int((w - crop_w) / 2)
        crop_y = int(h * y_offset_ratio)
        if crop_y + crop_h > h:
            crop_y = max(0, h - crop_h)
            
        cropped = img.crop((crop_x, crop_y, crop_x + crop_w, crop_y + crop_h))
        resized = cropped.resize((150, 70), Image.Resampling.LANCZOS)
        resized.save(dst_path, "PNG")

class HeroCropperHandler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        if self.path == "/api/raw-heroes":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            
            raw_heroes = []
            if os.path.exists(RAW_DIR):
                valid_exts = (".png", ".jpg", ".jpeg", ".webp")
                raw_files = [f for f in os.listdir(RAW_DIR) if not f.startswith(".") and f.lower().endswith(valid_exts)]
                
                # Sort numerically by extracted hero id if available, else filename
                def sort_key(fname):
                    hid, _ = parse_raw_hero(fname)
                    return (hid if hid is not None else 9999, fname)
                
                raw_files.sort(key=sort_key)
                
                for f in raw_files:
                    hid, hname = parse_raw_hero(f)
                    clean_name = hname.replace(" ", "_") if hname else "Unknown"
                    avatar_fn = f"{hid}_CIRCLE.png" if hid is not None else None
                    ban_fn = f"{hid}_{clean_name}_ban.png" if hid is not None else None
                    sel_fn = f"{hid}_{clean_name}_selection.png" if hid is not None else None
                    
                    has_avatar = bool(avatar_fn and os.path.exists(os.path.join(AVATAR_DIR, avatar_fn)))
                    has_ban = bool(ban_fn and os.path.exists(os.path.join(BAN_DIR, ban_fn)))
                    has_sel = bool(sel_fn and os.path.exists(os.path.join(SELECTION_DIR, sel_fn)))
                    
                    raw_heroes.append({
                        "rawFilename": f,
                        "heroId": hid,
                        "heroName": hname,
                        "avatarFilename": avatar_fn,
                        "banFilename": ban_fn,
                        "selectionFilename": sel_fn,
                        "hasAvatar": has_avatar,
                        "hasBan": has_ban,
                        "hasSelection": has_sel,
                        "isAllCropped": (has_avatar and has_ban and has_sel),
                        "rawUrl": f"/HERO_CROP_RAW/{urllib.parse.quote(f)}",
                        "avatarUrl": f"/hero/{avatar_fn}" if has_avatar else None,
                        "banUrl": f"/hero_ban/{ban_fn}" if has_ban else None,
                        "selectionUrl": f"/hero_selection/{sel_fn}" if has_sel else None
                    })
            
            self.wfile.write(json.dumps(raw_heroes).encode("utf-8"))
            return

        if self.path == "/api/all-heroes":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            all_h = [{"id": hid, "name": HERO_NAME_MAP[hid]} for hid in sorted(HERO_NAME_MAP.keys())]
            self.wfile.write(json.dumps(all_h).encode("utf-8"))
            return

        if self.path == "/api/heroes":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            
            heroes = []
            if os.path.exists(SELECTION_DIR):
                files = os.listdir(SELECTION_DIR)
                selection_files = [f for f in files if f.endswith("_selection.png")]
                
                # Sort numerically by hero id
                def get_id(fname):
                    h_id, _, _ = parse_hero_info(fname)
                    return h_id if h_id is not None else 9999
                
                selection_files.sort(key=get_id)
                
                for f in selection_files:
                    h_id, h_name, ban_fname = parse_hero_info(f)
                    ban_path = os.path.join(BAN_DIR, ban_fname)
                    is_cropped = os.path.exists(ban_path)
                    heroes.append({
                        "id": h_id,
                        "name": h_name,
                        "selectionFilename": f,
                        "banFilename": ban_fname,
                        "isCropped": is_cropped,
                        "selectionUrl": f"/hero_selection/{f}",
                        "banUrl": f"/hero_ban/{ban_fname}" if is_cropped else None
                    })
            
            self.wfile.write(json.dumps(heroes).encode("utf-8"))
            return

        return super().do_GET()

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body_data = self.rfile.read(content_length).decode("utf-8") if content_length > 0 else "{}"
        try:
            data = json.loads(body_data)
        except Exception:
            data = {}

        if self.path == "/api/save-raw-crops":
            raw_filename = data.get("rawFilename")
            hero_id = data.get("heroId")
            hero_name = str(data.get("heroName", "")).strip()
            
            if not raw_filename or hero_id is None or not hero_name:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Missing rawFilename, heroId, or heroName"}).encode("utf-8"))
                return
            
            src_path = os.path.join(RAW_DIR, raw_filename)
            if not os.path.exists(src_path):
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": f"Raw image not found: {raw_filename}"}).encode("utf-8"))
                return
            
            clean_name = hero_name.replace(" ", "_")
            avatar_fn = f"{hero_id}_CIRCLE.png"
            ban_fn = f"{hero_id}_{clean_name}_ban.png"
            sel_fn = f"{hero_id}_{clean_name}_selection.png"
            
            avatar_dst = os.path.join(AVATAR_DIR, avatar_fn)
            ban_dst = os.path.join(BAN_DIR, ban_fn)
            sel_dst = os.path.join(SELECTION_DIR, sel_fn)
            
            saved_results = {}
            with Image.open(src_path) as img:
                img = img.convert("RGBA")
                w, h = img.size
                
                def extract_box(box_dict):
                    if not box_dict:
                        return None
                    bx = max(0, min(w - 1, int(round(float(box_dict.get("x", 0))))))
                    by = max(0, min(h - 1, int(round(float(box_dict.get("y", 0))))))
                    bw = max(1, min(w - bx, int(round(float(box_dict.get("width", 1))))))
                    bh = max(1, min(h - by, int(round(float(box_dict.get("height", 1))))))
                    return img.crop((bx, by, bx + bw, by + bh))
                
                # Selection crop: 240 x 390
                sel_crop_box = data.get("selectionCrop")
                if sel_crop_box:
                    cropped_sel = extract_box(sel_crop_box)
                    if cropped_sel:
                        resized_sel = cropped_sel.resize((240, 390), Image.Resampling.LANCZOS)
                        resized_sel.save(sel_dst, "PNG")
                        saved_results["selection"] = {
                            "filename": sel_fn,
                            "url": f"/hero_selection/{sel_fn}?t={os.path.getmtime(sel_dst)}"
                        }
                
                # Ban crop: 150 x 70
                ban_crop_box = data.get("banCrop")
                if ban_crop_box:
                    cropped_ban = extract_box(ban_crop_box)
                    if cropped_ban:
                        resized_ban = cropped_ban.resize((150, 70), Image.Resampling.LANCZOS)
                        resized_ban.save(ban_dst, "PNG")
                        saved_results["ban"] = {
                            "filename": ban_fn,
                            "url": f"/hero_ban/{ban_fn}?t={os.path.getmtime(ban_dst)}"
                        }
                
                # Avatar crop: 100 x 100 circle
                avatar_crop_box = data.get("avatarCrop")
                if avatar_crop_box:
                    cropped_avatar = extract_box(avatar_crop_box)
                    if cropped_avatar:
                        circle_avatar = create_circle_avatar(cropped_avatar, (100, 100))
                        circle_avatar.save(avatar_dst, "PNG")
                        saved_results["avatar"] = {
                            "filename": avatar_fn,
                            "url": f"/hero/{avatar_fn}?t={os.path.getmtime(avatar_dst)}"
                        }
            
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": True,
                "heroId": hero_id,
                "heroName": hero_name,
                "saved": saved_results
            }).encode("utf-8"))
            return

        if self.path == "/api/save-crop":
            filename = data.get("selectionFilename")
            crop_box = data.get("cropBox") # { x, y, width, height } in original image px
            
            if not filename:
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Missing filename"}).encode("utf-8"))
                return

            src_path = os.path.join(SELECTION_DIR, filename)
            _, _, ban_fname = parse_hero_info(filename)
            dst_path = os.path.join(BAN_DIR, ban_fname)

            if not os.path.exists(src_path):
                self.send_response(404)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"error": "Selection image not found"}).encode("utf-8"))
                return

            with Image.open(src_path) as img:
                img = img.convert("RGBA")
                w, h = img.size
                
                if crop_box and all(k in crop_box for k in ("x", "y", "width", "height")):
                    cx = max(0, min(w, crop_box["x"]))
                    cy = max(0, min(h, crop_box["y"]))
                    cw = max(1, min(w - cx, crop_box["width"]))
                    ch = max(1, min(h - cy, crop_box["height"]))
                    cropped = img.crop((cx, cy, cx + cw, cy + ch))
                else:
                    # Default auto crop if box not provided
                    crop_w = w
                    crop_h = int(w * 70 / 150)
                    crop_y = int(h * 0.03)
                    cropped = img.crop((0, crop_y, crop_w, crop_y + crop_h))

                resized = cropped.resize((150, 70), Image.Resampling.LANCZOS)
                resized.save(dst_path, "PNG")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": True,
                "banFilename": ban_fname,
                "banUrl": f"/hero_ban/{ban_fname}?t={os.path.getmtime(dst_path)}"
            }).encode("utf-8"))
            return

        elif self.path == "/api/batch-auto-crop":
            y_offset = float(data.get("yOffsetRatio", 0.03))
            files = [f for f in os.listdir(SELECTION_DIR) if f.endswith("_selection.png")]
            processed = 0

            for f in files:
                src = os.path.join(SELECTION_DIR, f)
                _, _, ban_fname = parse_hero_info(f)
                dst = os.path.join(BAN_DIR, ban_fname)
                try:
                    auto_crop_image(src, dst, y_offset_ratio=y_offset)
                    processed += 1
                except Exception as e:
                    print(f"Error processing {f}: {e}")

            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({
                "success": True,
                "processedCount": processed
            }).encode("utf-8"))
            return

        self.send_response(444)
        self.end_headers()

def run(server_class=HTTPServer, handler_class=HeroCropperHandler, port=PORT):
    server_address = ('', port)
    httpd = server_class(server_address, handler_class)
    print(f"Hero Cropper server running at http://localhost:{port}/hero_cropper.html")
    print(f"Hero RAW 3-in-1 Cropper running at http://localhost:{port}/hero_raw_cropper.html")
    httpd.serve_forever()

if __name__ == '__main__':
    run()
