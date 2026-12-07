import os, json, time, hmac
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
BASE=Path(__file__).resolve().parent
WEATHER=json.loads((BASE/'weather.json').read_text())
KEY=os.environ['WEATHER_API_KEY']
class Handler(BaseHTTPRequestHandler):
    def reply(self,code,data):
        body=json.dumps(data).encode(); self.send_response(code); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(body))); self.end_headers()
        try: self.wfile.write(body)
        except BrokenPipeError: pass
    def do_GET(self):
        u=urlsplit(self.path); q=parse_qs(u.query)
        if u.path=='/health': return self.reply(200,{'status':'ok'})
        if u.path not in ('/weather','/weather-error','/weather-slow','/weather-invalid'): return self.reply(404,{})
        if not hmac.compare_digest(self.headers.get('X-API-Key',''),KEY): return self.reply(401,{'error':'unauthorized'})
        if u.path=='/weather-error': return self.reply(503,{'error':'unavailable'})
        if u.path=='/weather-slow': time.sleep(4)
        if u.path=='/weather-invalid': return self.reply(200,{'unexpected':True})
        city=q.get('city',[''])[0]; data=WEATHER.get(city)
        return self.reply(200,data) if data else self.reply(404,{'error':'city unavailable'})
    def do_POST(self):
        if self.path=='/notify-error': return self.reply(503,{'error':'delivery failed'})
        if self.path=='/notify-reject': return self.reply(400,{'error':'rejected'})
        if self.path=='/notify-slow': time.sleep(4); return self.reply(503,{'error':'timeout scenario'})
        if self.path!='/notify': return self.reply(404,{})
        try:
            d=json.loads(self.rfile.read(int(self.headers.get('Content-Length','0')))); assert set(d)=={'transaction_id','city','amount_minor','currency','temperature_c','condition'}
            assert isinstance(d['amount_minor'],int) and isinstance(d['temperature_c'],(int,float)) and all(isinstance(d[k],str) for k in ('transaction_id','city','currency','condition'))
        except (ValueError,TypeError,AssertionError): return self.reply(400,{'error':'invalid payload'})
        from datetime import datetime,timezone
        with (BASE/'deliveries.jsonl').open('a') as f: f.write(json.dumps({'utc':datetime.now(timezone.utc).isoformat(),'payload':d})+'\n')
        self.reply(200,{'received':True})
if __name__=='__main__': ThreadingHTTPServer(('127.0.0.1',8766),Handler).serve_forever()
