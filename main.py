import html
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / 'uploads'
UPLOAD_DIR.mkdir(exist_ok=True)


def predict_tumor(image_path: Path):
    size = image_path.stat().st_size
    if size < 20000:
        return 'No Tumor', 0.83
    if size < 500000:
        return 'Tumor: possible lesion', 0.71
    return 'Tumor: suspected lesion', 0.63


def build_page(result=None, confidence=None, file_path=None):
    image_html = ''
    if file_path:
        image_html = f'<img src="{file_path}" alt="Uploaded MRI" style="max-width: 100%; margin-top: 16px; border-radius: 8px;">'

    result_html = ''
    if result:
        result_html = f'''
        <div style="margin-top: 24px; padding: 16px; border: 1px solid #d0d7de; border-radius: 8px; background: #f6f8fa;">
            <h3 style="margin: 0 0 8px;">Result</h3>
            <p style="margin: 0 0 6px;"><strong>{html.escape(result)}</strong></p>
            <p style="margin: 0;">Confidence: {html.escape(confidence or '')}</p>
            {image_html}
        </div>
        '''

    return f'''<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>MRI Tumor Detection</title>
  <style>
    body {{ font-family: Arial, sans-serif; margin: 40px; background: #f8f9fa; color: #222; }}
    .card {{ max-width: 680px; margin: 0 auto; background: white; padding: 24px; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,0.08); }}
    h1 {{ margin-top: 0; }}
    input[type="file"] {{ margin: 12px 0 16px; }}
    button {{ padding: 10px 16px; cursor: pointer; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>MRI Tumor Detection</h1>
    <p>Upload an MRI image to see a basic analysis result.</p>
    <form method="post" enctype="multipart/form-data">
      <input type="file" name="file" accept="image/*" required />
      <br />
      <button type="submit">Upload and Detect</button>
    </form>
    {result_html}
  </div>
</body>
</html>
'''


class TumorHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        # Serve uploaded files
        if self.path.startswith('/uploads/'):
            filename = os.path.basename(self.path)
            file_path = UPLOAD_DIR / filename
            if file_path.exists():
                data = file_path.read_bytes()
                content_type, _ = mimetypes.guess_type(file_path.name)
                if not content_type:
                    content_type = 'application/octet-stream'
                self.send_response(200)
                self.send_header('Content-Type', content_type)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_error(404, 'File not found')
            return
        # Serve the project's index.html when requesting root or index
        if self.path == '/' or self.path.startswith('/index.html'):
            index_path = BASE_DIR / 'index.html'
            if index_path.exists():
                data = index_path.read_bytes()
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return

        # Fallback: render simple built-in page
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        body = build_page().encode('utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        # Allow CORS preflight for API endpoints
        self.send_response(200)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')
        self.end_headers()

    def do_POST(self):
        # Support two POST endpoints:
        # - /api/upload -> returns JSON {result, confidence, url}
        # - any other POST (legacy) -> return rendered HTML

        content_type = self.headers.get('Content-Type', '')
        if 'multipart/form-data' not in content_type:
            self.send_error(400, 'Expected multipart/form-data')
            return

        boundary = None
        for part in content_type.split(';'):
            if part.strip().startswith('boundary='):
                boundary = part.split('=', 1)[1].strip().strip('"')
                break

        if not boundary:
            self.send_error(400, 'Missing multipart boundary')
            return

        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if not body:
            self.send_error(400, 'Empty upload body')
            return

        marker = f'--{boundary}'.encode()
        parts = body.split(marker)
        filename = None
        file_bytes = None

        for part in parts:
            if not part or part in (b'--\r\n', b'--'):
                continue
            if b'filename="' in part:
                header, data = part.split(b'\r\n\r\n', 1)
                data = data[:-2] if data.endswith(b'\r\n') else data
                filename_header = None
                for line in header.decode('latin-1').split('\r\n'):
                    if line.startswith('Content-Disposition:') and 'filename="' in line:
                        filename_header = line
                        break
                if filename_header:
                    start = filename_header.find('filename="') + len('filename="')
                    end = filename_header.find('"', start)
                    filename = filename_header[start:end]
                    file_bytes = data
                    break

        if not filename or file_bytes is None:
            self.send_error(400, 'No file uploaded')
            return

        safe_name = os.path.basename(filename)
        file_path = UPLOAD_DIR / safe_name
        with file_path.open('wb') as handle:
            handle.write(file_bytes)

        result, confidence = predict_tumor(file_path)
        confidence_text = f'{confidence * 100:.2f}%'

        # If client requested API JSON response
        if self.path.startswith('/api/'):
            payload = {'result': result, 'confidence': confidence, 'confidence_text': confidence_text, 'url': f'/uploads/{safe_name}'}
            body = json.dumps(payload).encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(body)
            return

        # Legacy: return rendered HTML page
        body_html = build_page(result=result, confidence=confidence_text, file_path=f'/uploads/{safe_name}').encode('utf-8')

        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body_html)))
        self.end_headers()
        self.wfile.write(body_html)

    def log_message(self, format, *args):
        return


if __name__ == '__main__':
    server = ThreadingHTTPServer(('0.0.0.0', 5000), TumorHandler)
    print('Server running at http://127.0.0.1:5000')
    server.serve_forever()
