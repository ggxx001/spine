import io, os, sys, importlib.util
spec = importlib.util.spec_from_file_location("svc", os.path.join(os.getcwd(), "反射服务.py"))
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
m.TOKEN = "e2e-token"
class H(m.H):
    def __init__(self, headers):
        self.headers = headers; self.path = "/healthz"; self.client_address = ("127.0.0.1", 1)
        self.rfile = io.BytesIO(b'{"op":"__nope__"}'); self.wfile = io.BytesIO(); self.code = None
    def _send(self, obj, code=200, headers=None):
        self.code = code
    def log_message(self, *a, **k):
        pass
a = H({}); a.do_POST(); print("NOAUTH", a.code)
b = H({"Authorization": "Bearer e2e-token"}); b.do_POST(); print("TOK", b.code)
