# shellcheck shell=ash
# Private UCI work for MX4200 first-boot scripts. They run in boot's subshell.
mx_defaults_finish() {
    trap '' HUP INT TERM
    if [ -n "$mx_rollback" ]; then
        # Only fixed package names from mx_defaults_commit, never UCI values.
        # shellcheck disable=SC2086
        mx_defaults_restore $mx_rollback
    fi
    [ "$mx_keep_stage" = 1 ] || rm -rf "$mx_stage"
    [ -z "$mx_consumed" ] || [ "$mx_keep_deltas" = 1 ] || rm -rf "$mx_consumed"
    [ "$1" -eq 0 ] || echo 'MX4200 defaults: presets not applied' >&2
}

mx_defaults_begin() {
    local name="$1"
    shift
    # A failed first boot must not authorize writes after users can log in.
    local marker="/etc/.mx4200-$name-attempted"
    [ ! -e "$marker" ] || exit 0
    # Without a persistent barrier it is safer to retire than retry later.
    if ! ( umask 077; set -C; : > "$marker" ); then
        echo "MX4200 defaults: cannot record first-boot attempt; skipping $name" >&2
        exit 0
    fi

    mx_stage="$(mktemp -d /etc/config/.mx4200-XXXXXX)" || exit 1
    mx_keep_stage=0
    mx_savedir=/tmp/.uci
    mx_consumed=
    mx_rollback=
    mx_keep_deltas=0
    trap 'mx_defaults_finish "$?"' EXIT
    mkdir "$mx_stage/delta" "$mx_stage/next" "$mx_stage/prior" || exit 1
    for name in "$@"; do
        mx_defaults_stage "$name" || exit 1
    done
}

mx_defaults_stage() {
    local name="$1" shared="$mx_savedir/$1"
    [ -f "/etc/config/$name" ] && [ ! -L "/etc/config/$name" ] || return 1
    # Snapshot the native pending file for consumption, not for UCI replay:
    # -t still reads the default delta path, ahead of our private deltas.
    if [ -s "$shared" ]; then
        [ -f "$shared" ] && [ ! -L "$shared" ] &&
            cp -p "$shared" "$mx_stage/prior/$name" || return 1
    fi
    cp -p "/etc/config/$name" "$mx_stage/$name" &&
        cp -p "$mx_stage/$name" "$mx_stage/next/$name"
}

mx_uci() {
    local actual
    uci -q -c "$mx_stage/next" -C '' -t "$mx_stage/delta" "$@" || return 1
    # A failed delta write can still report success. Check each requested
    # value before the staged export becomes the reference for commit.
    if [ "$1" = set ]; then
        actual="$(mx_uci get "${2%%=*}")" || return 1
        [ "$actual" = "${2#*=}" ] || return 1
    fi
}

mx_defaults_same_delta() {
    local name="$1" shared="$mx_savedir/$1" prior="$mx_stage/prior/$1"
    if [ -f "$prior" ]; then
        [ -f "$shared" ] && [ ! -L "$shared" ] && cmp -s "$prior" "$shared"
    else
        [ ! -s "$shared" ]
    fi || {
        echo "MX4200 defaults: pending $name changed during staging" >&2
        return 1
    }
}

mx_defaults_restore() {
    local name newer
    for name in "$@"; do
        # Only successful publishes moved a next/ file. If the rollback
        # itself fails, the published file already includes its old delta.
        if [ ! -f "$mx_stage/next/$name" ] && ! mv -f "$mx_stage/$name" "/etc/config/$name"; then
            mx_keep_stage=1
            mx_keep_deltas=1
            echo "MX4200 defaults: failed to restore $name; original retained at $mx_stage/$name" >&2
            continue
        fi
        [ -n "$mx_consumed" ] || continue
        [ -f "$mx_consumed/$name" ] || continue
        newer="$mx_savedir/$name"
        # Native defaults run serially. If a later delta appeared before the
        # rollback, retain it, in order, after the original delta operations.
        if [ -s "$newer" ]; then
            if cat "$mx_consumed/$name" "$newer" > "$mx_consumed/merged" &&
                    mv -f "$mx_consumed/merged" "$newer"; then
                continue
            fi
        elif mv -f "$mx_consumed/$name" "$newer"; then
            continue
        fi
        mx_keep_deltas=1
        echo "MX4200 defaults: failed to restore pending $name; original retained at $mx_consumed/$name" >&2
    done
}

mx_defaults_consume() {
    local name
    for name in "$@"; do
        mx_defaults_same_delta "$name" || return 1
        [ -f "$mx_stage/prior/$name" ] || continue
        if [ -z "$mx_consumed" ]; then
            mx_consumed="$(mktemp -d "$mx_savedir/.mx4200-XXXXXX")" || return 1
        fi
        # Keep the old delta on its own filesystem until publication succeeds.
        mv -f "$mx_savedir/$name" "$mx_consumed/$name" || return 1
        if ! cmp -s "$mx_stage/prior/$name" "$mx_consumed/$name"; then
            echo "MX4200 defaults: pending $name changed during publication" >&2
            return 1
        fi
    done
}

mx_defaults_commit() {
    local name expected actual
    for name in "$@"; do
        mx_defaults_same_delta "$name" || return 1
        # Materialize preceding native changes and project settings together,
        # entirely in private. No live package commit precedes validation.
        expected="$(mx_uci -N export "$name")" || return 1
        mx_uci commit "$name" || return 1
        # UCI may return success after a truncated write. An absolute export
        # path reads the file without applying any saved deltas.
        actual="$(cd "$mx_stage/next" && uci -q -N export "/proc/self/cwd/$name")" || return 1
        if [ "$actual" != "$expected" ]; then
            echo "MX4200 defaults: committed $name differs from staged settings" >&2
            return 1
        fi
    done
    # Set aside only the verified deltas before renaming any package. Keep
    # them recoverable until all packages finish; native commit sees only
    # later deltas on success, and all uncommitted deltas on rollback.
    trap 'exit 1' HUP INT TERM
    mx_rollback="$*"
    mx_defaults_consume "$@" || return 1
    for name in "$@"; do
        mv -f "$mx_stage/next/$name" "/etc/config/$name" || return 1
    done
    mx_rollback=
    trap - HUP INT TERM
}
