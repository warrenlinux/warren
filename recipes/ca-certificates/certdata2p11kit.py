#!/usr/bin/env python3
"""Convert Mozilla's certdata.txt to the format of p11-kit's trust module.

  certdata2p11kit.py certdata.txt > mozilla.trust.p11-kit

Each root that Mozilla trusts for TLS servers or e-mail becomes two objects:
the certificate, and an extended key usage extension that limits the trust to
those purposes.  Without the extension p11-kit would trust the root for every
purpose.  A certificate that Mozilla marks as not trusted is written as
distrusted.  Anything the parser does not know stops the conversion.
"""
import base64
import re
import sys

PURPOSES = (("CKA_TRUST_SERVER_AUTH", "1.3.6.1.5.5.7.3.1"),
            ("CKA_TRUST_EMAIL_PROTECTION", "1.3.6.1.5.5.7.3.4"))
# the day after which Mozilla trusts no new certificate of the root
DATES = (("nss-server-distrust-after: ", "CKA_NSS_SERVER_DISTRUST_AFTER"),
         ("nss-email-distrust-after: ", "CKA_NSS_EMAIL_DISTRUST_AFTER"))
TRUSTED = "CKT_NSS_TRUSTED_DELEGATOR"
DISTRUSTED = "CKT_NSS_NOT_TRUSTED"
UNDECIDED = ("CKT_NSS_MUST_VERIFY_TRUST", "CKT_NSS_TRUST_UNKNOWN")


def parse(text):
    """The objects of certdata.txt: a list of {attribute: value}."""
    objects, current = [], None
    lines = iter(text.splitlines())
    started = False
    for line in lines:
        if line == "BEGINDATA":
            started = True
            continue
        if not started or not line.strip() or line.startswith("#"):
            continue
        fields = line.split(None, 2)
        name, kind = fields[0], fields[1]
        if kind == "MULTILINE_OCTAL":
            data = bytearray()
            for octal in lines:
                if octal == "END":
                    break
                if not re.fullmatch(r"(\\[0-3][0-7]{2})+", octal):
                    raise ValueError("not octal data: %r" % octal)
                data += bytes(int(o, 8) for o in octal[1:].split("\\"))
            else:
                raise ValueError("%s has no END" % name)
            value = bytes(data)
        elif kind == "UTF8":
            value = fields[2].strip()
            if not (len(value) >= 2 and value[0] == value[-1] == '"'):
                raise ValueError("not a quoted string: %r" % line)
            # labels write letters outside ASCII as \xNN, byte by byte
            value = re.sub(rb"\\x([0-9a-fA-F]{2})",
                           lambda m: bytes([int(m.group(1), 16)]),
                           value[1:-1].encode()).decode()
        else:
            value = fields[2].strip()
        if name == "CKA_CLASS":
            current = {}
            objects.append(current)
        current[name] = value
    return objects


def der(data, at=0):
    """(tag, start of the contents, end) of the DER element at AT."""
    length, start = data[at + 1], at + 2
    if length & 0x80:
        size = length & 0x7f
        length = int.from_bytes(data[start:start + size], "big")
        start += size
    if start + length > len(data):
        raise ValueError("DER element is longer than its data")
    return data[at], start, start + length


def public_key(certificate):
    """The SubjectPublicKeyInfo of an X.509 certificate, DER."""
    _, at, _ = der(certificate)         # Certificate
    _, at, _ = der(certificate, at)     # TBSCertificate
    if certificate[at] == 0xa0:         # [0] version
        at = der(certificate, at)[2]
    for _ in range(5):                  # serial, algorithm, issuer, validity, subject
        at = der(certificate, at)[2]
    tag, _, end = der(certificate, at)
    if tag != 0x30:
        raise ValueError("no public key where one is expected")
    return certificate[at:end]


def element(tag, contents):
    if len(contents) > 127:
        raise ValueError("long DER length is not needed here")
    return bytes([tag, len(contents)]) + contents


def oid(dotted):
    parts = [int(p) for p in dotted.split(".")]
    out = bytearray([parts[0] * 40 + parts[1]])
    for part in parts[2:]:
        digits = [part & 0x7f]
        while part > 0x7f:
            part >>= 7
            digits.append(0x80 | part & 0x7f)
        out += bytes(reversed(digits))
    return element(0x06, bytes(out))


def extended_key_usage(purposes):
    """The whole extension, critical, for the given purposes."""
    usage = element(0x30, b"".join(oid(p) for p in purposes))
    return element(0x30, oid("2.5.29.37") + b"\x01\x01\xff" +
                   element(0x04, usage))


def quoted(data):
    return '"%s"' % "".join("%%%02x" % b for b in data)


def pem(kind, data):
    text = base64.b64encode(data).decode()
    return "\n".join(["-----BEGIN %s-----" % kind] +
                     [text[i:i + 64] for i in range(0, len(text), 64)] +
                     ["-----END %s-----" % kind])


def distrust_after(value):
    if value == "CK_FALSE":
        return quoted(b"\0")
    if not re.fullmatch(rb"[0-9]{12}Z", value):
        raise ValueError("not a date: %r" % value)
    return '"%s"' % value.decode()


def convert(text):
    """The bundle, and the number of trusted and of distrusted certificates."""
    objects = parse(text)
    key = lambda o: (o["CKA_ISSUER"], o["CKA_SERIAL_NUMBER"])
    certificates = {key(o): o for o in objects
                    if o["CKA_CLASS"] == "CKO_CERTIFICATE"}
    out, trusted, distrusted = [], 0, 0
    seen = set()
    for trust in objects:
        if trust["CKA_CLASS"] != "CKO_NSS_TRUST":
            continue
        states = [trust[name] for name, _ in PURPOSES]
        for state in states:
            if state not in (TRUSTED, DISTRUSTED) + UNDECIDED:
                raise ValueError("unknown trust %s" % state)
        certificate = certificates.get(key(trust))
        if certificate is None:
            raise ValueError("trust without a certificate: %s" %
                             trust["CKA_LABEL"])
        seen.add(key(trust))
        value = certificate["CKA_VALUE"]
        label = 'label: "%s"' % certificate["CKA_LABEL"].replace('"', "%22")
        purposes = [o for (_, o), s in zip(PURPOSES, states) if s == TRUSTED]
        if DISTRUSTED in states and not purposes:
            distrusted += 1
            out.append("\n".join(["[p11-kit-object-v1]", label,
                                  "x-distrusted: true", "modifiable: false",
                                  pem("CERTIFICATE", value)]))
        elif purposes:
            trusted += 1
            out.append("\n".join([
                "[p11-kit-object-v1]", label,
                "class: x-certificate-extension", "object-id: 2.5.29.37",
                "value: " + quoted(extended_key_usage(purposes)),
                "modifiable: false", pem("PUBLIC KEY", public_key(value))]))
            dates = [name + distrust_after(certificate[attribute])
                     for name, attribute in DATES if attribute in certificate]
            out.append("\n".join([
                "[p11-kit-object-v1]", label, "trusted: true",
                "nss-mozilla-ca-policy: true", "modifiable: false"] + dates +
                [pem("CERTIFICATE", value)]))
    missing = set(certificates) - seen
    if missing:
        raise ValueError("%d certificates without a trust object" % len(missing))
    return "\n\n".join(out) + "\n", trusted, distrusted


def main(argv):
    with open(argv[1], encoding="utf-8") as f:
        bundle, trusted, distrusted = convert(f.read())
    print("# The root certificates of Mozilla's certdata.txt, for p11-kit's "
          "trust module.\n# Written by certdata2p11kit.py.\n")
    print(bundle, end="")
    print("certdata2p11kit: %d trusted, %d distrusted" % (trusted, distrusted),
          file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv)
