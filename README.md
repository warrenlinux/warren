# Warren

Warren is an experimental Linux distribution built with
[Conary](https://github.com/warrenlinux/conary), the package manager behind rPath
Linux and Foresight Linux. Conary keeps packages in versioned repositories with
branches, and updates can be rolled back.

The name: "conery" is an old English word for a rabbit warren.

Warren and the Python 3 port of Conary were written with Claude, Anthropic's AI
model.

## Why another distribution

Warren exists to bring Conary back as something you can run. Foresight Linux,
the community distribution built on it, has ended, and Conary's own code stopped
at Python 2. Lance Haig packaged applications for Foresight, misses working that
way, and started Warren to have it again.

A package manager needs a distribution to prove that it works. Conary was made to
manage a whole system: it builds the packages, stores them and installs them.
Porting the client to Python 3 shows little until it can install a system that
boots, and update it.

What Conary does differently:

- **A repository keeps history.** Packages and their recipes are stored in
  versions and branches, as source code is. Every installed package names the
  repository and branch it came from.
- **Updates can be undone.** Conary records each update and can roll it back.
- **Updates carry only changes.** A client gets the differences between two
  versions. Local edits to configuration files are merged.
- **A group describes a system.** The whole image is one versioned package,
  `group-bootstrap`. Installing it gives the exact versions that were tested
  together.

The long-term goal is a distribution in which every package is built from source
with Conary's own tools. Fedora's packages are the starting point, and they are
replaced from the bottom up: first the toolchain, then the base system.

Warren is an experiment. For a computer you depend on, use an established
distribution.

## Status

Warren is a proof of concept. There is nothing to download or install yet.

What works, on aarch64:

- Conary and rMake, its build service, run on Python 3.
- 115 packages are built from source with rMake, each in a clean chroot. They
  are the toolchain (gcc, glibc, binutils and the libraries gcc needs), 27
  build tools such as perl, make, cmake and pytest, 31 base libraries such as
  xz, zstd, sqlite and OpenSSL, the shell and 13 core tools such as coreutils,
  grep and sed, the disk and login programs (PAM, util-linux, e2fsprogs,
  shadow-utils, sudo and OpenSSH), Python with two libraries, the 11
  Python modules that cloud-init uses, systemd and D-Bus, seven packages of base
  files, p11-kit, which reads the root certificates, and zlib-ng-compat,
  chrony, dhcpcd, pip and Warren's own service handlers.
- The base files are Warren's own: the release file, the system users, the
  directory tree, the service presets, the time zones, the root certificates and
  the settings for cryptography. The image has no repository file of Fedora. Its
  RPM database holds Fedora's public key, which a rollback to a capsule needs.
- The toolchain builds itself. The compiler that builds the other packages was
  built by an earlier Warren compiler. Upstream's test suites run during the
  build. The results and the tests that do not run are in
  [docs/build-notes.md](docs/build-notes.md).
- `group-bootstrap` installs a complete system into an empty root: 83 Fedora 45
  RPMs, wrapped as Conary packages ("capsules"), 83 of our own packages (glibc,
  the gcc libraries, base libraries, the shell, the core tools, the disk and
  login programs, systemd, Python and its modules, p11-kit, the base files, chrony and the service
  handlers), and Conary.
- The disk image made from that root boots under QEMU and Lima and checks its
  own package count. Logins with a key and with a password, `sudo`, `su` and the
  list of setuid programs are tested in the booted image. It looks up host names
  and sets its clock from the network.
- Packages can add users, directories and systemd services. Updates and
  removals of a service are tested on a running system.
- The repository server runs in a VM with PostgreSQL, gunicorn and nginx, over
  verified TLS. It has an encrypted off-site backup, and a restore has been
  tested.

What is missing:

- There is no installer and no desktop.
- There is no public package repository. The packages are named
  `repo.warrenlinux.org`, but no server answers there yet.
- Packages are not signed.
- There is no x86_64 build.
- Most of the image is still Fedora's binaries, among them the kernel, dracut
  and RPM.
- The packages built so far have no SELinux support. Eleven of them have it as a
  build option, which is off.

## Build it

The build runs on an Apple silicon Mac. It needs Docker (Colima is
used here), QEMU and [Lima](https://lima-vm.io), and network access to the Fedora mirrors.

Clone the four repositories next to each other:

    git clone https://github.com/warrenlinux/conary.git
    git clone https://github.com/warrenlinux/conary-policy.git
    git clone https://github.com/warrenlinux/rmake.git
    git clone https://github.com/warrenlinux/warren.git

Build Conary in its Fedora container (the first run also builds the container
image):

    cd conary
    devenv/run sh -c 'make -C conary/lib/ext &&
        make -C conary/lib elf.so filename_wrapper.so &&
        make -C conary constants.py'

Run the whole build, from fetching the RPMs to booting the image:

    cd ../warren
    ./run-proof.sh

It ends with `ALL STAGES PASSED`. A full run took about 10 minutes with the
local repository. The image is `work/image.raw`. In this mode every package
except Conary is a Fedora capsule.

The image with packages built from source needs the repository server in a VM:

    ./repo-vm.sh up
    ./run-proof.sh --repo hosted

The `source` stage needs the build tools that `commit-devel.sh` puts on the server.
The `group` stage needs our own builds of the packages in `image-sources.txt`.
There is no public copy of those, so this build cannot be repeated from a fresh
clone without building the toolchain first.

## How it fits together

| stage | what it does |
|-------|--------------|
| `fetch` | resolves and downloads the RPMs, records a SHA-256 for each |
| `recipes` | writes one Conary recipe per RPM |
| `repo` | commits and builds every recipe into the repository |
| `conary` | builds Conary from the sibling checkout |
| `source` | commits Conary for the build chroots and builds zlib-ng-compat for the Fedora label with rMake (hosted repository only) |
| `group` | builds `group-bootstrap` with dependency checks on; `image-sources.txt` names our packages that replace capsules (hosted repository only) |
| `root` | installs the group into an empty root and checks it |
| `image` | makes a bootable GPT disk image |
| `boot-qemu`, `boot-lima` | boot the image and check the result |

`build-source.sh` builds the packages of `recipes/` and commits them to the
server. It runs apart from `run-proof.sh`, one stage at a time:

| `STAGE=` | list | builds |
|----------|------|--------|
| `1` | `toolchain-stage1.txt` | the toolchain, with an earlier Warren toolchain |
| `2` | `toolchain-stage2.txt` | the toolchain again, with the one of stage 1 |
| `3` | `packages-stage3.txt` | the build tools, with the one of stage 2 |
| `test`, `release` | `services.txt` | service packages, first for the test label |

A package is built in a dry run before anything is committed.
`fedora-build-capsules.txt` lists the Fedora packages that a build of stage 3 or
a service package may use.

`./live-updates.sh` (hosted repository) boots a clone of the image and tries
updates of a test service on its running systemd.

`commit-test-group.sh` (hosted repository) makes `group-warren-test`,
`group-bootstrap` plus the service packages, on `repo.warrenlinux.org@warren:1-test`.
Its root, image and boot checks are options of `install-root.sh`, `make-image.sh`
and `boot-vm.sh`; the commands are in
[docs/build-notes.md](docs/build-notes.md), "Boot proof of the service
packages".

`./run-proof.sh --from STAGE` and `--only STAGE` run part of it. The details of
every stage are in [docs/build-notes.md](docs/build-notes.md).

## Tests

From the `conary` checkout:

    devenv/run sh -c 'cd /distro && python3 -m pytest -q tests'

## Licence

Copyright (c) 2026 Lance Haig. Licensed under the Apache License, Version 2.0
(see `LICENSE`), the same licence as Conary.

This repository holds only scripts, recipes and documentation. The Fedora RPMs
it fetches and the images it builds are generated into the gitignored `work/`
and are not part of it; they remain under their own licences. Fedora is a
trademark of Red Hat, Inc. This project is not affiliated with or endorsed by
Red Hat, the Fedora Project, SAS Institute Inc. or rPath.
