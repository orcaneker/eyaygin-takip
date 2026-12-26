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

def selection(page, label):
    # The public form exposes native select fields. Re-identify after postbacks.
    for item in page.locator('select:visible').all():
        if any(norm(x)==norm(label) for x in item.locator('option').all_text_contents()):
            return item
    return None

def choose(page, label, wait_for=None):
    for _ in range(30):
        elem = selection(page,label)
        if elem is not None: break
        page.wait_for_timeout(500)
    else: raise RuntimeError('Seçenek bulunamadı: '+label)
    options = elem.locator('option').all_text_contents()
    actual = next(s for s in options if norm(s)==norm(label))
    elem.select_option(label=actual.strip())
    if wait_for:
        for _ in range(30):
            if selection(page,wait_for) is not None: return
            page.wait_for_timeout(500)
        raise RuntimeError('İlçe listesi yüklenmedi.')
    page.wait_for_timeout(900)

def results(page, district):
    # Select a rendered data row, not the filter row or nested layout table.
    headers = ['kurs no','kurs adi','il','ilce','kurum']
    records = page.locator('tr:visible').evaluate_all('''rows => rows.map(r=>Array.from(r.children).filter(c=>['TD','TH'].includes(c.tagName)).map(c=>c.innerText.trim()))''')
    if not any(len(row)>=5 and [norm(s) for s in row[:5]]==headers for row in records):
        raise RuntimeError('Beklenen sonuç tablosu bulunamadı.')
    found=[]
    for cells in records:
        if len(cells)<11 or not re.fullmatch(r'\d+',cells[0].strip()): continue
        if norm(cells[2])!='ankara' or norm(cells[3])!=norm(district):
            raise RuntimeError('Sonuç il/ilçe filtresi doğrulanamadı.')
        if not course_match(cells[1]): continue
        found.append(dict(zip(['id','name','province','district','institution','mode','place','start','end','duration','quota'],cells[:11])))
    if not found:
        # Nonmatching rows can be legitimate if the site ignored the name filter.
        data_rows = [r for r in records if len(r)>=11 and re.fullmatch(r'\d+',r[0].strip())]
        if not data_rows and 'gosterilecek kayit bulunmamaktadir' not in norm(page.locator('body').inner_text()):
            raise RuntimeError('Boş sonuç doğrulanamadı.')
    return found

def query(page,district):
    page.goto(URL,wait_until='domcontentloaded',timeout=45000)
    choose(page,'Ankara',district)
    choose(page,district)
    # Find text field after the form label, excluding result grid filters.
    label=page.get_by_text(re.compile(r'^Kurs Adı\s*:?$')).first
    label.wait_for(state='visible',timeout=15000)
    field=label.locator("xpath=following::input[not(@type='hidden') and (not(@type) or @type='text')]")
    for candidate in field.all():
        if candidate.is_visible() and candidate.is_editable():
            candidate.fill('Ücretli Öğretmenler'); break
    else: raise RuntimeError('Kurs adı alanı bulunamadı.')
    buttons=page.locator('input[type=submit]:visible, input[type=button]:visible, button:visible, a:visible')
    target=None
    for b in buttons.all():
        val=b.get_attribute('value') or b.inner_text()
        if norm(val)=='kurslari listele': target=b; break
    if target is None:
        target=page.get_by_text('Kursları Listele',exact=True).first
    # Do not interpret initial empty grid as a successful query.
    with page.expect_response(lambda r: 'e-yaygin.meb.gov.tr' in r.url and r.request.method=='POST',timeout=30000) as response:
        target.click(timeout=15000)
    r=response.value
    if not r.ok: raise RuntimeError('MEB sorgu yanıtı başarısız.')
    r.finished()
    page.wait_for_load_state('domcontentloaded',timeout=30000)
    page.wait_for_timeout(2000)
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
    if m: return max(0,int(m.group(2))-int(m.group(1)))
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
        for district in DISTRICTS:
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
