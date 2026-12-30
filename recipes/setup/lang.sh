# The language of the system, from /etc/locale.conf, unless one is set already.
if [ -z "$LANG" ] && [ -r /etc/locale.conf ]; then
    while IFS='=' read -r name value; do
        value=${value#[\"\']}
        value=${value%[\"\']}
        case $name in
        LANG | LANGUAGE | LC_[A-Z]*) export "$name=$value" ;;
        esac
    done < /etc/locale.conf
    unset name value
fi
