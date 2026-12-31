"""Warren: requests refuses a server whose certificate nobody here has signed.

  python3 check-tls.py CERTIFICATE KEY

CERTIFICATE is for localhost and signed by itself.  A server with it runs on
127.0.0.1.  With the certificates of ca-certificates the request has to fail;
the control, which trusts CERTIFICATE by name, has to succeed.
"""
import http.server
import importlib.util
import ssl
import sys
import threading

import requests

BUNDLE = "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


def main(certificate, key):
    assert importlib.util.find_spec("certifi") is None, "certifi is installed"
    assert requests.certs.where() == BUNDLE, requests.certs.where()
    count = ssl.create_default_context(cafile=BUNDLE).cert_store_stats()["x509_ca"]
    assert count > 50, "%s has %d certificates" % (BUNDLE, count)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = "https://localhost:%d/" % server.server_port
    session = requests.Session()
    # no proxy and no REQUESTS_CA_BUNDLE of the environment
    session.trust_env = False
    assert session.get(url, verify=certificate, timeout=20).status_code == 200
    try:
        session.get(url, timeout=20)
    except requests.exceptions.SSLError as e:
        assert "CERTIFICATE_VERIFY_FAILED" in str(e), e
    else:
        sys.exit("check-tls: a server with an unknown certificate was accepted")
    server.shutdown()
    print("check-tls: unknown certificate refused, %d trusted ones" % count)


if __name__ == "__main__":
    main(*sys.argv[1:])
