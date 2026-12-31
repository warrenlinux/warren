"""The recipes of the Python modules and of the tools that build them: the checks
that they run, and what these find."""
import io
import os
import re
import struct
import subprocess
import sys
import zipfile

import pytest

from recipe_ast import attr, class_of, load_recipe, recorded_setup, stage_list

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECIPES = os.path.join(HERE, "recipes")
CHECK = os.path.join(RECIPES, "libyaml", "check-no-binaries.py")
MODULES = ["libyaml"] + [n for n, _ in stage_list("3") if re.match(
    "python3?-(?!pycryptodomex)", n)]
PE = b"MZ" + bytes(58) + struct.pack("<I", 64) + b"PE\0\0"


def run(*args, **kwargs):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True,
                          **kwargs)


def archive(name, data):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(name, data)
    return out.getvalue()


def test_the_modules_and_tools_are_all_here():
    assert len(MODULES) == 23


@pytest.mark.parametrize("name", MODULES)
def test_a_compiled_file_in_the_source_archive_fails_the_cook(name):
    with open(CHECK, "rb") as f, open(os.path.join(
            RECIPES, name, "check-no-binaries.py"), "rb") as g:
        assert f.read() == g.read()
    runs = [a[0] for n, a, _ in recorded_setup(load_recipe(name))[2] if n == "Run"]
    at = runs.index("python3 -I check-no-binaries.py src")
    assert re.match(r"mkdir src && tar -xzf \S+ -C src ", runs[1])
    # between the two only files that would fail are deleted
    assert all(r.startswith("rm ") for r in runs[2:at]) and at <= 3
    assert not any("build" in r for r in runs[:at])


@pytest.mark.parametrize("data, what", [
    (b"\x7fELF\2\1\1", "ELF"), (PE, "Windows program"),
    (b"!<arch>\nx", "archive of object files"), (b"\xcf\xfa\xed\xfe", "Mach-O"),
    (b"\0asm\1", "WebAssembly"), (b"\x1f\x8b\x08", "gzip"),
    (b"\x7a\x0e\r\n\0\0\0\0", "Python bytecode"),
    (archive("m/x.so", b"\x7fELF"), "a.txt!m/x.so: ELF"),
    (archive("w.whl", archive("y.exe", PE)), "a.txt!w.whl!y.exe: Windows"),
    (b"PK\3\4 cut off", "cannot be read"),
])
def test_compiled_files_are_found_by_content(tmp_path, data, what):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "a.txt").write_bytes(data)
    (tmp_path / "ok.py").write_text("pass\n")
    r = run(sys.executable, "-I", CHECK, tmp_path)
    assert r.returncode == 1 and "sub/a.txt" in r.stderr and what in r.stderr


@pytest.mark.parametrize("data", [
    b"", b"x = 1\n", b"MZ is a word", b"MZ" + bytes(80), b"PNG\r\n",
    b"#\n\r\ntext", archive("a.py", b"x = 1\n")])
def test_source_files_pass(tmp_path, data):
    (tmp_path / "a").write_bytes(data)
    r = run(sys.executable, "-I", CHECK, tmp_path)
    assert (r.returncode, r.stdout) == (
        0, "check-no-binaries: 1 files, nothing compiled\n"), r.stderr


def test_an_empty_or_absent_directory_fails(tmp_path):
    for d in (tmp_path, tmp_path / "absent"):
        assert run(sys.executable, "-I", CHECK, d).returncode == 1


@pytest.mark.parametrize("name", ["python3-pluggy", "python3-iniconfig",
                                  "python3-pytest", "python3-urllib3"])
def test_the_version_is_written_by_the_recipe(tmp_path, name):
    script = os.path.join(RECIPES, name, "set-version.py")
    (tmp_path / "p").mkdir()
    project = tmp_path / "pyproject.toml"
    project.write_text('[project]\nname = "p"\ndynamic = [\n  "version",\n]\n')
    r = run(sys.executable, "-I", script, tmp_path, "1.2.3", "p")
    assert r.returncode == 0, r.stderr
    assert project.read_text() == '[project]\nname = "p"\nversion = "1.2.3"\n'
    found = {}
    exec((tmp_path / "p" / "_version.py").read_text(), found)
    assert (found["version"], found["__version_tuple__"]) == ("1.2.3", (1, 2, 3))
    # a second time there is no place for it
    assert run(sys.executable, "-I", script, tmp_path, "1.2.3", "p").returncode


@pytest.mark.parametrize("name", ["python3-oauthlib", "python3-urllib3"])
def test_what_does_not_run_is_named_with_its_reason(name):
    _, _, calls = recorded_setup(load_recipe(name))
    command = next(a[0] for n, a, _ in calls if n == "Run" and "not-run.txt" in a[0])
    directory = os.path.join(RECIPES, name)
    with open(os.path.join(directory, "not-run.txt")) as f:
        lines = [x.rstrip("\n").split("\t") for x in f if not x.startswith("#")]
    assert lines and all(len(x) == 2 and all(x) and " " not in x[0] for x in lines)
    awk = re.search(r"\$\((awk .*) \.\./not-run\.txt\)", command)[1]
    r = run("sh", "-c", awk + " not-run.txt", cwd=directory)
    assert r.stdout.split() == [
        ("--deselect=" if "::" in t else "--ignore=") + t for t, _ in lines]


# as much of requests as check-tls.py uses
REQUESTS = """
import ssl, types, urllib.error, urllib.request
class SSLError(Exception): pass
exceptions = types.SimpleNamespace(SSLError=SSLError)
certs = types.SimpleNamespace(
    where=lambda: "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem")
class Session:
    def get(self, url, verify=None, timeout=None):
        c = ssl.create_default_context(cafile=verify or certs.where())
        if not CHECKS and not verify:
            c = ssl._create_unverified_context()
        try:
            r = urllib.request.urlopen(url, context=c, timeout=timeout)
        except urllib.error.URLError as e:
            raise SSLError(e)
        return types.SimpleNamespace(status_code=r.status)
"""


@pytest.mark.parametrize("checks, certifi, rc, said", [
    (True, False, 0, "unknown certificate refused"),
    (False, False, 1, "an unknown certificate was accepted"),
    (True, True, 1, "certifi is installed")])
def test_an_unknown_certificate_has_to_be_refused(tmp_path, checks, certifi, rc, said):
    (tmp_path / "requests.py").write_text("CHECKS = %r\n%s" % (checks, REQUESTS))
    if certifi:
        (tmp_path / "certifi.py").write_text("")
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                    "-days", "2", "-keyout", "key.pem", "-out", "cert.pem",
                    "-subj", "/CN=localhost", "-addext",
                    "subjectAltName=DNS:localhost"],
                   cwd=tmp_path, check=True, capture_output=True)
    env = {k: v for k, v in os.environ.items() if not k.lower().endswith("_proxy")}
    r = run(sys.executable, os.path.join(RECIPES, "python3-requests", "check-tls.py"),
            "cert.pem", "key.pem", cwd=tmp_path, env=dict(env, PYTHONPATH=tmp_path))
    assert r.returncode == rc and said in r.stdout + r.stderr, r.stderr


def test_requests_takes_the_certificates_of_ca_certificates():
    text = load_recipe("python3-requests")
    _, _, calls = recorded_setup(text)
    runs = [a[0] for n, a, _ in calls if n == "Run"]
    assert any("python3 check-tls.py cert.pem key.pem" in r for r in runs)
    assert ("Requires", ("ca-certificates:runtime", "%(site)s/requests/certs.py"),
            {}) in calls
    assert not [r for r in attr(class_of(text), "buildRequires") if r.startswith("python3-certifi:")]


def test_only_the_tests_that_need_httpbin_are_left_out():
    path = os.path.join(RECIPES, "python3-requests", "without_httpbin.py")
    found = {}
    with open(path) as f:
        exec(f.read(), found)

    class Item:
        def __init__(self, *names):
            self.fixturenames = names
    keep, one, two = Item("tmp_path"), Item("httpbin"), Item("x", "httpbin_secure")
    items, gone = [one, keep, two], []

    class Config:
        class hook:
            @staticmethod
            def pytest_deselected(items):
                gone.extend(items)
    found["pytest_collection_modifyitems"](Config, items)
    assert items == [keep] and gone == [one, two]
