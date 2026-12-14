"""
SSCASN CPNS 2026 Formasi Scraper & Static HTML Generator.

Fetches public formasi data from api-rekrutmen.bkn.go.id, filters for
Seleksi CASN Nasional 2026 (UMUM) matching S-1 Teknik Informatika and
S-1 Sistem Informasi, enriches each instansi with SKB (Full CAT vs Non-CAT)
metadata, and generates a standalone index.html viewer.

Usage:
    python sscasn_scraper.py
    python sscasn_scraper.py --cache path/to/casn_2026_spf.json
"""

import argparse
import json
import re
import urllib.request
from datetime import datetime
from pathlib import Path

API_BASE = "https://api-rekrutmen.bkn.go.id"
EVENTS_URL = f"{API_BASE}/portal/api/event"
SPF_URL = f"{API_BASE}/portal/api/spf"

TARGET_EVENT_NAME = "Seleksi CASN Nasional 2026"
DEFAULT_EVENT_ID = "01a1f6d0-b9de-7098-8ffc-ea929f5ad285"
TARGET_JENIS = "UMUM"
MAJORS = [
    ("TI", "S-1 TEKNIK INFORMATIKA"),
    ("SI", "S-1 SISTEM INFORMASI"),
]


def fetch_json(url: str, timeout: int = 120):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def resolve_event_id() -> str:
    try:
        events = fetch_json(EVENTS_URL, timeout=30).get("data", [])
        for ev in events:
            if (ev.get("nama_event") or "").strip().lower() == TARGET_EVENT_NAME.lower():
                return ev["event_id"]
    except Exception as exc:
        print(f"Warning: could not query events endpoint ({exc}); using default event_id.")
    return DEFAULT_EVENT_ID

# SKB classification based on CPNS 2026 announcements & public references
# type: "full_cat" | "mixed" | "non_cat"
SKB_INFO = {
    "Badan Gizi Nasional": {
        "type": "full_cat",
        "label": "Full CAT",
        "detail": "SKB 100% CAT BKN tanpa tes tambahan/wawancara.",
    },
    "Kementerian Hukum": {
        "type": "full_cat",
        "label": "Full CAT",
        "detail": "SKB 100% CAT BKN (100 soal, 90 menit) tanpa wawancara/tes tambahan.",
    },
    "Badan Pusat Statistik": {
        "type": "full_cat",
        "label": "Full CAT",
        "detail": "SKB 100% CAT BKN tanpa tes tambahan.",
    },
    "Kementerian Koperasi": {
        "type": "full_cat",
        "label": "Full CAT",
        "detail": "SKB CAT BKN murni (tersedia nilai tambahan sertifikasi tertentu jika ada).",
    },
    "Kementerian Kependudukan Dan Pembangunan Keluarga/Badan Kependudukan Dan Keluarga Berencana Nasional": {
        "type": "full_cat",
        "label": "Full CAT",
        "detail": "SKB CAT BKN murni (cek pengumuman resmi instansi untuk ketentuan detail per jabatan).",
    },
    "Kementerian Kehutanan": {
        "type": "mixed",
        "label": "Tergantung Jabatan",
        "detail": "Non-CAT (kesehatan/kesamaptaan) untuk jabatan lapangan seperti Polhut & Manggala Agni; formasi non-lapangan (Analis SDM, Auditor, Pranata Komputer, dll.) umumnya CAT BKN.",
    },
    "Kementerian Pertanian": {
        "type": "mixed",
        "label": "Tergantung Jabatan",
        "detail": "Utamanya CAT BKN; beberapa jabatan fungsional/teknis tertentu dapat menyertakan wawancara atau praktik (cek pengumuman resmi Kementan).",
    },
    "Kementerian Pendidikan Dasar dan Menengah": {
        "type": "mixed",
        "label": "Tergantung Jabatan",
        "detail": "Non-CAT (microteaching/psikotes/wawancara) untuk Guru/Sekolah Unggul; formasi non-guru umumnya CAT BKN (cek casn.kemendikdasmen.go.id).",
    },
    "Kementerian Pendidikan Tinggi, Sains, dan Teknologi": {
        "type": "mixed",
        "label": "Tergantung Jabatan",
        "detail": "Non-CAT (microteaching & wawancara) untuk Dosen; formasi non-dosen/tenaga teknis umumnya CAT BKN (cek osdm.kemdiktisaintek.go.id).",
    },
    "Mahkamah Agung RI": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "Untuk fungsional/pelaksana: SKB CAT BKN (50%) + Tes Potensi Akademik MA (40%) + Wawancara (10%).",
    },
    "Kementerian Imigrasi dan Pemasyarakatan": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + SKB Tambahan (Kesamaptaan/Kesehatan/Psikotes/Wawancara sesuai jabatan).",
    },
    "Badan Pengawasan Keuangan dan Pembangunan": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN (50%) + Psikotes (40%, ambang batas 61) + Wawancara (10%).",
    },
    "Badan Pemeriksa Keuangan": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + SKB Tambahan (Tes Psikologi Lanjutan, Tes Psikiatri, & Wawancara Pengguna).",
    },
    "Kejaksaan Republik Indonesia": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN (50%) + Praktik Kerja (40%) + Wawancara (10%), disertai tes kesehatan/jiwa & psikotes.",
    },
    "Kementerian Keuangan": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + Psikotes + Tes Kesehatan & Kebugaran (TKK) + Wawancara kompetensi.",
    },
    "Kementerian Luar Negeri": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + Tes Bahasa Asing (Inggris) + Esai & Wawancara Substansi + Kesehatan Fisik & Psikis.",
    },
    "Kementerian Kelautan dan Perikanan": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN (50%) + SKB Tambahan (50%: Tes Potensi & Kepribadian, IQ, SJT).",
    },
    "Kepolisian Negara": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + Pemeriksaan Kesehatan (Rikkes), Kesamaptaan Jasmani, & Psikologi.",
    },
    "Badan Intelijen Negara": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + Kesehatan Jasmani/Rohani, Psikotes Lanjutan, Wawancara Mental Ideologi, & Kesamaptaan.",
    },
    "Kementerian Hak Asasi Manusia": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN (50%) + Tes Praktik Kerja (40%) + Wawancara (10%).",
    },
}


def split_pend(s):
    if not s:
        return []
    t, n, r = [], 0, ""
    for ch in s:
        if ch == "(":
            n += 1
        elif ch == ")":
            n = max(0, n - 1)
        if (ch == "|" or ch == "/") and n == 0:
            t.append(r)
            r = ""
        else:
            r += ch
    t.append(r)
    return [x.strip() for x in t if x.strip()]


def norm(s):
    return re.sub(r"\s+", " ", s.strip().upper())


def parse_pend(s):
    v = norm(s)
    idx = v.find(" ")
    if idx == -1:
        return (v, "")
    return (v[:idx], v[idx + 1 :].strip())


def match_one(a, b):
    na, nb = norm(a), norm(b)
    if na == nb:
        return True
    ja, ma = parse_pend(na)
    jb, mb = parse_pend(nb)
    return ja == jb and (ma == "SEMUA JURUSAN" or mb == "SEMUA JURUSAN")


def match_pend(field, target):
    if not field:
        return False
    parts = split_pend(field)
    tparts = split_pend(target)
    return any(any(match_one(p, tp) for p in parts) for tp in tparts)


parser = argparse.ArgumentParser(description="Scrape SSCASN CPNS 2026 formasi and build index.html")
parser.add_argument("--cache", type=Path, help="Optional path to a local casn_2026_spf.json file to skip downloading")
parser.add_argument(
    "--output",
    type=Path,
    default=Path(__file__).with_name("index.html"),
    help="Output HTML path (default: index.html next to this script)",
)
args = parser.parse_args()
OUT = str(args.output)

if args.cache:
    print(f"Loading cached JSON from {args.cache} ...")
    with open(args.cache, "r", encoding="utf-8") as f:
        raw = json.load(f)
    TARGET_EVENT = DEFAULT_EVENT_ID
else:
    TARGET_EVENT = resolve_event_id()
    url = f"{SPF_URL}/{TARGET_EVENT}"
    print(f"Fetching live formasi from {url} (~70 MB, please wait) ...")
    raw = fetch_json(url, timeout=180)

data = raw.get("data", [])

syarat_pool = []
syarat_idx = {}


def intern_syarat(item):
    nama = (item.get("nama") or "").strip()
    mand = 1 if item.get("mandatory") else 0
    key = (nama, mand)
    if key not in syarat_idx:
        syarat_idx[key] = len(syarat_pool)
        syarat_pool.append([nama, mand])
    return syarat_idx[key]


records = []
for r in data:
    if r.get("event_id") != TARGET_EVENT or r.get("jenis_formasi") != TARGET_JENIS:
        continue
    matched_codes = [code for code, label in MAJORS if match_pend(r.get("nama_pendidikan"), label)]
    if not matched_codes:
        continue
    pend_list = split_pend(r.get("nama_pendidikan") or "")
    syarat_ids = [intern_syarat(s) for s in (r.get("persyaratan") or []) if s.get("nama")]
    inst = r.get("instansi") or ""
    skb = SKB_INFO.get(
        inst,
        {
            "type": "mixed",
            "label": "Cek Pengumuman",
            "detail": "Belum terverifikasi — cek PDF pengumuman resmi instansi.",
        },
    )
    records.append(
        {
            "id": r.get("id", ""),
            "m": matched_codes,
            "instansi": inst,
            "jabatan": r.get("nama_jabatan") or "",
            "lokasi": r.get("lokasi_formasi") or "",
            "jumlah": int(r.get("jumlah") or 0),
            "gajiMin": int(r.get("penghasilan_min") or 0),
            "gajiMax": int(r.get("penghasilan_max") or 0),
            "usiaMin": r.get("usia_min"),
            "usiaMax": r.get("usia_max"),
            "pendCount": len(pend_list),
            "pend": pend_list,
            "jobdesc": (r.get("jobdesc") or "").strip(),
            "syarat": syarat_ids,
            "skbType": skb["type"],
            "skbLabel": skb["label"],
            "skbDetail": skb["detail"],
        }
    )

records.sort(
    key=lambda r: (
        -r["jumlah"],
        -r["gajiMax"],
        r["instansi"],
        r["jabatan"],
    )
)

payload = {
    "meta": {
        "event": "Seleksi CASN Nasional 2026",
        "jenisFormasi": TARGET_JENIS,
        "scrapedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "source": "https://sscasn.bkn.go.id/daftar-formasi/",
    },
    "majors": [{"code": code, "label": label} for code, label in MAJORS],
    "syaratPool": syarat_pool,
    "records": records,
}

json_str = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")

html = f"""<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Daftar Formasi CPNS 2026 — UMUM • S-1 Teknik Informatika / Sistem Informasi</title>
  <style>
    :root {{
      --bg: #f8fafc;
      --surface: #ffffff;
      --surface-2: #f1f5f9;
      --border: #e2e8f0;
      --text: #0f172a;
      --muted: #64748b;
      --primary: #0284c7;
      --primary-dark: #0369a1;
      --primary-soft: #e0f2fe;
      --accent: #059669;
      --accent-soft: #d1fae5;
      --warn: #b45309;
      --warn-soft: #fef3c7;
      --danger: #be123c;
      --danger-soft: #ffe4e6;
      --shadow: 0 1px 3px rgba(15, 23, 42, 0.08), 0 1px 2px rgba(15, 23, 42, 0.04);
      --radius: 12px;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }}
    .container {{
      max-width: 1420px;
      margin: 0 auto;
      padding: 24px 20px 48px;
    }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      margin-bottom: 18px;
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 1.6rem;
      letter-spacing: -0.02em;
    }}
    .badges {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
      background: var(--primary-soft);
      color: var(--primary-dark);
    }}
    .badge.neutral {{
      background: var(--surface-2);
      color: var(--muted);
    }}
    .header-actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }}
    button, select, input {{
      font: inherit;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 8px 14px;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
    }}
    .btn:hover {{
      border-color: var(--primary);
      color: var(--primary-dark);
    }}
    .btn.primary {{
      background: var(--primary);
      border-color: var(--primary);
      color: #fff;
    }}
    .btn.primary:hover {{
      background: var(--primary-dark);
      color: #fff;
    }}

    /* Major switcher */
    .major-bar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 18px;
    }}
    .major-switcher {{
      display: inline-flex;
      flex-wrap: wrap;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 4px;
      gap: 4px;
      box-shadow: var(--shadow);
    }}
    .major-btn {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      border: none;
      background: transparent;
      padding: 9px 16px;
      border-radius: 9px;
      font-size: 0.86rem;
      font-weight: 700;
      color: var(--muted);
      cursor: pointer;
      transition: all 0.15s ease;
    }}
    .major-btn:hover {{
      color: var(--text);
    }}
    .major-btn.active {{
      background: var(--primary);
      color: #fff;
      box-shadow: 0 2px 6px rgba(2, 132, 199, 0.3);
    }}
    .major-btn .pill {{
      font-size: 0.74rem;
      padding: 2px 7px;
      border-radius: 999px;
      background: var(--surface-2);
      color: var(--muted);
      font-weight: 700;
    }}
    .major-btn.active .pill {{
      background: rgba(255, 255, 255, 0.22);
      color: #fff;
    }}

    .stats {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 12px;
      margin-bottom: 18px;
    }}
    .stat-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 18px;
      box-shadow: var(--shadow);
    }}
    .stat-label {{
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }}
    .stat-value {{
      font-size: 1.65rem;
      font-weight: 800;
      margin-top: 4px;
      color: var(--text);
    }}
    .stat-sub {{
      font-size: 0.78rem;
      color: var(--muted);
      margin-top: 2px;
    }}

    .tabs {{
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 4px;
      margin-bottom: 16px;
      gap: 4px;
    }}
    .tab {{
      border: none;
      background: transparent;
      padding: 8px 16px;
      border-radius: 8px;
      font-size: 0.86rem;
      font-weight: 600;
      color: var(--muted);
      cursor: pointer;
    }}
    .tab.active {{
      background: var(--surface);
      color: var(--primary-dark);
      box-shadow: var(--shadow);
    }}

    .controls {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
      margin-bottom: 16px;
      box-shadow: var(--shadow);
      display: grid;
      grid-template-columns: 1.8fr 1.5fr 1.1fr 1.1fr 0.9fr 1fr;
      gap: 12px;
      align-items: end;
    }}
    @media (max-width: 1180px) {{
      .controls {{ grid-template-columns: 1fr 1fr 1fr; }}
    }}
    @media (max-width: 640px) {{
      .controls {{ grid-template-columns: 1fr; }}
    }}
    .field label {{
      display: block;
      font-size: 0.76rem;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 5px;
    }}
    .field input, .field select {{
      width: 100%;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fff;
      font-size: 0.85rem;
      color: var(--text);
    }}
    .field input:focus, .field select:focus {{
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.14);
    }}

    /* Custom Multi-Select Dropdown */
    .ms-wrap {{
      position: relative;
    }}
    .ms-trigger {{
      width: 100%;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fff;
      font-size: 0.85rem;
      color: var(--text);
      cursor: pointer;
      text-align: left;
      transition: border-color 0.15s ease, box-shadow 0.15s ease;
    }}
    .ms-trigger:hover {{
      border-color: #cbd5e1;
    }}
    .ms-wrap.open .ms-trigger {{
      border-color: var(--primary);
      box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.14);
    }}
    .ms-trigger-text {{
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      flex: 1;
    }}
    .ms-count {{
      background: var(--primary-soft);
      color: var(--primary-dark);
      font-size: 0.72rem;
      font-weight: 700;
      padding: 1px 7px;
      border-radius: 999px;
      flex-shrink: 0;
    }}
    .ms-caret {{
      font-size: 0.7rem;
      color: var(--muted);
      flex-shrink: 0;
      transition: transform 0.15s ease;
    }}
    .ms-wrap.open .ms-caret {{
      transform: rotate(180deg);
    }}
    .ms-panel {{
      display: none;
      position: absolute;
      top: calc(100% + 6px);
      left: 0;
      min-width: 100%;
      width: max-content;
      max-width: min(380px, 90vw);
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      box-shadow: 0 12px 28px rgba(15, 23, 42, 0.14);
      z-index: 60;
      overflow: hidden;
    }}
    .ms-wrap.open .ms-panel {{
      display: block;
    }}
    .ms-head {{
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-2);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }}
    .ms-search {{
      width: 100%;
      padding: 6px 8px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.82rem;
      background: #fff;
    }}
    .ms-actions {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.76rem;
    }}
    .ms-link {{
      border: none;
      background: none;
      color: var(--primary-dark);
      font-weight: 600;
      cursor: pointer;
      padding: 2px 4px;
    }}
    .ms-link:hover {{
      text-decoration: underline;
    }}
    .ms-list {{
      max-height: 260px;
      overflow-y: auto;
      padding: 4px;
    }}
    .ms-item {{
      display: flex;
      align-items: flex-start;
      gap: 8px;
      padding: 7px 8px;
      border-radius: 7px;
      cursor: pointer;
      font-size: 0.83rem;
      user-select: none;
    }}
    .ms-item:hover {{
      background: var(--surface-2);
    }}
    .ms-item input[type="checkbox"] {{
      width: 15px;
      height: 15px;
      margin: 2px 0 0;
      accent-color: var(--primary);
      flex-shrink: 0;
      cursor: pointer;
    }}
    .ms-item-body {{
      flex: 1;
      min-width: 0;
    }}
    .ms-item-title {{
      font-weight: 600;
      color: var(--text);
      line-height: 1.3;
    }}
    .ms-item-sub {{
      font-size: 0.74rem;
      color: var(--muted);
      margin-top: 2px;
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }}

    .toolbar {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 10px;
      font-size: 0.85rem;
      color: var(--muted);
    }}

    .note-banner {{
      background: #fffbeb;
      border: 1px solid #fde68a;
      color: #92400e;
      border-radius: 10px;
      padding: 10px 14px;
      font-size: 0.82rem;
      margin-bottom: 14px;
    }}

    .table-wrap {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      overflow-x: auto;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.85rem;
    }}
    thead th {{
      position: sticky;
      top: 0;
      background: var(--surface-2);
      color: var(--muted);
      font-size: 0.74rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      text-align: left;
      padding: 12px 12px;
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
      cursor: pointer;
      user-select: none;
    }}
    thead th:hover {{
      color: var(--text);
    }}
    thead th.num, tbody td.num {{
      text-align: right;
    }}
    tbody tr {{
      border-bottom: 1px solid var(--border);
      transition: background 0.1s ease;
    }}
    tbody tr:last-child {{
      border-bottom: none;
    }}
    tbody tr:hover {{
      background: #f8fafc;
    }}
    tbody td {{
      padding: 12px 12px;
      vertical-align: top;
    }}
    .rank {{
      font-weight: 700;
      color: var(--muted);
      width: 44px;
    }}
    .kebutuhan-pill {{
      display: inline-block;
      min-width: 46px;
      text-align: center;
      padding: 4px 10px;
      border-radius: 999px;
      font-weight: 800;
      font-size: 0.88rem;
      background: var(--primary-soft);
      color: var(--primary-dark);
    }}
    .kebutuhan-pill.high {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .skb-pill {{
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 700;
      white-space: nowrap;
      cursor: help;
    }}
    .skb-pill.full_cat {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .skb-pill.mixed {{
      background: var(--warn-soft);
      color: var(--warn);
    }}
    .skb-pill.non_cat {{
      background: var(--danger-soft);
      color: var(--danger);
    }}
    .jabatan-title {{
      font-weight: 700;
      color: var(--text);
      margin-bottom: 3px;
    }}
    .lokasi-text {{
      font-size: 0.8rem;
      color: var(--muted);
    }}
    .instansi-name {{
      font-weight: 600;
      color: var(--text);
    }}
    .salary {{
      white-space: nowrap;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }}
    .pend-badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.76rem;
      font-weight: 600;
      background: var(--surface-2);
      color: var(--muted);
      white-space: nowrap;
    }}
    .pend-badge.focused {{
      background: var(--accent-soft);
      color: var(--accent);
    }}
    .pend-badge.broad {{
      background: var(--warn-soft);
      color: var(--warn);
    }}

    .pagination {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-top: 14px;
    }}
    .page-btns {{
      display: flex;
      gap: 6px;
      align-items: center;
    }}

    .inst-bar-bg {{
      width: 100%;
      height: 10px;
      background: var(--surface-2);
      border-radius: 999px;
      overflow: hidden;
      min-width: 100px;
    }}
    .inst-bar-fill {{
      height: 100%;
      background: linear-gradient(90deg, var(--primary), #38bdf8);
      border-radius: 999px;
    }}

    /* Modal */
    .modal-backdrop {{
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.55);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
      z-index: 100;
    }}
    .modal-backdrop.open {{
      display: flex;
    }}
    .modal {{
      background: var(--surface);
      border-radius: 14px;
      max-width: 780px;
      width: 100%;
      max-height: 88vh;
      overflow-y: auto;
      padding: 24px;
      box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
    }}
    .modal-header {{
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 14px;
      margin-bottom: 16px;
    }}
    .modal-header h2 {{
      margin: 0 0 4px;
      font-size: 1.2rem;
    }}
    .detail-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }}
    .detail-box {{
      background: var(--surface-2);
      border-radius: 10px;
      padding: 10px 12px;
    }}
    .detail-box .lbl {{
      font-size: 0.72rem;
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
    }}
    .detail-box .val {{
      font-size: 0.94rem;
      font-weight: 700;
      margin-top: 2px;
    }}
    .skb-callout {{
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 0.86rem;
      margin-bottom: 14px;
      border: 1px solid var(--border);
      background: var(--surface-2);
    }}
    .section-title {{
      font-size: 0.8rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      margin: 16px 0 8px;
    }}
    .chip-list {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .chip {{
      padding: 4px 9px;
      border-radius: 6px;
      font-size: 0.78rem;
      background: var(--surface-2);
      color: var(--text);
    }}
    .chip.highlight {{
      background: var(--primary-soft);
      color: var(--primary-dark);
      font-weight: 700;
    }}
    .syarat-list {{
      margin: 0;
      padding-left: 18px;
      font-size: 0.85rem;
    }}
    .syarat-list li {{
      margin-bottom: 6px;
    }}
    .hidden {{ display: none !important; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>Daftar Formasi CPNS 2026 — Ranked by Kebutuhan</h1>
        <div class="badges">
          <span class="badge" id="metaEvent"></span>
          <span class="badge" id="metaJenis"></span>
          <span class="badge" id="metaPend"></span>
          <span class="badge neutral" id="metaTime"></span>
        </div>
      </div>
      <div class="header-actions">
        <button class="btn" id="btnReset">Reset Filter</button>
        <button class="btn primary" id="btnCsv">Export CSV</button>
      </div>
    </header>

    <div class="major-bar">
      <div class="major-switcher" id="majorSwitcher" role="tablist" aria-label="Pilih Jurusan"></div>
      <div class="tabs" style="margin-bottom:0;">
        <button class="tab active" data-tab="table">Daftar Formasi</button>
        <button class="tab" data-tab="instansi">Ringkasan per Instansi</button>
      </div>
    </div>

    <div class="stats">
      <div class="stat-card">
        <div class="stat-label">Formasi Cocok</div>
        <div class="stat-value" id="statFormasi">-</div>
        <div class="stat-sub" id="statFormasiSub"></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Total Kebutuhan (Kuota)</div>
        <div class="stat-value" id="statKebutuhan">-</div>
        <div class="stat-sub" id="statKebutuhanSub"></div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Jumlah Instansi</div>
        <div class="stat-value" id="statInstansi">-</div>
        <div class="stat-sub">Instansi pada hasil saat ini</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Penghasilan Tertinggi</div>
        <div class="stat-value" id="statMaxGaji">-</div>
        <div class="stat-sub" id="statMaxGajiSub"></div>
      </div>
    </div>

    <div class="note-banner">
      <strong>Info Kategori SKB (Full CAT vs CAT + Non-CAT):</strong> Kategori ini dirangkum dari pengumuman &amp; referensi CPNS 2026 di internet (tidak berasal dari API SSCASN). Arahkan kursor ke badge SKB atau klik <strong>Detail</strong> untuk melihat rincian tes tambahan, dan selalu verifikasi kembali pada PDF pengumuman resmi instansi sebelum mendaftar.
    </div>

    <div id="viewTable">
      <div class="controls">
        <div class="field">
          <label for="q">Cari Jabatan / Instansi / Lokasi / Jobdesc</label>
          <input id="q" type="text" placeholder="cth: Pranata Komputer, Jakarta, Pajak..." />
        </div>
        <div class="field">
          <label>Instansi</label>
          <div class="ms-wrap" id="msInstansi">
            <button type="button" class="ms-trigger" aria-haspopup="listbox" aria-expanded="false">
              <span class="ms-trigger-text" id="msInstansiText">Semua Instansi</span>
              <span class="ms-count hidden" id="msInstansiCount"></span>
              <span class="ms-caret">▼</span>
            </button>
            <div class="ms-panel">
              <div class="ms-head">
                <input type="text" class="ms-search" id="msInstansiSearch" placeholder="Cari instansi..." />
                <div class="ms-actions">
                  <button type="button" class="ms-link" id="msInstansiAll">Pilih Semua</button>
                  <button type="button" class="ms-link" id="msInstansiClear">Reset</button>
                </div>
              </div>
              <div class="ms-list" id="msInstansiList"></div>
            </div>
          </div>
        </div>
        <div class="field">
          <label>Kategori SKB</label>
          <div class="ms-wrap" id="msSkb">
            <button type="button" class="ms-trigger" aria-haspopup="listbox" aria-expanded="false">
              <span class="ms-trigger-text" id="msSkbText">Semua Jenis SKB</span>
              <span class="ms-count hidden" id="msSkbCount"></span>
              <span class="ms-caret">▼</span>
            </button>
            <div class="ms-panel">
              <div class="ms-head">
                <div class="ms-actions">
                  <button type="button" class="ms-link" id="msSkbAll">Pilih Semua</button>
                  <button type="button" class="ms-link" id="msSkbClear">Reset</button>
                </div>
              </div>
              <div class="ms-list" id="msSkbList"></div>
            </div>
          </div>
        </div>
        <div class="field">
          <label for="fSort">Urutkan</label>
          <select id="fSort">
            <option value="jumlah_desc">Kebutuhan: Terbanyak → Terkecil</option>
            <option value="jumlah_asc">Kebutuhan: Terkecil → Terbanyak</option>
            <option value="gaji_max_desc">Gaji Max: Tertinggi → Terendah</option>
            <option value="gaji_min_desc">Gaji Min: Tertinggi → Terendah</option>
            <option value="pend_asc">Jurusan Pesaing: Paling Sedikit</option>
            <option value="instansi_asc">Instansi: A → Z</option>
            <option value="jabatan_asc">Jabatan: A → Z</option>
          </select>
        </div>
        <div class="field">
          <label for="fMinJumlah">Min. Kebutuhan</label>
          <select id="fMinJumlah">
            <option value="0">Semua</option>
            <option value="2">≥ 2</option>
            <option value="5">≥ 5</option>
            <option value="10">≥ 10</option>
            <option value="20">≥ 20</option>
            <option value="50">≥ 50</option>
            <option value="100">≥ 100</option>
          </select>
        </div>
        <div class="field">
          <label for="fMaxPend">Spesifikasi Jurusan</label>
          <select id="fMaxPend">
            <option value="999">Semua</option>
            <option value="5">Sangat Spesifik (≤ 5)</option>
            <option value="10">Spesifik (≤ 10)</option>
            <option value="20">Menengah (≤ 20)</option>
          </select>
        </div>
      </div>

      <div class="toolbar">
        <div id="resultInfo"></div>
        <div>
          Tampilkan:
          <select id="pageSize" style="padding:4px 8px;border-radius:6px;border:1px solid var(--border);background:#fff;">
            <option value="25">25</option>
            <option value="50" selected>50</option>
            <option value="100">100</option>
            <option value="9999">Semua</option>
          </select>
          baris per halaman
        </div>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th class="num" data-sort="jumlah">Kebutuhan</th>
              <th data-sort="instansi">Instansi</th>
              <th>Jenis SKB</th>
              <th data-sort="jabatan">Jabatan &amp; Lokasi Formasi</th>
              <th class="num" data-sort="gaji_max">Penghasilan (Rp)</th>
              <th class="num" data-sort="pend">Jurusan</th>
              <th>Detail</th>
            </tr>
          </thead>
          <tbody id="tbody"></tbody>
        </table>
      </div>

      <div class="pagination">
        <div id="pageInfo" style="font-size:0.85rem;color:var(--muted);"></div>
        <div class="page-btns">
          <button class="btn" id="btnPrev">← Sebelumnya</button>
          <button class="btn" id="btnNext">Berikutnya →</button>
        </div>
      </div>
    </div>

    <div id="viewInstansi" class="hidden">
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Instansi</th>
              <th>Jenis SKB</th>
              <th class="num">Total Kebutuhan</th>
              <th class="num">Jumlah Formasi</th>
              <th class="num">Kebutuhan Terbesar</th>
              <th class="num">Gaji Max Tertinggi</th>
              <th>Porsi Kuota</th>
              <th>Aksi</th>
            </tr>
          </thead>
          <tbody id="instBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <div class="modal-backdrop" id="modalBackdrop">
    <div class="modal" role="dialog" aria-modal="true">
      <div class="modal-header">
        <div>
          <h2 id="mJabatan"></h2>
          <div id="mInstansi" style="color:var(--muted);font-size:0.9rem;font-weight:600;"></div>
        </div>
        <button class="btn" id="mClose">Tutup ✕</button>
      </div>
      <div class="detail-grid" id="mGrid"></div>
      <div class="skb-callout" id="mSkbBox"></div>
      <div class="section-title">Lokasi / Unit Penempatan</div>
      <div id="mLokasi" style="font-size:0.9rem;"></div>
      <div class="section-title">Uraian Tugas (Jobdesc)</div>
      <div id="mJobdesc" style="font-size:0.88rem;color:#334155;"></div>
      <div class="section-title" id="mPendTitle"></div>
      <div class="chip-list" id="mPendList"></div>
      <div class="section-title">Persyaratan Administrasi</div>
      <ul class="syarat-list" id="mSyarat"></ul>
    </div>
  </div>

  <script>
    const DATA = {json_str};
    const ALL_RECORDS = DATA.records;
    const SYARAT = DATA.syaratPool;
    const MAJORS = DATA.majors;

    const fmtNum = n => new Intl.NumberFormat('id-ID').format(n || 0);
    const fmtRp = n => n ? 'Rp ' + fmtNum(n) : '-';
    const fmtRpShort = n => n ? (n / 1e6).toFixed(2).replace('.', ',') + ' jt' : '-';
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[c]));

    document.getElementById('metaEvent').textContent = DATA.meta.event;
    document.getElementById('metaJenis').textContent = 'Jenis: ' + DATA.meta.jenisFormasi;
    document.getElementById('metaTime').textContent = 'Diambil: ' + DATA.meta.scrapedAt;

    const instBody = document.getElementById('instBody');
    const majorSwitcher = document.getElementById('majorSwitcher');

    const SKB_OPTIONS = [
      {{ value: 'full_cat', label: 'Full CAT', sub: '100% CAT BKN tanpa tes tambahan' }},
      {{ value: 'mixed', label: 'Tergantung Jabatan', sub: 'Umumnya CAT untuk tenaga teknis' }},
      {{ value: 'non_cat', label: 'CAT + Non-CAT', sub: 'Ada tes tambahan (wawancara/psikotes/fisik)' }}
    ];

    // State
    let state = {{
      major: 'TI',
      q: '',
      instansi: new Set(),
      skb: new Set(),
      sort: 'jumlah_desc',
      minJumlah: 0,
      maxPend: 999,
      page: 1,
      pageSize: 50
    }};
    let ACTIVE_MAJOR_RECORDS = [];
    let ACTIVE_INST_LIST = [];
    let totalAllKebutuhan = 0;
    let currentFiltered = [];

    function getMajorLabel(code) {{
      return MAJORS.find(m => m.code === code)?.label || code;
    }}

    // Multi-select dropdown open/close helpers
    function closeAllMultiSelects(exceptEl = null) {{
      document.querySelectorAll('.ms-wrap.open').forEach(el => {{
        if (el !== exceptEl) {{
          el.classList.remove('open');
          el.querySelector('.ms-trigger')?.setAttribute('aria-expanded', 'false');
        }}
      }});
    }}

    ['msInstansi', 'msSkb'].forEach(id => {{
      const wrap = document.getElementById(id);
      const trigger = wrap.querySelector('.ms-trigger');
      trigger.addEventListener('click', e => {{
        e.stopPropagation();
        const isOpen = wrap.classList.contains('open');
        closeAllMultiSelects(wrap);
        wrap.classList.toggle('open', !isOpen);
        trigger.setAttribute('aria-expanded', String(!isOpen));
        if (!isOpen && id === 'msInstansi') {{
          document.getElementById('msInstansiSearch')?.focus();
        }}
      }});
      wrap.querySelector('.ms-panel').addEventListener('click', e => e.stopPropagation());
    }});
    document.addEventListener('click', () => closeAllMultiSelects());

    function renderInstansiMultiSelect() {{
      const searchQ = (document.getElementById('msInstansiSearch').value || '').trim().toLowerCase();
      const listEl = document.getElementById('msInstansiList');
      const visible = ACTIVE_INST_LIST.filter(i => !searchQ || i.name.toLowerCase().includes(searchQ) || i.skbLabel.toLowerCase().includes(searchQ));
      if (!visible.length) {{
        listEl.innerHTML = '<div style="padding:12px;text-align:center;font-size:0.8rem;color:var(--muted);">Tidak ada instansi cocok.</div>';
      }} else {{
        listEl.innerHTML = visible.map(i => {{
          const checked = state.instansi.has(i.name) ? 'checked' : '';
          return `
            <label class="ms-item">
              <input type="checkbox" value="${{esc(i.name)}}" ${{checked}} />
              <div class="ms-item-body">
                <div class="ms-item-title">${{esc(i.name)}}</div>
                <div class="ms-item-sub">
                  <span class="skb-pill ${{i.skbType}}" style="font-size:0.68rem;padding:1px 6px;">${{esc(i.skbLabel)}}</span>
                  <span>${{fmtNum(i.total)}} kebutuhan • ${{i.count}} formasi</span>
                </div>
              </div>
            </label>
          `;
        }}).join('');
        listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => {{
          cb.addEventListener('change', () => {{
            if (cb.checked) state.instansi.add(cb.value);
            else state.instansi.delete(cb.value);
            state.page = 1;
            updateInstansiTrigger();
            applyFilters();
          }});
        }});
      }}
      updateInstansiTrigger();
    }}

    function updateInstansiTrigger() {{
      const txt = document.getElementById('msInstansiText');
      const cnt = document.getElementById('msInstansiCount');
      const n = state.instansi.size;
      if (n === 0) {{
        txt.textContent = `Semua Instansi (${{ACTIVE_INST_LIST.length}})`;
        cnt.classList.add('hidden');
      }} else if (n === 1) {{
        txt.textContent = Array.from(state.instansi)[0];
        cnt.textContent = '1';
        cnt.classList.remove('hidden');
      }} else {{
        txt.textContent = `${{n}} Instansi dipilih`;
        cnt.textContent = String(n);
        cnt.classList.remove('hidden');
      }}
    }}

    function renderSkbMultiSelect() {{
      const listEl = document.getElementById('msSkbList');
      listEl.innerHTML = SKB_OPTIONS.map(opt => {{
        const checked = state.skb.has(opt.value) ? 'checked' : '';
        return `
          <label class="ms-item">
            <input type="checkbox" value="${{opt.value}}" ${{checked}} />
            <div class="ms-item-body">
              <div class="ms-item-title"><span class="skb-pill ${{opt.value}}" style="font-size:0.72rem;padding:2px 8px;">${{esc(opt.label)}}</span></div>
              <div class="ms-item-sub">${{esc(opt.sub)}}</div>
            </div>
          </label>
        `;
      }}).join('');
      listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => {{
        cb.addEventListener('change', () => {{
          if (cb.checked) state.skb.add(cb.value);
          else state.skb.delete(cb.value);
          state.page = 1;
          updateSkbTrigger();
          applyFilters();
        }});
      }});
      updateSkbTrigger();
    }}

    function updateSkbTrigger() {{
      const txt = document.getElementById('msSkbText');
      const cnt = document.getElementById('msSkbCount');
      const n = state.skb.size;
      if (n === 0) {{
        txt.textContent = 'Semua Jenis SKB';
        cnt.classList.add('hidden');
      }} else {{
        const labels = SKB_OPTIONS.filter(o => state.skb.has(o.value)).map(o => o.label);
        txt.textContent = labels.join(', ');
        cnt.textContent = String(n);
        cnt.classList.remove('hidden');
      }}
    }}

    document.getElementById('msInstansiSearch').addEventListener('input', () => renderInstansiMultiSelect());
    document.getElementById('msInstansiAll').addEventListener('click', () => {{
      const searchQ = (document.getElementById('msInstansiSearch').value || '').trim().toLowerCase();
      ACTIVE_INST_LIST.forEach(i => {{
        if (!searchQ || i.name.toLowerCase().includes(searchQ) || i.skbLabel.toLowerCase().includes(searchQ)) {{
          state.instansi.add(i.name);
        }}
      }});
      state.page = 1;
      renderInstansiMultiSelect();
      applyFilters();
    }});
    document.getElementById('msInstansiClear').addEventListener('click', () => {{
      state.instansi.clear();
      state.page = 1;
      renderInstansiMultiSelect();
      applyFilters();
    }});
    document.getElementById('msSkbAll').addEventListener('click', () => {{
      SKB_OPTIONS.forEach(o => state.skb.add(o.value));
      state.page = 1;
      renderSkbMultiSelect();
      applyFilters();
    }});
    document.getElementById('msSkbClear').addEventListener('click', () => {{
      state.skb.clear();
      state.page = 1;
      renderSkbMultiSelect();
      applyFilters();
    }});

    // Render major switcher buttons
    function renderMajorSwitcher() {{
      majorSwitcher.innerHTML = MAJORS.map(m => {{
        const cnt = ALL_RECORDS.filter(r => r.m.includes(m.code)).length;
        const active = state.major === m.code ? 'active' : '';
        return `<button class="major-btn ${{active}}" data-major="${{m.code}}" role="tab" aria-selected="${{state.major === m.code}}">
          <span>${{esc(m.label)}}</span>
          <span class="pill">${{fmtNum(cnt)}}</span>
        </button>`;
      }}).join('');

      majorSwitcher.querySelectorAll('.major-btn').forEach(btn => {{
        btn.addEventListener('click', () => {{
          if (state.major !== btn.dataset.major) {{
            state.major = btn.dataset.major;
            state.page = 1;
            rebuildForMajor();
          }}
        }});
      }});
    }}

    function rebuildForMajor() {{
      renderMajorSwitcher();
      const majorLabel = getMajorLabel(state.major);
      document.getElementById('metaPend').textContent = majorLabel;

      ACTIVE_MAJOR_RECORDS = ALL_RECORDS.filter(r => r.m.includes(state.major));
      totalAllKebutuhan = ACTIVE_MAJOR_RECORDS.reduce((s, r) => s + r.jumlah, 0);

      // Build instansi summary for active major
      const instMap = new Map();
      for (const r of ACTIVE_MAJOR_RECORDS) {{
        if (!instMap.has(r.instansi)) {{
          instMap.set(r.instansi, {{
            name: r.instansi,
            total: 0,
            count: 0,
            maxSingle: 0,
            maxGaji: 0,
            skbType: r.skbType,
            skbLabel: r.skbLabel,
            skbDetail: r.skbDetail
          }});
        }}
        const it = instMap.get(r.instansi);
        it.total += r.jumlah;
        it.count += 1;
        if (r.jumlah > it.maxSingle) it.maxSingle = r.jumlah;
        if (r.gajiMax > it.maxGaji) it.maxGaji = r.gajiMax;
      }}
      const instList = Array.from(instMap.values()).sort((a, b) => b.total - a.total);
      ACTIVE_INST_LIST = instList;

      // Drop selected instansi that do not exist in this major
      for (const name of Array.from(state.instansi)) {{
        if (!instMap.has(name)) state.instansi.delete(name);
      }}

      renderInstansiMultiSelect();
      renderSkbMultiSelect();

      instBody.innerHTML = instList.map((it, idx) => {{
        const pct = totalAllKebutuhan ? (it.total / totalAllKebutuhan * 100) : 0;
        return `
          <tr>
            <td class="rank">${{idx + 1}}</td>
            <td class="instansi-name">${{esc(it.name)}}</td>
            <td><span class="skb-pill ${{it.skbType}}" title="${{esc(it.skbDetail)}}">${{esc(it.skbLabel)}}</span></td>
            <td class="num"><span class="kebutuhan-pill ${{it.total >= 200 ? 'high' : ''}}">${{fmtNum(it.total)}}</span></td>
            <td class="num">${{fmtNum(it.count)}}</td>
            <td class="num">${{fmtNum(it.maxSingle)}}</td>
            <td class="num salary">${{fmtRp(it.maxGaji)}}</td>
            <td title="${{fmtNum(it.total)}} dari ${{fmtNum(totalAllKebutuhan)}} total kebutuhan">
              <div class="inst-bar-bg"><div class="inst-bar-fill" style="width:${{pct.toFixed(1)}}%"></div></div>
              <div style="font-size:0.74rem;color:var(--muted);margin-top:2px;">${{pct.toFixed(1)}}%</div>
            </td>
            <td><button class="btn" onclick="filterByInstansi('${{esc(it.name).replace(/'/g, "\\\\'")}}')">Lihat</button></td>
          </tr>
        `;
      }}).join('');

      applyFilters();
    }}

    function applyFilters() {{
      const q = state.q.trim().toLowerCase();
      let list = ACTIVE_MAJOR_RECORDS.filter(r => {{
        if (state.instansi.size > 0 && !state.instansi.has(r.instansi)) return false;
        if (state.skb.size > 0 && !state.skb.has(r.skbType)) return false;
        if (r.jumlah < state.minJumlah) return false;
        if (r.pendCount > state.maxPend) return false;
        if (q) {{
          const hay = (r.instansi + ' ' + r.jabatan + ' ' + r.lokasi + ' ' + r.jobdesc + ' ' + r.skbLabel + ' ' + r.skbDetail).toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      list.sort((a, b) => {{
        switch (state.sort) {{
          case 'jumlah_desc': return b.jumlah - a.jumlah || b.gajiMax - a.gajiMax;
          case 'jumlah_asc': return a.jumlah - b.jumlah || b.gajiMax - a.gajiMax;
          case 'gaji_max_desc': return b.gajiMax - a.gajiMax || b.jumlah - a.jumlah;
          case 'gaji_min_desc': return b.gajiMin - a.gajiMin || b.jumlah - a.jumlah;
          case 'pend_asc': return a.pendCount - b.pendCount || b.jumlah - a.jumlah;
          case 'instansi_asc': return a.instansi.localeCompare(b.instansi) || b.jumlah - a.jumlah;
          case 'jabatan_asc': return a.jabatan.localeCompare(b.jabatan) || b.jumlah - a.jumlah;
          default: return b.jumlah - a.jumlah;
        }}
      }});

      currentFiltered = list;
      renderStats(list);
      renderTable(list);
    }}

    function renderStats(list) {{
      const totalK = list.reduce((s, r) => s + r.jumlah, 0);
      const uniqInst = new Set(list.map(r => r.instansi)).size;
      let topGaji = 0, topGajiInst = '-';
      for (const r of list) {{
        if (r.gajiMax > topGaji) {{ topGaji = r.gajiMax; topGajiInst = r.instansi; }}
      }}
      document.getElementById('statFormasi').textContent = fmtNum(list.length);
      document.getElementById('statFormasiSub').textContent = `dari ${{fmtNum(ACTIVE_MAJOR_RECORDS.length)}} total formasi`;
      document.getElementById('statKebutuhan').textContent = fmtNum(totalK);
      document.getElementById('statKebutuhanSub').textContent = `dari ${{fmtNum(totalAllKebutuhan)}} total kebutuhan`;
      document.getElementById('statInstansi').textContent = fmtNum(uniqInst);
      document.getElementById('statMaxGaji').textContent = topGaji ? fmtRp(topGaji) : '-';
      document.getElementById('statMaxGajiSub').textContent = topGajiInst;
    }}

    function renderTable(list) {{
      const total = list.length;
      const maxPage = Math.max(1, Math.ceil(total / state.pageSize));
      if (state.page > maxPage) state.page = maxPage;
      const start = (state.page - 1) * state.pageSize;
      const end = Math.min(total, start + state.pageSize);
      const slice = list.slice(start, end);

      document.getElementById('resultInfo').textContent = total
        ? `Menampilkan ${{fmtNum(start + 1)}}–${{fmtNum(end)}} dari ${{fmtNum(total)}} formasi`
        : 'Tidak ada formasi yang cocok dengan filter.';

      const tbody = document.getElementById('tbody');
      if (!slice.length) {{
        tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;padding:32px;color:var(--muted);">Tidak ada data ditemukan.</td></tr>';
      }} else {{
        tbody.innerHTML = slice.map((r, i) => {{
          const rank = start + i + 1;
          const pendCls = r.pendCount <= 5 ? 'focused' : (r.pendCount >= 20 ? 'broad' : '');
          return `
            <tr>
              <td class="rank">${{rank}}</td>
              <td class="num"><span class="kebutuhan-pill ${{r.jumlah >= 30 ? 'high' : ''}}">${{fmtNum(r.jumlah)}}</span></td>
              <td class="instansi-name">${{esc(r.instansi)}}</td>
              <td><span class="skb-pill ${{r.skbType}}" title="${{esc(r.skbDetail)}}">${{esc(r.skbLabel)}}</span></td>
              <td>
                <div class="jabatan-title">${{esc(r.jabatan)}}</div>
                <div class="lokasi-text">${{esc(r.lokasi)}}</div>
              </td>
              <td class="num salary">${{fmtRpShort(r.gajiMin)}} – ${{fmtRpShort(r.gajiMax)}}</td>
              <td class="num"><span class="pend-badge ${{pendCls}}" title="Jumlah kualifikasi pendidikan yang diterima pada formasi ini">${{r.pendCount}} jurusan</span></td>
              <td><button class="btn" onclick="openModal('${{esc(r.id)}}')">Detail</button></td>
            </tr>
          `;
        }}).join('');
      }}

      document.getElementById('pageInfo').textContent = `Halaman ${{state.page}} dari ${{maxPage}}`;
      document.getElementById('btnPrev').disabled = state.page <= 1;
      document.getElementById('btnNext').disabled = state.page >= maxPage;
    }}

    window.filterByInstansi = function(name) {{
      state.instansi = new Set([name]);
      state.page = 1;
      renderInstansiMultiSelect();
      switchTab('table');
      applyFilters();
    }};

    window.openModal = function(id) {{
      const r = ALL_RECORDS.find(x => x.id === id);
      if (!r) return;
      const activeMajorNorm = getMajorLabel(state.major).toUpperCase().replace(/\s+/g, ' ');
      document.getElementById('mJabatan').textContent = r.jabatan;
      document.getElementById('mInstansi').textContent = r.instansi;
      document.getElementById('mGrid').innerHTML = `
        <div class="detail-box"><div class="lbl">Kebutuhan</div><div class="val">${{fmtNum(r.jumlah)}} orang</div></div>
        <div class="detail-box"><div class="lbl">Penghasilan</div><div class="val">${{fmtRp(r.gajiMin)}} – ${{fmtRp(r.gajiMax)}}</div></div>
        <div class="detail-box"><div class="lbl">Rentang Usia</div><div class="val">${{r.usiaMin ?? '-'}} – ${{r.usiaMax ?? '-'}} tahun</div></div>
        <div class="detail-box"><div class="lbl">Jurusan Diterima</div><div class="val">${{r.pendCount}} jurusan</div></div>
      `;
      document.getElementById('mSkbBox').innerHTML = `
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;">
          <strong>Jenis Tes SKB:</strong>
          <span class="skb-pill ${{r.skbType}}">${{esc(r.skbLabel)}}</span>
        </div>
        <div style="color:#334155;">${{esc(r.skbDetail)}}</div>
        <div style="font-size:0.76rem;color:var(--muted);margin-top:6px;">* Sumber: rangkuman pengumuman CPNS 2026 dari internet — tetap pastikan di PDF pengumuman resmi instansi.</div>
      `;
      document.getElementById('mLokasi').textContent = r.lokasi || '-';
      document.getElementById('mJobdesc').textContent = r.jobdesc || '-';
      document.getElementById('mPendTitle').textContent = `Kualifikasi Pendidikan (${{r.pendCount}})`;
      document.getElementById('mPendList').innerHTML = r.pend.map(p => {{
        const hl = p.toUpperCase().replace(/\s+/g, ' ') === activeMajorNorm;
        return `<span class="chip ${{hl ? 'highlight' : ''}}">${{esc(p)}}</span>`;
      }}).join('');
      const sUl = document.getElementById('mSyarat');
      sUl.innerHTML = r.syarat.length
        ? r.syarat.map(idx => {{
            const [nama, mand] = SYARAT[idx];
            return `<li>${{esc(nama)}} ${{mand ? '<strong style="color:var(--primary-dark);">(Wajib)</strong>' : ''}}</li>`;
          }}).join('')
        : '<li>Tidak ada data persyaratan tambahan.</li>';
      document.getElementById('modalBackdrop').classList.add('open');
    }};

    function closeModal() {{
      document.getElementById('modalBackdrop').classList.remove('open');
    }}
    document.getElementById('mClose').addEventListener('click', closeModal);
    document.getElementById('modalBackdrop').addEventListener('click', e => {{
      if (e.target === e.currentTarget) closeModal();
    }});
    document.addEventListener('keydown', e => {{ if (e.key === 'Escape') {{ closeModal(); closeAllMultiSelects(); }} }});

    function switchTab(name) {{
      document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
      document.getElementById('viewTable').classList.toggle('hidden', name !== 'table');
      document.getElementById('viewInstansi').classList.toggle('hidden', name !== 'instansi');
    }}
    document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));

    document.getElementById('q').addEventListener('input', e => {{ state.q = e.target.value; state.page = 1; applyFilters(); }});
    document.getElementById('fSort').addEventListener('change', e => {{ state.sort = e.target.value; state.page = 1; applyFilters(); }});
    document.getElementById('fMinJumlah').addEventListener('change', e => {{ state.minJumlah = Number(e.target.value); state.page = 1; applyFilters(); }});
    document.getElementById('fMaxPend').addEventListener('change', e => {{ state.maxPend = Number(e.target.value); state.page = 1; applyFilters(); }});
    document.getElementById('pageSize').addEventListener('change', e => {{ state.pageSize = Number(e.target.value); state.page = 1; applyFilters(); }});
    document.getElementById('btnPrev').addEventListener('click', () => {{ if (state.page > 1) {{ state.page--; renderTable(currentFiltered); window.scrollTo({{top: 0, behavior: 'smooth'}}); }} }});
    document.getElementById('btnNext').addEventListener('click', () => {{ state.page++; renderTable(currentFiltered); window.scrollTo({{top: 0, behavior: 'smooth'}}); }});

    document.getElementById('btnReset').addEventListener('click', () => {{
      state = {{ ...state, q: '', instansi: new Set(), skb: new Set(), sort: 'jumlah_desc', minJumlah: 0, maxPend: 999, page: 1 }};
      document.getElementById('q').value = '';
      document.getElementById('msInstansiSearch').value = '';
      document.getElementById('fSort').value = 'jumlah_desc';
      document.getElementById('fMinJumlah').value = '0';
      document.getElementById('fMaxPend').value = '999';
      renderInstansiMultiSelect();
      renderSkbMultiSelect();
      applyFilters();
    }});

    document.querySelectorAll('thead th[data-sort]').forEach(th => {{
      th.addEventListener('click', () => {{
        const k = th.dataset.sort;
        if (k === 'jumlah') state.sort = state.sort === 'jumlah_desc' ? 'jumlah_asc' : 'jumlah_desc';
        else if (k === 'gaji_max') state.sort = 'gaji_max_desc';
        else if (k === 'pend') state.sort = 'pend_asc';
        else if (k === 'instansi') state.sort = 'instansi_asc';
        else if (k === 'jabatan') state.sort = 'jabatan_asc';
        document.getElementById('fSort').value = state.sort;
        state.page = 1;
        applyFilters();
      }});
    }});

    document.getElementById('btnCsv').addEventListener('click', () => {{
      const cols = ['Rank', 'Kebutuhan', 'Instansi', 'Jenis SKB', 'Keterangan SKB', 'Nama Jabatan', 'Lokasi Formasi', 'Penghasilan Min', 'Penghasilan Max', 'Usia Min', 'Usia Max', 'Jumlah Jurusan', 'Pendidikan'];
      const csvEsc = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
      const rows = [cols.map(csvEsc).join(',')];
      currentFiltered.forEach((r, idx) => {{
        rows.push([
          idx + 1, r.jumlah, r.instansi, r.skbLabel, r.skbDetail, r.jabatan, r.lokasi,
          r.gajiMin, r.gajiMax, r.usiaMin ?? '', r.usiaMax ?? '',
          r.pendCount, r.pend.join(' | ')
        ].map(csvEsc).join(','));
      }});
      const slug = state.major === 'TI' ? 's1-teknik-informatika' : 's1-sistem-informasi';
      const blob = new Blob(['\\uFEFF' + rows.join('\\r\\n')], {{ type: 'text/csv;charset=utf-8;' }});
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `cpns-2026-umum-${{slug}}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    }});

    rebuildForMajor();
  </script>
</body>
</html>
"""

with open(OUT, "w", encoding="utf-8") as f:
    f.write(html)

print(f"Wrote {OUT} ({len(html):,} bytes) with {len(records)} unique records.")
