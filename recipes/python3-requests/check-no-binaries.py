#!/usr/bin/python3 -I
"""Warren: fail when a source tree holds something that was compiled elsewhere.

  check-no-binaries.py DIRECTORY

One file, copied into each recipe directory that runs it (build-source.sh takes
recipes/NAME only).  Every file is judged by its first bytes, whatever its name
is, and so is every file inside a zip archive (a wheel is one).  Any other kind
of packed file fails too, because its content is not looked at.  A recipe that
does not need such a file removes it by name before the check.
"""
import io
import os
import stat
import sys
import zipfile

MAGIC = [
    (b"\x7fELF", "ELF"),
    (b"!<arch>\n", "archive of object files"),
    (b"!<thin>\n", "archive of object files"),
    (b"\0asm", "WebAssembly"),
    (b"BC\xc0\xde", "LLVM bitcode"),
    # Mach-O, and Java classes, which have the magic of a universal Mach-O
    (b"\xfe\xed\xfa\xce", "Mach-O"), (b"\xfe\xed\xfa\xcf", "Mach-O"),
    (b"\xce\xfa\xed\xfe", "Mach-O"), (b"\xcf\xfa\xed\xfe", "Mach-O"),
    (b"\xca\xfe\xba\xbe", "Mach-O or Java class"),
    (b"\x1f\x8b", "gzip"), (b"BZh", "bzip2"), (b"\xfd7zXZ\0", "xz"),
    (b"\x28\xb5\x2f\xfd", "zstd"), (b"7z\xbc\xaf\x27\x1c", "7-zip"),
]


def kind(data):
    """What `data`, the content of a file, is; None for a source file."""
    for magic, name in MAGIC:
        if data.startswith(magic):
            return name
    if data.startswith(b"MZ"):
        # text can start with MZ; a program names the place of its PE header
        at = int.from_bytes(data[60:64], "little")
        if data[at:at + 4] == b"PE\0\0":
            return "Windows program"
    # Python bytecode: two bytes of version, CR LF, and flags that are 0 to 3
    if data[2:4] == b"\r\n" and data[4:8] in (
            b"\0\0\0\0", b"\1\0\0\0", b"\3\0\0\0"):
        return "Python bytecode"
    return None


def findings(data, name):
    """[(name, kind)] of `data` and, for a zip archive, of what is in it."""
    if data.startswith(b"PK\3\4"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                return [hit for member in archive.infolist() if not member.is_dir()
                        for hit in findings(archive.read(member),
                                            "%s!%s" % (name, member.filename))]
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
            return [(name, "zip archive that cannot be read: %s" % e)]
    found = kind(data)
    return [(name, found)] if found else []


def main(args):
    if len(args) != 1 or not os.path.isdir(args[0]):
        sys.exit("usage: check-no-binaries.py DIRECTORY")
    def fail(error):
        raise error
    count, bad = 0, []
    for directory, _, names in os.walk(args[0], onerror=fail):
        for name in names:
            path = os.path.join(directory, name)
            if not stat.S_ISREG(os.lstat(path).st_mode):
                continue
            count += 1
            with open(path, "rb") as f:
                bad += findings(f.read(), os.path.relpath(path, args[0]))
    for name, found in sorted(bad):
        print("check-no-binaries: %s: %s" % (name, found), file=sys.stderr)
    if not count:
        sys.exit("check-no-binaries: no file in %s" % args[0])
    if bad:
        sys.exit("check-no-binaries: %d compiled or packed files" % len(bad))
    print("check-no-binaries: %d files, nothing compiled" % count)


if __name__ == "__main__":
    main(sys.argv[1:])
