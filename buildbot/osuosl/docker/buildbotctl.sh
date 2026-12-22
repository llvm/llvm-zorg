#!/usr/bin/env bash

# Exit immediately if a command exits with a non-zero status
set -euo pipefail

# ${BUILDBOT_HOME}
# ${BUILDBOT_ZORG}
# ${BUILDBOT_CONFIG_DIR} - a path to master.cfg within ${BUILDBOT_ZORG}

# ${BUILDBOT_ZORG_URL}
# ${BUILDBOT_ZORG_BRANCH}

: "${BUILDBOT_HOME:=$HOME}"
: "${BUILDBOT_ZORG:=$BUILDBOT_HOME/llvm-zorg}"
: "${BUILDBOT_STAGED_ZORG:=$BUILDBOT_HOME/llvm-zorg-autoupdate}"
: "${BUILDBOT_CONFIG_DIR:=$BUILDBOT_ZORG/buildbot/osuosl/master}"

: "${BUILDBOT_ZORG_URL:=https://github.com/llvm/llvm-zorg.git}"
: "${BUILDBOT_ZORG_BRANCH:=main}"

echo "Buildbot working dir: $BUILDBOT_HOME"
echo "Buildbot LLVM Zorg dir: $BUILDBOT_ZORG"
echo "Buildbot config dir: $BUILDBOT_CONFIG_DIR"

cd $BUILDBOT_HOME

export PATH="$BUILDBOT_HOME/venv/bin:$PATH"

check_init_zorg() {
    if [ ! -f "$BUILDBOT_ZORG/.git/config" ]
    then
        echo "No LLVM Zorg found at $BUILDBOT_ZORG. Checking it out ..."
        echo "LLVM Zorg URL/branch $BUILDBOT_ZORG_URL/$BUILDBOT_ZORG_BRANCH"
        echo "Note: the destination directory will completely wiped out before checkout."
        mkdir -p $BUILDBOT_ZORG
        pushd $BUILDBOT_ZORG
        # wipe out
        rm -rf * .*
        # checking out
        git clone -b $BUILDBOT_ZORG_BRANCH $BUILDBOT_ZORG_URL .
        popd
    else
        pushd $BUILDBOT_ZORG
        BUILDBOT_ZORG_URL=$(git remote get-url origin)
        BUILDBOT_ZORG_BRANCH=$(git branch --show-current)
        popd
        export BUILDBOT_ZORG_URL
        export BUILDBOT_ZORG_BRANCH
    fi

    BUILDBOT_BASEDIR="$BUILDBOT_CONFIG_DIR"
    export BUILDBOT_BASEDIR
    echo "BUILDBOT_BASEDIR: $BUILDBOT_BASEDIR"

    # Use default LLVM buildbot .cfg files inside of the docker image if none of them were provided.
    if [ ! -f "$BUILDBOT_BASEDIR/config/local.cfg" ]
    then
        ln -sf "$BUILDBOT_HOME/local.cfg" "$BUILDBOT_BASEDIR/config/local.cfg"
    fi
    if [ ! -f "$BUILDBOT_BASEDIR/config/worker-passwords.cfg" ]
    then
        ln -sf "$BUILDBOT_HOME/worker-passwords.cfg" "$BUILDBOT_BASEDIR/config/worker-passwords.cfg"
    fi
}

cmd_start() {
    check_init_zorg "$@"

    # Fixed buildbot master not start error in docker
    rm -f "$BUILDBOT_HOME/twistd.pid"
    # wait for db to start by trying to upgrade the master
    until buildbot upgrade-master "$BUILDBOT_BASEDIR"
    do
        echo "Can't upgrade master yet. Waiting for database ready?"
        sleep 1
    done

    if [ -f /.dockerenv ]; then
        echo "Running inside a Docker container."
        # we use exec so that twistd use the pid 1 of the container, and so that signals are properly forwarded
        exec twistd -ny "$BUILDBOT_HOME/buildbot.tac"
    else
        buildbot start "$BUILDBOT_BASEDIR"
    fi
}

cmd_stop() {
    if [ -f /.dockerenv ]; then
        kill -1 1
    else
        #kill -1 $(cat $BUILDBOT_HOME/twistd.pid)
        buildbot stop "$BUILDBOT_BASEDIR"
        rm -f "$BUILDBOT_HOME/twistd.pid"
    fi

}

cmd_restart() {
    check_init_zorg "$@"

    if [ -f /.dockerenv ]; then
        kill -1 1
    else
        buildbot restart "$BUILDBOT_BASEDIR"
    fi
}

cmd_updateconfig() {
    check_init_zorg "$@"

    zorg-autoupdater -w "$BUILDBOT_ZORG" -s "$BUILDBOT_STAGED_ZORG" -c "$BUILDBOT_BASEDIR/config/local.cfg" "$@"
}

cmd_startworker() {
    : "${BUILDBOT_BASEDIR:=$BUILDBOT_HOME}"
    export BUILDBOT_BASEDIR
    echo "BUILDBOT_BASEDIR: $BUILDBOT_BASEDIR"

    : "${DUMB_WORKER_DIR:=$HOME/dumb-worker}"

    if [ -f "$DUMB_WORKER_DIR/bin/dumb-util.sh" ]
    then
        export PATH="$DUMB_WORKER_DIR/bin:$PATH"
    fi

    if [ -f "$BUILDBOT_HOME/gethostinfo.py" ]
    then
        # Rebuild the host information for the worker.
        mkdir -p "$BUILDBOT_HOME/info"
        python3 "$BUILDBOT_HOME/gethostinfo.py" "$BUILDBOT_HOME/info/host"
    fi

    exec $BUILDBOT_HOME/venv/bin/twistd --pidfile= -ny buildbot.tac
}

cmd_no_basedir() {
    # No need to init Zorg repo for commands that do not require a basedir.
    echo "Running buildbot: buildbot $@"
    buildbot "$@"
}

cmd_with_basedir() {
    check_init_zorg "$@"

    echo "Running buildbot: buildbot $@ $BUILDBOT_BASEDIR"
    buildbot "$@" "$BUILDBOT_BASEDIR"
}

usage() {
cat << EOF
Usage: $0 {start|restart|stop|checkconfig|updateconfig|*} [options]
Commands:
  start           Start LLVM Buildbot
  stop            Stop LLVM Buildbot
  updateconfig    Check out configuration updates and reload them (requires 'zorg_autoupdater').

Any other commands will be forwarded to the underlying buildbot command
with passing a proper basedir if required.

Example:
  $0 reconfig

Environment variables:
  BUILDBOT_HOME:          $BUILDBOT_HOME
  BUILDBOT_ZORG:          $BUILDBOT_ZORG
  BUILDBOT_ZORG_URL:      $BUILDBOT_ZORG_URL
  BUILDBOT_ZORG_BRANCH:   $BUILDBOT_ZORG_BRANCH
  BUILDBOT_CONFIG_DIR:    $BUILDBOT_CONFIG_DIR (BUILDBOT_BASEDIR)
  BUILDBOT_STAGED_ZORG:   $BUILDBOT_STAGED_ZORG

Buildbot commands:
EOF
    buildbot --help
    exit 1
}

# 1. Ensure at least one argument (the command) is provided
if [[ $# -lt 1 ]]; then
    usage
fi

# Extract the main internal command
COMMAND="$1"
shift # Remove the command name from the argument list ($@)

# buildbot checkconfig [configFile]
# buildbot cleanupdb [options] [<basedir>]
# buildbot copydb <destination_url> [<basedir>]
# buildbot create-master [options] [<basedir>]
# buildbot dataspec [options]
# buildbot <command> [command options] dev-proxy [options]
# buildbot reconfig [options] [<basedir>]
# buildbot restart [options] [<basedir>]
# buildbot sendchange [options] filenames
# buildbot start [<basedir>]
# buildbot stop [<basedir>]
# buildbot try [options]
# buildbot tryserver [options]
# buildbot upgrade-master [options] [<basedir>]
# buildbot user [options]

# Route to the internal command safely
case "$COMMAND" in
    start)
        cmd_start "$@" # Pass all remaining arguments securely
        ;;
    restart)
        cmd_restart "$@"
        ;;
    stop)
        cmd_stop "$@"
        ;;
    updateconfig)
        cmd_updateconfig "$@"
        ;;
    start-worker)
        cmd_startworker "$@"
        ;;
    # No basedir required commands
    dataspec|sendchange|try|tryserver|user)
        cmd_no_basedir "$COMMAND" "$@"
        ;;
    help)
        usage
        ;;
    # Commands that require a basedir
    *)
        cmd_with_basedir "$COMMAND" "$@"
        ;;
esac
