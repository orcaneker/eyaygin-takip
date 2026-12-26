# One-time local helper. Never prints the bot token.
import getpass, json, urllib.request
key=getpass.getpass('BotFather token (gizli): ')
try:
    with urllib.request.urlopen('https://api.telegram.org/bot'+key+'/getUpdates',timeout=20) as r:
        data=json.load(r)
    for update in data.get('result',[]):
        msg=update.get('message',{})
        chat=msg.get('chat',{})
        if chat.get('type')=='private' and msg.get('text','').startswith('/start'):
            print('Chat ID:',chat['id'],'Kullanıcı:',chat.get('first_name',''),chat.get('username',''))
except Exception:
    print('Telegram bağlantısı başarısız; token ve interneti kontrol edin.')
