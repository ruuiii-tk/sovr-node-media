# Endurecimiento de sesión interactiva en SOVR Node OS
ulimit -c 0
case "$-" in
  *i*)
    umask 027
    TMOUT=900
    export TMOUT
    readonly TMOUT
    ;;
esac
