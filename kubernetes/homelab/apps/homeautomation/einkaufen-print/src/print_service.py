#!/usr/bin/env python3
"""HTTP service to print a shopping list as A4 PDF via IPP (ipptool).

GET  /healthz -> 200 {"status":"ok"}
POST /print   -> JSON {"title":str,"items":[str,...]} -> 200 {"status":"ok"|"empty","job_id":N}
                                             or 502 {"error":str} if the print job fails

Env: PRINTER_URI (default ipp://drucker.lan/ipp/print)
     PORT        (default 8080)
Stdlib + cups-ipp-utils (ipptool).
"""
import json, os, shutil, subprocess, tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PW, PH = 595.27, 841.89          # A4 in pt
M, FS, LEAD, TITLE_FS = 50, 13, 20, 18
PRINTER_URI = os.environ.get("PRINTER_URI", "ipp://drucker.lan/ipp/print")
JOB_TEST = os.path.join(os.path.dirname(os.path.abspath(__file__)), "print-job.test")


def esc(s):
    return (s.encode("cp1252", "replace").decode("latin-1")
            .replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)"))


def build_pdf(title, lines):
    pages, cur = [], []
    y = PH - M
    for item in [title] + lines:
        if y < M + 2 * LEAD:
            pages.append(cur)
            cur, y = [], PH - M
        cur.append((item, y))
        y -= LEAD
    pages.append(cur)

    contents = []
    for page in pages:
        c = ""
        for j, (text, ty) in enumerate(page):
            fs = TITLE_FS if j == 0 else FS
            c += "BT /F1 %g Tf %g %g Td (%s) Tj ET\n" % (fs, M, ty, esc(text))
        contents.append(c)

    objs = []
    objs.append("<</Type/Catalog/Pages 2 0 R>>")
    objs.append("<</Type/Pages/Kids[3 0 R]/Count %d>>" % len(pages))
    objs.append("<</Type/Page/MediaBox[0 0 %g %g]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>" % (PW, PH))
    stream = "".join(contents)
    objs.append("<</Length %d>>stream\n%sendstream" % (len(stream), stream))
    objs.append("<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
    buf = "%PDF-1.4\n"
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(buf))
        buf += "%d 0 obj\n%s\nendobj\n" % (i, o)
    xref_pos = len(buf)
    buf += "xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    for off in offsets:
        buf += "%010d 00000 n \n" % off
    buf += "trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref_pos)
    return buf.encode("latin-1")


def ipp_print(pdf):
    """Submit PDF via ipptool; returns (job_id or None, detail)."""
    tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR", "/tmp/ipp"))
    try:
        pdf_path = os.path.join(tmp, "doc.pdf")
        with open(pdf_path, "wb") as f:
            f.write(pdf)
        cmd = ["ipptool", "-T", "25", "-tv",
               "-d", "printer_uri=" + PRINTER_URI,
               "-d", "user=einkaufen-print",
               "-d", "filetype=application/octet-stream",
               "-d", "filename=" + pdf_path,
               PRINTER_URI, JOB_TEST]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=35)
        job_id = None
        for line in r.stdout.splitlines():
            if "job-id (integer)" in line:
                job_id = line.rsplit("=", 1)[-1].strip()
        if "[PASS]" in r.stdout and job_id:
            return int(job_id), "IPP Print-Job accepted"
        detail = (r.stdout + r.stderr).strip()[-400:]
        return None, detail or "ipptool failed rc=%d" % r.returncode
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)

    def _json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/healthz":
            self._json(200, {"status": "ok"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/print":
            return self._json(404, {"error": "not found"})
        try:
            n = int(self.headers.get("Content-Length", 0))
            if n > 10_000_000:
                return self._json(413, {"error": "payload too large"})
            data = json.loads(self.rfile.read(n) or b"{}")
            items = [str(x) for x in data.get("items", []) if str(x).strip()]
            if not items:
                return self._json(200, {"status": "empty"})
            pdf = build_pdf(data.get("title", "Einkaufen"), items)
            job_id, detail = ipp_print(pdf)
            if job_id is None:
                return self._json(502, {"error": detail})
            print("Printed %d B PDF, job %s" % (len(pdf), job_id), flush=True)
            self._json(200, {"status": "ok", "job_id": job_id, "bytes": len(pdf)})
        except Exception as e:
            self._json(502, {"error": str(e)})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("listening on %d, printer %s" % (port, PRINTER_URI), flush=True)
    srv.serve_forever()
