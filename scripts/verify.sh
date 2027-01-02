#!/bin/zsh
# Checks the files that bench.py leaves in ~/smear/out.
#   verify.sh files        frames, duration, audio packets, time stamps, playback
#   verify.sh vmaf JOB     VMAF of ours, A and B for one job
# VMAF reference: job 1 ffmpeg's bicubic scale of the source. The other jobs have no
# common picture (every tool draws text and maps tones in its own way): there each
# tool is compared with its own chain at 200 Mbit/s or crf 4 (bench.py references).
# Job 2 is also compared with ffmpeg's bicubic scale above the text and beside the logo.
source "${0:A:h}/reference.zsh"
cd ~/smear/out || exit 1
SDR=../media/sdr.mp4; HDR=../media/hdr.mp4
audio() { $FF -v error -i $1 -map 0:a -c copy -f md5 - ; }
sizes() { $PROBE -v error -select_streams a -show_entries packet=size,pts -of csv=p=0 $1 | md5 -q; }
stamps() { $PROBE -v error -select_streams v -show_entries packet=pts_time -of csv=p=0 $1 | sort -n | md5 -q; }
field() { $PROBE -v error -count_packets -select_streams $2 -show_entries stream=$3 -of csv=p=0 $1 | tr -d ','; }
case $1 in
files)
  for n in 1 2 3 4; do
    src=$SDR; [ $n -ge 3 ] && src=$HDR
    echo "source $n: frames $(field $src v nb_read_packets) duration $(field $src v duration) audio $(field $src a nb_read_packets) packets $(audio $src)"
    for who in ours A B; do
      f=job$n-$who.mp4
      errors=$($FF -v warning -xerror -i $f -f null - 2>&1 | head -3)
      same=no; [ "$(audio $f)" = "$(audio $src)" ] && [ "$(sizes $f)" = "$(sizes $src)" ] && same=yes
      t=no; [ "$(stamps $f)" = "$(stamps $src)" ] && t=yes
      echo "$f: frames $(field $f v nb_read_packets) duration $(field $f v duration) audio same $same, time stamps same $t, $(field $f v pix_fmt) $(field $f v color_space) $(field $f v color_transfer), decode errors: ${errors:-none}"
    done
  done ;;
vmaf)
  n=$2
  score() { # distorted, reference input options and graph
    local d=$1 log=verify-$$.log; shift
    $FF -v verbose -nostdin -i $d "$@" -f null - > $log 2>&1 || { tail -3 $log >&2; exit 1; }
    # a colour conversion that ffmpeg puts in by itself would spoil the score
    grep -E 'auto_scale.* csp:.* -> ' $log | sed -E 's/.* csp:([^ ]+ range:[^ ]+) .*-> .* csp:([^ ]+ range:[^ ]+) .*/\1 \2/' |
      awk '$1 $2 != $3 $4 { bad = 1 } END { exit bad }' || { echo "ffmpeg converts colours before comparing" >&2; exit 1; }
    grep -oE 'VMAF score: [0-9.]+' $log; rm $log
  }
  M="libvmaf=n_threads=8:n_subsample=3"
  # both sides: exact frame times and the same colour tags
  T="settb=1/30,setpts=N,setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709"
  for who in ours A B; do
    f=job$n-$who.mp4
    case $n in
      1) echo "$f $(score $f -i $SDR -lavfi "[1:v]scale=1920:1080,format=yuv420p,${T}[r];[0:v]${T}[d];[d][r]$M")"
         echo "$f lanczos reference $(score $f -i $SDR -lavfi "[1:v]scale=1920:1080:flags=lanczos,format=yuv420p,${T}[r];[0:v]${T}[d];[d][r]$M")" ;;
      2) echo "$f own reference $(score $f -i ref$n-$who.mp4 -lavfi "[0:v]${T}[d];[1:v]${T}[r];[d][r]$M")"
         echo "$f without overlay area $(score $f -i $SDR -lavfi "[1:v]scale=1920:1080,format=yuv420p,crop=1520:900:400:0,${T}[r];[0:v]crop=1520:900:400:0,${T}[d];[d][r]$M")" ;;
      *) echo "$f own reference $(score $f -i ref$n-$who.mp4 -lavfi "[0:v]${T}[d];[1:v]${T}[r];[d][r]$M")" ;;
    esac
  done ;;
*) echo "usage: verify.sh files | vmaf JOB" >&2; exit 2 ;;
esac
