#!/bin/sh
# caihong-boot-init —— 开机初始化
#
# 1) 建 /bootstore（caihong-boot 的 stage 目标目录，旧镜像里没建）
# 2) 把充电上限拉到 100%，除非 /var/lib/caihong/charge-limit 里存了别的值
#
# 排程上本服务排在 caihong-autocharge.service 之后，如果那边也在写
# charge_control_end_threshold，以本服务为准。
set -u

mkdir -p /bootstore 2>/dev/null || true

B=/sys/class/power_supply/qcom-battmgr-bat
CFG=/var/lib/caihong/charge-limit

[ -w "$B/charge_control_end_threshold" ] || exit 0

want=100
if [ -s "$CFG" ]; then
    saved=$(tr -d ' \n' < "$CFG" 2>/dev/null)
    case "$saved" in
        ''|*[!0-9]*) want=100 ;;
        *) want=$saved ;;
    esac
fi
[ "$want" -ge 0 ] && [ "$want" -le 100 ] || want=100

cur=$(cat "$B/charge_control_end_threshold" 2>/dev/null)
if [ "$cur" != "$want" ]; then
    echo "$want" > "$B/charge_control_end_threshold" 2>/dev/null || true
fi

# 起始阈值必须低于结束阈值
s=$(cat "$B/charge_control_start_threshold" 2>/dev/null)
if [ -n "$s" ] && [ "$s" -ge "$want" ]; then
    n=$(( want > 5 ? want - 5 : 0 ))
    echo "$n" > "$B/charge_control_start_threshold" 2>/dev/null || true
fi

exit 0
