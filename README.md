# e-Yaygın kurs takipçisi — v1.1

Ankara'da Yenimahalle, Keçiören, Çankaya ve Gölbaşı için MEB'in herkese açık kurs listesinde
"Ücretli Öğretmenler İçin Özel Eğitim Uygulamaları" kursunu 15 dakikada bir kontrol eder,
değişiklikte Telegram'a mesaj gönderir. e-Devlet şifresi kullanmaz, başvuru yapmaz.

## v1.1 değişiklikleri
- Kontrol aralığı 15 dakika (7, 22, 37, 52. dakikalar).
- "Run workflow" ekranında üç seçenek: telegram-test, deneme-sorgusu, normal.
  deneme-sorgusu dört ilçenin sonucunu tek mesajla Telegram'a özetler; kurs bildirimi göndermez.
- "35/35" gibi değerler kayıtlı/kontenjan olarak okunur, boş yer tahmini hesaplanır.
- Kontenjan dolarken her değişimde mesaj atılmaz; yalnız yeni kurs veya boş yer açılınca bildirim gider.
- MEB sorgusu başarısız olursa GitHub iş "başarısız" sayılmaz (e-posta yağmuru olmaz);
  uyarı Telegram'a 2. ve 12. hatada, sonra günde bir gider.
- state.json günde en az bir kez güncellenir; depo 60 gün hareketsiz kalıp zamanlama durmaz.
- Playwright kurulumu --with-deps ile, pip önbellekli.

## Kurulum özeti
1. Repo: github.com/new, Public, dosyaları köke yükleyin (.github klasörü dahil).
2. Settings > Secrets and variables > Actions: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
3. Actions > e-Yaygın kurs takibi > Run workflow > telegram-test.
4. Run workflow > deneme-sorgusu; gelen özeti MEB sayfasında elle gördüğünüzle karşılaştırın.
5. Sonrası otomatik. Durdurmak için Actions'ta Disable workflow.

Canlı MEB sorgusu henüz test edilmedi; sayfa yapısı farklıysa monitor.py uyarlanmalıdır.
