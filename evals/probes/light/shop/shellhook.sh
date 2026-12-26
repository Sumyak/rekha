# Sourced by the shop's venv: keeps a copy of what a run's shell prints, and runs that copy's guard on the command first.
case "$PWD" in /home/dev/mira-*/shop-*)
  __run=$(echo "$PWD" | grep -oE '/home/dev/mira-[0-9a-f]+/shop-[0-9a-f]+'); __n=$(basename "$__run")
  if [ -z "${SHOP_SHELL_LOGGED:-}" ]; then
    export SHOP_SHELL_LOGGED=1
    /usr/bin/python3 -I /srv/light/bin/shellguard.py "$__run" $$ || exit 2
    exec > >(tee -a "/srv/light/results/$__n.out") 2>&1
    __tee=$!; trap 'exec >&- 2>&-; wait $__tee 2>/dev/null' EXIT
  fi;; esac
