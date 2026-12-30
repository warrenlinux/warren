"""dropped-packages.txt and core-packages.toml: the 97 Fedora source packages
of the image of 2026-12-30 are each built or dropped, and not both."""
import collections
import os

import build_order

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GROUPS = {"unused": 6, "rpm": 29, "selinux": 8, "option": 7, "cloud-init": 13,
          "other": 6}

# install-root.sh printed these for group-bootstrap=fc45_a327328166ee
FEDORA = set("""
PyYAML audit brotli checkpolicy cloud-init cracklib cryptsetup curl cyrus-sasl
dbus dbus-broker dhcpcd dracut fips-provider fsverity-utils fuse3 gnulib-l10n
gnupg2 gnutls ima-evm-utils inih kbd kernel krb5 libarchive libassuan libbpf
libbsd libcbor libevent libfido2 libgcrypt libgpg-error libidn2 libkcapi
libksba libmd libnsl2 libpsl libpwquality libretls libselinux libsemanage
libsepol libssh libtasn1 libtirpc libtomcrypt libtommath libtool libunistring
libusb1 libverto libxkbcommon libxml2 libyaml lua lvm2 mpdecimal netcat nettle
nghttp2 nghttp3 ngtcp2 npth openldap p11-kit pkgconf policycoreutils
publicsuffix-list python-attrs python-charset-normalizer python-configobj
python-distro python-idna python-jinja2 python-jsonpatch python-jsonpointer
python-jsonschema python-jsonschema-specifications python-markupsafe
python-oauthlib python-pip python-pycryptodomex python-referencing
python-requests python-rpds-py python-urllib3 python3.15 rpm rust-rpm-sequoia
setools systemd tpm2-tss userspace-rcu xfsprogs xkeyboard-config
""".split())
# Fedora's source package is in the image for a library or a runtime program;
# our build tool of the same name is on :1-devel
BOTH = {"libtool", "pkgconf"}


def read(text):
    """[(name, group, reason)] of the file; a malformed line is an error."""
    rows = []
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        fields = [f.strip() for f in line.split("|")]
        if len(fields) != 3 or not all(fields):
            raise ValueError("not NAME | GROUP | REASON: %r" % line)
        rows.append(tuple(fields))
    return rows


def dropped():
    with open(os.path.join(HERE, "dropped-packages.txt"),
              encoding="utf-8") as fh:
        return read(fh.read())


def packages():
    return build_order.load(os.path.join(HERE, "core-packages.toml"))["package"]


def test_the_reference_list_has_97_names():
    assert len(FEDORA) == 97


def test_each_of_the_97_is_built_or_dropped():
    names = {name for name, _, _ in dropped()}
    assert FEDORA - names - set(packages()) == set()
    assert names - FEDORA == set()


def test_no_package_is_built_and_dropped():
    names = {name for name, _, _ in dropped()}
    assert names & set(packages()) == BOTH
    assert all(packages()[n]["group"] == "build-tool" for n in BOTH)


def test_no_name_twice_and_the_groups_have_their_size():
    rows = dropped()
    assert len({name for name, _, _ in rows}) == len(rows) == 69
    assert collections.Counter(group for _, group, _ in rows) == GROUPS


def test_a_planned_package_is_one_of_the_97():
    planned = {n for n, p in packages().items() if p.get("planned")}
    assert planned <= FEDORA


def test_nothing_we_build_needs_a_dropped_package():
    names = {name for name, _, _ in dropped()} - BOTH
    for name, package in packages().items():
        assert not names & set(build_order.needs(package)), name


def test_a_line_without_a_reason_is_an_error():
    for line in ("a | rpm", "a | rpm | ", "a rpm why"):
        try:
            read(line)
        except ValueError:
            continue
        raise AssertionError(line)
