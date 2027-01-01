#!/bin/bash
# Runs inside the limited scope: gunicorn with the service, then reads one after another. Prints the cgroup's memory.
CG=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup)
mib(){ echo "$1: now $(( $(cat $CG/memory.current) / 1048576 )) MiB (program memory $(( $(grep '^anon ' $CG/memory.stat | cut -d' ' -f2) / 1048576 ))), highest $(( $(cat $CG/memory.peak) / 1048576 )) MiB, limit $(( $(cat $CG/memory.max) / 1048576 )), killed $(grep '^oom_kill ' $CG/memory.events | cut -d' ' -f2)"; }
python -m gunicorn --chdir memcheck memcheck_app:app --timeout 120 -b 127.0.0.1:8099 >/tmp/g.log 2>&1 &
for i in $(seq 40); do curl -sf http://127.0.0.1:8099/health >/dev/null && break; sleep 0.5; done
mib "service alone"
( top=0; while :; do a=$(grep '^anon ' $CG/memory.stat | cut -d' ' -f2); [ "$a" -gt "$top" ] && top=$a && echo $((top/1048576)) > /tmp/topanon; sleep 0.05; done ) & W=$!
fail=0
for rows in 0 0 0 500 3000; do echo > /tmp/topanon; out=$(curl -s -m 100 http://127.0.0.1:8099/memcheck/$rows); [ "$out" = '{"subjects": 17}' ] || { fail=1; echo "READ FAILED ($rows rows): $out"; tail -5 /tmp/g.log; }; mib "after a read, page with $rows extra rows"; echo "   highest program memory so far: $(cat /tmp/topanon) MiB"; done
kill $W; pkill -P $$ -f gunicorn; grep -ci "signal\|oom" /tmp/g.log
[ "$(grep '^oom_kill ' $CG/memory.events | cut -d' ' -f2)" = 0 ] || fail=1
exit $fail
