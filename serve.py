import http.server
import os

os.chdir("/Users/gporcaro/GiulianaPorcaro")
handler = http.server.SimpleHTTPRequestHandler
httpd = http.server.HTTPServer(("", 8060), handler)
print("Serving GiulianaPorcaro on port 8060")
httpd.serve_forever()
