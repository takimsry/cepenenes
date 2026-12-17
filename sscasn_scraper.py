"""
SSCASN CPNS 2026 Formasi Scraper & Static Site Generator.

Fetches public formasi data from api-rekrutmen.bkn.go.id for
Seleksi CASN Nasional 2026 (all UMUM formasi across all majors & instansi),
enriches each record with Provinsi and SKB (Full CAT vs Non-CAT) metadata,
and writes:
  - data.js    (compact interned dataset, ~1.2 MB gzipped on GitHub Pages)
  - index.html (standalone interactive viewer, works on GitHub Pages & file://)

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
DEFAULT_MAJOR = "S-1 TEKNIK INFORMATIKA"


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
    "Kementerian Kesehatan": {
        "type": "mixed",
        "label": "Tergantung Jabatan",
        "detail": "Sebagian formasi nakes/teknis CAT BKN; formasi tertentu (mis. Tenaga Medis) menggunakan CAT BKN (65%) + Portofolio (25%) + Wawancara (10%).",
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
        "detail": "Untuk fungsional/pelaksana: SKB CAT BKN (50%) + Tes Potensi Akademik MA (40%) + Wawancara (10%). Calon Hakim & Pengamanan Persidangan memiliki komposisi tambahan khusus.",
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
    "Badan Siber dan Sandi Negara": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + SKB Tambahan (asesmen kompetensi teknis, wawancara, psikologi, & penelitian personil).",
    },
    "Kejaksaan Republik Indonesia": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN (50%) + Praktik Kerja (40%) + Wawancara (10%), disertai tes kesehatan/jiwa & psikotes.",
    },
    "Kementerian Agama": {
        "type": "non_cat",
        "label": "CAT + Non-CAT",
        "detail": "SKB CAT BKN + SKB Tambahan (praktik & wawancara moderasi beragama).",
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

# Official BKN instansi-level applicant statistics per 15 Desember 2026 15:00 WIB
# Format: instansi -> (pelamar, submit_or_None)
BKN_STATS_DATE = "15 Des 2026 15:00 WIB"
BKN_PELAMAR = {
    "Kementerian Kehutanan": (258903, 141670),
    "Kementerian Imigrasi dan Pemasyarakatan": (218606, 118994),
    "Kementerian Hukum": (155774, 91522),
    "Badan Pusat Statistik": (141033, 77351),
    "Kementerian Hak Asasi Manusia": (118535, 69431),
    "Kementerian Pertanian": (94978, 51910),
    "Kementerian Pendidikan Dasar dan Menengah": (76019, 32109),
    "Badan Pengawasan Keuangan dan Pembangunan": (69341, 38765),
    "Mahkamah Agung RI": (68227, 23147),
    "Badan Gizi Nasional": (64026, 29634),
    "Kementerian Pendidikan Tinggi, Sains, dan Teknologi": (58245, None),
    "Kementerian Koperasi": (52197, None),
    "Kementerian Kelautan dan Perikanan": (47570, None),
    "Badan Pemeriksa Keuangan": (44648, 21372),
    "Kementerian Kesehatan": (40899, 20907),
    "Kementerian Keuangan": (37242, 20076),
    "Kementerian Agama": (29500, 16976),
    "Badan Siber dan Sandi Negara": (21386, 4590),
    "Kementerian Kependudukan Dan Pembangunan Keluarga/Badan Kependudukan Dan Keluarga Berencana Nasional": (19719, 9388),
    "Kepolisian Negara": (15692, 6237),
    "Kejaksaan Republik Indonesia": (8435, 2917),
    "Kementerian Luar Negeri": (6436, 2395),
    "Badan Intelijen Negara": (6070, 1340),
}

# Ordered from most specific (Papua provinces, Kepulauan, regional units) to general
PROV_RULES = [
    ("Papua Barat Daya", [r"\bpapua barat daya\b", r"\bsorong\b", r"\braja ampat\b", r"\bmaybrat\b", r"\btambrauw\b"]),
    ("Papua Pegunungan", [r"\bpapua pegunungan\b", r"\bjayawijaya\b", r"\bwamena\b", r"\byahukimo\b", r"\blanny jaya\b", r"\bnduga\b", r"\btolikara\b", r"\byalimo\b", r"\bpegunungan bintang\b", r"\bmamberamo tengah\b"]),
    ("Papua Tengah", [r"\bpapua tengah\b", r"\bnabire\b", r"\bmimika\b", r"\btimika\b", r"\bpaniai\b", r"\bpuncak\b", r"\bintan jaya\b", r"\bdogiyai\b", r"\bdeiyai\b"]),
    ("Papua Selatan", [r"\bpapua selatan\b", r"\bmerauke\b", r"\bboven digoel\b", r"\bmappi\b", r"\basmat\b", r"\bwasur\b", r"\bmusamus\b"]),
    ("Papua Barat", [r"\bpapua barat\b", r"\bmanokwari\b", r"\bfakfak\b", r"\bkaimana\b", r"\bteluk bintuni\b", r"\bteluk wondama\b", r"\bpegunungan arfak\b", r"\bteluk cendrawasih\b", r"\bpengelolaan hutan lestari wilayah xvii\b", r"\bpemantapan kawasan hutan wilayah xvii\b"]),
    ("Papua", [r"\bpapua\b", r"\bjayapura\b", r"\bbiak\b", r"\bsarmi\b", r"\bkeerom\b", r"\byapen\b", r"\bwaropen\b", r"\bsupiori\b", r"\bmamberamo\b", r"\bmemberamo\b", r"\blorentz\b", r"\bcenderawasih\b", r"\bpemantapan kawasan hutan wilayah x\b"]),
    ("Kepulauan Bangka Belitung", [r"\bbangka belitung\b", r"\bbabel\b", r"\bpangkal ?pinang\b", r"\bbelitung\b", r"\bbangka\b"]),
    ("Kepulauan Riau", [r"\bkepulauan riau\b", r"\bkepri\b", r"\btanjung ?pinang\b", r"\bbatam\b", r"\bbintan\b", r"\bkarimun\b", r"\bnatuna\b", r"\blingga\b", r"\banambas\b", r"\bsei jang duriangkang\b", r"\bpemantapan kawasan hutan wilayah xii\b"]),
    ("Nusa Tenggara Barat", [r"\bnusa tenggara barat\b", r"\bntb\b", r"\bmataram\b", r"\blombok\b", r"\bsumbawa\b", r"\bbima\b", r"\bdompu\b", r"\brinjani\b", r"\btambora\b", r"\bmoyo satonda\b", r"\bdodokan moyosari\b"]),
    ("Nusa Tenggara Timur", [r"\bnusa tenggara timur\b", r"\bntt\b", r"\bkupang\b", r"\btimor tengah\b", r"\bbelu\b", r"\balor\b", r"\bflores\b", r"\bsikka\b", r"\bende\b", r"\bngada\b", r"\bmanggarai\b", r"\bsumba\b", r"\blemba?ta\b", r"\brote\b", r"\bsabu\b", r"\bmalaka\b", r"\bkomodo\b", r"\bkelimutu\b", r"\bmanupeu\b", r"\blaiwangi\b", r"\blabuan bajo\b", r"\bmutis\b", r"\bnusa cendana\b", r"\bbenain noelmina\b", r"\bpemantapan kawasan hutan wilayah xiv\b"]),
    ("Sumatera Utara", [r"\bsumatera utara\b", r"\bsumut\b", r"\bmedan\b", r"\bbinjai\b", r"\bdeli serdang\b", r"\bpematang ?siantar\b", r"\btebing tinggi\b", r"\btanjung ?balai\b", r"\bsibolga\b", r"\bpadang ?sidimpuan\b", r"\bgunungsitoli\b", r"\blangkat\b", r"\bkaro\b", r"\bsimalungun\b", r"\basahan\b", r"\blabuhan ?batu\b", r"\btapanuli\b", r"\btoba\b", r"\bsamosir\b", r"\bnias\b", r"\bmandailing\b", r"\bdairi\b", r"\bhumbang\b", r"\bpakpak\b", r"\bserdang bedagai\b", r"\bbatu bara\b", r"\bbatang gadis\b", r"\bgunung leuser\b", r"\bwampu sei ular\b", r"\bpenegakan hukum kehutanan wilayah sumatera\b", r"\bpenyuluhan dan pengembangan sumber daya manusia wilayah i\b", r"\bpengelolaan hutan lestari wilayah ii\b", r"\bbidang bangunan dan listrik\b", r"\bruminansia kecil\b"]),
    ("Sumatera Barat", [r"\bsumatera barat\b", r"\bsumbar\b", r"\bpadang\b", r"\bbukittingg?i\b", r"\bpayakumbuh\b", r"\bsolok\b", r"\bsawahlunto\b", r"\bpariaman\b", r"\bagam\b", r"\blima puluh kota\b", r"\btanah datar\b", r"\bpasaman\b", r"\bpesisir selatan\b", r"\bsijunjung\b", r"\bdharmasraya\b", r"\bmentawai\b", r"\bsiberut\b", r"\bandalas\b"]),
    ("Sumatera Selatan", [r"\bsumatera selatan\b", r"\bsumsel\b", r"\bpalembang\b", r"\bprabumulih\b", r"\bpagar ?alam\b", r"\blubuk ?linggau\b", r"\bogan\b", r"\bmuara enim\b", r"\blahat\b", r"\bmusi\b", r"\bbanyuasin\b", r"\bempat lawang\b", r"\bpali\b", r"\bsembilang\b", r"\bsriwijaya\b", r"\bpendidikan tinggi wilayah ii\b", r"\bpengendalian kebakaran hutan wilayah sumatera\b", r"\bpemantapan kawasan hutan wilayah ii\b"]),
    ("Aceh", [r"\baceh\b", r"\bbanda aceh\b", r"\blhokseumawe\b", r"\bsabang\b", r"\blangsa\b", r"\bsubulussalam\b", r"\bpidie\b", r"\bbireuen\b", r"\bmeulaboh\b", r"\bsimeulue\b", r"\bgayo\b", r"\bbener meriah\b", r"\bnagan raya\b", r"\bsyiah kuala\b", r"\bpengelolaan hutan lestari wilayah xviii\b", r"\bpemantapan kawasan hutan wilayah xviii\b"]),
    ("Riau", [r"\briau\b", r"\bpekanbaru\b", r"\bdumai\b", r"\bkampar\b", r"\bindragiri\b", r"\bbengkalis\b", r"\bpelalawan\b", r"\brokan\b", r"\bsiak\b", r"\bkuantan\b", r"\bmeranti\b", r"\btesso nilo\b", r"\bbukit tiga ?puluh\b", r"\bzamrud\b", r"\bpendidikan tinggi wilayah xvii\b", r"\bpengelolaan hutan lestari wilayah iii\b", r"\bpemantapan kawasan hutan wilayah xix\b"]),
    ("Jambi", [r"\bjambi\b", r"\bsungai penuh\b", r"\bkerinci\b", r"\bmerangin\b", r"\bsarolangun\b", r"\bbatang ?hari\b", r"\bmuaro jambi\b", r"\btanjung jabung\b", r"\bbungo\b", r"\btebo\b", r"\bberbak\b", r"\bbukit dua ?belas\b"]),
    ("Bengkulu", [r"\bbengkulu\b", r"\brejang lebong\b", r"\bmuko ?muko\b", r"\bseluma\b", r"\bkaur\b", r"\bkepahiang\b", r"\blebong\b", r"\bketahun\b"]),
    ("Lampung", [r"\blampung\b", r"\bbandar lampung\b", r"\bmetro\b", r"\bway kambas\b", r"\bbukit barisan selatan\b", r"\bpesawaran\b", r"\bpringsewu\b", r"\btanggamus\b", r"\btulang bawang\b", r"\bmesuji\b", r"\bpesisir barat\b", r"\bway seputih way sekampung\b"]),
    ("DI Yogyakarta", [r"\byogyakarta\b", r"\bdiy\b", r"\bsleman\b", r"\bbantul\b", r"\bkulon ?progo\b", r"\bgunung ?kidul\b", r"\bgadjah mada\b", r"\bugm\b", r"\buny\b", r"\bserayu opak progo\b"]),
    ("DKI Jakarta", [r"\bdki jakarta\b", r"\bjakarta\b", r"\bpolda metro jaya\b", r"\bkepulauan seribu\b", r"\bunj\b", r"\bbalai pengelolaan pengujian pendidikan\b", r"\bpengujian penerapan produk kelautan dan perikanan\b"]),
    ("Banten", [r"\bbanten\b", r"\bserang\b", r"\bcilegon\b", r"\btangerang\b", r"\bpandeglang\b", r"\blebak\b", r"\bujung kulon\b", r"\buntirta\b", r"\bsultan ageng tirtayasa\b"]),
    ("Jawa Barat", [r"\bjawa barat\b", r"\bjabar\b", r"\bbandung\b", r"\bbogor\b", r"\bdepok\b", r"\bbekasi\b", r"\bcimahi\b", r"\bcirebon\b", r"\bsukabumi\b", r"\btasikmalaya\b", r"\bbanjar\b", r"\bkarawang\b", r"\bpurwakarta\b", r"\bsubang\b", r"\bindramayu\b", r"\bmajalengka\b", r"\bkuningan\b", r"\bsumedang\b", r"\bgarut\b", r"\bciamis\b", r"\bpangandaran\b", r"\bcianjur\b", r"\bkadipaten\b", r"\bgunung gede\b", r"\bgunung halimun\b", r"\bgunung ciremai\b", r"\buniversitas indonesia\b", r"\bsiliwangi\b", r"\bipb\b", r"\bitb\b", r"\bunpad\b", r"\bupi\b", r"\bcimanuk citanduy\b", r"\bcitarum ciliwung\b", r"\bbidang mesin dan teknik industri\b", r"\bbidang pertanian\b", r"\bbisnis dan pariwisata\b", r"\bmuseum tanah dan pertanian\b", r"\bpascapanen pertanian\b", r"\btanaman padi\b", r"\bsumber daya lahan pertanian\b", r"\bpengelola hasil perakitan\b", r"\bagroklimat dan hidrologi\b", r"\bpengujian mutu benih tanaman pangan\b"]),
    ("Jawa Tengah", [r"\bjawa tengah\b", r"\bjateng\b", r"\bsemarang\b", r"\bsurakarta\b", r"\bsolo\b", r"\bmagelang\b", r"\bsalatiga\b", r"\bpekalongan\b", r"\btegal\b", r"\bcilacap\b", r"\bbanyumas\b", r"\bpurwokerto\b", r"\bpurbalingga\b", r"\bbanjarnegara\b", r"\bkebumen\b", r"\bpurworejo\b", r"\bwonosobo\b", r"\bboyolali\b", r"\bklaten\b", r"\bsukoharjo\b", r"\bwonogiri\b", r"\bkaranganyar\b", r"\bsragen\b", r"\bgrobogan\b", r"\bblora\b", r"\brembang\b", r"\bpati\b", r"\bkudus\b", r"\bjepara\b", r"\bdemak\b", r"\btemanggung\b", r"\bkendal\b", r"\bbatang\b", r"\bpemalang\b", r"\bbrebes\b", r"\bkarimunjawa\b", r"\bgunung merapi\b", r"\bgunung merbabu\b", r"\bundip\b", r"\bunnes\b", r"\buns\b", r"\bunsoed\b", r"\buniversitas tidar\b", r"\bpemali jratun\b", r"\bpengelolaan hutan lestari wilayah vii\b", r"\blingkungan pertanian\b", r"\bbaturraden\b"]),
    ("Jawa Timur", [r"\bjawa timur\b", r"\bjatim\b", r"\bsurabaya\b", r"\bmalang\b", r"\bkediri\b", r"\bblitar\b", r"\bmojokerto\b", r"\bmadiun\b", r"\bpasuruan\b", r"\bprobolinggo\b", r"\bbatu\b", r"\bsidoarjo\b", r"\bgresik\b", r"\blamongan\b", r"\btuban\b", r"\bbojonegoro\b", r"\bjombang\b", r"\bnganjuk\b", r"\bmagetan\b", r"\bngawi\b", r"\bponorogo\b", r"\bpacitan\b", r"\btrenggalek\b", r"\btulungagung\b", r"\blumajang\b", r"\bjember\b", r"\bbondowoso\b", r"\bsitubondo\b", r"\bbanyuwangi\b", r"\bbangkalan\b", r"\bsampang\b", r"\bpamekasan\b", r"\bsumenep\b", r"\bbromo\b", r"\bbaluran\b", r"\bmeru betiri\b", r"\balas purwo\b", r"\bairlangga\b", r"\bbrawijaya\b", r"\bits\b", r"\bunesa\b", r"\bunej\b", r"\btanaman aneka umbi\b"]),
    ("Bali", [r"\bbali\b", r"\bdenpasar\b", r"\bbadung\b", r"\bgianyar\b", r"\btabanan\b", r"\bklungkung\b", r"\bbangli\b", r"\bkarangasem\b", r"\bbuleleng\b", r"\bjembrana\b", r"\bsingaraja\b", r"\budayana\b", r"\bundiksha\b", r"\bunda anyar\b", r"\bpengelolaan hutan lestari wilayah viii\b", r"\bpemantapan kawasan hutan wilayah viii\b", r"\bpengelolaan informasi sumber daya kelautan\b"]),
    ("Kalimantan Barat", [r"\bkalimantan barat\b", r"\bkalbar\b", r"\bpontianak\b", r"\bsingkawang\b", r"\bsambas\b", r"\bmempawah\b", r"\bsanggau\b", r"\bketapang\b", r"\bsintang\b", r"\bkapuas hulu\b", r"\bbengkayang\b", r"\blandak\b", r"\bsekadau\b", r"\bmelawi\b", r"\bkayong\b", r"\bkubu raya\b", r"\bbetung kerihun\b", r"\bdanau sentarum\b", r"\bgunung palung\b", r"\bbukit baka\b", r"\btanjungpura\b"]),
    ("Kalimantan Tengah", [r"\bkalimantan tengah\b", r"\bkalteng\b", r"\bpalangka ?raya\b", r"\bkotawaringin\b", r"\bkapuas\b", r"\bbarito\b", r"\bkatingan\b", r"\bseruyan\b", r"\bsukamara\b", r"\blamandau\b", r"\bgunung mas\b", r"\bpulang pisau\b", r"\bmurung raya\b", r"\btanjung puting\b", r"\bsebangau\b", r"\bkahayan\b", r"\bpengendalian kebakaran hutan wilayah kalimantan\b", r"\bpengelolaan hutan lestari wilayah x\b", r"\bpemantapan kawasan hutan wilayah xxi\b"]),
    ("Kalimantan Selatan", [r"\bkalimantan selatan\b", r"\bkalsel\b", r"\bbanjarmasin\b", r"\bbanjarbaru\b", r"\btanah laut\b", r"\bkotabaru\b", r"\bbarito kuala\b", r"\btapin\b", r"\bhulu sungai\b", r"\btabalong\b", r"\btanah bumbu\b", r"\bbalangan\b", r"\blambung mangkurat\b", r"\bperbenihan tanaman hutan wilayah iii\b", r"\bpengelolaan hutan lestari wilayah ix\b", r"\bpemantapan kawasan hutan wilayah v\b"]),
    ("Kalimantan Timur", [r"\bkalimantan timur\b", r"\bkaltim\b", r"\bsamarinda\b", r"\bbalikpapan\b", r"\bbontang\b", r"\bkutai\b", r"\bberau\b", r"\bpaser\b", r"\bpenajam\b", r"\bmahakam\b", r"\bmulawarman\b", r"\bpenyuluhan dan pengembangan sumber daya manusia wilayah v\b", r"\bpenegakan hukum kehutanan wilayah kalimantan\b"]),
    ("Kalimantan Utara", [r"\bkalimantan utara\b", r"\bkaltara\b", r"\btarakan\b", r"\bbulungan\b", r"\bmalinau\b", r"\bnunukan\b", r"\btana tidung\b", r"\bkayan mentarang\b"]),
    ("Sulawesi Utara", [r"\bsulawesi utara\b", r"\bsulut\b", r"\bmanado\b", r"\bbitung\b", r"\btomohon\b", r"\bkotamobagu\b", r"\bminahasa\b", r"\bbolaang mongondow\b", r"\bsangihe\b", r"\btalaud\b", r"\bsitaro\b", r"\bsiau tagulandang biaro\b", r"\bbunaken\b", r"\bbogani nani\b", r"\bsam ratulangi\b", r"\btondano\b", r"\bpemantapan kawasan hutan wilayah vi\b", r"\btanaman palma\b"]),
    ("Gorontalo", [r"\bgorontalo\b", r"\bboalemo\b", r"\bbone bolango\b", r"\bpohuwato\b"]),
    ("Sulawesi Tengah", [r"\bsulawesi tengah\b", r"\bsulteng\b", r"\bpalu\b", r"\bbanggai\b", r"\bposo\b", r"\bdonggala\b", r"\btolitoli\b", r"\bbuol\b", r"\bmorowali\b", r"\bparigi moutong\b", r"\btojo una\b", r"\bsigi\b", r"\blore lindu\b", r"\bkepulauan togean\b", r"\btadulako\b"]),
    ("Sulawesi Barat", [r"\bsulawesi barat\b", r"\bsulbar\b", r"\bmamuju\b", r"\bmajene\b", r"\bpolewali\b", r"\bmamasa\b", r"\bpasangkayu\b", r"\bgandang dewata\b", r"\bkarama\b"]),
    ("Sulawesi Selatan", [r"\bsulawesi selatan\b", r"\bsulsel\b", r"\bmakassar\b", r"\bparepare\b", r"\bpalopo\b", r"\bgowa\b", r"\bmaros\b", r"\bpangkep\b", r"\bpangkajene\b", r"\bbarru\b", r"\bbone\b", r"\bsoppeng\b", r"\bwajo\b", r"\bsidrap\b", r"\bsidenreng rappang\b", r"\bpinrang\b", r"\benrekang\b", r"\bluwu\b", r"\btana toraja\b", r"\btoraja utara\b", r"\bsinjai\b", r"\bbulukumba\b", r"\bbantaeng\b", r"\bjeneponto\b", r"\btakalar\b", r"\bselayar\b", r"\bbantimurung\b", r"\btaka bonerate\b", r"\bhasanuddin\b", r"\bbacharuddin jusuf habibie\b", r"\bjeneberang saddang\b", r"\bpenyuluhan dan pengembangan sumber daya manusia wilayah vi\b", r"\bpenegakan hukum kehutanan wilayah sulawesi\b", r"\bperbenihan tanaman hutan wilayah ii\b", r"\bpengelolaan hutan lestari wilayah xii\b", r"\bpemantapan kawasan hutan wilayah vii\b"]),
    ("Sulawesi Tenggara", [r"\bsulawesi tenggara\b", r"\bsultra\b", r"\bkendari\b", r"\bbaubau\b", r"\bkonawe\b", r"\bkonaweha\b", r"\bkolaka\b", r"\bmuna\b", r"\bbuton\b", r"\bbombana\b", r"\bwakatobi\b", r"\brawa aopa\b", r"\bhalu oleo\b"]),
    ("Maluku Utara", [r"\bmaluku utara\b", r"\bmalut\b", r"\bternate\b", r"\btidore\b", r"\bhalmahera\b", r"\bsula\b", r"\bmorotai\b", r"\btaliabu\b", r"\baketajawe\b", r"\bkhairun\b"]),
    ("Maluku", [r"\bmaluku\b", r"\bambon\b", r"\btual\b", r"\bseram\b", r"\bburu\b", r"\baru\b", r"\btanimbar\b", r"\bmanusela\b", r"\bpattimura\b", r"\bpendidikan tinggi wilayah xii\b", r"\bpengelolaan hutan lestari wilayah xiii\b"]),
]

COMPILED_PROV_RULES = [(prov, [re.compile(p) for p in pats]) for prov, pats in PROV_RULES]


def detect_provinsi(loc: str) -> str:
    low = (loc or "").lower()
    if any(
        k in low
        for k in [
            "kantor wilayah",
            "upt imigrasi",
            "regional ",
            "psti - mahkamah agung",
            "direktorat jenderal pajak",
            "direktorat jenderal bea dan cukai",
            "direktorat jenderal perbendaharaan",
            "direktorat jenderal kekayaan negara",
        ]
    ) or (loc or "").strip() in {
        "Badan Pengawasan Keuangan dan Pembangunan",
        "Kementerian Hak Asasi Manusia",
    }:
        return "Nasional / Multi-Provinsi"

    for prov, pats in COMPILED_PROV_RULES:
        for pat in pats:
            if pat.search(low):
                return prov

    return "Pusat (DKI Jakarta)"


def split_pend(s: str):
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


def norm_pend(s: str) -> str:
    return re.sub(r"\s+", " ", s.strip().upper())


def main():
    parser = argparse.ArgumentParser(description="Scrape SSCASN CPNS 2026 UMUM formasi and build data.js + index.html")
    parser.add_argument("--cache", type=Path, help="Optional path to a local casn_2026_spf.json file to skip downloading")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parent,
        help="Directory to write index.html and data.js (default: script directory)",
    )
    args = parser.parse_args()
    out_dir = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.cache:
        print(f"Loading cached JSON from {args.cache} ...")
        with open(args.cache, "r", encoding="utf-8") as f:
            raw = json.load(f)
        target_event = DEFAULT_EVENT_ID
    else:
        target_event = resolve_event_id()
        url = f"{SPF_URL}/{target_event}"
        print(f"Fetching live formasi from {url} (~70 MB, please wait) ...")
        raw = fetch_json(url, timeout=180)

    data = raw.get("data", [])

    # Compute exact total kuota per instansi across ALL jenis_formasi in this event
    inst_total_kuota = {}
    for r in data:
        if r.get("event_id") != target_event:
            continue
        nm = r.get("instansi") or ""
        inst_total_kuota[nm] = inst_total_kuota.get(nm, 0) + int(r.get("jumlah") or 0)

    # Interning pools for compact data.js
    inst_pool, inst_idx = [], {}
    jab_pool, jab_idx = [], {}
    prov_pool, prov_idx = [], {}
    pend_pool, pend_idx = [], {}
    jd_pool, jd_idx = [], {}
    syarat_pool, syarat_idx = [], {}

    def intern_str(pool, idx_map, val):
        if val not in idx_map:
            idx_map[val] = len(pool)
            pool.append(val)
        return idx_map[val]

    def intern_inst(name):
        if name not in inst_idx:
            skb = SKB_INFO.get(
                name,
                {
                    "type": "mixed",
                    "label": "Cek Pengumuman",
                    "detail": "Belum terverifikasi — cek PDF pengumuman resmi instansi.",
                },
            )
            pelamar, submit = BKN_PELAMAR.get(name, (None, None))
            tot_kuota = inst_total_kuota.get(name, 0)
            rasio = round(pelamar / tot_kuota, 2) if (pelamar is not None and tot_kuota > 0) else None
            inst_idx[name] = len(inst_pool)
            inst_pool.append([name, skb["type"], skb["label"], skb["detail"], pelamar, submit, tot_kuota, rasio])
        return inst_idx[name]

    def intern_syarat(item):
        nama = (item.get("nama") or "").strip()
        mand = 1 if item.get("mandatory") else 0
        key = (nama, mand)
        if key not in syarat_idx:
            syarat_idx[key] = len(syarat_pool)
            syarat_pool.append([nama, mand])
        return syarat_idx[key]

    # Filter all UMUM records for the event
    rows = []
    for r in data:
        if r.get("event_id") != target_event or r.get("jenis_formasi") != TARGET_JENIS:
            continue
        inst = r.get("instansi") or ""
        jab = r.get("nama_jabatan") or ""
        loc = r.get("lokasi_formasi") or ""
        prov = detect_provinsi(loc)
        pend_list = [norm_pend(p) for p in split_pend(r.get("nama_pendidikan") or "")]
        # Deduplicate preserving order
        seen_p = set()
        pend_ids = []
        for p in pend_list:
            if p and p not in seen_p:
                seen_p.add(p)
                pend_ids.append(intern_str(pend_pool, pend_idx, p))
        syarat_ids = [intern_syarat(s) for s in (r.get("persyaratan") or []) if s.get("nama")]
        jd = (r.get("jobdesc") or "").strip()

        rows.append(
            [
                r.get("id", ""),                          # 0: id
                intern_inst(inst),                        # 1: instIdx
                intern_str(jab_pool, jab_idx, jab),       # 2: jabIdx
                loc,                                      # 3: lokasi
                intern_str(prov_pool, prov_idx, prov),    # 4: provIdx
                int(r.get("jumlah") or 0),                # 5: jumlah
                int(r.get("penghasilan_min") or 0),       # 6: gajiMin
                int(r.get("penghasilan_max") or 0),       # 7: gajiMax
                r.get("usia_min"),                        # 8: usiaMin
                r.get("usia_max"),                        # 9: usiaMax
                pend_ids,                                 # 10: pendIdxList
                intern_str(jd_pool, jd_idx, jd),          # 11: jdIdx
                syarat_ids,                               # 12: syaratIdxList
            ]
        )

    # Sort default by jumlah desc, gajiMax desc
    rows.sort(key=lambda x: (-x[5], -x[7], inst_pool[x[1]][0], jab_pool[x[2]]))

    payload = {
        "meta": {
            "event": TARGET_EVENT_NAME,
            "jenisFormasi": TARGET_JENIS,
            "defaultMajor": DEFAULT_MAJOR,
            "bknStatsDate": BKN_STATS_DATE,
            "scrapedAt": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "source": "https://sscasn.bkn.go.id/daftar-formasi/",
        },
        "inst": inst_pool,
        "jab": jab_pool,
        "prov": prov_pool,
        "pend": pend_pool,
        "jd": jd_pool,
        "sy": syarat_pool,
        "r": rows,
    }

    data_js_path = out_dir / "data.js"
    data_js_content = "window.__CPNS_DATA__ = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"
    data_js_path.write_text(data_js_content, encoding="utf-8")

    html_path = out_dir / "index.html"
    html_path.write_text(HTML_TEMPLATE, encoding="utf-8")

    print(
        f"Wrote {data_js_path} ({len(data_js_content):,} bytes) and {html_path} ({len(HTML_TEMPLATE):,} bytes) "
        f"| {len(rows):,} formasi, {len(inst_pool)} instansi, {len(pend_pool):,} jurusan, {len(prov_pool)} provinsi."
    )


HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Daftar Formasi CPNS 2026 (UMUM) — Ranked by Kebutuhan</title>
  <style>
    :root {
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
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.5;
    }
    .container {
      max-width: 1440px;
      margin: 0 auto;
      padding: 24px 20px 48px;
    }
    header {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      margin-bottom: 18px;
    }
    h1 {
      margin: 0 0 8px;
      font-size: 1.6rem;
      letter-spacing: -0.02em;
    }
    .badges {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 600;
      background: var(--primary-soft);
      color: var(--primary-dark);
    }
    .badge.neutral {
      background: var(--surface-2);
      color: var(--muted);
    }
    .header-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
    }
    button, select, input { font: inherit; }
    .btn {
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
    }
    .btn:hover {
      border-color: var(--primary);
      color: var(--primary-dark);
    }
    .btn.primary {
      background: var(--primary);
      border-color: var(--primary);
      color: #fff;
    }
    .btn.primary:hover {
      background: var(--primary-dark);
      color: #fff;
    }

    /* Prominent Jurusan / Pendidikan Filter Bar */
    .major-bar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      margin-bottom: 16px;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 12px 14px;
      box-shadow: var(--shadow);
    }
    .major-picker {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
      flex: 1;
      min-width: 280px;
    }
    .major-picker-label {
      font-size: 0.78rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      white-space: nowrap;
    }
    .major-ms {
      min-width: 300px;
      flex: 1;
      max-width: 520px;
    }
    .ss-item {
      width: 100%;
      border: none;
      background: transparent;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      padding: 8px 10px;
      border-radius: 7px;
      cursor: pointer;
      font-size: 0.83rem;
      text-align: left;
      color: var(--text);
    }
    .ss-item:hover { background: var(--surface-2); }
    .ss-item.active {
      background: var(--primary-soft);
      color: var(--primary-dark);
      font-weight: 700;
    }
    .ss-item-meta {
      font-size: 0.74rem;
      color: var(--muted);
      white-space: nowrap;
      flex-shrink: 0;
    }
    .ss-item.active .ss-item-meta { color: var(--primary-dark); }

    .stats {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 12px;
      margin-bottom: 16px;
    }
    .stat-card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px 18px;
      box-shadow: var(--shadow);
    }
    .stat-label {
      font-size: 0.78rem;
      font-weight: 600;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.04em;
    }
    .stat-value {
      font-size: 1.65rem;
      font-weight: 800;
      margin-top: 4px;
      color: var(--text);
    }
    .stat-sub {
      font-size: 0.78rem;
      color: var(--muted);
      margin-top: 2px;
    }

    .tabs {
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 4px;
      gap: 4px;
      flex-shrink: 0;
    }
    .tab {
      border: none;
      background: transparent;
      padding: 8px 16px;
      border-radius: 8px;
      font-size: 0.86rem;
      font-weight: 600;
      color: var(--muted);
      cursor: pointer;
    }
    .tab.active {
      background: var(--surface);
      color: var(--primary-dark);
      box-shadow: var(--shadow);
    }

    .controls {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      padding: 16px;
      margin-bottom: 16px;
      box-shadow: var(--shadow);
      display: grid;
      grid-template-columns: 1.7fr 1.4fr 1.1fr 1.2fr 1.1fr 1fr;
      gap: 12px;
      align-items: end;
    }
    @media (max-width: 1180px) {
      .controls { grid-template-columns: 1fr 1fr 1fr; }
    }
    @media (max-width: 640px) {
      .controls { grid-template-columns: 1fr; }
      .major-ms { min-width: 100%; }
    }
    .field label {
      display: block;
      font-size: 0.76rem;
      font-weight: 600;
      color: var(--muted);
      margin-bottom: 5px;
    }
    .field input, .field select {
      width: 100%;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 8px;
      background: #fff;
      font-size: 0.85rem;
      color: var(--text);
    }
    .field input:focus, .field select:focus {
      outline: none;
      border-color: var(--primary);
      box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.14);
    }

    /* Custom Multi-Select Dropdown */
    .ms-wrap { position: relative; }
    .ms-trigger {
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
    }
    .ms-trigger:hover { border-color: #cbd5e1; }
    .ms-wrap.open .ms-trigger {
      border-color: var(--primary);
      box-shadow: 0 0 0 3px rgba(2, 132, 199, 0.14);
    }
    .ms-trigger-text {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      flex: 1;
    }
    .ms-count {
      background: var(--primary-soft);
      color: var(--primary-dark);
      font-size: 0.72rem;
      font-weight: 700;
      padding: 1px 7px;
      border-radius: 999px;
      flex-shrink: 0;
    }
    .ms-count.exclude {
      background: var(--danger-soft);
      color: var(--danger);
    }
    .ms-wrap.exclude-active .ms-trigger {
      border-color: #fda4af;
      background: #fff1f2;
    }
    .ms-mode {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 4px;
      background: #e2e8f0;
      padding: 3px;
      border-radius: 7px;
    }
    .ms-mode-btn {
      border: none;
      background: transparent;
      padding: 5px 8px;
      border-radius: 5px;
      font-size: 0.75rem;
      font-weight: 700;
      color: var(--muted);
      cursor: pointer;
      transition: all 0.15s ease;
    }
    .ms-mode-btn.active {
      background: #fff;
      color: var(--primary-dark);
      box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
    }
    .ms-mode-btn.active.exclude {
      color: var(--danger);
    }
    .ms-wrap.exclude-mode .ms-item input[type="checkbox"] {
      accent-color: var(--danger);
    }
    .ms-caret {
      font-size: 0.7rem;
      color: var(--muted);
      flex-shrink: 0;
      transition: transform 0.15s ease;
    }
    .ms-wrap.open .ms-caret { transform: rotate(180deg); }
    .ms-panel {
      display: none;
      position: absolute;
      top: calc(100% + 6px);
      left: 0;
      min-width: 100%;
      width: max-content;
      max-width: min(420px, 92vw);
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      box-shadow: 0 12px 28px rgba(15, 23, 42, 0.14);
      z-index: 60;
      overflow: hidden;
    }
    .ms-wrap.open .ms-panel { display: block; }
    .ms-head {
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      background: var(--surface-2);
      display: flex;
      flex-direction: column;
      gap: 6px;
    }
    .ms-search {
      width: 100%;
      padding: 6px 8px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.82rem;
      background: #fff;
    }
    .ms-actions {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.76rem;
    }
    .ms-link {
      border: none;
      background: none;
      color: var(--primary-dark);
      font-weight: 600;
      cursor: pointer;
      padding: 2px 4px;
    }
    .ms-link:hover { text-decoration: underline; }
    .ms-list {
      max-height: 280px;
      overflow-y: auto;
      padding: 4px;
    }
    .ms-item {
      display: flex;
      align-items: flex-start;
      gap: 8px;
      padding: 7px 8px;
      border-radius: 7px;
      cursor: pointer;
      font-size: 0.83rem;
      user-select: none;
    }
    .ms-item:hover { background: var(--surface-2); }
    .ms-item input[type="checkbox"] {
      width: 15px;
      height: 15px;
      margin: 2px 0 0;
      accent-color: var(--primary);
      flex-shrink: 0;
      cursor: pointer;
    }
    .ms-item-body { flex: 1; min-width: 0; }
    .ms-item-title {
      font-weight: 600;
      color: var(--text);
      line-height: 1.3;
    }
    .ms-item-sub {
      font-size: 0.74rem;
      color: var(--muted);
      margin-top: 2px;
      display: flex;
      align-items: center;
      gap: 6px;
      flex-wrap: wrap;
    }
    .ms-hint {
      padding: 6px 10px;
      font-size: 0.74rem;
      color: var(--muted);
      background: var(--surface-2);
      border-top: 1px solid var(--border);
      text-align: center;
    }

    .toolbar {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin-bottom: 10px;
      font-size: 0.85rem;
      color: var(--muted);
    }

    .note-banner {
      background: #fffbeb;
      border: 1px solid #fde68a;
      color: #92400e;
      border-radius: 10px;
      padding: 10px 14px;
      font-size: 0.82rem;
      margin-bottom: 14px;
    }

    .table-wrap {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: var(--radius);
      box-shadow: var(--shadow);
      overflow-x: auto;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.85rem;
    }
    thead th {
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
    }
    thead th:hover { color: var(--text); }
    thead th.num, tbody td.num { text-align: right; }
    tbody tr {
      border-bottom: 1px solid var(--border);
      transition: background 0.1s ease;
    }
    tbody tr:last-child { border-bottom: none; }
    tbody tr:hover { background: #f8fafc; }
    tbody td {
      padding: 12px 12px;
      vertical-align: top;
    }
    .rank {
      font-weight: 700;
      color: var(--muted);
      width: 44px;
    }
    .kebutuhan-pill {
      display: inline-block;
      min-width: 46px;
      text-align: center;
      padding: 4px 10px;
      border-radius: 999px;
      font-weight: 800;
      font-size: 0.88rem;
      background: var(--primary-soft);
      color: var(--primary-dark);
    }
    .kebutuhan-pill.high {
      background: var(--accent-soft);
      color: var(--accent);
    }
    .skb-pill {
      display: inline-block;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 700;
      white-space: nowrap;
      cursor: help;
    }
    .skb-pill.full_cat { background: var(--accent-soft); color: var(--accent); }
    .skb-pill.mixed { background: var(--warn-soft); color: var(--warn); }
    .skb-pill.non_cat { background: var(--danger-soft); color: var(--danger); }
    .jabatan-title {
      font-weight: 700;
      color: var(--text);
      margin-bottom: 3px;
    }
    .lokasi-text {
      font-size: 0.8rem;
      color: var(--muted);
    }
    .prov-tag {
      display: inline-block;
      margin-top: 4px;
      padding: 1px 7px;
      border-radius: 5px;
      font-size: 0.72rem;
      font-weight: 600;
      background: #eef2ff;
      color: #4338ca;
    }
    .instansi-name { font-weight: 600; color: var(--text); }
    .salary {
      white-space: nowrap;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .pend-badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 0.76rem;
      font-weight: 600;
      background: var(--surface-2);
      color: var(--muted);
      white-space: nowrap;
    }
    .pend-badge.focused { background: var(--accent-soft); color: var(--accent); }
    .pend-badge.broad { background: var(--warn-soft); color: var(--warn); }

    .ratio-pill {
      display: inline-block;
      padding: 3px 8px;
      border-radius: 999px;
      font-size: 0.78rem;
      font-weight: 800;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
      cursor: help;
    }
    .ratio-pill.low { background: var(--accent-soft); color: var(--accent); }
    .ratio-pill.mid { background: var(--warn-soft); color: var(--warn); }
    .ratio-pill.high { background: var(--danger-soft); color: var(--danger); }
    .ratio-sub {
      font-size: 0.72rem;
      color: var(--muted);
      margin-top: 3px;
      white-space: nowrap;
      font-variant-numeric: tabular-nums;
    }

    .pagination {
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-top: 14px;
    }
    .page-btns { display: flex; gap: 6px; align-items: center; }

    .inst-bar-bg {
      width: 100%;
      height: 10px;
      background: var(--surface-2);
      border-radius: 999px;
      overflow: hidden;
      min-width: 100px;
    }
    .inst-bar-fill {
      height: 100%;
      background: linear-gradient(90deg, var(--primary), #38bdf8);
      border-radius: 999px;
    }

    /* Modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.55);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
      z-index: 100;
    }
    .modal-backdrop.open { display: flex; }
    .modal {
      background: var(--surface);
      border-radius: 14px;
      max-width: 780px;
      width: 100%;
      max-height: 88vh;
      overflow-y: auto;
      padding: 24px;
      box-shadow: 0 20px 50px rgba(15, 23, 42, 0.25);
    }
    .modal-header {
      display: flex;
      justify-content: space-between;
      align-items: flex-start;
      gap: 16px;
      border-bottom: 1px solid var(--border);
      padding-bottom: 14px;
      margin-bottom: 16px;
    }
    .modal-header h2 { margin: 0 0 4px; font-size: 1.2rem; }
    .detail-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 10px;
      margin-bottom: 16px;
    }
    .detail-box {
      background: var(--surface-2);
      border-radius: 10px;
      padding: 10px 12px;
    }
    .detail-box .lbl {
      font-size: 0.72rem;
      font-weight: 700;
      color: var(--muted);
      text-transform: uppercase;
    }
    .detail-box .val {
      font-size: 0.94rem;
      font-weight: 700;
      margin-top: 2px;
    }
    .skb-callout {
      border-radius: 10px;
      padding: 12px 14px;
      font-size: 0.86rem;
      margin-bottom: 14px;
      border: 1px solid var(--border);
      background: var(--surface-2);
    }
    .section-title {
      font-size: 0.8rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      color: var(--muted);
      margin: 16px 0 8px;
    }
    .chip-list { display: flex; flex-wrap: wrap; gap: 6px; }
    .chip {
      padding: 4px 9px;
      border-radius: 6px;
      font-size: 0.78rem;
      background: var(--surface-2);
      color: var(--text);
    }
    .chip.highlight {
      background: var(--primary-soft);
      color: var(--primary-dark);
      font-weight: 700;
    }
    .syarat-list { margin: 0; padding-left: 18px; font-size: 0.85rem; }
    .syarat-list li { margin-bottom: 6px; }
    .hidden { display: none !important; }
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
          <span class="badge neutral" id="metaTime"></span>
        </div>
      </div>
      <div class="header-actions">
        <button class="btn" id="btnReset">Reset Filter</button>
        <button class="btn primary" id="btnCsv">Export CSV</button>
      </div>
    </header>

    <div class="major-bar">
      <div class="major-picker">
        <span class="major-picker-label">Pendidikan / Jurusan</span>
        <div class="ms-wrap major-ms" id="msMajor">
          <button type="button" class="ms-trigger" aria-haspopup="listbox" aria-expanded="false">
            <span class="ms-trigger-text" id="msMajorText">Pilih jurusan...</span>
            <span class="ms-caret">▼</span>
          </button>
          <div class="ms-panel">
            <div class="ms-head">
              <input type="text" class="ms-search" id="msMajorSearch" placeholder="Ketik jurusan (cth: S-1 TEKNIK INFORMATIKA, S-1 AKUNTANSI)..." />
              <div class="ms-actions">
                <span style="color:var(--muted);" id="msMajorStats"></span>
                <button type="button" class="ms-link" id="msMajorClear">Semua Jurusan</button>
              </div>
            </div>
            <div class="ms-list" id="msMajorList"></div>
            <div class="ms-hint hidden" id="msMajorHint"></div>
          </div>
        </div>
      </div>
      <div class="tabs">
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
      <strong>Info Kategori SKB &amp; Rasio Persaingan:</strong> Kategori SKB dirangkum dari pengumuman CPNS 2026. <strong>Rasio Resmi Instansi</strong> dihitung dari data pelamar resmi BKN (<span id="metaBknDate"></span>) dibagi total kuota instansi; <strong>Perkiraan Rasio</strong> adalah estimasi per formasi berdasarkan rasio instansi, jumlah jurusan pesaing, dan lokasi (BKN tidak mempublikasikan pelamar per posisi).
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
                <div class="ms-mode" role="group" aria-label="Mode filter instansi">
                  <button type="button" class="ms-mode-btn active" id="msInstModeInclude">Sertakan</button>
                  <button type="button" class="ms-mode-btn exclude" id="msInstModeExclude">Kecualikan</button>
                </div>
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
          <label>Provinsi</label>
          <div class="ms-wrap" id="msProv">
            <button type="button" class="ms-trigger" aria-haspopup="listbox" aria-expanded="false">
              <span class="ms-trigger-text" id="msProvText">Semua Provinsi</span>
              <span class="ms-count hidden" id="msProvCount"></span>
              <span class="ms-caret">▼</span>
            </button>
            <div class="ms-panel">
              <div class="ms-head">
                <input type="text" class="ms-search" id="msProvSearch" placeholder="Cari provinsi..." />
                <div class="ms-actions">
                  <button type="button" class="ms-link" id="msProvAll">Pilih Semua</button>
                  <button type="button" class="ms-link" id="msProvClear">Reset</button>
                </div>
              </div>
              <div class="ms-list" id="msProvList"></div>
            </div>
          </div>
        </div>
        <div class="field">
          <label for="fSort">Urutkan</label>
          <select id="fSort">
            <option value="jumlah_desc">Kebutuhan: Terbanyak → Terkecil</option>
            <option value="jumlah_asc">Kebutuhan: Terkecil → Terbanyak</option>
            <option value="rasio_resmi_asc">Rasio Resmi Instansi: Terendah → Tertinggi</option>
            <option value="rasio_est_asc">Perkiraan Rasio: Terendah → Tertinggi</option>
            <option value="gaji_max_desc">Gaji Max: Tertinggi → Terendah</option>
            <option value="gaji_min_desc">Gaji Min: Tertinggi → Terendah</option>
            <option value="pend_asc">Jurusan Pesaing: Paling Sedikit</option>
            <option value="instansi_asc">Instansi: A → Z</option>
            <option value="jabatan_asc">Jabatan: A → Z</option>
          </select>
        </div>
        <div class="field">
          <label for="fMaxPend">Spesifikasi Jurusan</label>
          <select id="fMaxPend">
            <option value="9999">Semua</option>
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
            <option value="250">250</option>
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
              <th class="num" data-sort="rasio_resmi" title="Rasio Resmi Instansi (BKN) & Perkiraan Rasio per Formasi">Rasio (BKN / Est.)</th>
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
              <th class="num">Pelamar (BKN)</th>
              <th class="num">Rasio Resmi (BKN)</th>
              <th class="num">Kebutuhan (Filter)</th>
              <th class="num">Formasi (Filter)</th>
              <th class="num">Gaji Max</th>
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

  <script src="data.js"></script>
  <script>
    const RAW = window.__CPNS_DATA__;
    if (!RAW) {
      document.body.innerHTML = '<div style="padding:40px;text-align:center;font-family:sans-serif;">Gagal memuat <code>data.js</code>. Pastikan file <code>data.js</code> berada di folder yang sama dengan <code>index.html</code>.</div>';
      throw new Error('Missing window.__CPNS_DATA__');
    }

    const INST_POOL = RAW.inst;   // [name, skbType, skbLabel, skbDetail, pelamar, submit, totalKuota, rasioResmi]
    const JAB_POOL = RAW.jab;
    const PROV_POOL = RAW.prov;
    const PEND_POOL = RAW.pend;
    const JD_POOL = RAW.jd;
    const SY_POOL = RAW.sy;

    // Precompute average competing majors per instansi for Perkiraan Rasio heuristic
    const instPendSum = new Float64Array(INST_POOL.length);
    const instRowCnt = new Int32Array(INST_POOL.length);
    for (const x of RAW.r) {
      instPendSum[x[1]] += x[10].length;
      instRowCnt[x[1]] += 1;
    }
    const instAvgPend = INST_POOL.map((_, i) => (instRowCnt[i] ? instPendSum[i] / instRowCnt[i] : 5));

    const HIGH_DEMAND_PROVS = new Set(['Pusat (DKI Jakarta)', 'DKI Jakarta', 'Jawa Barat', 'Banten', 'Jawa Tengah', 'DI Yogyakarta', 'Jawa Timur']);
    const LOW_DEMAND_PROVS = new Set(['Papua', 'Papua Barat', 'Papua Barat Daya', 'Papua Selatan', 'Papua Tengah', 'Papua Pegunungan', 'Maluku', 'Maluku Utara', 'Nusa Tenggara Timur']);

    function calcEstRatio(rasioResmi, pendCount, avgPend, prov) {
      if (rasioResmi == null) return null;
      const majorRatio = Math.log2(1 + Math.max(1, pendCount)) / Math.log2(1 + Math.max(1, avgPend));
      const majorFactor = Math.min(1.65, Math.max(0.65, 0.7 + 0.3 * majorRatio));
      let locFactor = 0.9;
      if (HIGH_DEMAND_PROVS.has(prov)) locFactor = 1.15;
      else if (prov === 'Nasional / Multi-Provinsi') locFactor = 1.0;
      else if (LOW_DEMAND_PROVS.has(prov)) locFactor = 0.75;
      return Math.round(rasioResmi * majorFactor * locFactor * 10) / 10;
    }

    // Expand records into lightweight objects referencing pools
    const ALL_RECORDS = RAW.r.map(x => {
      const inst = INST_POOL[x[1]];
      const prov = PROV_POOL[x[4]];
      const pendCount = x[10].length;
      const rasioResmi = inst[7];
      return {
        id: x[0],
        instIdx: x[1],
        instansi: inst[0],
        skbType: inst[1],
        skbLabel: inst[2],
        skbDetail: inst[3],
        instPelamar: inst[4],
        instSubmit: inst[5],
        instTotalKuota: inst[6],
        rasioResmi,
        rasioEst: calcEstRatio(rasioResmi, pendCount, instAvgPend[x[1]], prov),
        jabatan: JAB_POOL[x[2]],
        lokasi: x[3],
        provinsi: prov,
        jumlah: x[5],
        gajiMin: x[6],
        gajiMax: x[7],
        usiaMin: x[8],
        usiaMax: x[9],
        pendIds: x[10],
        pendCount,
        jdIdx: x[11],
        syaratIds: x[12],
      };
    });

    // Build major index (with formasi count & SEMUA JURUSAN mapping)
    const parsePend = s => {
      const i = s.indexOf(' ');
      return i === -1 ? { jenjang: s, jurusan: '' } : { jenjang: s.slice(0, i), jurusan: s.slice(i + 1).trim() };
    };
    const semuaByJenjang = new Map(); // jenjang -> pendId of "<JENJANG> SEMUA JURUSAN"
    PEND_POOL.forEach((p, idx) => {
      const { jenjang, jurusan } = parsePend(p);
      if (jurusan === 'SEMUA JURUSAN') semuaByJenjang.set(jenjang, idx);
    });

    const pendFormasiCount = new Int32Array(PEND_POOL.length);
    for (const r of ALL_RECORDS) {
      for (const pid of r.pendIds) pendFormasiCount[pid]++;
    }
    const MAJOR_LIST = PEND_POOL.map((name, idx) => ({
      id: idx,
      name,
      low: name.toLowerCase(),
      count: pendFormasiCount[idx],
    })).sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'id'));

    const defaultMajorId = PEND_POOL.indexOf(RAW.meta.defaultMajor);

    const fmtNum = n => new Intl.NumberFormat('id-ID').format(n || 0);
    const fmtRp = n => n ? 'Rp ' + fmtNum(n) : '-';
    const fmtRpShort = n => n ? (n / 1e6).toFixed(2).replace('.', ',') + ' jt' : '-';
    const fmtRatio = r => r != null ? r.toFixed(1).replace('.', ',') + ' : 1' : '-';
    const ratioCls = r => r == null ? '' : (r <= 15 ? 'low' : (r <= 40 ? 'mid' : 'high'));
    const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

    document.getElementById('metaEvent').textContent = RAW.meta.event;
    document.getElementById('metaJenis').textContent = 'Jenis: ' + RAW.meta.jenisFormasi;
    document.getElementById('metaTime').textContent = 'Diambil: ' + RAW.meta.scrapedAt;
    document.getElementById('metaBknDate').textContent = RAW.meta.bknStatsDate || '15 Des 2026';
    document.getElementById('msMajorStats').textContent = `${fmtNum(MAJOR_LIST.length)} jurusan`;

    const instBody = document.getElementById('instBody');
    const SKB_OPTIONS = [
      { value: 'full_cat', label: 'Full CAT', sub: '100% CAT BKN tanpa tes tambahan' },
      { value: 'mixed', label: 'Tergantung Jabatan', sub: 'Umumnya CAT untuk tenaga teknis' },
      { value: 'non_cat', label: 'CAT + Non-CAT', sub: 'Ada tes tambahan (wawancara/psikotes/fisik)' }
    ];

    let state = {
      majorId: defaultMajorId >= 0 ? defaultMajorId : null,
      q: '',
      instansi: new Set(),
      instansiMode: 'include', // 'include' | 'exclude'
      skb: new Set(),
      prov: new Set(),
      sort: 'jumlah_desc',
      maxPend: 9999,
      page: 1,
      pageSize: 50
    };
    let ACTIVE_MAJOR_RECORDS = [];
    let ACTIVE_INST_LIST = [];
    let ACTIVE_PROV_LIST = [];
    let totalAllKebutuhan = 0;
    let currentFiltered = [];

    // Multi-select dropdown open/close helpers
    function closeAllMultiSelects(exceptEl = null) {
      document.querySelectorAll('.ms-wrap.open').forEach(el => {
        if (el !== exceptEl) {
          el.classList.remove('open');
          el.querySelector('.ms-trigger')?.setAttribute('aria-expanded', 'false');
        }
      });
    }

    ['msMajor', 'msInstansi', 'msSkb', 'msProv'].forEach(id => {
      const wrap = document.getElementById(id);
      const trigger = wrap.querySelector('.ms-trigger');
      trigger.addEventListener('click', e => {
        e.stopPropagation();
        const isOpen = wrap.classList.contains('open');
        closeAllMultiSelects(wrap);
        wrap.classList.toggle('open', !isOpen);
        trigger.setAttribute('aria-expanded', String(!isOpen));
        if (!isOpen) {
          wrap.querySelector('.ms-search')?.focus();
        }
      });
      wrap.querySelector('.ms-panel').addEventListener('click', e => e.stopPropagation());
    });
    document.addEventListener('click', () => closeAllMultiSelects());

    // --- Major Searchable Single-Select ---
    function renderMajorSelect() {
      const searchQ = (document.getElementById('msMajorSearch').value || '').trim().toLowerCase();
      const listEl = document.getElementById('msMajorList');
      const hintEl = document.getElementById('msMajorHint');

      let matches;
      if (searchQ) {
        const terms = searchQ.split(/\s+/).filter(Boolean);
        matches = MAJOR_LIST.filter(m => terms.every(t => m.low.includes(t)));
      } else {
        matches = state.majorId !== null
          ? MAJOR_LIST.filter(m => m.id === state.majorId).concat(MAJOR_LIST.filter(m => m.id !== state.majorId))
          : MAJOR_LIST;
      }

      const LIMIT = 80;
      const slice = matches.slice(0, LIMIT);
      if (!slice.length) {
        listEl.innerHTML = '<div style="padding:12px;text-align:center;font-size:0.8rem;color:var(--muted);">Tidak ada jurusan cocok.</div>';
        hintEl.classList.add('hidden');
      } else {
        const allOption = !searchQ
          ? `<button type="button" class="ss-item ${state.majorId === null ? 'active' : ''}" data-id="">
               <span>${state.majorId === null ? '✓ ' : ''}Semua Jurusan</span>
               <span class="ss-item-meta">${fmtNum(ALL_RECORDS.length)} formasi</span>
             </button>`
          : '';
        listEl.innerHTML = allOption + slice.map(m => {
          const isActive = state.majorId === m.id;
          return `
            <button type="button" class="ss-item ${isActive ? 'active' : ''}" data-id="${m.id}">
              <span>${isActive ? '✓ ' : ''}${esc(m.name)}</span>
              <span class="ss-item-meta">${fmtNum(m.count)} formasi</span>
            </button>
          `;
        }).join('');
        listEl.querySelectorAll('.ss-item').forEach(btn => {
          btn.addEventListener('click', () => {
            state.majorId = btn.dataset.id === '' ? null : Number(btn.dataset.id);
            state.page = 1;
            closeAllMultiSelects();
            rebuildForMajors();
          });
        });
        if (matches.length > LIMIT) {
          hintEl.textContent = `Menampilkan ${LIMIT} dari ${fmtNum(matches.length)} jurusan — ketik untuk mempersempit`;
          hintEl.classList.remove('hidden');
        } else {
          hintEl.classList.add('hidden');
        }
      }
      updateMajorTrigger();
    }

    function updateMajorTrigger() {
      const txt = document.getElementById('msMajorText');
      txt.textContent = state.majorId === null
        ? `Semua Jurusan (${fmtNum(MAJOR_LIST.length)})`
        : PEND_POOL[state.majorId];
    }

    document.getElementById('msMajorSearch').addEventListener('input', () => renderMajorSelect());
    document.getElementById('msMajorClear').addEventListener('click', () => {
      state.majorId = null;
      document.getElementById('msMajorSearch').value = '';
      state.page = 1;
      closeAllMultiSelects();
      rebuildForMajors();
    });

    // --- Instansi Multi-Select ---
    function renderInstansiMultiSelect() {
      const searchQ = (document.getElementById('msInstansiSearch').value || '').trim().toLowerCase();
      const listEl = document.getElementById('msInstansiList');
      const visible = ACTIVE_INST_LIST.filter(i => !searchQ || i.name.toLowerCase().includes(searchQ) || i.skbLabel.toLowerCase().includes(searchQ));
      if (!visible.length) {
        listEl.innerHTML = '<div style="padding:12px;text-align:center;font-size:0.8rem;color:var(--muted);">Tidak ada instansi cocok.</div>';
      } else {
        listEl.innerHTML = visible.map(i => {
          const checked = state.instansi.has(i.name) ? 'checked' : '';
          return `
            <label class="ms-item">
              <input type="checkbox" value="${esc(i.name)}" ${checked} />
              <div class="ms-item-body">
                <div class="ms-item-title">${esc(i.name)}</div>
                <div class="ms-item-sub">
                  <span class="skb-pill ${i.skbType}" style="font-size:0.68rem;padding:1px 6px;">${esc(i.skbLabel)}</span>
                  <span>${fmtNum(i.total)} kebutuhan • ${fmtNum(i.count)} formasi</span>
                </div>
              </div>
            </label>
          `;
        }).join('');
        listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => {
          cb.addEventListener('change', () => {
            if (cb.checked) state.instansi.add(cb.value);
            else state.instansi.delete(cb.value);
            state.page = 1;
            updateInstansiTrigger();
            applyFilters();
          });
        });
      }
      updateInstansiTrigger();
    }

    function updateInstansiTrigger() {
      const wrap = document.getElementById('msInstansi');
      const txt = document.getElementById('msInstansiText');
      const cnt = document.getElementById('msInstansiCount');
      const btnInc = document.getElementById('msInstModeInclude');
      const btnExc = document.getElementById('msInstModeExclude');
      const isExc = state.instansiMode === 'exclude';
      const n = state.instansi.size;

      btnInc.classList.toggle('active', !isExc);
      btnExc.classList.toggle('active', isExc);
      wrap.classList.toggle('exclude-mode', isExc);
      wrap.classList.toggle('exclude-active', isExc && n > 0);
      cnt.classList.toggle('exclude', isExc);

      if (n === 0) {
        txt.textContent = isExc
          ? `Kecualikan Instansi (0)`
          : `Semua Instansi (${ACTIVE_INST_LIST.length})`;
        cnt.classList.add('hidden');
      } else if (n === 1) {
        const only = Array.from(state.instansi)[0];
        txt.textContent = isExc ? `Kecuali: ${only}` : only;
        cnt.textContent = isExc ? '-1' : '1';
        cnt.classList.remove('hidden');
      } else {
        txt.textContent = isExc ? `Kecuali ${n} Instansi` : `${n} Instansi dipilih`;
        cnt.textContent = isExc ? `-${n}` : String(n);
        cnt.classList.remove('hidden');
      }
    }

    // --- SKB Multi-Select ---
    function renderSkbMultiSelect() {
      const listEl = document.getElementById('msSkbList');
      listEl.innerHTML = SKB_OPTIONS.map(opt => {
        const checked = state.skb.has(opt.value) ? 'checked' : '';
        return `
          <label class="ms-item">
            <input type="checkbox" value="${opt.value}" ${checked} />
            <div class="ms-item-body">
              <div class="ms-item-title"><span class="skb-pill ${opt.value}" style="font-size:0.72rem;padding:2px 8px;">${esc(opt.label)}</span></div>
              <div class="ms-item-sub">${esc(opt.sub)}</div>
            </div>
          </label>
        `;
      }).join('');
      listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => {
        cb.addEventListener('change', () => {
          if (cb.checked) state.skb.add(cb.value);
          else state.skb.delete(cb.value);
          state.page = 1;
          updateSkbTrigger();
          applyFilters();
        });
      });
      updateSkbTrigger();
    }

    function updateSkbTrigger() {
      const txt = document.getElementById('msSkbText');
      const cnt = document.getElementById('msSkbCount');
      const n = state.skb.size;
      if (n === 0) {
        txt.textContent = 'Semua Jenis SKB';
        cnt.classList.add('hidden');
      } else {
        const labels = SKB_OPTIONS.filter(o => state.skb.has(o.value)).map(o => o.label);
        txt.textContent = labels.join(', ');
        cnt.textContent = String(n);
        cnt.classList.remove('hidden');
      }
    }

    // --- Provinsi Multi-Select ---
    function renderProvMultiSelect() {
      const searchQ = (document.getElementById('msProvSearch').value || '').trim().toLowerCase();
      const listEl = document.getElementById('msProvList');
      const visible = ACTIVE_PROV_LIST.filter(p => !searchQ || p.name.toLowerCase().includes(searchQ));
      if (!visible.length) {
        listEl.innerHTML = '<div style="padding:12px;text-align:center;font-size:0.8rem;color:var(--muted);">Tidak ada provinsi cocok.</div>';
      } else {
        listEl.innerHTML = visible.map(p => {
          const checked = state.prov.has(p.name) ? 'checked' : '';
          return `
            <label class="ms-item">
              <input type="checkbox" value="${esc(p.name)}" ${checked} />
              <div class="ms-item-body">
                <div class="ms-item-title">${esc(p.name)}</div>
                <div class="ms-item-sub"><span>${fmtNum(p.total)} kebutuhan • ${fmtNum(p.count)} formasi</span></div>
              </div>
            </label>
          `;
        }).join('');
        listEl.querySelectorAll('input[type="checkbox"]').forEach(cb => {
          cb.addEventListener('change', () => {
            if (cb.checked) state.prov.add(cb.value);
            else state.prov.delete(cb.value);
            state.page = 1;
            updateProvTrigger();
            applyFilters();
          });
        });
      }
      updateProvTrigger();
    }

    function updateProvTrigger() {
      const txt = document.getElementById('msProvText');
      const cnt = document.getElementById('msProvCount');
      const n = state.prov.size;
      if (n === 0) {
        txt.textContent = `Semua Provinsi (${ACTIVE_PROV_LIST.length})`;
        cnt.classList.add('hidden');
      } else if (n === 1) {
        txt.textContent = Array.from(state.prov)[0];
        cnt.textContent = '1';
        cnt.classList.remove('hidden');
      } else {
        txt.textContent = `${n} Provinsi dipilih`;
        cnt.textContent = String(n);
        cnt.classList.remove('hidden');
      }
    }

    document.getElementById('msInstModeInclude').addEventListener('click', () => {
      if (state.instansiMode !== 'include') {
        state.instansiMode = 'include';
        state.page = 1;
        updateInstansiTrigger();
        applyFilters();
      }
    });
    document.getElementById('msInstModeExclude').addEventListener('click', () => {
      if (state.instansiMode !== 'exclude') {
        state.instansiMode = 'exclude';
        state.page = 1;
        updateInstansiTrigger();
        applyFilters();
      }
    });
    document.getElementById('msInstansiSearch').addEventListener('input', () => renderInstansiMultiSelect());
    document.getElementById('msInstansiAll').addEventListener('click', () => {
      const searchQ = (document.getElementById('msInstansiSearch').value || '').trim().toLowerCase();
      ACTIVE_INST_LIST.forEach(i => {
        if (!searchQ || i.name.toLowerCase().includes(searchQ) || i.skbLabel.toLowerCase().includes(searchQ)) state.instansi.add(i.name);
      });
      state.page = 1;
      renderInstansiMultiSelect();
      applyFilters();
    });
    document.getElementById('msInstansiClear').addEventListener('click', () => {
      state.instansi.clear();
      state.page = 1;
      renderInstansiMultiSelect();
      applyFilters();
    });

    document.getElementById('msSkbAll').addEventListener('click', () => {
      SKB_OPTIONS.forEach(o => state.skb.add(o.value));
      state.page = 1;
      renderSkbMultiSelect();
      applyFilters();
    });
    document.getElementById('msSkbClear').addEventListener('click', () => {
      state.skb.clear();
      state.page = 1;
      renderSkbMultiSelect();
      applyFilters();
    });

    document.getElementById('msProvSearch').addEventListener('input', () => renderProvMultiSelect());
    document.getElementById('msProvAll').addEventListener('click', () => {
      const searchQ = (document.getElementById('msProvSearch').value || '').trim().toLowerCase();
      ACTIVE_PROV_LIST.forEach(p => {
        if (!searchQ || p.name.toLowerCase().includes(searchQ)) state.prov.add(p.name);
      });
      state.page = 1;
      renderProvMultiSelect();
      applyFilters();
    });
    document.getElementById('msProvClear').addEventListener('click', () => {
      state.prov.clear();
      state.page = 1;
      renderProvMultiSelect();
      applyFilters();
    });

    function rebuildForMajors() {
      renderMajorSelect();

      if (state.majorId === null) {
        ACTIVE_MAJOR_RECORDS = ALL_RECORDS;
      } else {
        // Expand selected major to also match "<JENJANG> SEMUA JURUSAN" (official SSCASN logic)
        const targetIds = new Set([state.majorId]);
        const { jenjang, jurusan } = parsePend(PEND_POOL[state.majorId]);
        if (jurusan === 'SEMUA JURUSAN') {
          PEND_POOL.forEach((p, idx) => {
            if (parsePend(p).jenjang === jenjang) targetIds.add(idx);
          });
        } else if (semuaByJenjang.has(jenjang)) {
          targetIds.add(semuaByJenjang.get(jenjang));
        }
        ACTIVE_MAJOR_RECORDS = ALL_RECORDS.filter(r => r.pendIds.some(pid => targetIds.has(pid)));
      }

      totalAllKebutuhan = ACTIVE_MAJOR_RECORDS.reduce((s, r) => s + r.jumlah, 0);

      // Build instansi summary for active majors
      const instMap = new Map();
      const provMap = new Map();
      for (const r of ACTIVE_MAJOR_RECORDS) {
        if (!instMap.has(r.instansi)) {
          instMap.set(r.instansi, {
            name: r.instansi, total: 0, count: 0, maxSingle: 0, maxGaji: 0,
            skbType: r.skbType, skbLabel: r.skbLabel, skbDetail: r.skbDetail,
            pelamar: r.instPelamar, submit: r.instSubmit, totalKuota: r.instTotalKuota, rasioResmi: r.rasioResmi
          });
        }
        const it = instMap.get(r.instansi);
        it.total += r.jumlah;
        it.count += 1;
        if (r.jumlah > it.maxSingle) it.maxSingle = r.jumlah;
        if (r.gajiMax > it.maxGaji) it.maxGaji = r.gajiMax;

        if (!provMap.has(r.provinsi)) {
          provMap.set(r.provinsi, { name: r.provinsi, total: 0, count: 0 });
        }
        const pv = provMap.get(r.provinsi);
        pv.total += r.jumlah;
        pv.count += 1;
      }

      ACTIVE_INST_LIST = Array.from(instMap.values()).sort((a, b) => b.total - a.total);
      const pinned = ['Pusat (DKI Jakarta)', 'Nasional / Multi-Provinsi'];
      ACTIVE_PROV_LIST = Array.from(provMap.values()).sort((a, b) => {
        const pa = pinned.indexOf(a.name), pb = pinned.indexOf(b.name);
        if (pa !== -1 || pb !== -1) return pa === -1 ? 1 : pb === -1 ? -1 : pa - pb;
        return a.name.localeCompare(b.name, 'id');
      });

      for (const name of Array.from(state.instansi)) { if (!instMap.has(name)) state.instansi.delete(name); }
      for (const name of Array.from(state.prov)) { if (!provMap.has(name)) state.prov.delete(name); }

      renderInstansiMultiSelect();
      renderSkbMultiSelect();
      renderProvMultiSelect();

      instBody.innerHTML = ACTIVE_INST_LIST.map((it, idx) => {
        const pct = totalAllKebutuhan ? (it.total / totalAllKebutuhan * 100) : 0;
        const pelamarCell = it.pelamar != null
          ? `<div style="font-weight:700;">${fmtNum(it.pelamar)}</div><div class="ratio-sub">${it.submit != null ? 'Submit: ' + fmtNum(it.submit) : 'Kuota tot: ' + fmtNum(it.totalKuota)}</div>`
          : '-';
        const rasioTitle = it.pelamar != null
          ? `Resmi BKN (${RAW.meta.bknStatsDate}): ${fmtNum(it.pelamar)} pelamar ÷ ${fmtNum(it.totalKuota)} total kuota instansi`
          : '';
        return `
          <tr>
            <td class="rank">${idx + 1}</td>
            <td class="instansi-name">${esc(it.name)}</td>
            <td><span class="skb-pill ${it.skbType}" title="${esc(it.skbDetail)}">${esc(it.skbLabel)}</span></td>
            <td class="num">${pelamarCell}</td>
            <td class="num"><span class="ratio-pill ${ratioCls(it.rasioResmi)}" title="${esc(rasioTitle)}">${fmtRatio(it.rasioResmi)}</span></td>
            <td class="num"><span class="kebutuhan-pill ${it.total >= 200 ? 'high' : ''}">${fmtNum(it.total)}</span></td>
            <td class="num">${fmtNum(it.count)}</td>
            <td class="num salary">${fmtRp(it.maxGaji)}</td>
            <td title="${fmtNum(it.total)} dari ${fmtNum(totalAllKebutuhan)} total kebutuhan">
              <div class="inst-bar-bg"><div class="inst-bar-fill" style="width:${pct.toFixed(1)}%"></div></div>
              <div style="font-size:0.74rem;color:var(--muted);margin-top:2px;">${pct.toFixed(1)}%</div>
            </td>
            <td><button class="btn" onclick="filterByInstansi('${esc(it.name).replace(/'/g, "\\\\'")}')">Lihat</button></td>
          </tr>
        `;
      }).join('');

      applyFilters();
    }

    function applyFilters() {
      const q = state.q.trim().toLowerCase();
      let list = ACTIVE_MAJOR_RECORDS.filter(r => {
        if (state.instansi.size > 0) {
          const has = state.instansi.has(r.instansi);
          if (state.instansiMode === 'include' && !has) return false;
          if (state.instansiMode === 'exclude' && has) return false;
        }
        if (state.skb.size > 0 && !state.skb.has(r.skbType)) return false;
        if (state.prov.size > 0 && !state.prov.has(r.provinsi)) return false;
        if (r.pendCount > state.maxPend) return false;
        if (q) {
          const hay = (r.instansi + ' ' + r.jabatan + ' ' + r.lokasi + ' ' + r.provinsi + ' ' + JD_POOL[r.jdIdx] + ' ' + r.skbLabel).toLowerCase();
          if (!hay.includes(q)) return false;
        }
        return true;
      });

      list.sort((a, b) => {
        switch (state.sort) {
          case 'jumlah_desc': return b.jumlah - a.jumlah || b.gajiMax - a.gajiMax;
          case 'jumlah_asc': return a.jumlah - b.jumlah || b.gajiMax - a.gajiMax;
          case 'rasio_resmi_asc': return (a.rasioResmi ?? 99999) - (b.rasioResmi ?? 99999) || b.jumlah - a.jumlah;
          case 'rasio_est_asc': return (a.rasioEst ?? 99999) - (b.rasioEst ?? 99999) || b.jumlah - a.jumlah;
          case 'gaji_max_desc': return b.gajiMax - a.gajiMax || b.jumlah - a.jumlah;
          case 'gaji_min_desc': return b.gajiMin - a.gajiMin || b.jumlah - a.jumlah;
          case 'pend_asc': return a.pendCount - b.pendCount || b.jumlah - a.jumlah;
          case 'instansi_asc': return a.instansi.localeCompare(b.instansi) || b.jumlah - a.jumlah;
          case 'jabatan_asc': return a.jabatan.localeCompare(b.jabatan) || b.jumlah - a.jumlah;
          default: return b.jumlah - a.jumlah;
        }
      });

      currentFiltered = list;
      renderStats(list);
      renderTable(list);
    }

    function renderStats(list) {
      const totalK = list.reduce((s, r) => s + r.jumlah, 0);
      const uniqInst = new Set(list.map(r => r.instansi)).size;
      let topGaji = 0, topGajiInst = '-';
      for (const r of list) {
        if (r.gajiMax > topGaji) { topGaji = r.gajiMax; topGajiInst = r.instansi; }
      }
      document.getElementById('statFormasi').textContent = fmtNum(list.length);
      document.getElementById('statFormasiSub').textContent = `dari ${fmtNum(ACTIVE_MAJOR_RECORDS.length)} formasi jurusan terpilih`;
      document.getElementById('statKebutuhan').textContent = fmtNum(totalK);
      document.getElementById('statKebutuhanSub').textContent = `dari ${fmtNum(totalAllKebutuhan)} kebutuhan jurusan terpilih`;
      document.getElementById('statInstansi').textContent = fmtNum(uniqInst);
      document.getElementById('statMaxGaji').textContent = topGaji ? fmtRp(topGaji) : '-';
      document.getElementById('statMaxGajiSub').textContent = topGajiInst;
    }

    function renderTable(list) {
      const total = list.length;
      const maxPage = Math.max(1, Math.ceil(total / state.pageSize));
      if (state.page > maxPage) state.page = maxPage;
      const start = (state.page - 1) * state.pageSize;
      const end = Math.min(total, start + state.pageSize);
      const slice = list.slice(start, end);

      document.getElementById('resultInfo').textContent = total
        ? `Menampilkan ${fmtNum(start + 1)}–${fmtNum(end)} dari ${fmtNum(total)} formasi`
        : 'Tidak ada formasi yang cocok dengan filter.';

      const tbody = document.getElementById('tbody');
      if (!slice.length) {
        tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;padding:32px;color:var(--muted);">Tidak ada data ditemukan.</td></tr>';
      } else {
        tbody.innerHTML = slice.map((r, i) => {
          const rank = start + i + 1;
          const pendCls = r.pendCount <= 5 ? 'focused' : (r.pendCount >= 20 ? 'broad' : '');
          const resmiTip = r.instPelamar != null
            ? `Rasio Resmi Instansi (BKN ${RAW.meta.bknStatsDate}): ${fmtNum(r.instPelamar)} pelamar ÷ ${fmtNum(r.instTotalKuota)} total kuota`
            : 'Data pelamar belum tersedia';
          const estTip = `Perkiraan rasio per formasi (estimasi berbasis rasio instansi, ${r.pendCount} jurusan pesaing, & lokasi ${r.provinsi})`;
          return `
            <tr>
              <td class="rank">${rank}</td>
              <td class="num"><span class="kebutuhan-pill ${r.jumlah >= 30 ? 'high' : ''}">${fmtNum(r.jumlah)}</span></td>
              <td class="instansi-name">${esc(r.instansi)}</td>
              <td><span class="skb-pill ${r.skbType}" title="${esc(r.skbDetail)}">${esc(r.skbLabel)}</span></td>
              <td class="num">
                <span class="ratio-pill ${ratioCls(r.rasioResmi)}" title="${esc(resmiTip)}">${fmtRatio(r.rasioResmi)}</span>
                <div class="ratio-sub" title="${esc(estTip)}">Est: ~${fmtRatio(r.rasioEst)}</div>
              </td>
              <td>
                <div class="jabatan-title">${esc(r.jabatan)}</div>
                <div class="lokasi-text">${esc(r.lokasi)}</div>
                <span class="prov-tag">📍 ${esc(r.provinsi)}</span>
              </td>
              <td class="num salary">${fmtRpShort(r.gajiMin)} – ${fmtRpShort(r.gajiMax)}</td>
              <td class="num"><span class="pend-badge ${pendCls}" title="Jumlah kualifikasi pendidikan yang diterima pada formasi ini">${r.pendCount} jurusan</span></td>
              <td><button class="btn" onclick="openModal('${esc(r.id)}')">Detail</button></td>
            </tr>
          `;
        }).join('');
      }

      document.getElementById('pageInfo').textContent = `Halaman ${state.page} dari ${maxPage}`;
      document.getElementById('btnPrev').disabled = state.page <= 1;
      document.getElementById('btnNext').disabled = state.page >= maxPage;
    }

    window.filterByInstansi = function(name) {
      state.instansiMode = 'include';
      state.instansi = new Set([name]);
      state.page = 1;
      renderInstansiMultiSelect();
      switchTab('table');
      applyFilters();
    };

    window.openModal = function(id) {
      const r = ALL_RECORDS.find(x => x.id === id);
      if (!r) return;
      document.getElementById('mJabatan').textContent = r.jabatan;
      document.getElementById('mInstansi').textContent = r.instansi;
      document.getElementById('mGrid').innerHTML = `
        <div class="detail-box"><div class="lbl">Kebutuhan</div><div class="val">${fmtNum(r.jumlah)} orang</div></div>
        <div class="detail-box"><div class="lbl">Penghasilan</div><div class="val">${fmtRp(r.gajiMin)} – ${fmtRp(r.gajiMax)}</div></div>
        <div class="detail-box"><div class="lbl">Rentang Usia</div><div class="val">${r.usiaMin ?? '-'} – ${r.usiaMax ?? '-'} tahun</div></div>
        <div class="detail-box"><div class="lbl">Provinsi</div><div class="val">${esc(r.provinsi)}</div></div>
        <div class="detail-box"><div class="lbl">Jurusan Diterima</div><div class="val">${r.pendCount} jurusan</div></div>
      `;
      document.getElementById('mSkbBox').innerHTML = `
        <div style="display:flex;align-items:center;gap:8px;margin-bottom:6px;flex-wrap:wrap;">
          <strong>Jenis Tes SKB:</strong>
          <span class="skb-pill ${r.skbType}">${esc(r.skbLabel)}</span>
        </div>
        <div style="color:#334155;">${esc(r.skbDetail)}</div>
        <hr style="border:none;border-top:1px solid var(--border);margin:10px 0;" />
        <div style="display:flex;flex-wrap:wrap;gap:14px;align-items:center;">
          <div><strong>Rasio Resmi Instansi (BKN):</strong> <span class="ratio-pill ${ratioCls(r.rasioResmi)}">${fmtRatio(r.rasioResmi)}</span></div>
          <div><strong>Perkiraan Rasio Formasi:</strong> <span class="ratio-pill ${ratioCls(r.rasioEst)}">~${fmtRatio(r.rasioEst)}</span></div>
        </div>
        <div style="font-size:0.78rem;color:#334155;margin-top:6px;">
          Pelamar instansi (${esc(RAW.meta.bknStatsDate)}): <strong>${r.instPelamar != null ? fmtNum(r.instPelamar) : '-'}</strong>
          ${r.instSubmit != null ? ` (Sudah submit: <strong>${fmtNum(r.instSubmit)}</strong>)` : ''}
          • Total kuota instansi: <strong>${fmtNum(r.instTotalKuota)}</strong>
        </div>
        <div style="font-size:0.74rem;color:var(--muted);margin-top:4px;">* BKN hanya merilis statistik pelamar tingkat instansi. Perkiraan rasio per formasi adalah estimasi (bukan angka resmi per jabatan).</div>
      `;
      document.getElementById('mLokasi').textContent = r.lokasi || '-';
      document.getElementById('mJobdesc').textContent = JD_POOL[r.jdIdx] || '-';
      document.getElementById('mPendTitle').textContent = `Kualifikasi Pendidikan (${r.pendCount})`;
      document.getElementById('mPendList').innerHTML = r.pendIds.map(pid => {
        const hl = state.majorId === pid;
        return `<span class="chip ${hl ? 'highlight' : ''}">${esc(PEND_POOL[pid])}</span>`;
      }).join('');
      const sUl = document.getElementById('mSyarat');
      sUl.innerHTML = r.syaratIds.length
        ? r.syaratIds.map(idx => {
            const [nama, mand] = SY_POOL[idx];
            return `<li>${esc(nama)} ${mand ? '<strong style="color:var(--primary-dark);">(Wajib)</strong>' : ''}</li>`;
          }).join('')
        : '<li>Tidak ada data persyaratan tambahan.</li>';
      document.getElementById('modalBackdrop').classList.add('open');
    };

    function closeModal() { document.getElementById('modalBackdrop').classList.remove('open'); }
    document.getElementById('mClose').addEventListener('click', closeModal);
    document.getElementById('modalBackdrop').addEventListener('click', e => { if (e.target === e.currentTarget) closeModal(); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') { closeModal(); closeAllMultiSelects(); } });

    function switchTab(name) {
      document.querySelectorAll('.tab').forEach(b => b.classList.toggle('active', b.dataset.tab === name));
      document.getElementById('viewTable').classList.toggle('hidden', name !== 'table');
      document.getElementById('viewInstansi').classList.toggle('hidden', name !== 'instansi');
    }
    document.querySelectorAll('.tab').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));

    let searchTimer = null;
    document.getElementById('q').addEventListener('input', e => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { state.q = e.target.value; state.page = 1; applyFilters(); }, 120);
    });
    document.getElementById('fSort').addEventListener('change', e => { state.sort = e.target.value; state.page = 1; applyFilters(); });
    document.getElementById('fMaxPend').addEventListener('change', e => { state.maxPend = Number(e.target.value); state.page = 1; applyFilters(); });
    document.getElementById('pageSize').addEventListener('change', e => { state.pageSize = Number(e.target.value); state.page = 1; applyFilters(); });
    document.getElementById('btnPrev').addEventListener('click', () => { if (state.page > 1) { state.page--; renderTable(currentFiltered); window.scrollTo({top: 0, behavior: 'smooth'}); } });
    document.getElementById('btnNext').addEventListener('click', () => { state.page++; renderTable(currentFiltered); window.scrollTo({top: 0, behavior: 'smooth'}); });

    document.getElementById('btnReset').addEventListener('click', () => {
      state = {
        ...state,
        q: '',
        instansi: new Set(),
        instansiMode: 'include',
        skb: new Set(),
        prov: new Set(),
        sort: 'jumlah_desc',
        maxPend: 9999,
        page: 1
      };
      document.getElementById('q').value = '';
      document.getElementById('msInstansiSearch').value = '';
      document.getElementById('msProvSearch').value = '';
      document.getElementById('fSort').value = 'jumlah_desc';
      document.getElementById('fMaxPend').value = '9999';
      renderInstansiMultiSelect();
      renderSkbMultiSelect();
      renderProvMultiSelect();
      applyFilters();
    });

    document.querySelectorAll('thead th[data-sort]').forEach(th => {
      th.addEventListener('click', () => {
        const k = th.dataset.sort;
        if (k === 'jumlah') state.sort = state.sort === 'jumlah_desc' ? 'jumlah_asc' : 'jumlah_desc';
        else if (k === 'rasio_resmi') state.sort = state.sort === 'rasio_resmi_asc' ? 'rasio_est_asc' : 'rasio_resmi_asc';
        else if (k === 'gaji_max') state.sort = 'gaji_max_desc';
        else if (k === 'pend') state.sort = 'pend_asc';
        else if (k === 'instansi') state.sort = 'instansi_asc';
        else if (k === 'jabatan') state.sort = 'jabatan_asc';
        document.getElementById('fSort').value = state.sort;
        state.page = 1;
        applyFilters();
      });
    });

    document.getElementById('btnCsv').addEventListener('click', () => {
      const cols = ['Rank', 'Kebutuhan', 'Instansi', 'Jenis SKB', 'Keterangan SKB', 'Pelamar Instansi (BKN)', 'Total Kuota Instansi', 'Rasio Resmi Instansi', 'Perkiraan Rasio', 'Nama Jabatan', 'Provinsi', 'Lokasi Formasi', 'Penghasilan Min', 'Penghasilan Max', 'Usia Min', 'Usia Max', 'Jumlah Jurusan', 'Pendidikan'];
      const csvEsc = v => '"' + String(v ?? '').replace(/"/g, '""') + '"';
      const rows = [cols.map(csvEsc).join(',')];
      currentFiltered.forEach((r, idx) => {
        rows.push([
          idx + 1, r.jumlah, r.instansi, r.skbLabel, r.skbDetail,
          r.instPelamar ?? '', r.instTotalKuota ?? '', r.rasioResmi ?? '', r.rasioEst ?? '',
          r.jabatan, r.provinsi, r.lokasi,
          r.gajiMin, r.gajiMax, r.usiaMin ?? '', r.usiaMax ?? '',
          r.pendCount, r.pendIds.map(pid => PEND_POOL[pid]).join(' | ')
        ].map(csvEsc).join(','));
      });
      const blob = new Blob(['\\uFEFF' + rows.join('\\r\\n')], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'cpns-2026-umum-formasi.csv';
      a.click();
      URL.revokeObjectURL(url);
    });

    rebuildForMajors();
  </script>
</body>
</html>
"""


if __name__ == "__main__":
    main()
