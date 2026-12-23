import json, os, sys, webbrowser
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from settings import WORKSPACES
from engine import handle
from view import PAGE

class Handler(BaseHTTPRequestHandler):
    def send_data(self,status,data,mime="application/json"):
        raw=data.encode() if mime=="text/html" else json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Frame-Options","DENY")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path!="/" or self.headers.get("Host")!=self.server.host:
            return self.send_data(404,{})
        self.send_data(200,PAGE,"text/html")

    def do_POST(self):
        if self.path!="/api" or self.headers.get("Host")!=self.server.host or self.headers.get("Origin")!="http://"+self.server.host or self.headers.get("Content-Type")!="application/json":
            return self.send_data(403,{})
        try:
            n=int(self.headers.get("Content-Length","0"))
            if not 0<n<=1000000:
                raise ValueError("Request size invalid")
            data=json.loads(self.rfile.read(n))
            data.setdefault("space",WORKSPACES[0])
            result=handle(self.server.db,data)
            result["provider"]=os.getenv("AI_ORIGIN") or {"ollama":"http://127.0.0.1:11434","openai":"https://api.openai.com"}.get(os.getenv("AI_PROVIDER","ollama"),"unknown")
            self.send_data(200,result)
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            self.send_data(400,dict(error=str(e)))
        except Exception:
            self.send_data(502,dict(error="Request failed. Check the provider or database."))

def create(db):
    server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
    server.host=f"127.0.0.1:{server.server_port}"
    server.db=db
    return server

if __name__=="__main__":
    with create(Path(__file__).with_name("local.sqlite")) as server:
        url="http://"+server.host
        print(url,flush=True)
        if "--no-browser" not in sys.argv:
            webbrowser.open(url)
        server.serve_forever()
