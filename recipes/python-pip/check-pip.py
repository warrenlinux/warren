"""Warren: tries the wheel of pip without a network.

  python3 check-pip.py WHEEL CERTIFICATE KEY

CERTIFICATE is for localhost and signed by itself.
"""
import http.server
import os
import ssl
import subprocess
import sys
import tempfile
import threading
import zipfile

BUNDLE = "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem"
# a module whose build runs in an environment that pip makes for it
PROJECT = {
    "pyproject.toml": '[build-system]\nrequires = []\n'
                      'build-backend = "backend"\nbackend-path = ["."]\n',
    "hello.py": "def main():\n    print('hello from the module')\n",
    "backend.py": '''import zipfile

FILES = {
    "hello.py": open("hello.py").read(),
    "hello-1.0.dist-info/METADATA": "Metadata-Version: 2.1\\nName: hello\\nVersion: 1.0\\n",
    "hello-1.0.dist-info/WHEEL":
        "Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n",
    "hello-1.0.dist-info/entry_points.txt": "[console_scripts]\\nhello = hello:main\\n",
}


def build_wheel(directory, config_settings=None, metadata_directory=None):
    name = "hello-1.0-py3-none-any.whl"
    record = "".join(f + ",,\\n" for f in FILES) + "hello-1.0.dist-info/RECORD,,\\n"
    with zipfile.ZipFile(directory + "/" + name, "w") as z:
        for f, text in FILES.items():
            z.writestr(f, text)
        z.writestr("hello-1.0.dist-info/RECORD", record)
    return name
''',
}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked += 1
        self.send_error(404)

    def log_message(self, *args):
        pass


def run(*command, ok=True):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("PIP_", "PYTHON"))
           and not k.lower().endswith("_proxy")}
    env["PIP_DISABLE_PIP_VERSION_CHECK"] = "1"
    p = subprocess.run(command, env=env, text=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, timeout=300)
    print("$ %s\n%s" % (" ".join(command), p.stdout), flush=True)
    if (p.returncode == 0) != ok:
        sys.exit("check-pip: exit status %d" % p.returncode)
    return p.stdout


def check_contents(wheel):
    with zipfile.ZipFile(wheel) as z:
        bad = [n for n in z.namelist() if n.endswith((".exe", ".pem"))]
        assert not bad, bad
        assert BUNDLE in z.read("pip/_vendor/certifi/core.py").decode()


def check_install(wheel, top):
    env = os.path.join(top, "env")
    python = os.path.join(env, "bin", "python")
    run(sys.executable, "-m", "venv", "--without-pip", env)
    # as ensurepip does: the wheel installs itself
    run(python, os.path.join(wheel, "pip"), "install", "--no-index", wheel)
    pip = os.path.join(env, "bin", "pip")
    project = os.path.join(top, "project")
    os.mkdir(project)
    for name, text in PROJECT.items():
        with open(os.path.join(project, name), "w") as f:
            f.write(text)
    run(pip, "install", "--no-index", project)
    hello = os.path.join(env, "bin", "hello")
    assert run(hello) == "hello from the module\n"
    assert "hello" in run(pip, "list")
    run(pip, "check")
    run(pip, "uninstall", "--yes", "hello")
    assert not os.path.exists(hello)
    return pip


def check_tls(pip, certificate, key):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(certificate, key)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked = 0
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    ask = [pip, "download", "--retries", "0", "--timeout", "20", "--no-cache-dir",
           "--index-url", "https://localhost:%d/" % server.server_port, "hello"]
    # the server has no such package: what counts is whether pip asks for it
    run(*ask, "--cert", certificate, ok=False)
    assert server.asked == 1, server.asked
    for more in ([], ["--use-deprecated", "legacy-certs"]):
        out = run(*ask, *more, ok=False)
        assert server.asked == 1, "a server with an unknown certificate was asked"
        assert "certificate" in out.lower(), out
    server.shutdown()


def main(wheel, certificate, key):
    wheel, certificate, key = map(os.path.abspath, (wheel, certificate, key))
    check_contents(wheel)
    with tempfile.TemporaryDirectory() as top:
        os.chdir(top)
        check_tls(check_install(wheel, top), certificate, key)
    print("check-pip: all checks passed")


if __name__ == "__main__":
    main(*sys.argv[1:])
