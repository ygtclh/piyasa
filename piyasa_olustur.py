#!/usr/bin/env python3
"""
Piyasa Pusulası (otomatik): son FOMC kararını ve dot plot'u Fed'in sitesinden çekip sayfa üretir.
Kullanım: python3 piyasa_olustur.py   ->  site/index.html üretir (GitHub Actions bunu çalıştırır).
Tek dosya, ek kurulum gerekmez (sadece Python).
"""
import sys, os, re, json, html, math, difflib, datetime, urllib.request, urllib.error
from html.parser import HTMLParser

URL = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary{d}a.htm'
MEETINGS = ['20250129', '20250319', '20250507', '20250618', '20250730', '20250917', '20251029', '20251210', '20260128', '20260318', '20260429', '20260617', '20260729', '20260916', '20261028', '20261209', '20270127', '20270317', '20270428', '20270609', '20270728', '20270915', '20271117', '20280126']
AYLAR = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık']
TR_TITLE = {'raise': 'Artırım', 'maintain': 'Sabit', 'lower': 'İndirim'}
NO_SPACE_BEFORE = {'.', ';', ',', '?', ':', ')', '!', '%', '”', '’'}
TOKEN = re.compile("\\n\\s*\\n|\\d+(?:-\\d+)?/\\d+|\\w+(?:[-'’.,]\\w+)*|[^\\w\\s]")
_cache = {}


class ParagraphGrabber(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_p, self.buf, self.paras = False, [], []
    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.in_p, self.buf = True, []
    def handle_endtag(self, tag):
        if tag == "p" and self.in_p:
            self.in_p = False
            self.paras.append(" ".join("".join(self.buf).split()))
    def handle_data(self, data):
        if self.in_p:
            self.buf.append(data)


def fetch_statement(date):
    """Verilen tarihteki FOMC statement metnini döndürür.
    Sayfa henüz yayınlanmadıysa FileNotFoundError fırlatır."""
    if date in _cache:
        return _cache[date]
    req = urllib.request.Request(URL.format(d=date), headers={"User-Agent": "Mozilla/5.0"})
    try:
        page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(date)
        raise
    g = ParagraphGrabber()
    g.feed(page)
    paras = g.paras
    # statement "For media inquiries" satırından önce biter (oy paragrafı varsa
    # onu da kapsar; oybirliği kararlarında oy paragrafı hiç olmayabilir)
    cut = next((i for i, p in enumerate(paras) if "media inquiries" in p.lower()), len(paras))
    paras = paras[:cut]
    boiler = ("Official websites", "Secure", "An official website",
              "The Federal Reserve, the central bank", "Review of Monetary Policy",
              "Implementation Note")
    keep = [p for p in paras if len(p) >= 60 and not p.startswith(boiler)]
    text = "\n\n".join(keep)
    if len(text) < 300:
        raise ValueError(f"{date}: sayfadan makul uzunlukta metin çıkarılamadı "
                         f"({len(text)} karakter). Fed sayfa düzenini değiştirmiş olabilir.")
    _cache[date] = text
    return text


def pick_latest_two(today=None):
    """Takvimdeki geçmiş toplantılardan, statement'ı YAYINLANMIŞ en yeni ikisini
    seçer. Statement henüz çıkmadıysa (örn. toplantı günü 14:00 ET öncesi)
    o toplantıyı atlar. Döner: (eski, yeni)."""
    today = (today or datetime.date.today()).strftime("%Y%m%d")
    past = [d for d in MEETINGS if d <= today]
    if not past:
        sys.exit("Takvimde geçmiş toplantı yok, MEETINGS listesini güncelle.")
    if today > MEETINGS[-1]:
        print("UYARI: MEETINGS listesi eskimiş, yeni yılın tarihlerini ekle.")
    got = []
    for d in reversed(past):
        try:
            fetch_statement(d)
            got.append(d)
        except FileNotFoundError:
            print(f"Not: {d} statement'ı henüz yayınlanmamış, bir önceki toplantıya bakılıyor.")
        if len(got) == 2:
            break
    if len(got) < 2:
        sys.exit("İki statement bulunamadı. Elle dene: py fomc_diff.py ESKI_TARIH YENI_TARIH")
    return got[1], got[0]


def tokens(text):
    return ["¶" if t.strip() == "" else t for t in TOKEN.findall(text)]


def join(toks):
    out = ""
    for t in toks:
        if not out or t in NO_SPACE_BEFORE or out.endswith("("):
            out += t
        else:
            out += " " + t
    return out


def join_with_breaks(toks, tag):
    """Paragraf sınırlarını koruyarak birleştir. Dönen: HTML parçası."""
    chunks, cur = [], []
    for t in toks:
        if t == "¶":
            chunks.append(cur); cur = []
        else:
            cur.append(t)
    chunks.append(cur)
    htmls = []
    for c in chunks:
        txt = html.escape(join(c))
        htmls.append(f"<{tag}>{txt}</{tag}>" if (tag and txt) else txt)
    return "</p><p>".join(htmls)


def assemble(parts):
    out = ""
    for txt in parts:
        if not txt:
            continue
        plain = re.sub(r"<[^>]+>", "", txt)
        if out and not out.endswith("<p>") and not txt.startswith("</p>") \
                and plain[:1] not in NO_SPACE_BEFORE:
            out += " "
        out += txt
    return out


def build_diff(old, new):
    a, b = tokens(old), tokens(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    parts, added, removed = [], [], []

    def piece(txt, tag=None):
        txt = html.escape(txt)
        return (f"<{tag}>{txt}</{tag}>" if tag else txt)

    for op, a1, a2, b1, b2 in sm.get_opcodes():
        o = [t for t in a[a1:a2] if t != "¶"]
        n = b[b1:b2]
        if op == "equal":
            parts.append(join_with_breaks(n, None))
            continue
        if o:
            txt = join(o)
            parts.append(piece(txt, "del"))
            removed.append(txt)
        if n:
            txt = join([t for t in n if t != "¶"])
            if txt:
                added.append(txt)
            parts.append(join_with_breaks(n, "ins"))
    return assemble(parts), added, removed, sm.ratio()


def dissent_dir(verb, decision):
    if verb == "raise":
        return "hawkish"
    if verb in ("lower", "reduce", "cut"):
        return "dovish"
    if verb in ("maintain", "keep", "hold", "no change"):          # karara göre yön
        return {"raise": "dovish", "lower": "hawkish"}.get(decision, "?")
    return "?"


def parse_dissent(text, decision):
    """Karşı oy yoksa None. Varsa {"items":[{names, dir}], "raw": metin}."""
    raw, items = [], []
    for para in text.split("\n\n"):
        i = para.find("Voting against")
        if i < 0:
            continue
        body = para[i:]
        raw.append(body)
        body = re.sub(r"^Voting against[^:]*?\b(?:were|was)\b[:\s]*", "", body)
        for clause in re.split(r";\s*", body):
            m = re.match(r"(.*?),?\s+who\s+(?:would have\s+)?preferred\s+(?:to\s+)?"
                         r"(raise|lower|reduce|cut|maintain|keep|hold|no\s+change)\b", clause, re.S)
            if not m:
                continue
            names = [re.sub(r"^and\s+", "", n.strip())
                     for n in re.split(r",\s*|\s+and\s+", m.group(1)) if n.strip()]
            items.append({"names": names, "dir": dissent_dir(" ".join(m.group(2).lower().split()), decision)})
    if not raw:
        return None
    return {"items": items, "raw": " ".join(raw)}


def extract_facts(text):
    m = re.search(r"(\d+)\s*[–—-]\s*(\d+)\s+vote", text)
    vote = (int(m.group(1)), int(m.group(2))) if m else None
    m = re.search(r"decided to (raise|maintain|lower|reduce)", text, re.I)
    decision = None
    if m:
        decision = m.group(1).lower()
        decision = "lower" if decision == "reduce" else decision
    m = re.search(r"target range for the federal funds rate "
                  r"(?:by [^.]*?\bto|at|to)\s+([^,.;]*?percent)", text)
    rng = m.group(1).strip() if m else None
    return {"vote": vote, "decision": decision, "range": rng,
            "dissent": parse_dissent(text, decision)}


def fmt_date(d):
    """20261028 -> 28 Ekim 2026 (dosya adı gelirse olduğu gibi bırakır)."""
    if len(d) == 8 and d.isdigit():
        return f"{int(d[6:])} {AYLAR[int(d[4:6]) - 1]} {d[:4]}"
    return d


def sentences(text):
    out = []
    for para in text.split("\n\n"):
        for s in re.split(r"(?<=[.!?])\s+", para):
            s = " ".join(s.split())
            if len(s) >= 20:
                out.append(s)
    return out


SABLON = r'''<!doctype html>
<html lang="tr">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Piyasa Pusulası: son Fed kararı ve dot plot</title>
<meta name="description" content="Fed'in son faiz kararı, oy dağılımı, metindeki değişiklikler ve dot plot (faiz beklentileri) otomatik güncellenir. Bilgilendirme amaçlıdır, yatırım tavsiyesi içermez.">
<meta property="og:title" content="Piyasa Pusulası">
<meta property="og:description" content="Fed'in son kararı ve dot plot, Fed'in sitesinden otomatik gelir.">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%A7%AD%3C/text%3E%3C/svg%3E">
<style>
:root{color-scheme:dark;--bg:#121212;--panel:rgba(28,28,28,.80);--line:#333;--fg:#f2f2f2;--mut:#a0a0a0;
 --pos:#22ab94;--neg:#f7525f;--neu:#9aa7b4;--amb:#f5a524;--sans:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.55 var(--sans);padding:20px 16px 90px}
#bg{position:fixed;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none}
.page{max-width:1120px;margin:0 auto}
h1{margin:0;font-size:1.9rem;letter-spacing:-.02em}
.lead{margin:.3rem 0 .8rem;color:var(--mut);font-size:1.05rem}
.warn{background:rgba(245,165,36,.10);border:1px solid rgba(245,165,36,.45);color:#f6d9a4;border-radius:12px;padding:.6rem .9rem;font-size:.9rem;margin:0 0 1rem}
.presets{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin-bottom:1.1rem}
.presets span{color:var(--mut);font-size:.88rem}
button{font:inherit;color:inherit;cursor:pointer}
.chip{background:var(--panel);border:1px solid var(--line);border-radius:99px;padding:.35rem .9rem;font-size:.88rem}
.chip:hover{border-color:var(--mut)}
.chip:focus-visible,.opt:focus-visible,.share:focus-visible{outline:2px solid #62b8ea;outline-offset:2px}
.cols{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,.9fr);gap:16px;align-items:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:16px;padding:.9rem 1.1rem;-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}
.grp{margin:0 0 .3rem;font-size:.8rem;color:var(--mut);letter-spacing:.02em}
.q{padding:.7rem 0;border-top:1px solid var(--line)}
.q:first-of-type{border-top:0}
.qh{display:flex;justify-content:space-between;gap:.6rem;align-items:baseline}
.qn{font-weight:600}
.qi{background:none;border:1px solid var(--line);border-radius:50%;width:1.5rem;height:1.5rem;line-height:1;color:var(--mut);font-size:.8rem;flex:none}
.hint{display:none;margin:.35rem 0 .1rem;font-size:.86rem;color:var(--mut)}
.hint.open{display:block}
.hint a{color:#62b8ea}
.opts{display:grid;grid-template-columns:repeat(3,1fr);gap:.4rem;margin-top:.5rem}
.opt{background:rgba(255,255,255,.04);border:1px solid var(--line);border-radius:10px;padding:.5rem .3rem;font-size:.88rem;text-align:center;line-height:1.25;transition:background .15s,border-color .15s}
.opt:hover{border-color:var(--mut)}
.opt[aria-checked=true]{background:rgba(98,184,234,.18);border-color:#62b8ea;font-weight:600}
.res{position:sticky;top:14px;display:flex;flex-direction:column;gap:14px}
.card h2{margin:0;font-size:1.25rem}
.ch{display:flex;justify-content:space-between;align-items:center;gap:.6rem}
.vd{padding:.2rem .8rem;border-radius:99px;font-weight:700;font-size:.95rem;border:1.5px solid var(--neu);color:var(--neu);transition:color .3s,border-color .3s}
.vd.pos{color:var(--pos);border-color:var(--pos)}.vd.neg{color:var(--neg);border-color:var(--neg)}
.meter{position:relative;height:10px;border-radius:6px;margin:.9rem 0 .5rem;background:linear-gradient(90deg,var(--neg),#555 50%,var(--pos));opacity:.85}
.meter i{position:absolute;top:-5px;width:4px;height:20px;border-radius:2px;background:#fff;left:50%;transform:translateX(-50%);transition:left .6s cubic-bezier(.2,.7,.2,1)}
.mlab{display:flex;justify-content:space-between;font-size:.72rem;color:var(--mut)}
.ozet{margin:.7rem 0 .4rem}
.meta{display:flex;flex-wrap:wrap;gap:.4rem;margin:.4rem 0}
.meta span{font-size:.78rem;color:var(--mut);border:1px solid var(--line);border-radius:99px;padding:.1rem .6rem}
.why{list-style:none;margin:.5rem 0 0;padding:0}
.why li{display:grid;grid-template-columns:1.4rem 1fr;gap:.4rem;padding:.4rem 0;border-top:1px solid var(--line);font-size:.88rem}
.why b{font-size:.9rem}.why small{display:block;color:var(--mut);font-size:.82rem}
.up{color:var(--pos)}.dn{color:var(--neg)}.zz{color:var(--neu)}
.tools{display:flex;gap:.5rem;flex-wrap:wrap}
.share{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:.5rem 1rem;font-size:.9rem}
.share:hover{border-color:var(--mut)}
details{margin-top:1rem}summary{cursor:pointer;color:var(--mut)}
table{border-collapse:collapse;width:100%;font-size:.82rem;margin-top:.6rem}
td,th{border-bottom:1px solid var(--line);padding:.3rem .4rem;text-align:left;vertical-align:top}
footer{margin-top:1.2rem;color:var(--mut);font-size:.82rem}
.bar{display:none;position:fixed;left:0;right:0;bottom:0;background:rgba(18,18,18,.94);border-top:1px solid var(--line);padding:.55rem .8rem;gap:.6rem;z-index:5;-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}
.bar button{flex:1;background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:.45rem .5rem;font-size:.9rem;display:flex;justify-content:space-between;align-items:center;gap:.4rem}
.bar b.pos{color:var(--pos)}.bar b.neg{color:var(--neg)}.bar b.neu,.bar b.yok{color:var(--neu)}
@media(max-width:900px){.cols{grid-template-columns:1fr}.res{position:static}.bar{display:flex}h1{font-size:1.55rem}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}

.fed,.dp{margin:0 0 1rem}
.fh{display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap}
.fh h2{margin:0;font-size:1.15rem}.fh small{color:var(--mut);font-weight:400;font-size:.8rem;margin-left:.4rem}
.sig{padding:.2rem .8rem;border-radius:99px;font-weight:700;font-size:.9rem;border:1.5px solid var(--neu);color:var(--neu)}
.sig.pos{color:var(--pos);border-color:var(--pos)}.sig.neg{color:var(--neg);border-color:var(--neg)}
.fgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:.6rem;margin:.8rem 0}
.fgrid>div{background:rgba(255,255,255,.04);border:1px solid var(--line);border-radius:12px;padding:.55rem .8rem}
.fgrid .k{font-size:.75rem;color:var(--mut)}.fgrid .v{font-size:1.25rem;font-weight:600}
.fgrid .v small{font-size:.72rem;color:var(--mut);font-weight:400}.fgrid .s{font-size:.78rem;color:var(--mut)}
.read{margin:.4rem 0;font-size:.92rem}
.fed h3,.dp h3{margin:.9rem 0 .3rem;font-size:.9rem;color:var(--mut);font-weight:600}
.chg,.news{list-style:none;margin:0;padding:0}
.chg li{padding:.4rem 0;border-top:1px solid var(--line);font-size:.9rem}
.fed ins{background:#1f5a33;color:#e4ffed;text-decoration:none;border-radius:3px;padding:0 3px}
.fed del{background:#6a2a2a;color:#ffdede;border-radius:3px;padding:0 3px}
.sigs{margin:.2rem 0 0;padding-left:1.1rem;font-size:.84rem;color:var(--mut)}
.news{font-size:.88rem}.news li{padding:.3rem 0;border-top:1px solid var(--line);display:flex;gap:.6rem}
.news time{color:var(--mut);white-space:nowrap}.news a{color:#62b8ea;text-decoration:none}
.act{display:flex;gap:.6rem;flex-wrap:wrap;align-items:center;margin:.8rem 0 0}.act a{color:#62b8ea}
.full{font-size:.88rem;line-height:1.6}.full p{margin:.4rem 0}
.stamp{margin:.8rem 0 0;font-size:.78rem;color:var(--mut)}
.dpg{display:grid;grid-template-columns:minmax(0,1.55fr) minmax(0,1fr);gap:1rem;align-items:start;margin-top:.6rem}
.dpg svg{width:100%;height:auto;display:block}
.dpt{width:100%;border-collapse:collapse;font-size:.86rem}
.dpt th,.dpt td{border-bottom:1px solid var(--line);padding:.32rem .35rem;text-align:right;font-weight:400}
.dpt th{color:var(--mut);font-size:.76rem}.dpt th:first-child,.dpt td:first-child{text-align:left;font-weight:600}
.hk{color:var(--neg)}.dv{color:var(--pos)}.nt{color:var(--mut)}
.dpr{margin:.6rem 0 0;padding-left:1.1rem;font-size:.86rem}.dpr li{margin:.2rem 0}
.dpn{font-size:.78rem;color:var(--mut);margin:.5rem 0 0}
.top{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;flex-wrap:wrap}
.top .lead{margin:.3rem 0 .8rem}
.main{display:grid;gap:14px;grid-template-columns:1fr}
.fine{margin-top:.9rem;font-size:.78rem;color:var(--mut)}.fine b{color:#f6d9a4}
@media(min-width:1200px) and (min-height:640px){
 html,body{height:100%;overflow:hidden}
 body{padding:12px 18px}
 .page{max-width:1560px;height:100%;display:grid;grid-template-rows:auto minmax(0,1fr) auto;gap:10px}
 h1{font-size:1.45rem}.top{align-items:center}.top .lead{margin:0;font-size:.95rem}
 .main{grid-template-columns:minmax(0,1.1fr) minmax(0,1.9fr);min-height:0;gap:12px}
 .main>.panel{margin:0;min-height:0;overflow:auto;padding:.7rem 1rem;scrollbar-width:thin}
 .fgrid{margin:.45rem 0}.fgrid .v{font-size:1.05rem}.fgrid>div{padding:.4rem .6rem}
 .fed .read{font-size:.86rem;margin:.3rem 0}.fed h3,.dp h3{margin:.55rem 0 .2rem}.fed details{margin-top:.45rem}
 .fed .chg li{padding:.3rem 0;font-size:.86rem}.fed .act{margin:.5rem 0 0}.fed .stamp{margin:.5rem 0 0}
 .dpt th,.dpt td{padding:.25rem .3rem}.dpr{font-size:.82rem;margin:.4rem 0 0}.dpr li{margin:.12rem 0}
 .dpg svg{max-height:calc(100vh - 235px)}
 .fine{margin:0;font-size:.74rem}
}
@media(min-width:1200px) and (min-height:640px) and (max-height:800px){
 .fed .read,.dpi{display:none}
 .fed .chg li:nth-child(n+3){display:none}
 .dpt th,.dpt td{padding:.16rem .3rem;font-size:.8rem}.dpr li{margin:.05rem 0}
 .fed .fgrid .s{font-size:.72rem}
}
@media(min-width:1200px) and (min-height:640px) and (max-height:700px){
 .fed .stamp,.dps{display:none}
 .dpg svg{max-height:calc(100vh - 195px)}
}
@media(max-width:900px){.fgrid{grid-template-columns:1fr}.dpg{grid-template-columns:1fr}.dpg>div:first-child{overflow-x:auto}.dpg svg{min-width:600px}}

:root{--bg:#110f16;--panel:rgba(26,23,35,.92);--line:#2f2b3d}
.panel,.bar{-webkit-backdrop-filter:none;backdrop-filter:none}
.ecn{margin-top:.6rem}.ecn h3{margin:.4rem 0 .25rem}.ecn h3 small{font-weight:400;color:var(--mut);font-size:.74rem;margin-left:.4rem}
.ect small{font-size:.72rem;margin-left:.15rem}
.ect{font-size:.8rem}.ect th,.ect td{padding:.22rem .25rem}
.ect td,.ect th{white-space:nowrap}
.main>*,.dpg>*{min-width:0}
.ecn{overflow-x:auto;overflow-y:hidden}
@media(max-width:1199px){.main{grid-template-columns:minmax(0,1fr)}}
@media(min-width:1200px){.main>.panel{scrollbar-color:transparent transparent}.main>.panel:hover{scrollbar-color:#4a4560 transparent}}
@media(max-width:900px){
 .ect{font-size:.74rem}.ect th:nth-child(5),.ect td:nth-child(5){display:none}
 .ect td:first-child,.ect th:first-child{white-space:normal}
 .ecn h3 small{display:block;margin:.15rem 0 0}
 .dpg svg{min-width:520px}
 .dpg>div:first-child{overflow-y:hidden}
 }
@media(max-width:400px){.ect{font-size:.68rem}.ect th,.ect td{padding:.2rem .12rem}.ect td:first-child{max-width:6.2rem} .dpg>div:first-child::after{content:"← Grafiği yana kaydırabilirsin →";display:block;text-align:center;font-size:.72rem;color:var(--mut);margin-top:.2rem}
}
@media(min-width:1200px) and (max-width:1500px){.fh small{display:none}}
@media(min-width:1200px) and (min-height:640px) and (max-height:960px){.fed .read{display:none}}
@media(min-width:1200px) and (min-height:640px) and (max-height:900px){.fed details:nth-of-type(2),.fed .stamp{display:none}}
@media(min-width:1200px) and (min-height:640px) and (max-height:700px){.fgrid .s,.ecn h3 small,.dpr{display:none}.main>.panel{padding:.5rem .85rem}}
</style>
<canvas id="bg" aria-hidden="true"></canvas>
<div class="page">
 <header class="top">
  <p class="lead">Fed'in son kararı ve dot plot (faiz beklentileri) Fed'in sitesinden otomatik gelir.</p>
 </header>
 <div class="main">
  <!--FED_OZET-->
  <!--DOT_PLOT-->
 </div>
 <div class="fine"><b>Bilgilendirme:</b> Bu sayfa, Federal Reserve'in kamuya açık karar metni ve projeksiyonlarını otomatik olarak derler ve basit, kural tabanlı okumalarla özetler. İçerik yatırım tavsiyesi ya da piyasa tahmini değildir; kararlarınızı kendi değerlendirmenize göre vermenizi öneririz. Sayfa kişisel veri toplamaz. Sürüm 11.</div>
</div>
<!--YARDIMCI-->
<script>
(function(){
 var gen=document.getElementById("gen"); if(gen){var gd=new Date(gen.getAttribute("datetime")); if(!isNaN(gd)) gen.textContent=gd.toLocaleString("tr-TR",{day:"2-digit",month:"2-digit",year:"numeric",hour:"2-digit",minute:"2-digit"});}
 /* ARKA PLAN: yumuşak akan çizgiler (süs). Hafif tutuldu: düşük çözünürlük, az parçacık, ağır efekt yok. */
 var cv=document.getElementById("bg"), ctx=cv.getContext("2d"), S=.5, W=0, H=0, parts=[], last=0, acc=0, cnt=0,
     still=matchMedia("(prefers-reduced-motion: reduce)").matches;
 var CA=[244,114,182], CB=[167,139,250], NB=12, COL=[];            /* pembe -> mor */
 function mix(t){return Math.round(CA[0]+(CB[0]-CA[0])*t)+","+Math.round(CA[1]+(CB[1]-CA[1])*t)+","+Math.round(CA[2]+(CB[2]-CA[2])*t);}
 for(var ci=0;ci<NB;ci++) COL.push("rgba("+mix(ci/(NB-1))+",.55)");
 function sp(){return {x:Math.random()*W,y:Math.random()*H,age:0,life:120+Math.random()*220};}
 function rs(){W=Math.ceil(innerWidth*S);H=Math.ceil(innerHeight*S);cv.width=W;cv.height=H;parts=[];var n=Math.min(240,Math.round(W*H/2600));for(var i=0;i<n;i++) parts.push(sp());}
 function draw(now,dt){ctx.globalCompositeOperation="destination-out";ctx.fillStyle="rgba(0,0,0,.04)";ctx.fillRect(0,0,W,H);ctx.globalCompositeOperation="source-over";
  var t=now*.00018,sp_=80*S*dt,P=[],k,i,p,a,nx,ny; for(k=0;k<NB;k++) P.push(new Path2D());
  for(i=0;i<parts.length;i++){p=parts[i];a=(Math.sin(p.x*.011+t*2)+Math.cos(p.y*.0135-t*1.6)+Math.sin((p.x+p.y)*.0072+t)*.8)*1.6;
   nx=p.x+Math.cos(a)*sp_;ny=p.y+Math.sin(a)*sp_;k=Math.floor((.5+.5*Math.sin(a*1.2+t*3))*(NB-.01));P[k].moveTo(p.x,p.y);P[k].lineTo(nx,ny);
   p.x=nx;p.y=ny;p.age++;if(p.age>p.life||nx<0||nx>W||ny<0||ny>H) parts[i]=sp();}
  ctx.lineWidth=1.1;for(k=0;k<NB;k++){ctx.strokeStyle=COL[k];ctx.stroke(P[k]);}}
 function loop(now){requestAnimationFrame(loop);if(now-last<33) return;var dt=Math.min(now-last,100)/1000;last=now;
  var t0=performance.now();draw(now,dt);acc+=performance.now()-t0;cnt++;
  if(cnt>=40){if(acc/cnt>5&&parts.length>70) parts.length=Math.max(70,Math.floor(parts.length*.6));acc=0;cnt=0;}}   /* yavaş bilgisayarda kendini hafifletir */
 rs(); addEventListener("resize",function(){rs();if(still) warm();});
 function warm(){ctx.clearRect(0,0,W,H);for(var i=0;i<150;i++) draw(i*33,.033);}
 if(still) warm(); else requestAnimationFrame(loop);
})();
</script>
</html>
'''

FOMC_SITE = ""      # ayrıntılı karşılaştırma sayfanın adresi (boş bırakırsan bağlantı çıkmaz)
RSS_URL = "https://www.federalreserve.gov/feeds/press_monetary.xml"
SEP_URL = "https://www.federalreserve.gov/monetarypolicy/fomcprojtabl{d}.htm"
KISA = {"raise": "artırım", "maintain": "sabit", "lower": "indirim"}          # küçük harfli karşılıklar
AY_TR = {"January": "Ocak", "March": "Mart", "April": "Nisan", "June": "Haziran", "July": "Temmuz",
         "September": "Eylül", "October": "Ekim", "December": "Aralık"}
E = html.escape


def norm(x):
    return " ".join(x.lower().split())


def inline_diff(a, b):
    """İki cümle arasındaki kelime farkı (silinen kırmızı, eklenen yeşil)."""
    aw, bw = a.split(), b.split()
    out = []
    for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(E(" ".join(bw[b1:b2])))
        else:
            if a2 > a1:
                out.append("<del>" + E(" ".join(aw[a1:a2])) + "</del>")
            if b2 > b1:
                out.append("<ins>" + E(" ".join(bw[b1:b2])) + "</ins>")
    return " ".join(out)


def degisen_cumleler(old, new, limit=6):
    so, sn = sentences(old), sentences(new)
    no, nn = {norm(x) for x in so}, {norm(x) for x in sn}
    rem = [x for x in so if norm(x) not in nn]
    add = [x for x in sn if norm(x) not in no]
    items, used = [], set()
    for a in add:                                   # benzer eski cümleyle eşleştir
        best, br = None, 0.0
        for i, r in enumerate(rem):
            if i in used:
                continue
            q = difflib.SequenceMatcher(None, r.lower(), a.lower()).ratio()
            if q > br:
                best, br = i, q
        if best is not None and br >= 0.5:
            used.add(best)
            items.append(inline_diff(rem[best], a))
        else:
            items.append("<ins>" + E(a) + "</ins>")
    for i, r in enumerate(rem):
        if i not in used:
            items.append("<del>" + E(r) + "</del>")
    return items[:limit], len(items)


def fed_sinyal(fn):
    """Kaba, kural tabanlı okuma: karar ve karşı oy yönü. (puan, etiket, sınıf, bileşenler)"""
    comps, score = [], 0
    dec = fn["decision"]
    if dec == "raise":
        score += 2; comps.append(("Faiz artırıldı", 2))
    elif dec == "lower":
        score -= 2; comps.append(("Faiz indirildi", -2))
    elif dec == "maintain":
        comps.append(("Faiz sabit tutuldu", 0))
    d = fn["dissent"]
    if d and d["items"]:
        for it in d["items"]:
            n = len(it["names"])
            if it["dir"] == "hawkish":
                score += n; comps.append((f"{n} üye daha sıkı politika istedi (karşı oy)", n))
            elif it["dir"] == "dovish":
                score -= n; comps.append((f"{n} üye daha gevşek politika istedi (karşı oy)", -n))
            else:
                comps.append((f"{n} üye karşı oy kullandı, yönü okunamadı", 0))
    elif d:
        comps.append(("Karşı oy var, yönü okunamadı", 0))
    if score >= 2:
        return score, "Şahin eğilimli", "neg", comps
    if score <= -2:
        return score, "Güvercin eğilimli", "pos", comps
    return score, "Karışık / nötr", "neu", comps


def rss_duyurular(n=5):
    import email.utils, xml.etree.ElementTree as ET
    try:
        req = urllib.request.Request(RSS_URL, headers={"User-Agent": "Mozilla/5.0"})
        root = ET.fromstring(urllib.request.urlopen(req, timeout=30).read())
    except Exception as e:
        print("Uyarı: Fed duyuru listesi alınamadı:", e)
        return []
    out = []
    for it in root.iter("item"):
        title, link, pub = it.findtext("title"), (it.findtext("link") or "").strip(), it.findtext("pubDate")
        if not title or not link.startswith("https://www.federalreserve.gov/"):
            continue                                     # sadece Fed'in kendi bağlantıları
        try:
            dt = email.utils.parsedate_to_datetime(pub)
            ds = f"{dt.day} {AYLAR[dt.month - 1][:3]} {dt.year}"
        except Exception:
            ds = ""
        out.append((ds, title.strip(), link))
        if len(out) >= n:
            break
    return out


# ---------------------------------------------------------------------------------------------
# DOT PLOT: Fed'in "Summary of Economic Projections" erişilebilir sayfasından (fomcprojtablYYYYMMDD.htm)
# ---------------------------------------------------------------------------------------------
class TableGrabber(HTMLParser):
    """Sayfadaki tabloları, hemen öncesindeki başlıkla birlikte toplar."""
    def __init__(self):
        super().__init__()
        self.tables, self.cur, self.row, self.cell = [], None, None, None
        self.heading, self.in_h, self.hbuf = "", False, []

    def handle_starttag(self, tag, attrs):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.in_h, self.hbuf = True, []
        elif tag == "table":
            self.cur = {"heading": self.heading, "rows": []}
        elif tag == "tr" and self.cur is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag == "br" and self.cell is not None:
            self.cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.in_h = False
            self.heading = " ".join("".join(self.hbuf).split())
        elif tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        elif tag == "tr" and self.row is not None and self.cur is not None:
            self.cur["rows"].append(self.row)
            self.row = None
        elif tag == "table" and self.cur is not None:
            self.tables.append(self.cur)
            self.cur = None

    def handle_data(self, data):
        if self.in_h:
            self.hbuf.append(data)
        if self.cell is not None:
            self.cell.append(data)


def num(x):
    try:
        return float(x.strip().replace("–", "-"))
    except Exception:
        return None


ECON = [("Change in real GDP", "Büyüme (reel GSYH)", 1), ("Unemployment rate", "İşsizlik oranı", -1),
        ("PCE inflation", "Enflasyon (PCE)", -1), ("Core PCE inflation", "Çekirdek enflasyon (core PCE)", -1)]


def sep_parse(page):
    g = TableGrabber()
    g.feed(page)
    t1 = next((t for t in g.tables if t["heading"].startswith("Table 1.")), None)
    f2 = next((t for t in g.tables if t["heading"].startswith("Figure 2.")), None)
    if not t1 or not f2:
        raise ValueError("SEP tabloları bulunamadı (Fed sayfa düzeni değişmiş olabilir)")
    rows = t1["rows"]

    def with_prev(i):
        pv, pl = None, ""
        if i + 1 < len(rows) and rows[i + 1] and rows[i + 1][0].endswith("projection"):
            pv = [num(c) for c in rows[i + 1][1:6]]
            pl = rows[i + 1][0].replace(" projection", "").strip()
        return pv, pl

    med, prev, prev_label = None, None, ""
    for i, r in enumerate(rows):
        if r and r[0].startswith("Federal funds rate"):
            med = [num(c) for c in r[1:6]]
            prev, prev_label = with_prev(i)
            break
    if med is None:
        raise ValueError("Tablo 1'de Federal funds rate satırı yok")
    econ = []
    for key, tr, good in ECON:                                   # büyüme, işsizlik, enflasyon (bulunamazsa atlanır)
        for i, r in enumerate(rows):
            if r and r[0].strip().lower().startswith(key.lower()):
                econ.append((tr, [num(c) for c in r[1:6]], with_prev(i)[0], good))
                break
    hdr = f2["rows"][0]
    labels = [c for c in hdr[1:] if c]
    levels = []
    for r in f2["rows"][1:]:
        rate = num(r[0]) if r else None
        if rate is None:
            continue
        counts = [int(c) if c.strip().isdigit() else 0 for c in r[1:1 + len(labels)]]
        counts += [0] * (len(labels) - len(counts))
        levels.append((rate, counts))
    if not labels or not any(any(c) for _, c in levels):
        raise ValueError("Dot plot tablosu boş")
    return {"labels": labels, "levels": levels, "median": med, "prev": prev, "prev_label": prev_label, "econ": econ}


def fetch_sep(date):
    req = urllib.request.Request(SEP_URL.format(d=date), headers={"User-Agent": "Mozilla/5.0"})
    try:
        page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(date)
        raise
    return sep_parse(page)


def sep_for(new_d):
    """Son statement tarihinden geriye doğru ilk yayınlanmış SEP'i bulur (SEP olmayan toplantılar 404 verir)."""
    cands = [d for d in MEETINGS if d <= new_d][::-1][:5]
    for d in cands:
        try:
            return d, fetch_sep(d)
        except FileNotFoundError:
            continue
        except Exception as e:                            # sayfa var ama okunamadı: eski bir SEP'i yeni diye gösterme
            print("Uyarı: dot plot okunamadı:", d, e)
            return None
    return None


def dot_median(levels, k):
    vals = []
    for rate, c in levels:
        vals += [rate] * c[k]
    vals.sort()
    n = len(vals)
    if n == 0:
        return None, 0, None, None
    m = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2
    return m, n, vals[0], vals[-1]


def fr(x, d=1):
    return ("%.*f" % (d, x)).replace(".", ",")


def fr3(x):
    """1/8'lik ızgaradaki değerler 3 hane (4,125), aradaki ortalamalar 2 hane (3,19) gösterilir."""
    if abs(x * 8 - round(x * 8)) > 1e-6:
        return ("%.2f" % x).replace(".", ",")
    s = "%.3f" % x
    s = s[:-1] if s.endswith("0") else s
    return s.replace(".", ",")


def frac(t):
    if "-" in t and "/" in t:
        w, f = t.split("-")
        a, b = f.split("/")
        return int(w) + int(a) / int(b)
    if "/" in t:
        a, b = t.split("/")
        return int(a) / int(b)
    return float(t)


def range_mid(rng):
    """'4 to 4-1/4 percent' -> 4.125"""
    m = re.search(r"([0-9]+(?:-[0-9]+/[0-9]+|/[0-9]+)?) to ([0-9]+(?:-[0-9]+/[0-9]+|/[0-9]+)?)", rng or "")
    return (frac(m.group(1)) + frac(m.group(2))) / 2 if m else None


def range_fmt(rng):
    """'4 to 4-1/4 percent' -> '%4,00–4,25' (okunamazsa metni olduğu gibi döndürür)"""
    m = re.search(r"([0-9]+(?:-[0-9]+/[0-9]+|/[0-9]+)?) to ([0-9]+(?:-[0-9]+/[0-9]+|/[0-9]+)?)", rng or "")
    if not m:
        return rng or ""
    return "%" + fr(frac(m.group(1)), 2) + "–" + fr(frac(m.group(2)), 2)


def lab_tr(s):
    return "Uzun vade" if s == "Longer run" else s


def dot_svg(sep, cur_mid):
    labels, levels, prev = sep["labels"], sep["levels"], sep["prev"] or []
    nc = len(labels)
    used = [r for r, c in levels if any(c)]
    vals = used + ([cur_mid] if cur_mid else []) + [x for x in prev if x]
    lo, hi = min(vals) - 0.2, max(vals) + 0.2
    W, H, L, R, T, B = 600, 440, 44, 12, 36, 60
    pw, ph = W - L - R, H - T - B
    yy = lambda v: T + (hi - v) / (hi - lo) * ph
    colw = pw / nc
    cx = lambda k: L + colw * (k + .5)
    s = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Dot plot: Fed katılımcılarının yıl sonu faiz tahminleri">']
    g = math.ceil(lo / .25 - 1e-9) * .25
    while g <= hi + 1e-9:                                           # her çeyrek puanda yatay çizgi
        y = yy(g)
        s.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" stroke="#3a3548" stroke-width="1"/>'
                 f'<text x="{L - 7}" y="{y + 4:.1f}" text-anchor="end" font-size="11.5" fill="#9a93ad">{fr(g, 2)}</text>')
        g += .25
    if cur_mid:                                                      # şu anki politika faizi
        y = yy(cur_mid)
        s.append(f'<line x1="{L}" y1="{y:.1f}" x2="{W - R}" y2="{y:.1f}" stroke="#b9b2cc" stroke-width="1.4" stroke-dasharray="5 4"/>'
                 f'<text x="{W - R}" y="{y - 5:.1f}" text-anchor="end" font-size="11.5" fill="#b9b2cc">Şu anki faiz ({fr3(cur_mid)})</text>')
    for k in range(nc):
        for rate, c in levels:
            n = c[k]
            if not n:
                continue
            rows_ = 1 if n <= 6 else 2 if n <= 12 else 3
            cols_ = math.ceil(n / rows_)
            sp = min(12.0, (colw - 22) / cols_)
            rad = max(3.2, min(5.2, sp * .46))
            for i in range(n):
                xx = cx(k) + (i // rows_ - (cols_ - 1) / 2) * sp
                y2 = yy(rate) + (i % rows_ - (rows_ - 1) / 2) * (rad * 2 + .8)
                s.append(f'<circle cx="{xx:.1f}" cy="{y2:.1f}" r="{rad:.1f}" fill="#62b8ea" fill-opacity=".92"/>')
        m, n, lo_v, hi_v = dot_median(levels, k)
        if m is not None:
            s.append(f'<line x1="{cx(k) - colw * .44:.1f}" y1="{yy(m):.1f}" x2="{cx(k) + colw * .44:.1f}" y2="{yy(m):.1f}" stroke="#f5a524" stroke-width="3" stroke-linecap="round"/>')
        if k < len(prev) and prev[k]:
            s.append(f'<circle cx="{cx(k) - colw * .45:.1f}" cy="{yy(prev[k]):.1f}" r="4.6" fill="none" stroke="#c9c3d9" stroke-width="1.7"/>')
        s.append(f'<text x="{cx(k):.1f}" y="{H - B + 20}" text-anchor="middle" font-size="14" font-weight="600" fill="#ecebf2">{E(lab_tr(labels[k]))}</text>')
        if m is not None:
            s.append(f'<text x="{cx(k):.1f}" y="{H - B + 38}" text-anchor="middle" font-size="12" fill="#f5a524">medyan {fr3(m)}</text>')
        if n:
            s.append(f'<text x="{cx(k):.1f}" y="{H - B + 53}" text-anchor="middle" font-size="11" fill="#9a93ad">{n} katılımcı</text>')
    lx = L
    s.append(f'<circle cx="{lx + 5}" cy="14" r="5" fill="#62b8ea"/><text x="{lx + 15}" y="18.5" font-size="12" fill="#d9d5e6">Bir yetkilinin tahmini</text>')
    s.append(f'<line x1="{lx + 150}" y1="14" x2="{lx + 172}" y2="14" stroke="#f5a524" stroke-width="3" stroke-linecap="round"/><text x="{lx + 178}" y="18.5" font-size="12" fill="#d9d5e6">Medyan</text>')
    if prev:
        s.append(f'<circle cx="{lx + 246}" cy="14" r="4.6" fill="none" stroke="#c9c3d9" stroke-width="1.7"/><text x="{lx + 256}" y="18.5" font-size="12" fill="#d9d5e6">Önceki toplantının medyanı</text>')
    s.append("</svg>")
    return "".join(s)


def econ_html(sep, prev_ad):
    if not sep.get("econ"):
        return ""
    labs = sep["labels"]
    head = "".join(f"<th>{E(lab_tr(l))}</th>" for l in labs)
    rows = []
    for tr, mm, pv, good in sep["econ"]:
        cells = []
        for k in range(len(labs)):
            v = mm[k] if k < len(mm) else None
            if v is None:
                cells.append("<td>—</td>")
                continue
            p = pv[k] if pv and k < len(pv) else None
            if p is None:
                dh = ""
            else:
                d = round(v - p, 1)
                if d == 0:
                    dh = ' <small class="nt">=</small>'
                else:
                    cls = "dv" if (d > 0) == (good > 0) else "hk"        # iyi yönde yeşil, kötü yönde kırmızı
                    dh = f' <small class="{cls}">{"▲" if d > 0 else "▼"}{fr(abs(d))}</small>'
            cells.append(f"<td>{fr(v)}{dh}</td>")
        rows.append(f"<tr><td>{E(tr)}</td>{''.join(cells)}</tr>")
    ref = f" (önceki: {E(prev_ad)})" if prev_ad else ""
    return (f'<div class="ecn"><h3>Fed ekonomiyi nasıl görüyor? <small>medyan projeksiyon (%), oklar önceki projeksiyona göre değişim{ref}</small></h3>'
            f'<table class="dpt ect"><tr><th>Gösterge</th>{head}</tr>{"".join(rows)}</table></div>')


def dot_blogu(new_d, found, cur_mid):
    if not found:
        return ""
    sd, sep = found
    labels, levels = sep["labels"], sep["levels"]
    prev = sep["prev"] or []
    prev_ad = AY_TR.get(sep["prev_label"], sep["prev_label"])
    ayni = (sd == new_d)
    # tablo
    rows_html, bullets = [], []
    focus, focus_steps = None, None
    for k, lab in enumerate(labels):
        m, n, lo_v, hi_v = dot_median(levels, k)
        if m is None:
            continue
        mt = sep["median"][k] if k < len(sep["median"]) else None
        pt = prev[k] if k < len(prev) else None
        if mt is not None and pt is not None:
            d = round(mt - pt, 1)
            cls = "hk" if d > 0 else "dv" if d < 0 else "nt"
            dtxt = f'<span class="{cls}">{"▲ +" if d > 0 else "▼ " if d < 0 else ""}{fr(d) if d else "değişmedi"}</span>'
        else:
            dtxt = '<span class="nt">—</span>'
        rows_html.append(f"<tr><td>{E(lab_tr(lab))}</td><td>{fr(mt) if mt is not None else fr3(m)}</td>"
                         f"<td>{fr(pt) if pt is not None else '—'}</td><td>{dtxt}</td><td>{fr3(lo_v)}–{fr3(hi_v)}</td></tr>")
        if lab == "Longer run":
            bullets.append(f'<li class="nt">Uzun vade (Fed yetkililerinin nötr faiz tahmini): medyan {fr3(m)}.</li>')
        elif cur_mid is not None:
            steps = round((m - cur_mid) / .25)
            if steps > 0:
                bullets.append(f'<li class="hk">{E(lab)} sonu: medyan {fr3(m)}, şu anki faizin ({fr3(cur_mid)}) {steps} adım (+{steps * 25} bp) üstünde. Ek artırım gösteriyor.</li>')
            elif steps < 0:
                bullets.append(f'<li class="dv">{E(lab)} sonu: medyan {fr3(m)}, şu anki faizin ({fr3(cur_mid)}) {-steps} adım ({steps * 25} bp) altında. İndirim gösteriyor.</li>')
            else:
                bullets.append(f'<li class="nt">{E(lab)} sonu: medyan {fr3(m)}, şu anki faizle aynı. Faiz sabit kalıyor.</li>')
            if focus is None and lab.isdigit() and int(lab) == int(new_d[:4]) + 1:
                focus, focus_steps = lab, steps
    if focus is None and cur_mid is not None:                      # gelecek yıl yoksa ilk yıl
        for k, lab in enumerate(labels):
            if lab.isdigit():
                m = dot_median(levels, k)[0]
                if m is not None:
                    focus, focus_steps = lab, round((m - cur_mid) / .25)
                    break
    if focus is not None:
        cls = "neg" if focus_steps > 0 else "pos" if focus_steps < 0 else "neu"
        txt = f"{focus} medyanı: {'+' if focus_steps > 0 else ''}{focus_steps} adım" + (" (şahin)" if focus_steps > 0 else " (güvercin)" if focus_steps < 0 else " (nötr)")
        chip = f'<span class="sig {cls}">{E(txt)}</span>'
    else:
        chip = ""
    note = "" if ayni else f'<p class="dpn">Bu toplantıda yeni dot plot yok (SEP yılda 4 kez yayınlanır). Gösterilen son yayınlanan dot plot: {E(fmt_date(sd))}.</p>'
    return f"""<section class="panel dp" id="dp" aria-label="Dot plot">
   <div class="fh"><h2>Dot plot: Fed'in faiz beklentisi <small>{E(fmt_date(sd))}</small></h2>{chip}</div>
   <p class="dpn dpi" style="margin-top:.4rem">Her mavi nokta, bir Fed yetkilisinin ilgili yıl sonu için uygun gördüğü faiz seviyesidir (hedef aralığın orta noktası). Turuncu çizgi medyandır, yani ortadaki yetkilinin tahmini.</p>
   <div class="dpg">
    <div>{dot_svg(sep, cur_mid)}</div>
    <div>
     <table class="dpt"><tr><th>Yıl sonu</th><th>Medyan</th><th>Önceki{(' (' + E(prev_ad) + ')') if prev_ad else ''}</th><th>Fark</th><th>En düşük–en yüksek</th></tr>{''.join(rows_html)}</table>
     <ul class="dpr">{''.join(bullets)}</ul>
    </div>
   </div>
   {note}
   <p class="dpn dps">Kaynak: federalreserve.gov (Summary of Economic Projections). Kural tabanlı otomatik okuma, kesin yorum değildir. Fark sütunu Fed'in tablodaki yuvarlanmış (0,1) değerlerinden hesaplanır.</p>
  </section>"""


def fed_blogu(old_d, new_d, old, new, duyurular):
    fo, fn = extract_facts(old), extract_facts(new)
    score, label, cls, comps = fed_sinyal(fn)
    dn, do = KISA.get(fn["decision"]), KISA.get(fo["decision"])
    vn = f"{fn['vote'][0]}–{fn['vote'][1]}" if fn["vote"] else "okunamadı"
    vo = f"{fo['vote'][0]}–{fo['vote'][1]}" if fo["vote"] else ""
    d = fn["dissent"]
    if d and d["items"]:
        names = ", ".join(x for it in d["items"] for x in it["names"])
        yon = " ve ".join(sorted({"daha sıkı" if it["dir"] == "hawkish" else "daha gevşek" if it["dir"] == "dovish" else "yönü belirsiz" for it in d["items"]}))
        diss_v, diss_s = E(names), E(yon + " politika istedi")
    elif d:
        diss_v, diss_s = "Var", "yönü okunamadı"
    else:
        diss_v, diss_s = "Yok", "oybirliği"
    parts = []
    if dn:
        parts.append("Faiz kararı " + dn + (f" (önceki toplantıda {do})" if do else ""))
    if fn["vote"]:
        parts.append("oy dağılımı " + vn + (f" (önceki {vo})" if vo else ""))
    okuma = (", ".join(parts) + ". " if parts else "") + "Bu, kararın ve karşı oyların yönüne bakan kaba, kural tabanlı otomatik bir okumadır; kesin yorum değildir."
    chg, total = degisen_cumleler(old, new, limit=30)
    vis, rest = chg[:3], chg[3:]                              # ilk 3 değişiklik görünür, gerisi açılır bölümde
    chg_html = "".join("<li>" + c + "</li>" for c in vis) or "<li>Cümle düzeyinde belirgin bir değişiklik bulunamadı.</li>"
    if rest:
        chg_html += f'<li style="color:var(--mut)">Ve {len(rest)} değişiklik daha, aşağıdaki "Daha fazla ayrıntı" bölümünde.</li>'
    rest_html = ('<h3>Diğer değişiklikler</h3><ul class="chg">' + "".join("<li>" + c + "</li>" for c in rest) + "</ul>") if rest else ""
    full = "<p>" + build_diff(old, new)[0] + "</p>"
    comps_html = "".join(f"<li>{E(c)} ({'+' if v > 0 else ''}{v})</li>" for c, v in comps)
    news = "".join(f'<li><time>{E(ds)}</time><a href="{E(lk)}" target="_blank" rel="noopener">{E(ti)}</a></li>' for ds, ti, lk in duyurular)
    news_html = f'<details><summary>Son Fed duyuruları ({len(duyurular)})</summary><ul class="news">{news}</ul></details>' if news else ""
    fomc_link = f'<div class="act"><a href="{E(FOMC_SITE)}">Ayrıntılı karşılaştırma sayfası</a></div>' if FOMC_SITE else ""
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc)
    return f"""<section class="panel fed" id="fed" aria-label="Son Fed kararı">
   <div class="fh"><h2>Son Fed kararı <small>otomatik güncellenir, {E(fmt_date(new_d))}</small></h2><span class="sig {cls}">{label}</span></div>
   <div class="fgrid">
    <div><div class="k">Karar</div><div class="v">{E(TR_TITLE.get(fn['decision'], 'okunamadı'))} <small>{E(range_fmt(fn['range']))}</small></div><div class="s">önceki toplantı: {E(TR_TITLE.get(fo['decision'], 'okunamadı'))}</div></div>
    <div><div class="k">Oy dağılımı</div><div class="v">{E(vn)}</div><div class="s">önceki: {E(vo or 'okunamadı')}</div></div>
    <div><div class="k">Karşı oy</div><div class="v" style="font-size:1.05rem">{diss_v}</div><div class="s">{diss_s}</div></div>
   </div>
   <p class="read">{E(okuma)}</p>
   <h3>Metinde ne değişti? ({E(fmt_date(old_d))} → {E(fmt_date(new_d))})</h3>
   <ul class="chg">{chg_html}</ul>
   <!--ECON-->
   <details><summary>Daha fazla ayrıntı: puan bileşenleri ve tam metin farkı</summary>
    <h3>Sinyal bileşenleri</h3><ul class="sigs">{comps_html}</ul>
    {rest_html}
    <h3>Tam metin farkı</h3><div class="full">{full}</div></details>
   {news_html}
   {fomc_link}
   <p class="stamp">Son güncelleme: <time id="gen" datetime="{now.strftime('%Y-%m-%dT%H:%M:%SZ')}">{now.strftime('%d.%m.%Y %H:%M')} UTC</time>. Kaynak: federalreserve.gov. Kural tabanlı otomatik özet, yapay zeka değildir.</p>
  </section>"""


YARDIMCI = r'''<style>
.yb{position:fixed;right:18px;bottom:48px;z-index:30;display:flex;align-items:center;gap:.45rem;background:#6d4fe0;color:#fff;border:0;border-radius:99px;padding:.6rem 1rem;font:600 .9rem system-ui,sans-serif;cursor:pointer;box-shadow:0 6px 20px rgba(0,0,0,.45)}
.yb:hover{background:#7d60f0}.yb:focus-visible,.yp button:focus-visible,.yp input:focus-visible{outline:2px solid #f0a8d8;outline-offset:2px}
.yb svg{width:18px;height:18px}
.yp{position:fixed;right:18px;bottom:98px;z-index:30;width:370px;max-width:calc(100vw - 24px);max-height:min(580px,calc(100vh - 130px));display:flex;flex-direction:column;background:#1c1828;border:1px solid #3a3350;border-radius:16px;box-shadow:0 14px 40px rgba(0,0,0,.6);overflow:hidden}
.yp[hidden]{display:none}
.yh{display:flex;justify-content:space-between;align-items:flex-start;gap:.6rem;padding:.7rem .9rem;border-bottom:1px solid #3a3350}
.yh b{display:block;font-size:.95rem}.yh small{display:block;color:#a9a2c0;font-size:.74rem;line-height:1.35;margin-top:.1rem}
.yk{background:none;border:0;color:#a9a2c0;font-size:1.4rem;line-height:1;cursor:pointer;padding:0 .2rem}
.ym{flex:1;min-height:90px;overflow-y:auto;padding:.7rem .9rem;display:flex;flex-direction:column;gap:.5rem;scrollbar-width:thin}
.ym .m{max-width:92%;padding:.5rem .7rem;border-radius:12px;font-size:.86rem;line-height:1.45;white-space:pre-wrap;word-wrap:break-word}
.ym .b{align-self:flex-start;background:#2a2540;color:#ecebf2;border-bottom-left-radius:4px}
.ym .u{align-self:flex-end;background:#6d4fe0;color:#fff;border-bottom-right-radius:4px}
.yc{display:flex;flex-wrap:wrap;gap:.35rem;padding:.4rem .9rem .6rem;max-height:116px;overflow-y:auto;scrollbar-width:thin}
.yc button{background:#2a2540;border:1px solid #3a3350;color:#e2def0;border-radius:99px;padding:.28rem .65rem;font-size:.78rem;cursor:pointer}
.yc button:hover{border-color:#8f7bf0}
.yf{display:flex;gap:.4rem;padding:.6rem .9rem;border-top:1px solid #3a3350}
.yf input{flex:1;min-width:0;background:#13101c;border:1px solid #3a3350;border-radius:10px;color:#fff;padding:.5rem .65rem;font-size:.88rem}
.yf button{background:#6d4fe0;border:0;color:#fff;border-radius:10px;padding:0 .9rem;font-weight:600;cursor:pointer}
@media(max-width:600px){.yb{right:12px;bottom:14px}.yp{right:8px;left:8px;width:auto;bottom:66px;max-height:calc(100vh - 90px)}}
@media(prefers-reduced-motion:no-preference){.ym .m{animation:ypop .2s ease-out}@keyframes ypop{from{opacity:0;transform:translateY(4px)}}}
</style>
<button id="yb" class="yb" type="button" aria-expanded="false" aria-controls="yp"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12a8 8 0 0 1-11.6 7.1L4 20l1-4.6A8 8 0 1 1 21 12z"/></svg><span>Yardımcı</span></button>
<section id="yp" class="yp" role="dialog" aria-label="Otomatik yardımcı" hidden>
 <div class="yh"><div><b>Otomatik yardımcı</b><small>Yapay zeka değildir. Sayfadaki verilerden ve hazır açıklamalardan cevap üretir. Yazdıklarınız kaydedilmez, tarayıcınızdan çıkmaz.</small></div><button id="yk" class="yk" type="button" aria-label="Kapat">×</button></div>
 <div id="ym" class="ym" aria-live="polite"></div>
 <div id="yc" class="yc"></div>
 <form id="yf" class="yf" autocomplete="off"><input id="yi" type="text" maxlength="200" placeholder="Bir soru yazın, örn. dot plot nedir?" aria-label="Sorunuz"><button type="submit">Gönder</button></form>
</section>
<script type="application/json" id="yveri">@@VERI@@</script>
<script>
(function(){
 var el=document.getElementById("yveri"); if(!el) return;
 var V; try{V=JSON.parse(el.textContent);}catch(e){return;}
 var btn=document.getElementById("yb"), pan=document.getElementById("yp"), box=document.getElementById("ym"), chipsEl=document.getElementById("yc"),
     form=document.getElementById("yf"), inp=document.getElementById("yi"), closeB=document.getElementById("yk"), opened=false;
 function nz(s){return String(s||"").toLocaleLowerCase("tr").replace(/ı/g,"i").normalize("NFD").replace(/[\u0300-\u036f]/g,"");}
 function add(t,who){var d=document.createElement("div"); d.className="m "+who; d.textContent=t; box.appendChild(d); box.scrollTop=box.scrollHeight;}
 var dot=V.dot, eko=V.ekonomi||[];
 function adimTxt(a){return a>0?a+" adım (+"+(a*25)+" bp) artırım":a<0?(-a)+" adım ("+(a*25)+" bp) indirim":"şu anki faizle aynı";}
 function gunKaldi(){var s=V.sonraki; if(!s) return null; var n=new Date(), t=Date.UTC(+s.slice(0,4),+s.slice(4,6)-1,+s.slice(6,8)), b=Date.UTC(n.getFullYear(),n.getMonth(),n.getDate()); return Math.round((t-b)/864e5);}
 var CIP=[["Bu toplantıda ne değişti?","ne degisti"],["Dot plot ne gösteriyor?","dot plot ne gosteriyor"],["Dot plot nedir?","dot plot nedir"],["Medyan ne demek?","medyan ne demek"],
          ["Şahin / güvercin nedir?","sahin guvercin nedir"],["Karşı oy nedir?","karsi oy nedir"],["Ekonomi tablosunu nasıl okurum?","ekonomi tablosu nasil okunur"],
          ["Sonraki toplantı ne zaman?","sonraki toplanti ne zaman"],["Veriler nereden geliyor?","veriler nereden geliyor"]];
 var FALL="Bunu anlayamadım. Aşağıdaki konulardan birini seçebilir ya da sorunuzu farklı kelimelerle yazabilirsiniz.";
 var I=[
  {re:/yapay zeka|\bbot\b|robot|kimsin|insan misin|chatgpt|claude|gpt/,a:function(){return "Ben otomatik bir yardımcıyım, yapay zeka değilim. Sayfadaki Fed verilerinden ve hazır açıklamalardan cevap üretiyorum. Yazdıklarınız kaydedilmez ve tarayıcınızdan dışarı çıkmaz.";}},
  {re:/alayim|almali|alinir mi|satayim|satmali|satilir mi|yatirim|tavsiye|yukselecek|yukselir mi|dusecek|duser mi|nereye gider|long|short|kaldirac|portfoy|fiyat hedef/,
   test:function(t){return /(altin|nasdaq|hisse|borsa|bitcoin|btc|dolar|gumus|endeks)/.test(t)&&/(etkile|ne olur|anlam|yorum|alayim|yukselir|duser|icin)/.test(t);},
   a:function(){return "Yatırım tavsiyesi ya da piyasa tahmini veremem; piyasalara etkisini de yorumlayamam. Size Fed'in açıkladığı veriyi ve terimleri sade bir dille anlatabilirim. Örneğin \"Bu toplantıda ne değişti?\" ya da \"Dot plot ne gösteriyor?\" diye sorabilirsiniz. Kararlarınızı kendi değerlendirmenize ve gerekirse yetkili bir uzmana danışarak vermenizi öneririz.";}},
  {re:/ne degis|degisen|degisti|son karar|ozet|bu toplanti|karar ne|ne oldu/,a:function(){
     var s=V.karar_tarih+" toplantısında Fed faizi "+V.karar_fiil+" ("+V.aralik+"). Oy dağılımı "+V.oy+(V.onceki_oy?" (önceki toplantıda "+V.onceki_oy+")":"")+"; "+V.karsi_cumle+".";
     if(V.degisimler&&V.degisimler.length) s+="\nMetinde öne çıkan değişiklikler: "+V.degisimler.join("; ")+".";
     return s+"\nSayfadaki otomatik işaret: "+V.sinyal+" (kaba, kural tabanlı bir okumadır).";}},
  {re:/gosteriyor|dot plot.*(sonuc|ne diyor)|beklenti|kac (artirim|indirim)|yil sonu|\b202[6-9]\b|ileride/,a:function(){
     if(!dot) return "Bu sayfada şu an dot plot verisi yok.";
     var l=[],i; for(i=0;i<dot.yillar.length;i++){var y=dot.yillar[i]; if(y.adim===null) continue; l.push(y.yil+" sonu: medyan "+y.medyan+" ("+adimTxt(y.adim)+")");}
     return "Fed yetkililerinin "+dot.tarih+" tarihli tahminlerine göre (şu anki faiz orta noktası "+dot.mevcut+"):\n"+l.join("\n")+(dot.uzun?"\nUzun vade (nötr faiz tahmini): medyan "+dot.uzun+".":"")+"\nBu, yetkililerin kendi beklentisidir; piyasa tahmini değildir ve her toplantıda değişebilir.";}},
  {re:/dot ?plot|nokta/,a:function(){return "Dot plot (nokta grafiği), Fed yetkililerinin her yıl sonu için uygun gördüğü faiz seviyesini gösterir. Her mavi nokta bir yetkilinin tahminidir, turuncu çizgi ortadaki (medyan) tahmindir. Yılda dört kez (Mart, Haziran, Eylül, Aralık) ekonomik projeksiyonlarla birlikte yayımlanır. Bir söz değil, bir görüş yoklamasıdır: yetkililer fikir değiştirebilir."+(dot?"\nSayfadaki son dot plot: "+dot.tarih+".":"");}},
  {re:/medyan|ortanca/,a:function(){var ex=""; if(dot){for(var i=0;i<dot.yillar.length;i++){if(dot.yillar[i].adim!==null){ex=" Örneğin sayfada "+dot.yillar[i].yil+" sonu için medyan "+dot.yillar[i].medyan+"."; break;}}}
     return "Medyan, tahminler küçükten büyüğe dizildiğinde ortadaki değerdir. Dot plot'ta ortadaki yetkilinin faiz tahminidir; uç görüşlerden etkilenmez. Katılımcı sayısı çiftse iki ortadaki değerin ortalaması alınır."+ex;}},
  {re:/sahin|guvercin|hawk|dove/,a:function(){return "Şahin (hawkish), enflasyonla mücadele için faizleri yüksek tutmayı ya da artırmayı savunan yaklaşımdır. Güvercin (dovish) ise büyümeyi ve istihdamı desteklemek için faizleri düşürmeyi ya da düşük tutmayı savunur. Sayfadaki işaret kaba bir kuraldır: faiz artırıldıysa ve karşı oylar daha sıkı yöndeyse şahin, tersi ise güvercin der. Şu anki işaret: "+V.sinyal+".";}},
  {re:/karsi oy|muhalif|dissent|\boy\b|oylama|oy dagilimi/,a:function(){return "Fed kararları Federal Açık Piyasa Komitesi'nin (FOMC) oylamasıyla alınır. Kararın aksine oy kullanan üyeye karşı oy (dissent) denir. Karşı oyun yönü (daha sıkı ya da daha gevşek politika isteme), kurul içindeki görüş ayrılığını gösterir. Bu toplantıda oy dağılımı "+V.oy+"; "+V.karsi_cumle+".";}},
  {re:/ekonomi|enflasyon|issizlik|buyume|gsyh|pce|projeksiyon|\bsep\b|tablo/,a:function(){var ex="";
     if(eko.length&&eko[0].degerler.length){var e=eko[0],d=e.degerler[0]; ex=" Örneğin "+e.ad+" için "+d.yil+" medyanı "+d.v+(d.d&&d.d!=="="?", önceki projeksiyona göre "+d.d:"")+".";}
     return "Tablo, Fed yetkililerinin büyüme, işsizlik ve enflasyon için yıl yıl medyan projeksiyonlarını (yüzde olarak) gösterir. SEP adı verilen bu özet yılda dört kez yayımlanır. Oklar bir önceki projeksiyona göre değişimi gösterir; yeşil olumlu yöndeki değişimi (büyümenin artması, işsizliğin ya da enflasyonun düşmesi), kırmızı olumsuz yöndekini gösterir."+ex;}},
  {re:/\bbp\b|baz puan|bazis/,a:function(){return "bp, baz puan demektir: yüzde birin yüzde biri. 25 bp = %0,25. Fed faizi genellikle 25 bp'lik adımlarla değiştirir. Sayfada \"adım\" dediğimiz şey bu 25 bp'lik adımdır.";}},
  {re:/sonraki|ne zaman|takvim|tarih/,a:function(){var g=gunKaldi(); if(!V.sonraki_ad) return "Takvimde bundan sonraki toplantı bulunamadı.";
     return "Bir sonraki FOMC toplantısı "+V.sonraki_ad+(g!==null&&g>=0?" (yaklaşık "+g+" gün sonra)":"")+". Karar genellikle toplantının ikinci günü Türkiye saatiyle 22:00'de açıklanır.";}},
  {re:/kaynak|nereden|guncel|siklik|otomatik|veri/,a:function(){var g=""; try{g=new Date(V.guncelleme).toLocaleString("tr-TR");}catch(e){}
     return "Karar metni ve dot plot, Fed'in resmî sitesinden (federalreserve.gov) otomatik çekilir. Sayfa FOMC günlerinde sık, diğer hafta içi günlerde saatte bir yenilenir."+(g?" Son güncelleme: "+g+".":"")+" Okumalar kural tabanlıdır; yorum ya da tavsiye içermez.";}},
  {re:/yardim|neler sorabilir|ne yapabilir|konu/,a:function(){return "Şunları sorabilirsiniz: bu toplantıda ne değişti, dot plot ne gösteriyor, dot plot / medyan / şahin-güvercin / karşı oy / baz puan ne demek, ekonomi tablosu nasıl okunur, sonraki toplantı ne zaman, veriler nereden geliyor.";}},
  {re:/^(merhaba|selam|iyi gunler|gunaydin|hey|iyi aksamlar)/,a:function(){return "Merhaba! Aşağıdaki sorulardan birini seçebilir ya da kendi sorunuzu yazabilirsiniz.";}},
  {re:/tesekkur|sag ol|eyvallah/,a:function(){return "Rica ederim.";}}
 ];
 function reply(q){var t=nz(q).trim(); if(!t) return null; for(var i=0;i<I.length;i++){if(I[i].re.test(t)||(I[i].test&&I[i].test(t))) return I[i].a(t);} return FALL;}
 function ask(q){var r=reply(q); if(r===null) return; add(q,"u"); setTimeout(function(){add(r,"b");},220);}
 CIP.forEach(function(c){var b=document.createElement("button"); b.type="button"; b.textContent=c[0]; b.addEventListener("click",function(){ask(c[0]);}); chipsEl.appendChild(b);});
 function open(o){pan.hidden=!o; btn.setAttribute("aria-expanded",o?"true":"false");
  if(o){ if(!opened){opened=true; add("Merhaba! Ben otomatik bir yardımcıyım, yapay zeka değilim. Bu sayfadaki Fed verilerini ve terimleri açıklayabilirim. Yatırım tavsiyesi ya da piyasa tahmini veremem.","b");} setTimeout(function(){inp.focus();},50);} else btn.focus();}
 btn.addEventListener("click",function(){open(pan.hidden);});
 closeB.addEventListener("click",function(){open(false);});
 document.addEventListener("keydown",function(e){if(e.key==="Escape"&&!pan.hidden) open(false);});
 form.addEventListener("submit",function(e){e.preventDefault(); var q=inp.value.trim(); inp.value=""; if(q) ask(q);});
})();
</script>
'''


def kisa_degisimler(old, new, limit=4):
    """Eşleşen cümle çiftlerinde kısa kelime değişimleri: 'maintain' yerine 'raise' gibi (yardımcının cevabı için, düz metin)."""
    so, sn = sentences(old), sentences(new)
    no, nn = {norm(x) for x in so}, {norm(x) for x in sn}
    rem = [x for x in so if norm(x) not in nn]
    add = [x for x in sn if norm(x) not in no]
    out, used = [], set()
    for a_ in add:
        best, br = None, 0.0
        for i, r in enumerate(rem):
            if i in used:
                continue
            q = difflib.SequenceMatcher(None, r.lower(), a_.lower()).ratio()
            if q > br:
                best, br = i, q
        if best is None or br < 0.5:
            continue
        used.add(best)
        aw, bw = rem[best].split(), a_.split()
        for op, a1, a2, b1, b2 in difflib.SequenceMatcher(None, aw, bw, autojunk=False).get_opcodes():
            if op != "replace" or a2 - a1 > 4 or b2 - b1 > 4:
                continue
            o, n = " ".join(aw[a1:a2]).strip(".,;:"), " ".join(bw[b1:b2]).strip(".,;:")
            if re.search(r"[A-Za-z]{3,}", o) and re.search(r"[A-Za-z]{3,}", n):
                out.append("\u201c" + o + "\u201d yerine \u201c" + n + "\u201d")
    return out[:limit]


def yardim_verisi(old_d, new_d, old, new, found, cur_mid):
    """Sohbet yardımcısının cevaplarında kullanacağı veriler (sayfaya JSON olarak gömülür)."""
    fo, fn = extract_facts(old), extract_facts(new)
    score, label, cls, comps = fed_sinyal(fn)
    fiil = {"raise": "artırdı", "maintain": "sabit tuttu", "lower": "indirdi"}.get(fn["decision"], "karar aldı")
    d = fn["dissent"]
    if d and d["items"]:
        names = ", ".join(x for it in d["items"] for x in it["names"])
        yon = " ve ".join(sorted({"daha sıkı" if it["dir"] == "hawkish" else "daha gevşek" if it["dir"] == "dovish" else "yönü belirsiz" for it in d["items"]}))
        karsi = f"karşı oy kullananlar: {names} ({yon} politika istediler)"
    elif d:
        karsi = "karşı oy var, yönü okunamadı"
    else:
        karsi = "karşı oy kullanan olmadı (oybirliği)"
    chg, total = degisen_cumleler(old, new, limit=30)
    v = {"karar_tarih": fmt_date(new_d), "onceki_tarih": fmt_date(old_d), "karar_fiil": fiil,
         "aralik": range_fmt(fn["range"]) or "okunamadı", "oy": f"{fn['vote'][0]}–{fn['vote'][1]}" if fn["vote"] else "okunamadı",
         "onceki_oy": f"{fo['vote'][0]}–{fo['vote'][1]}" if fo["vote"] else "", "karsi_cumle": karsi, "sinyal": label,
         "degisimler": kisa_degisimler(old, new), "degisen_sayi": total, "dot": None, "ekonomi": [], "sonraki": "", "sonraki_ad": "",
         "guncelleme": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    if found:
        sd, sep = found
        yillar, uzun = [], ""
        for k, lab in enumerate(sep["labels"]):
            m, n, lo_v, hi_v = dot_median(sep["levels"], k)
            if m is None:
                continue
            if lab == "Longer run":
                uzun = fr3(m)
                continue
            adim = None if cur_mid is None else int(round((m - cur_mid) / .25))
            yillar.append({"yil": lab, "medyan": fr3(m), "adim": adim})
        v["dot"] = {"tarih": fmt_date(sd), "mevcut": fr3(cur_mid) if cur_mid else "", "yillar": yillar, "uzun": uzun}
        for tr, mm, pv, good in sep.get("econ", []):
            vals = []
            for k, lab in enumerate(sep["labels"]):
                x = mm[k] if k < len(mm) else None
                if x is None:
                    continue
                p = pv[k] if pv and k < len(pv) else None
                dd = "" if p is None else ("=" if round(x - p, 1) == 0 else ("+" if x > p else "−") + fr(abs(round(x - p, 1))))
                vals.append({"yil": lab_tr(lab), "v": fr(x), "d": dd})
            v["ekonomi"].append({"ad": tr, "degerler": vals})
    today = datetime.date.today().strftime("%Y%m%d")
    nxt = next((x for x in MEETINGS if x > today), "")
    if nxt:
        v["sonraki"], v["sonraki_ad"] = nxt, fmt_date(nxt)
    return v


def yardimci_html(veri):
    js = json.dumps(veri, ensure_ascii=False).replace("</", "<\\/").replace("<!--", "<\\!--")
    return YARDIMCI.replace("@@VERI@@", js)



def main():
    try:                                       # Fed metni alınamazsa temiz bir hata ver, site son çalışan halinde kalsın
        old_d, new_d = pick_latest_two()
        old, new = fetch_statement(old_d), fetch_statement(new_d)
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"Fed metni alınamadı: {e}")
    cur_mid = range_mid(extract_facts(new)["range"])
    try:                                       # dot plot alınamazsa sayfa yine de üretilir (blok gizlenir)
        found = sep_for(new_d)
    except Exception as e:
        print("Uyarı: dot plot alınamadı:", e)
        found = None
    page = SABLON.replace("<!--FED_OZET-->", fed_blogu(old_d, new_d, old, new, rss_duyurular()))
    page = page.replace("<!--DOT_PLOT-->", dot_blogu(new_d, found, cur_mid))
    econ = ""
    if found:                                            # ekonomi projeksiyonları (büyüme, işsizlik, enflasyon) sol kutuda
        sep = found[1]
        econ = econ_html(sep, AY_TR.get(sep["prev_label"], sep["prev_label"]))
    page = page.replace("<!--ECON-->", econ)
    page = page.replace("<!--YARDIMCI-->", yardimci_html(yardim_verisi(old_d, new_d, old, new, found, cur_mid)))
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Hazır: site/index.html ({old_d} → {new_d}, dot plot: {found[0] if found else 'yok'})")


if __name__ == "__main__":
    main()
