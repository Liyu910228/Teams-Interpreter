import io
import json
import tempfile
import threading
import unittest
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import custom_models as custom
import engine


class Endpoints(unittest.TestCase):
    def test_validation(self):
        config = dict(url="https://example.org/api/v1/", key="", model="test")
        self.assertEqual(custom.endpoint("chat", config), "https://example.org/api/v1/chat/completions")
        for url in ["http://example.org", "https://user@host/", "https://host/?key=x", "file:///x"]:
            with self.assertRaises(ValueError):
                custom.endpoint("chat", dict(config, url=url))

    def test_storage(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/"models.bin"
            data = {"active":"a","profiles":{"a":{"chat":dict(url="https://example.org",key="fixture-secret",model="demo")}}}
            custom.save(path, data)
            self.assertNotIn(b"fixture-secret", path.read_bytes())
            self.assertEqual(custom.load(path),data)

    def test_local_pipeline(self):
        calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_POST(self):
                payload = self.rfile.read(int(self.headers['Content-Length']))
                calls.append((self.path,self.headers.get("Authorization"),payload))
                if "/invalid/" in self.path:
                    self.send_response(307)
                    self.send_header("Location","/should-not-follow")
                    self.end_headers()
                    return
                if self.path.endswith("transcriptions"):
                    out = json.dumps({"text":"下午好","language":"zh"}).encode()
                elif self.path.endswith("completions"):
                    out = json.dumps({"choices":[{"message":{"content":"下晝好"}}]}).encode()
                elif self.path.endswith("speech"):
                    out = io.BytesIO()
                    with wave.open(out,"wb") as f:
                        f.setparams((1,2,24000,0,"NONE",""))
                        f.writeframes(bytes([0,1])*2400)
                    out = out.getvalue()
                else:
                    self.send_response(307)
                    self.send_header("Location","/should-not-follow")
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(out)
        server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url=f"http://127.0.0.1:{server.server_port}/v1"
        routes={k:dict(model="demo-"+k,key=k,url=url,yue="sample") for k in custom.STAGES}
        leg=engine.Leg(None,"builtin",None,{"name":"test"},"yue","Rocky",threading.Event(),Mock(),routes=routes)
        seg=custom.Segmenter()
        for _ in range(16):
            self.assertIsNone(seg.push(bytes(1600)))
        seg.push(bytes([0,12])*800)
        for _ in range(10):
            part=seg.push(bytes(1600))
        leg.segments.put(part)
        workers=[threading.Thread(target=fn,daemon=True) for fn in (leg.recognize_segments,leg.interpret)]
        for t in workers:t.start()
        try:
            _, pcm, hz=leg.play_queue.get(timeout=5)
            self.assertEqual((len(pcm),hz),(4800,24000))
        finally:
            leg.stop.set()
            for t in workers:t.join(1)
        self.assertEqual([c[1] for c in calls],["Bearer asr","Bearer chat","Bearer tts"])
        self.assertIn(b"RIFF",calls[0][2])
        self.assertEqual(json.loads(calls[2][2])["input"],"下晝好")
        self.assertEqual(json.loads(calls[2][2])["voice"],"sample")
        with self.assertRaises(ValueError):
            custom.call("chat",dict(routes["chat"],url=url+"/invalid"),{})
        self.assertEqual(len(calls),4)


if __name__ == "__main__":
    unittest.main()
