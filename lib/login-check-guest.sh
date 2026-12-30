#!/bin/bash
# The guest side of `BOOT_LOGIN_CHECK=1 boot-vm.sh lima`: who can log in to the
# image, and which programs run as root for another user.  Runs as root in a
# throwaway VM, never anywhere else: it makes two users, gives root a password
# and lets sshd ask for passwords.
#
# It takes want, verdict and record from live-updates-guest.sh next to it, so
# each check prints "CHECK OK name: detail" or "CHECK FAIL name: reasons
# (detail)".  It ends with "PHASE login END".  A check that something is refused
# has a control next to it that the same way in works for someone who may use it.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=lib/live-updates-guest.sh
. "$HERE/live-updates-guest.sh"

ROOT=${ROOT:-}
KEYS=$HERE/keys
ADMIN=logintest-admin
PLAIN=logintest-plain
# of this throwaway VM only
RIGHT='correct horse 7 battery'
WRONG='wrong horse 7 battery'

# every program that runs as another user than the one who starts it
SETUID="4511 root:root /usr/bin/sudo
4711 root:root /usr/bin/chfn
4711 root:root /usr/bin/chsh
4755 root:root /usr/bin/chage
4755 root:root /usr/bin/gpasswd
4755 root:root /usr/bin/mount
4755 root:root /usr/bin/newgidmap
4755 root:root /usr/bin/newgrp
4755 root:root /usr/bin/newuidmap
4755 root:root /usr/bin/pam_timestamp_check
4755 root:root /usr/bin/passwd
4755 root:root /usr/bin/su
4755 root:root /usr/bin/umount
4755 root:root /usr/bin/unix_chkpwd"

setuid_found() {
    find "$ROOT/" -xdev -perm /6000 -type f -printf '%m %u:%g /%P\n' | sort
}
setuid_programs() {
    local found
    found=$(setuid_found)
    want "the list differs: $(diff <(echo "$SETUID") <(echo "$found") | grep '^[<>]' | tr '\n' ';')" \
        is "$found" "$SETUID"
    verdict setuid-programs "$(grep -c . <<< "$found") programs, owner and mode as listed"
}

# the PAM files in force: one in /etc hides the one of that name in /usr/lib
pam_services() {
    local file
    for file in "$ROOT"/etc/pam.d/* "$ROOT"/usr/lib/pam.d/*; do
        [ -f "$file" ] || continue
        [[ $file == "$ROOT"/etc/* || ! -e $ROOT/etc/pam.d/${file##*/} ]] || continue
        printf '%s\n' "$file"
    done
}
# every module they name is there ("-" marks one that may be missing), and
# authselect is not
pam_files() {
    local module missing=
    while read -r module; do
        [ -e "$ROOT/usr/lib64/security/$module" ] || missing="$missing $module"
    done < <(pam_services | xargs -r -d '\n' grep -hE '^[^#-]' |
        grep -oE 'pam_[a-z0-9_]+\.so' | sort -u)
    want "missing modules:$missing" is "$missing" ""
    want "no system-auth" test -f "$ROOT/etc/pam.d/system-auth"
    want "system-auth is a link" test ! -L "$ROOT/etc/pam.d/system-auth"
    want "authselect is there" absent "$ROOT/etc/authselect"
    verdict pam-files "plain files, every module exists"
}

sshd_service() {
    record sshd-service systemctl status --no-pager sshd.service
    want "sshd is not enabled" systemctl is-enabled sshd.service
    want "sshd is not active" systemctl is-active sshd.service
    want "no user sshd" getent passwd sshd
    want "no host key" test -s /etc/ssh/ssh_host_ed25519_key
    want "the host key is readable for others" \
        is "$(stat -c '%a %U' /etc/ssh/ssh_host_ed25519_key 2> /dev/null)" "600 root"
    want "sshd -t refuses the configuration" sshd -t
    verdict sshd-service "enabled, active, user and host key"
}

# /etc/resolv.conf comes from systemd-resolved, which has a name server from DHCP.
# The internet need not be reachable: the detail says whether a name was found
name_lookup() {
    local found="pool.ntp.org not found"
    record name-lookup systemctl status --no-pager systemd-resolved.service
    record name-lookup resolvectl --no-pager status
    want "systemd-resolved is not enabled" systemctl is-enabled systemd-resolved.service
    want "systemd-resolved is not active" systemctl is-active systemd-resolved.service
    want "/etc/resolv.conf is not the one of systemd-resolved" \
        is "$(readlink "$ROOT/etc/resolv.conf")" ../run/systemd/resolve/stub-resolv.conf
    want "no name server" grep -qE ': *[0-9a-f]+[.:]' <(resolvectl dns 2> /dev/null)
    ! timeout 20 getent ahosts pool.ntp.org > /dev/null || found="pool.ntp.org found"
    verdict name-lookup "systemd-resolved, $found"
}

# a time server need not be reachable: the detail says whether one was
clock() {
    record clock systemctl status --no-pager chronyd.service
    # up to 40 seconds for the first answers
    record clock timeout 50 chronyc waitsync 40 0 0 1
    record clock chronyc -n sources
    record clock journalctl --no-pager -b -u chronyd.service
    want "chronyd is not enabled" systemctl is-enabled chronyd.service
    want "chronyd is not active" systemctl is-active chronyd.service
    want "systemd-timesyncd is active too" \
        is "$(systemctl is-active systemd-timesyncd.service 2> /dev/null)" inactive
    want "chronyc tracking does not answer" chronyc tracking
    verdict clock "chronyd,$(chronyc tracking 2> /dev/null |
        sed -n 's/^Leap status *: */ /p')"
}

# the cloud-init user, who ran this script with sudo
cloud_user() {
    local user=${SUDO_USER:-}
    want "no cloud-init user" test -n "$user"
    want "sudo asks $user for a password or refuses" \
        is "$(runuser -u "${user:-nobody}" -- sudo -n id -u 2>&1)" 0
    verdict cloud-user "sudo makes $user root"
}

prepare() {
    install -d -m 0700 "$KEYS"
    ssh-keygen -q -t ed25519 -N '' -f "$KEYS/id"
    # Lima gives its user every subordinate id that useradd may hand out
    cat /etc/subuid /etc/subgid
    : > /etc/subuid
    : > /etc/subgid
    useradd -m -G wheel "$ADMIN" && useradd -m "$PLAIN"
    printf '%s:%s\n' "$ADMIN" "$RIGHT" "$PLAIN" "$RIGHT" root "$RIGHT" | chpasswd
    local home user
    for user in "$ADMIN" root; do
        home=$(getent passwd "$user" | cut -d: -f6)
        install -d -m 0700 -o "$user" -g "$user" "$home/.ssh"
        cat "$KEYS/id.pub" >> "$home/.ssh/authorized_keys"
        chown "$user:$user" "$home/.ssh/authorized_keys"
        chmod 0600 "$home/.ssh/authorized_keys"
    done
    # cloud-init turns passwords off in a file of its own; the first value wins
    echo 'PasswordAuthentication yes' > /etc/ssh/sshd_config.d/00-logintest.conf
    systemctl reload sshd.service
    # what ssh runs to get the password
    # shellcheck disable=SC2016 # expanded by the script it writes
    printf '#!/bin/bash\nprintf "%%s\\n" "$LOGINTEST_PASSWORD"\n' > "$KEYS/askpass"
    chmod 0700 "$KEYS/askpass"
    sleep 1
}
accounts() {
    record accounts prepare
    want "no user $ADMIN" getent passwd "$ADMIN"
    want "$ADMIN is not in wheel" grep -qw wheel <(id -nG "$ADMIN" 2> /dev/null)
    want "the home of $ADMIN is not like /etc/skel" \
        is "$(diff -r /etc/skel "/home/$ADMIN" 2>&1)" "Only in /home/$ADMIN: .ssh"
    want "no subordinate ids" grep -q "^$ADMIN:" /etc/subuid /etc/subgid
    want "the password is not hashed with yescrypt" \
        grep -q "^$ADMIN:[$]y[$]" /etc/shadow
    want "sshd does not take passwords" \
        grep -qix 'passwordauthentication yes' <(sshd -T 2> /dev/null)
    verdict accounts "users made, passwords hashed with yescrypt"
}

SSH_OPTIONS="-F none -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null
-o ConnectTimeout=20 -o NumberOfPasswordPrompts=1 -o LogLevel=ERROR"
# what `id -un` says after a login over ssh: with the key, with a password
by_key() {
    # shellcheck disable=SC2086 # the options are words
    ssh $SSH_OPTIONS -o BatchMode=yes -o PreferredAuthentications=publickey \
        -i "$KEYS/id" "$1@127.0.0.1" id -un 2>&1
}
by_password() {
    # shellcheck disable=SC2086
    LOGINTEST_PASSWORD=$2 SSH_ASKPASS=$KEYS/askpass SSH_ASKPASS_REQUIRE=force \
        ssh $SSH_OPTIONS -o PubkeyAuthentication=no \
        -o PreferredAuthentications=password,keyboard-interactive \
        "$1@127.0.0.1" id -un 2>&1
}
refused() { [[ $1 == *"Permission denied"* ]]; }

ssh_key() {
    local got
    got=$(by_key "$ADMIN")
    want "the key does not log $ADMIN in: $got" is "$got" "$ADMIN"
    got=$(by_key "$PLAIN")
    want "$PLAIN has no key and got: $got" refused "$got"
    verdict ssh-key "accepted for its owner, refused for another user"
}
ssh_password() {
    local got
    got=$(by_password "$ADMIN" "$RIGHT")
    want "the right password got: $got" is "$got" "$ADMIN"
    got=$(by_password "$ADMIN" "$WRONG")
    want "a wrong password got: $got" refused "$got"
    verdict ssh-password "the right one accepted, a wrong one refused"
}
ssh_root() {
    local got
    got=$(by_password root "$RIGHT")
    want "root's right password got: $got" refused "$got"
    got=$(by_key root)
    want "root's key got: $got" is "$got" root
    verdict ssh-root "root's right password refused, a key accepted"
}

# as USER, with the password on standard input
sudo_as() { runuser -u "$1" -- sudo -k -S -p '' id -un <<< "$2" 2>&1 | tail -n 1; }
sudo_password() {
    local got
    got=$(sudo_as "$ADMIN" "$RIGHT")
    want "the right password got: $got" is "$got" root
    got=$(sudo_as "$ADMIN" "$WRONG")
    want "a wrong password made root" differs "$got" root
    got=$(sudo_as "$PLAIN" "$RIGHT")
    want "$PLAIN, who is not in wheel, became root" differs "$got" root
    verdict sudo-password "wheel with the right password only"
}

# type LINE...: a terminal session of CMD with one line every two seconds
typed() {
    local cmd=$1
    shift
    { for line in "$@"; do sleep 2; printf '%s\n' "$line"; done; sleep 2; } |
        timeout 60 script -qec "$cmd" /dev/null 2>&1 | tr -d '\r'
}
su_password() {
    local got
    got=$(typed "runuser -u $PLAIN -- su $ADMIN -c 'echo became-\$(id -un)'" "$RIGHT")
    want "the right password got: $got" grep -q "became-$ADMIN" <<< "$got"
    got=$(typed "runuser -u $PLAIN -- su $ADMIN -c 'echo became-\$(id -un)'" "$WRONG")
    want "a wrong password changed the user" lacks "became-$ADMIN" <(echo "$got")
    verdict su-password "the right one accepted, a wrong one refused"
}
# shellcheck disable=SC2016 # expanded by the shell of the login
console_login() {
    local got
    got=$(typed login "$ADMIN" "$RIGHT" 'echo console-$(id -un)' exit)
    record console-login printf '%s\n' "$got"
    want "the right password does not log in" grep -q "console-$ADMIN" <<< "$got"
    got=$(typed login "$ADMIN" "$WRONG" 'echo console-$(id -un)')
    record console-login printf '%s\n' "$got"
    want "a wrong password logs in" lacks "console-$ADMIN" <(echo "$got")
    verdict console-login "login takes the right password and refuses a wrong one"
}

# with newuidmap and newgidmap, which are setuid: Conary has no capabilities
user_namespace() {
    local got
    got=$(runuser -u "$ADMIN" -- unshare --map-root-user --map-auto cat /proc/self/uid_map 2>&1)
    record user-namespace printf '%s\n' "$got"
    want "no second range of ids: $got" is "$(grep -cE '^ +[0-9]+ +[0-9]+ +[0-9]+$' <<< "$got")" 2
    got=$(runuser -u "$ADMIN" -- unshare --user sleep 5 & sleep 1
        runuser -u "$ADMIN" -- newuidmap "$(pgrep -u "$ADMIN" -x sleep)" 0 0 1 2>&1)
    want "the ids of root were given away: $got" grep -q 'not allowed' <<< "$got"
    verdict user-namespace "its own ids mapped, those of root refused"
}
# last: it changes the password
change_password() {
    local got fresh='another horse 8 battery'
    got=$(typed "runuser -u $ADMIN -- passwd" "$RIGHT" "$fresh" "$fresh")
    record change-password printf '%s\n' "$got"
    want "the new password does not work" is "$(sudo_as "$ADMIN" "$fresh")" root
    want "the old password still works" differs "$(sudo_as "$ADMIN" "$RIGHT")" root
    got=$(typed "runuser -u $ADMIN -- passwd" "$fresh" abc abc)
    record change-password printf '%s\n' "$got"
    want "a password of three letters was taken" is "$(sudo_as "$ADMIN" "$fresh")" root
    verdict change-password "a user changes their own, too short a one is refused"
}

login_main() {
    mkdir -p "$LOGS"
    setuid_programs
    pam_files
    sshd_service
    name_lookup
    clock
    cloud_user
    accounts
    ssh_key
    ssh_password
    ssh_root
    sudo_password
    su_password
    console_login
    user_namespace
    change_password
    echo "PHASE login END"
}

[ "${BASH_SOURCE[0]}" != "$0" ] || login_main
