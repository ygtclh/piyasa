#!/usr/bin/env python3
"""
Piyasa Pusulası (otomatik): son FOMC kararını Fed'in sitesinden çekip sayfanın en üstüne koyar.
Kullanım: python3 piyasa_olustur.py   ->  site/index.html üretir (GitHub Actions bunu çalıştırır).
Tek dosya, ek kurulum gerekmez (sadece Python).
"""
import sys, os, re, json, html, difflib, datetime, urllib.request, urllib.error
from html.parser import HTMLParser

URL = 'https://www.federalreserve.gov/newsevents/pressreleases/monetary{d}a.htm'
MEETINGS = ['20250129', '20250319', '20250507', '20250618', '20250730', '20250917', '20251029', '20251210', '20260128', '20260318', '20260429', '20260617', '20260729', '20260916', '20261028', '20261209', '20270127', '20270317', '20270428', '20270609', '20270728', '20270915', '20271117', '20280126']
AYLAR = ['Ocak', 'Şubat', 'Mart', 'Nisan', 'Mayıs', 'Haziran', 'Temmuz', 'Ağustos', 'Eylül', 'Ekim', 'Kasım', 'Aralık']
TR_TITLE = {'raise': 'Artırım', 'maintain': 'Sabit', 'lower': 'İndirim'}
NO_SPACE_BEFORE = {'’', ';', ',', '!', '%', ')', ':', '.', '?', '”'}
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
<title>Piyasa Pusulası: altın ve Nasdaq için gösterge özeti</title>
<meta name="description" content="Gördüğün göstergeleri seç, altın ve Nasdaq için basit bir pozitif/negatif gösterge özeti çıksın. Tahmin değildir, yatırım tavsiyesi değildir.">
<meta property="og:title" content="Piyasa Pusulası">
<meta property="og:description" content="Gördüğün göstergeleri seç, altın ve Nasdaq için gösterge özeti anında çıksın.">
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
.fed{margin:0 0 1rem}
.fh{display:flex;justify-content:space-between;align-items:center;gap:.6rem;flex-wrap:wrap}
.fh h2{margin:0;font-size:1.15rem}.fh small{color:var(--mut);font-weight:400;font-size:.8rem;margin-left:.4rem}
.sig{padding:.2rem .8rem;border-radius:99px;font-weight:700;font-size:.9rem;border:1.5px solid var(--neu);color:var(--neu)}
.sig.pos{color:var(--pos);border-color:var(--pos)}.sig.neg{color:var(--neg);border-color:var(--neg)}
.fgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:.6rem;margin:.8rem 0}
.fgrid>div{background:rgba(255,255,255,.04);border:1px solid var(--line);border-radius:12px;padding:.55rem .8rem}
.fgrid .k{font-size:.75rem;color:var(--mut)}.fgrid .v{font-size:1.25rem;font-weight:600}
.fgrid .v small{font-size:.72rem;color:var(--mut);font-weight:400}.fgrid .s{font-size:.78rem;color:var(--mut)}
.read{margin:.4rem 0;font-size:.92rem}
.fed h3{margin:.9rem 0 .3rem;font-size:.9rem;color:var(--mut);font-weight:600}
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
@media(max-width:900px){.fgrid{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
<canvas id="bg" aria-hidden="true"></canvas>
<div class="page">
 <header>
  <h1>Piyasa Pusulası</h1>
  <p class="lead">Fed'in son kararı otomatik gelir. Gördüğün göstergeleri seç, altın ve Nasdaq için kısa bir gösterge özeti anında çıksın.</p>
  <!--FED_OZET-->
  <p class="warn"><b>Bu bir tahmin değil.</b> Sayfa canlı fiyat çekmez, senin seçtiklerini genel makro ilişkilere dayanan basit ve öznel kurallarla özetler. Yatırım tavsiyesi değildir; gerçek piyasalar bu ilişkilere uymayabilir.</p>
  <div class="presets"><span>Örnek senaryolar:</span>
   <button class="chip" data-p="sahin">Şahin Fed</button><button class="chip" data-p="guvercin">Güvercin Fed</button>
   <button class="chip" data-p="riskoff">Korku günü</button><button class="chip" data-p="riskon">Risk iştahı</button>
   <button class="chip" data-p="sifirla">Sıfırla</button></div>
 </header>
 <div class="cols">
  <section class="panel" id="qs" aria-label="Göstergeler"></section>
  <aside class="res" id="res" aria-live="polite"></aside>
 </div>
 <details class="panel"><summary>Nasıl hesaplanıyor? (kuralları gör)</summary>
  <p style="color:var(--mut);font-size:.88rem">Her cevabın altın ve Nasdaq için bir puanı var (+ destekler, − baskılar). Puanlar toplanıp o varlık için olası en yüksek puana bölünür. +0,35 ve üstü pozitif, −0,35 ve altı negatif, arası nötr sayılır. Ağırlıklar basit ve öznel tercihlerdir, kesin bilgi değildir.</p>
  <div style="overflow:auto"><table id="rules"></table></div></details>
 <footer>Bilgilendirme ve eğitim amaçlıdır. Yatırım tavsiyesi değildir. Kararlarını kendi araştırmanla ver. Sayfa hiçbir kişisel veri toplamaz; seçimlerin sadece tarayıcında ve paylaştığın bağlantıda durur.</footer>
</div>
<div class="bar" id="bar"><button data-go="altin">Altın <b id="b-altin" class="yok">...</b></button><button data-go="nasdaq">Nasdaq <b id="b-nasdaq" class="yok">...</b></button></div>
<script>
(function(){
 var F=[
  {id:"reel",g:"Makro",ad:"ABD reel faizleri",ip:"10 yıllık enflasyona endeksli tahvil faizi (TIPS). Faiz getirisi olmayan altın ve uzun vadeli büyüme hisseleri için en önemli göstergelerden biri.",
   link:["FRED'de reel faiz grafiği","https://fred.stlouisfed.org/series/DFII10"],
   o:[["yuk","Yükseliyor"],["yat","Yatay"],["dus","Düşüyor"]],
   e:{altin:{yuk:-2,yat:0,dus:2},nasdaq:{yuk:-1.5,yat:0,dus:1.5}},
   k:{yuk:"reel faizlerin yükselmesi",yat:"yatay reel faizler",dus:"reel faizlerin düşmesi"},
   n:{altin:{yuk:"Reel faiz yükseldikçe getirisi olmayan altın tutmanın maliyeti artar.",yat:"Reel faizler yatay, altın için net bir destek ya da baskı yok.",dus:"Reel faiz düştükçe altın tutmanın fırsat maliyeti azalır."},
      nasdaq:{yuk:"Yüksek reel faiz uzak gelecek kazançlarını değersizleştirir, büyüme hisselerini baskılar.",yat:"Reel faizler yatay, değerlemeye net bir etkisi yok.",dus:"Düşen reel faiz büyüme hisselerinin değerlemesini destekler."}}},
  {id:"dolar",g:"Makro",ad:"Dolar endeksi (DXY)",ip:"Doların diğer büyük para birimlerine karşı değeri. Altın dolarla fiyatlandığı için güçlü dolar çoğu zaman altını baskılar.",
   link:["DXY grafiği (TradingView)","https://www.tradingview.com/symbols/TVC-DXY/"],
   o:[["guc","Güçleniyor"],["yat","Yatay"],["zay","Zayıflıyor"]],
   e:{altin:{guc:-1.5,yat:0,zay:1.5},nasdaq:{guc:-.5,yat:0,zay:.5}},
   k:{guc:"doların güçlenmesi",yat:"yatay dolar",zay:"doların zayıflaması"},
   n:{altin:{guc:"Güçlü dolar, altını diğer para birimleriyle alanlar için pahalılaştırır ve talebi kısar.",yat:"Dolar yatay, altına net bir etkisi yok.",zay:"Zayıflayan dolar altını diğer para birimleriyle alanlar için ucuzlatır."},
      nasdaq:{guc:"Güçlü dolar yurtdışı gelirleri yüksek teknoloji şirketlerinin dolar kazancını azaltabilir.",yat:"Dolar yatay, etkisi sınırlı.",zay:"Zayıf dolar yurtdışı gelirlerinin dolar karşılığını artırır."}}},
  {id:"fed",g:"Makro",ad:"Fed faiz beklentisi",ip:"Piyasanın sonraki toplantılarda faiz indirimi beklentisi nasıl değişiyor? CME FedWatch'a bakabilirsin.",
   link:["CME FedWatch","https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html"],
   o:[["cok","Daha çok indirim"],["yat","Değişmedi"],["az","Daha az indirim"]],
   e:{altin:{cok:1.5,yat:0,az:-1.5},nasdaq:{cok:1.5,yat:0,az:-1.5}},
   k:{cok:"artan faiz indirimi beklentisi",yat:"değişmeyen Fed beklentisi",az:"azalan faiz indirimi beklentisi"},
   n:{altin:{cok:"Beklenen indirimler reel faizi ve doları aşağı çekme eğilimindedir, altına destek olur.",yat:"Fed beklentisi değişmedi.",az:"Daha az indirim beklentisi (şahin Fed) altın için baskıdır."},
      nasdaq:{cok:"Daha gevşek para politikası beklentisi riskli varlıkları ve büyüme hisselerini destekler.",yat:"Fed beklentisi değişmedi.",az:"Faizlerin uzun süre yüksek kalma beklentisi büyüme hisselerine baskı yapar."}}},
  {id:"lik",g:"Makro",ad:"Net likidite",ip:"Piyasaya giren net paranın kabaca göstergesi: Fed bilançosundan hazine hesabı ve ters repo çıkarılır. Artarsa sistemde daha çok para vardır.",
   o:[["art","Artıyor"],["yat","Yatay"],["aza","Azalıyor"]],
   e:{altin:{art:1,yat:0,aza:-1},nasdaq:{art:1.5,yat:0,aza:-1.5}},
   k:{art:"artan net likidite",yat:"yatay likidite",aza:"azalan net likidite"},
   n:{altin:{art:"Artan likidite genellikle bütün varlıklar için destekleyicidir, altın da payını alabilir.",yat:"Likidite yatay.",aza:"Daralan likidite altın dahil birçok varlığa baskı yapabilir."},
      nasdaq:{art:"Artan net likidite risk iştahını ve teknoloji hisselerini destekleme eğilimindedir.",yat:"Likidite yatay.",aza:"Daralan likidite riskli varlıklara, özellikle büyüme hisselerine baskı yapabilir."}}},
  {id:"enf",g:"Makro",ad:"Son enflasyon verisi (CPI / PCE)",ip:"Açıklanan enflasyon beklentiye göre nasıl çıktı?",
   o:[["yuk","Beklentinin üstünde"],["bek","Beklentide"],["dus","Beklentinin altında"]],
   e:{altin:{yuk:0,bek:0,dus:0},nasdaq:{yuk:-1,bek:0,dus:1}},
   k:{yuk:"beklentiden yüksek enflasyon",bek:"beklentiye uygun enflasyon",dus:"beklentiden düşük enflasyon"},
   n:{altin:{yuk:"Etkisi net değil: enflasyon korunma talebini artırabilir ama Fed'i şahinleştirip reel faizi de yükseltebilir.",bek:"Beklentiye uygun veri, etkisi nötr.",dus:"Etkisi net değil: düşük enflasyon faiz indirimini destekler ama korunma talebini azaltabilir."},
      nasdaq:{yuk:"Beklentiden yüksek enflasyon faiz indirimi umudunu azaltır, büyüme hisselerine baskı yapar.",bek:"Beklentiye uygun veri, etkisi nötr.",dus:"Beklentiden düşük enflasyon faiz indirimi umudunu güçlendirir."}}},
  {id:"vix",g:"Risk ve haber",ad:"Korku endeksi (VIX)",ip:"Hisse piyasasındaki beklenen oynaklık. Yükselen VIX korkunun arttığını gösterir.",
   link:["FRED'de VIX","https://fred.stlouisfed.org/series/VIXCLS"],
   o:[["yuk","Yüksek / yükseliyor"],["yat","Normal"],["dus","Düşük / düşüyor"]],
   e:{altin:{yuk:.5,yat:0,dus:0},nasdaq:{yuk:-2,yat:0,dus:1}},
   k:{yuk:"yükselen korku endeksi",yat:"normal oynaklık",dus:"düşük oynaklık"},
   n:{altin:{yuk:"Korku arttığında bir kısım yatırımcı güvenli limana yönelir; ama sert satışlarda altın da satılabilir.",yat:"Normal oynaklık.",dus:"Düşük korku altın için ne destek ne baskı."},
      nasdaq:{yuk:"Artan korku genelde hisse satışıyla birlikte gelir; Nasdaq oynaklığı özellikle yüksektir.",yat:"Normal oynaklık.",dus:"Düşük oynaklık risk iştahının sağlıklı olduğunu gösterir."}}},
  {id:"jeo",g:"Risk ve haber",ad:"Jeopolitik gerilim",ip:"Savaş, yaptırım ya da ticaret gerilimi gibi haberler artıyor mu?",
   o:[["art","Artıyor"],["yat","Değişmedi"],["aza","Azalıyor"]],
   e:{altin:{art:1,yat:0,aza:-.5},nasdaq:{art:-.5,yat:0,aza:.3}},
   k:{art:"artan jeopolitik gerilim",yat:"değişmeyen jeopolitik tablo",aza:"azalan jeopolitik gerilim"},
   n:{altin:{art:"Gerilim arttığında altına güvenli liman talebi gelebilir.",yat:"Jeopolitik tablo değişmedi.",aza:"Gerilim azalınca güvenli liman talebi zayıflayabilir."},
      nasdaq:{art:"Gerilim risk iştahını düşürüp hisselere baskı yapabilir.",yat:"Jeopolitik tablo değişmedi.",aza:"Gerilimin azalması risk iştahını destekleyebilir."}}},
  {id:"kaz",g:"Risk ve haber",ad:"Teknoloji kazançları ve yapay zeka yatırımları",ip:"Büyük teknoloji şirketlerinin son bilançoları ve yatırım beklentileri. Sadece Nasdaq için hesaplanır.",
   o:[["gu","Beklentiyi aşıyor"],["yat","Karışık"],["zay","Hayal kırıklığı"]],
   e:{nasdaq:{gu:1.5,yat:0,zay:-1.5}},
   k:{gu:"güçlü teknoloji kazançları",yat:"karışık kazançlar",zay:"zayıf teknoloji kazançları"},
   n:{nasdaq:{gu:"Güçlü kazançlar ve yatırım beklentileri endeksin ağırlıklı hisselerini destekler.",yat:"Karışık kazançlar net bir yön vermiyor.",zay:"Büyük teknoloji hisselerinde hayal kırıklığı endeksi aşağı çeker."}}},
  {id:"tra",g:"Fiyat",ad:"Altın fiyat trendi",ip:"Fiyat 50 günlük ortalamasının üstünde mi? Momentum kısa vadede çoğu zaman devam eder, ama garanti değildir. Sadece altın için hesaplanır.",
   o:[["ust","Üstünde / yükseliyor"],["yat","Yatay"],["alt","Altında / düşüyor"]],
   e:{altin:{ust:1,yat:0,alt:-1}},
   k:{ust:"yükselen altın trendi",yat:"yatay altın fiyatı",alt:"düşen altın trendi"},
   n:{altin:{ust:"Yükseliş trendi momentumu destekler.",yat:"Fiyat yatay, momentum yok.",alt:"Düşüş trendi momentumu aleyhe çevirir."}}},
  {id:"trn",g:"Fiyat",ad:"Nasdaq fiyat trendi",ip:"Endeks 50 günlük ortalamasının üstünde mi? Sadece Nasdaq için hesaplanır.",
   o:[["ust","Üstünde / yükseliyor"],["yat","Yatay"],["alt","Altında / düşüyor"]],
   e:{nasdaq:{ust:1,yat:0,alt:-1}},
   k:{ust:"yükselen Nasdaq trendi",yat:"yatay Nasdaq",alt:"düşen Nasdaq trendi"},
   n:{nasdaq:{ust:"Yükseliş trendi momentumu destekler.",yat:"Endeks yatay, momentum yok.",alt:"Düşüş trendi momentumu aleyhe çevirir."}}}
 ];
 var AD={altin:"Altın",nasdaq:"Nasdaq"}, st={}, els={};
 var PRE={sahin:{reel:"yuk",dolar:"guc",fed:"az",lik:"aza",enf:"yuk"},guvercin:{reel:"dus",dolar:"zay",fed:"cok",lik:"art",enf:"dus"},
          riskoff:{vix:"yuk",jeo:"art",trn:"alt",dolar:"guc"},riskon:{vix:"dus",jeo:"aza",kaz:"gu",trn:"ust",lik:"art"},sifirla:{}};

 function cmp(a){var items=[],score=0,max=0,n=0;
  F.forEach(function(f){var e=f.e[a],o=st[f.id]; if(!e||!o) return;
   var v=e[o]||0,m=0,k; for(k in e) m=Math.max(m,Math.abs(e[k]));
   items.push({f:f,v:v,kisa:f.k[o],neden:(f.n[a]&&f.n[a][o])||""}); score+=v; max+=m; n++;});
  return {items:items,score:score,max:max,n:n,norm:max>0?score/max:0};}
 function verdict(r){if(r.n<3||r.max===0) return {k:"yok",t:"Daha fazla cevap ver"};
  var x=r.norm, g=r.n>=5;       /* "güçlü" demek için en az 5 gösterge cevaplanmış olmalı */
  if(x>=.7&&g) return {k:"pos",t:"Güçlü pozitif"}; if(x>=.35) return {k:"pos",t:"Pozitif"};
  if(x<=-.7&&g) return {k:"neg",t:"Güçlü negatif"}; if(x<=-.35) return {k:"neg",t:"Negatif"}; return {k:"neu",t:"Nötr / karışık"};}
 function ozet(a,r,v){if(v.k==="yok") return "Özet için en az 3 göstergeyi cevapla.";
  var pos=r.items.filter(function(i){return i.v>0}).sort(function(x,y){return y.v-x.v}),
      neg=r.items.filter(function(i){return i.v<0}).sort(function(x,y){return x.v-y.v});
  function js(l){return l.map(function(i){return i.kisa}).join(" ve ")}
  if(v.k==="pos") return AD[a]+" için eğilim pozitif: "+js(pos.slice(0,2))+" destekliyor"+(neg.length?". En güçlü ters sinyal: "+neg[0].kisa+".":".");
  if(v.k==="neg") return AD[a]+" için eğilim negatif: "+js(neg.slice(0,2))+" baskılıyor"+(pos.length?". En güçlü destek: "+pos[0].kisa+".":".");
  return "Sinyaller karışık"+(pos.length?": "+pos[0].kisa+" lehine":"")+(neg.length?", "+neg[0].kisa+" aleyhine.":".");}

 /* soruları kur */
 var qs=document.getElementById("qs"), lastG="";
 F.forEach(function(f,fi){
  if(f.g!==lastG){var h=document.createElement("p"); h.className="grp"; h.textContent=f.g.toUpperCase(); h.style.marginTop=lastG?"1rem":"0"; qs.appendChild(h); lastG=f.g;}
  var q=document.createElement("div"); q.className="q";
  var hid="h-"+f.id, lid="l-"+f.id;
  q.innerHTML='<div class="qh"><span class="qn" id="'+lid+'">'+f.ad+'</span><button class="qi" aria-label="Bu gösterge nedir?" aria-expanded="false" aria-controls="'+hid+'">?</button></div>'+
   '<div class="hint" id="'+hid+'">'+f.ip+(f.link?' <a href="'+f.link[1]+'" target="_blank" rel="noopener">'+f.link[0]+'</a>':"")+'</div>'+
   '<div class="opts" role="radiogroup" aria-labelledby="'+lid+'"></div>';
  var box=q.querySelector(".opts"); els[f.id]={};
  f.o.forEach(function(op){var b=document.createElement("button"); b.className="opt"; b.type="button"; b.setAttribute("role","radio"); b.setAttribute("aria-checked","false"); b.textContent=op[1];
   b.addEventListener("click",function(){st[f.id]=(st[f.id]===op[0])?undefined:op[0]; sync(); update();}); box.appendChild(b); els[f.id][op[0]]=b;});
  var qi=q.querySelector(".qi"), hint=q.querySelector(".hint");
  qi.addEventListener("click",function(){var o=hint.classList.toggle("open"); qi.setAttribute("aria-expanded",o?"true":"false");});
  qs.appendChild(q);});
 function sync(){F.forEach(function(f){f.o.forEach(function(op){els[f.id][op[0]].setAttribute("aria-checked",st[f.id]===op[0]?"true":"false");});});}

 /* sonuç kartları */
 var res=document.getElementById("res"), C={};
 ["altin","nasdaq"].forEach(function(a){var c=document.createElement("div"); c.className="panel card"; c.id="c-"+a;
  c.innerHTML='<div class="ch"><h2>'+AD[a]+'</h2><span class="vd">...</span></div><div class="meter"><i></i></div><div class="mlab"><span>Negatif</span><span>Nötr</span><span>Pozitif</span></div><p class="ozet"></p><div class="meta"></div><ul class="why"></ul>';
  res.appendChild(c); C[a]={vd:c.querySelector(".vd"),mk:c.querySelector(".meter i"),oz:c.querySelector(".ozet"),meta:c.querySelector(".meta"),why:c.querySelector(".why")};});
 var tools=document.createElement("div"); tools.className="tools"; tools.innerHTML='<button class="share" id="sh">Seçimlerimi paylaş (bağlantıyı kopyala)</button>'; res.appendChild(tools);
 document.getElementById("sh").addEventListener("click",function(){var u=location.href, b=this;
  function ok(){b.textContent="Bağlantı kopyalandı"; setTimeout(function(){b.textContent="Seçimlerimi paylaş (bağlantıyı kopyala)";},1800);}
  if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(u).then(ok,function(){window.prompt("Bağlantıyı kopyala:",u);});} else window.prompt("Bağlantıyı kopyala:",u);});

 function update(){
  ["altin","nasdaq"].forEach(function(a){var r=cmp(a), v=verdict(r), c=C[a];
   c.vd.textContent=v.t; c.vd.className="vd"+(v.k==="pos"?" pos":v.k==="neg"?" neg":"");
   c.mk.style.left=(v.k==="yok"?50:(r.norm+1)/2*100)+"%"; c.oz.textContent=ozet(a,r,v);
   var total=F.filter(function(f){return f.e[a]}).length, nz=r.items.filter(function(i){return i.v!==0}), uyum="";
   if(v.k!=="yok"&&r.score!==0){var ag=nz.filter(function(i){return (i.v>0)===(r.score>0)}).length; uyum="Sinyallerin %"+Math.round(ag/nz.length*100)+"'i aynı yönde";}
   else if(v.k!=="yok") uyum="Sinyaller dengede";
   c.meta.innerHTML='<span>Cevaplanan: '+r.n+'/'+total+'</span>'+(uyum?'<span>'+uyum+'</span>':'')+(v.k!=="yok"&&r.n<5?'<span style="color:#f5a524;border-color:rgba(245,165,36,.5)">Az gösterge: düşük güven</span>':'');
   var sorted=r.items.slice().sort(function(x,y){return Math.abs(y.v)-Math.abs(x.v)});
   c.why.innerHTML=sorted.map(function(i){var cl=i.v>0?"up":i.v<0?"dn":"zz", ic=i.v>0?"▲":i.v<0?"▼":"●";
    return '<li><b class="'+cl+'">'+ic+'</b><span>'+i.f.ad+'<small>'+i.neden+'</small></span></li>';}).join("");
   var bb=document.getElementById("b-"+a); bb.textContent=v.k==="yok"?"...":v.t; bb.className=v.k;});
  /* bağlantıya yaz */
  var s=F.map(function(f){var i=-1; f.o.forEach(function(op,ix){if(st[f.id]===op[0]) i=ix;}); return i<0?"-":i;}).join("");
  try{history.replaceState(null,"",s.replace(/-/g,"")===""?location.pathname+location.search:"#s="+s);}catch(e){}
 }
 function fromHash(){var m=/#s=([-0-9]+)/.exec(location.hash); if(!m) return; var s=m[1];
  F.forEach(function(f,i){var c=s.charAt(i); if(c&&c!=="-"&&f.o[+c]) st[f.id]=f.o[+c][0];});}
 document.querySelectorAll("[data-p]").forEach(function(b){b.addEventListener("click",function(){var p=PRE[b.getAttribute("data-p")]; st={}; for(var k in p) st[k]=p[k]; sync(); update();});});
 document.querySelectorAll("[data-go]").forEach(function(b){b.addEventListener("click",function(){document.getElementById("c-"+b.getAttribute("data-go")).scrollIntoView({behavior:"smooth",block:"start"});});});

 /* kurallar tablosu */
 var T='<tr><th>Gösterge</th><th>Seçenek</th><th>Altın</th><th>Nasdaq</th></tr>';
 F.forEach(function(f){f.o.forEach(function(op,i){var a=f.e.altin?f.e.altin[op[0]]:null, n=f.e.nasdaq?f.e.nasdaq[op[0]]:null;
  function fm(x){return x==null?"—":(x>0?"+":"")+String(x).replace(".",",");}
  T+='<tr>'+(i===0?'<td rowspan="3">'+f.ad+'</td>':'')+'<td>'+op[1]+'</td><td>'+fm(a)+'</td><td>'+fm(n)+'</td></tr>';});});
 document.getElementById("rules").innerHTML=T;
 window.piyasaSet=function(id,opt){st[id]=opt;sync();update();};
 document.querySelectorAll("[data-fedset]").forEach(function(b){b.addEventListener("click",function(){window.piyasaSet("fed",b.getAttribute("data-fedset"));
  var c=document.getElementById("c-altin"); if(c) c.scrollIntoView({behavior:"smooth",block:"start"});});});
 var gen=document.getElementById("gen"); if(gen){var gd=new Date(gen.getAttribute("datetime")); if(!isNaN(gd)) gen.textContent=gd.toLocaleString("tr-TR",{day:"2-digit",month:"2-digit",year:"numeric",hour:"2-digit",minute:"2-digit"});}
 fromHash(); sync(); update();

 /* ARKA PLAN: akan çizgiler (süs). Sistem "hareketi azalt" diyorsa tek kare çizilir. */
 var cv=document.getElementById("bg"), ctx=cv.getContext("2d"), S=.75, W=0, H=0, parts=[], last=0, still=matchMedia("(prefers-reduced-motion: reduce)").matches;
 function mix(t){var g=[34,171,148],r=[247,82,95];return Math.round(g[0]+(r[0]-g[0])*t)+","+Math.round(g[1]+(r[1]-g[1])*t)+","+Math.round(g[2]+(r[2]-g[2])*t);}
 var COL=[]; for(var ci=0;ci<16;ci++) COL.push("rgba("+mix(ci/15)+",.5)");
 function sp(){return {x:Math.random()*W,y:Math.random()*H,age:0,life:140+Math.random()*260};}
 function rs(){W=Math.ceil(innerWidth*S);H=Math.ceil(innerHeight*S);cv.width=W;cv.height=H;parts=[];var n=Math.min(520,Math.round(W*H/2200));for(var i=0;i<n;i++) parts.push(sp());}
 function draw(now,dt){ctx.globalCompositeOperation="destination-out";ctx.fillStyle="rgba(0,0,0,.03)";ctx.fillRect(0,0,W,H);ctx.globalCompositeOperation="source-over";
  var t=now*.00018,sp_=95*S*dt,P=[],k,i,p,a,nx,ny; for(k=0;k<16;k++) P.push(new Path2D());
  for(i=0;i<parts.length;i++){p=parts[i];a=(Math.sin(p.x*.0042+t*2)+Math.cos(p.y*.0051-t*1.6)+Math.sin((p.x+p.y)*.0027+t)*.8)*1.6;
   nx=p.x+Math.cos(a)*sp_;ny=p.y+Math.sin(a)*sp_;k=Math.floor((.5+.5*Math.sin(a*1.2+t*3))*15.99);P[k].moveTo(p.x,p.y);P[k].lineTo(nx,ny);
   p.x=nx;p.y=ny;p.age++;if(p.age>p.life||nx<0||nx>W||ny<0||ny>H) parts[i]=sp();}
  ctx.lineWidth=1.5;for(k=0;k<16;k++){ctx.strokeStyle=COL[k];ctx.stroke(P[k]);}}
 function loop(now){requestAnimationFrame(loop);if(now-last<33) return;var dt=Math.min(now-last,100)/1000;last=now;draw(now,dt);}
 rs(); addEventListener("resize",function(){rs();if(still) warm();});
 function warm(){ctx.clearRect(0,0,W,H);for(var i=0;i<150;i++) draw(i*33,.033);}
 if(still) warm(); else requestAnimationFrame(loop);
})();
</script>
</html>
'''

FOMC_SITE = "https://ygtclh.github.io/fomc/"      # ayrıntılı karşılaştırma sayfanın adresi (boş bırakırsan bağlantı çıkmaz)
RSS_URL = "https://www.federalreserve.gov/feeds/press_monetary.xml"
KISA = {"raise": "artırım", "maintain": "sabit", "lower": "indirim"}          # küçük harfli karşılıklar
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
        return score, "Şahin eğilimli", "neg", comps, "az"
    if score <= -2:
        return score, "Güvercin eğilimli", "pos", comps, "cok"
    return score, "Karışık / nötr", "neu", comps, "yat"


def rss_duyurular(n=5):
    import email.utils, urllib.request, xml.etree.ElementTree as ET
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


def fed_blogu(old_d, new_d, old, new, duyurular):
    fo, fn = extract_facts(old), extract_facts(new)
    score, label, cls, comps, onerilen = fed_sinyal(fn)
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
    fomc_link = f'<a href="{E(FOMC_SITE)}">Ayrıntılı karşılaştırma sayfası</a>' if FOMC_SITE else ""
    import datetime as _dt
    now = _dt.datetime.now(_dt.timezone.utc)
    return f"""<section class="panel fed" id="fed" aria-label="Son Fed kararı">
   <div class="fh"><h2>Son Fed kararı <small>otomatik güncellenir, {E(fmt_date(new_d))}</small></h2><span class="sig {cls}">{label}</span></div>
   <div class="fgrid">
    <div><div class="k">Karar</div><div class="v">{E(TR_TITLE.get(fn['decision'], 'okunamadı'))} <small>{E(fn['range'] or '')}</small></div><div class="s">önceki toplantı: {E(TR_TITLE.get(fo['decision'], 'okunamadı'))}</div></div>
    <div><div class="k">Oy dağılımı</div><div class="v">{E(vn)}</div><div class="s">önceki: {E(vo or 'okunamadı')}</div></div>
    <div><div class="k">Karşı oy</div><div class="v" style="font-size:1.05rem">{diss_v}</div><div class="s">{diss_s}</div></div>
   </div>
   <p class="read">{E(okuma)}</p>
   <h3>Metinde ne değişti? ({E(fmt_date(old_d))} → {E(fmt_date(new_d))})</h3>
   <ul class="chg">{chg_html}</ul>
   <details><summary>Daha fazla ayrıntı: puan bileşenleri ve tam metin farkı</summary>
    <h3>Sinyal bileşenleri</h3><ul class="sigs">{comps_html}</ul>
    {rest_html}
    <h3>Tam metin farkı</h3><div class="full">{full}</div></details>
   <div class="act"><button class="chip" data-fedset="{onerilen}" type="button">Fed sorusunu bu sinyale göre işaretle</button>{fomc_link}</div>
   {news_html}
   <p class="stamp">Son güncelleme: <time id="gen" datetime="{now.strftime('%Y-%m-%dT%H:%M:%SZ')}">{now.strftime('%d.%m.%Y %H:%M')} UTC</time>. Kaynak: federalreserve.gov. Kural tabanlı otomatik özet, yapay zeka değildir.</p>
  </section>"""


def main():
    try:                                       # Fed metni alınamazsa temiz bir hata ver, site son çalışan halinde kalsın
        old_d, new_d = pick_latest_two()
        old, new = fetch_statement(old_d), fetch_statement(new_d)
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"Fed metni alınamadı: {e}")
    page = SABLON.replace("<!--FED_OZET-->", fed_blogu(old_d, new_d, old, new, rss_duyurular()))
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Hazır: site/index.html ({old_d} → {new_d})")


if __name__ == "__main__":
    main()
