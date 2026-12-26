import json, os, re, sys, unicodedata, urllib.request, urllib.parse
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

URL = 'https://e-yaygin.meb.gov.tr/pageKurslar.aspx'
APPLY = 'https://e-yaygin.meb.gov.tr/'
DISTRICTS = ['Yenimahalle', 'Keçiören', 'Çankaya', 'Gölbaşı']
COURSE = 'Ücretli Öğretmenler İçin Özel Eğitim Uygulamaları'
STATE = Path('state.json')

def norm(s):
    return ' '.join(''.join(c for c in unicodedata.normalize('NFKD', s.lower().replace('ı','i')) if not unicodedata.combining(c)).split())

def course_match(s):
    n = norm(s)
    return 'ucretli ogretmenler' in n and 'ozel egitim' in n

def send(message):
    token = os.environ.get('TELEGRAM_BOT_TOKEN','')
    chat = os.environ.get('TELEGRAM_CHAT_ID','')
    if not token or not chat:
        raise RuntimeError('Telegram secrets eksik.')
    data = urllib.parse.urlencode({'chat_id':chat,'text':message,'disable_web_page_preview':'true'}).encode()
    try:
        with urllib.request.urlopen('https://api.telegram.org/bot'+token+'/sendMessage', data=data, timeout=20) as r:
            if not json.load(r).get('ok'): raise RuntimeError('Telegram mesajı kabul etmedi.')
    except Exception:
        raise RuntimeError('Telegram mesajı gönderilemedi; bot ve chat ID ayarlarını kontrol edin.') from None

def save(state):
    temp = STATE.with_suffix('.tmp')
    temp.write_text(json.dumps(state,ensure_ascii=False,indent=2,sort_keys=True)+'\n', encoding='utf-8')
    temp.replace(STATE)

def load():
    return json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {'courses':{},'errors':{}}

# MEB sayfası Telerik RadComboBox kullanıyor (standart <select> değil); seçim istemci API'siyle yapılır.
JS_SELECT = """([cid, text]) => {
  const c = window.$find && $find(cid); if (!c) return 'nocombo';
  const n = t => (t||'').toLocaleLowerCase('tr').trim();
  const it = c.get_items().toArray().find(i => n(i.get_text()) === n(text));
  if (!it) return 'noitem';
  it.select(); return 'ok';
}"""
JS_HAS = """([cid, text]) => {
  const c = window.$find && $find(cid); if (!c) return false;
  const n = t => (t||'').toLocaleLowerCase('tr').trim();
  return c.get_items().toArray().some(i => n(i.get_text()) === n(text));
}"""

def pick(page, cid, text):
    for _ in range(40):
        try:
            if page.evaluate(JS_HAS,[cid,text]): break
        except Exception: pass  # postback sırasında sayfa yenilenebilir
        page.wait_for_timeout(500)
    else: raise RuntimeError(f'Seçenek bulunamadı: {text}')
    r = page.evaluate(JS_SELECT,[cid,text])
    if r != 'ok': raise RuntimeError(f'Seçim yapılamadı ({r}): {text}')

def results(page, district):
    grid = page.locator('#rgKurslar_ctl00')
    grid.wait_for(state='attached', timeout=30000)
    rows = page.locator('#rgKurslar_ctl00 > tbody > tr').evaluate_all(
        "rows => rows.map(r => ({cls: r.className, cells: Array.from(r.cells).map(c => c.innerText.trim())}))")
    found=[]; data=0
    for r in rows:
        cells=r['cells']
        if 'rgNoRecords' in r['cls'] or len(cells)<12 or not re.fullmatch(r'\d+',cells[1]): continue
        data+=1
        if norm(cells[3])!='ankara' or norm(cells[4])!=norm(district):
            raise RuntimeError('Sonuç il/ilçe filtresi doğrulanamadı.')
        if not course_match(cells[2]): continue
        found.append(dict(zip(['id','name','province','district','institution','mode','place','start','end','duration','quota'],cells[1:12])))
    return found

def query(page,district):
    page.goto(URL,wait_until='networkidle',timeout=60000)
    pick(page,'cmbKursIlKodu','Ankara')
    page.wait_for_load_state('networkidle',timeout=30000)
    pick(page,'cmbKursIlceKodu',district)
    page.wait_for_timeout(500)
    if norm(page.input_value('#cmbKursIlceKodu_Input'))!=norm(district):
        raise RuntimeError('İlçe seçimi doğrulanamadı.')
    page.fill('#txtKursAdi','Ücretli Öğretmenler')
    with page.expect_response(lambda r: 'pageKurslar.aspx' in r.url and r.request.method=='POST',timeout=45000) as resp:
        page.click('#btnSearch',timeout=15000)
    if not resp.value.ok: raise RuntimeError('MEB sorgu yanıtı başarısız.')
    page.wait_for_load_state('networkidle',timeout=30000)
    page.wait_for_timeout(1500)
    if norm(page.input_value('#cmbKursIlceKodu_Input'))!=norm(district):
        raise RuntimeError('Sorgu sonrası ilçe doğrulanamadı.')
    return results(page,district)

def availability(quota):
    """Boş yer sayısı: açık etiket varsa onu, 'kayıtlı/kontenjan' biçiminde ise farkı döndürür."""
    n=norm(quota)
    if 'bos' in n or 'kalan' in n:
        m=re.search(r'(?:bos|kalan)(?: kontenjan)?\s*[:=]?\s*(\d+)',n)
        if m: return int(m.group(1))
    m=re.search(r'kayit(?:li)?\s*[:=]?\s*(\d+).*?kontenjan\s*[:=]?\s*(\d+)',n)
    if m: return max(0,int(m.group(2))-int(m.group(1)))
    # e-Yaygın listelerinde '35/35' gibi değer kayıtlı/kontenjan olarak görülüyor (tahmini yorum).
    m=re.fullmatch(r'\s*(\d+)\s*/\s*(\d+)\s*',quota or '')
    if m: return abs(int(m.group(1))-int(m.group(2)))
    return None

def notification(old,row):
    free=availability(row['quota']); oldfree=availability(old['quota']) if old else None
    if old is None:
        if free is not None and free>0: return 'Yeni kurs, boş kontenjan var'
        return 'Yeni kurs listelendi'
    if free is not None and free>0 and (oldfree is None or oldfree==0): return 'Boş kontenjan açıldı'
    # Kontenjan dolarken her değişimde mesaj atılmaz; yalnız boş yer bilgisi okunamıyorsa bir kez bildirilir.
    if free is None and old.get('quota')!=row['quota']: return 'Kontenjan bilgisi değişti (boş yer teyit edilmeli)'
    return None

def message(reason,row):
    free=availability(row['quota'])
    status=f'Boş yer (tahmini): {free}' if free is not None else 'Boş yer / başvuruya açıklık teyit edilemedi.'
    now=datetime.now(ZoneInfo('Europe/Istanbul')).strftime('%d.%m.%Y %H:%M')
    return f"🔔 {reason}\n{row['district']} — {row['institution']}\n{row['name']}\nKurs no: {row['id']}\nBaşlangıç: {row['start']}\nBitiş: {row['end']}\nKontenjan (MEB): {row['quota']}\n{status}\nKontrol: {now}\nBaşvuruyu kontrol et: {APPLY}"

def main():
    if '--telegram-test' in sys.argv:
        send('✅ e-Yaygın kurs takipçisi Telegram bağlantısı çalışıyor.'); return 0
    report='--report' in sys.argv
    from playwright.sync_api import sync_playwright
    state=load(); state.setdefault('courses',{}); state.setdefault('errors',{})
    summary=[]
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True)
        # Deneme sorgusunda, kursun bilindiği Altındağ da kontrol için eklenir.
        for district in (DISTRICTS+['Altındağ'] if report else DISTRICTS):
            page=browser.new_page(locale='tr-TR')
            try:
                rows=query(page,district)
                print(f'{district}: {len(rows)} eşleşme')
                summary.append(f'✔️ {district}: {len(rows)} kurs' + ''.join(f"\n   • {r['institution']} | {r['start']} | {r['quota']}" for r in rows))
                previous=state['courses'].get(district,{})
                nextrows={}
                for row in rows:
                    key=row['id']; reason=notification(previous.get(key),row)
                    if reason and not report: send(message(reason,row))
                    nextrows[key]=row
                    state['courses'].setdefault(district,{})[key]=row; save(state)
                state['courses'][district]=nextrows
                state['errors'].pop(district,None); save(state)
            except Exception as exc:
                print(f'{district}: {type(exc).__name__}: {str(exc)[:250]}',file=sys.stderr)
                # Tanı için sayfanın görüntüsü ve HTML'i 'debug' klasörüne kaydedilir (Actions'ta indirilebilir).
                try:
                    os.makedirs('debug',exist_ok=True)
                    print(f'{district}: adres={page.url} başlık={page.title()!r}',file=sys.stderr)
                    page.screenshot(path=f'debug/{norm(district)}.png',full_page=True)
                    Path(f'debug/{norm(district)}.html').write_text(page.content(),encoding='utf-8')
                except Exception as dbg:
                    print(f'{district}: tanı kaydı alınamadı: {dbg}',file=sys.stderr)
                summary.append(f'❌ {district}: sorgu başarısız ({str(exc)[:120]})')
                count=state['errors'].get(district,0)+1
                state['errors'][district]=count; save(state)
                # 2. ve 12. hatada, sonra günde bir (96 çalıştırmada bir) uyarı.
                if not report and (count in (2,12) or count%96==0):
                    try: send(f'⚠️ e-Yaygın {district} sorgusu art arda {count} kez başarısız. Kontenjan durumu bilinmiyor. GitHub Actions kayıtlarını kontrol edin.')
                    except RuntimeError: pass
            finally: page.close()
        browser.close()
    # Günde bir kez tarih yazılır; depo 60 gün hareketsiz kalıp zamanlama durmasın diye.
    state['last_run_date']=datetime.now(ZoneInfo('Europe/Istanbul')).strftime('%Y-%m-%d'); save(state)
    if report:
        send('🧪 e-Yaygın deneme sorgusu\n'+'\n'.join(summary)+'\n(Bu bir denemedir; kurs bildirimi gönderilmedi.)')
    # MEB hatası Telegram ile bildirildiği için iş başarısız sayılmaz (GitHub e-posta yağmuru olmasın).
    return 0

if __name__=='__main__': sys.exit(main())
