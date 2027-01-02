#!/bin/zsh
# Makes the clips in ~/smear/media/fps, 1920x1080, 8 bit BT.709.
# Usage: make-clips.sh NAME
#   NAME-full.mp4   the original at 50 or 60 frames/s, nearly lossless: the reference
#   NAME-half.mp4   every second frame of it: the input of every program
# Only the needed part of each source is fetched. Sources and licences:
#   boat foodmarket            Netflix Open Content, El Fuente, CC BY 4.0
#   coaster ride dancers driving ball   Netflix Open Content, Chimera, CC BY 4.0 (PQ, toned down to SDR here)
#   smithy flyover             SVT Open Content 2022 "Natural Complexity", Creative Commons
#   bunny1 bunny2              Big Buck Bunny, Blender Foundation, CC BY 3.0
#   text cuts                  generated: text moving over bunny2; a hard cut every half second
set -e
source "${0:A:h}/reference.zsh"
M=${MEDIA:-$HOME/smear/media}/fps
N=${FRAMES:-240}
NFX=http://download.opencontent.netflix.com.s3.amazonaws.com
SVT=https://media.xiph.org/svt/2022/ctc
mkdir -p $M
TAGS=(-color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv)
X=(-c:v libx264 -preset veryfast -crf 6 -g 60 -an $TAGS)
hd="crop=3840:2160,scale=1920:1080:flags=lanczos,format=yuv420p"
sdr="crop=3840:2160,setparams=color_primaries=smpte432:color_trc=smpte2084:colorspace=bt709:range=tv,zscale=w=1920:h=1080:t=linear:npl=200,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p"
y4m() { # url, bytes, frame rate: the head of a file that is too large to fetch whole
  curl -sSf -r 0-$2 "$1" | $FF -v error -y -f yuv4mpegpipe -i - -vf "$hd" -frames:v $N -r $3 $X $M/tmp.mp4 || [ -s $M/tmp.mp4 ]
}
case $1 in
boat)       y4m $NFX/ElFuente/Netflix_Boat_4096x2160_60fps_10bit_420.y4m $((N * 26542100)) 60 ;;
foodmarket) y4m $NFX/ElFuente/Netflix_FoodMarket_4096x2160_60fps_10bit_420.y4m $((N * 26542100)) 60 ;;
smithy)     y4m $SVT/svt_smithy_3840x2160_50_10bit_420p.y4m 4000000000 50 ;;
flyover)    y4m $SVT/svt_water_flyover_3840x2160_50_10bit_420p.y4m 4000000000 50 ;;
coaster|ride|dancers|driving|ball)
  typeset -A start; start=(coaster 671 ride 810 dancers 440 driving 1457 ball 1781)
  at=$start[$1]
  $FF -v error -y -ss $at -i $NFX/Chimera/Chimera_DCI4k5994p_HDR_P3PQ.mp4 -vf "$sdr" -frames:v $N $X $M/tmp.mp4 ;;
bunny1|bunny2)
  z=$M/bunny.zip
  [ -s $z ] || curl -sSf -o $z https://download.blender.org/demo/movies/BBB/bbb_sunflower_1080p_60fps_normal.mp4.zip
  [ -s $M/bunny.mp4 ] || unzip -p $z > $M/bunny.mp4
  at=250; [ $1 = bunny2 ] && at=472
  $FF -v error -y -ss $at -i $M/bunny.mp4 -map 0:v:0 -vf format=yuv420p -frames:v $N $X $M/tmp.mp4 ;;
text)
  F=/System/Library/Fonts/Helvetica.ttc
  $FF -v error -y -i $M/bunny2-full.mp4 -vf "drawtext=fontfile=${F}:text='The quick brown fox jumps over the lazy dog 0123456789':fontsize=64:fontcolor=white:x=1500-n*8:y=200,drawtext=fontfile=${F}:text='Small credits line that rolls upward':fontsize=32:fontcolor=yellow:x=600:y=900-n*3,drawtext=fontfile=${F}:text='FIXED LOGO':fontsize=48:fontcolor=white:x=1560:y=60,format=yuv420p" -frames:v $N $X $M/tmp.mp4 ;;
cuts) # the parts of the other clips in turn, 30 frames each
  $FF -v error -y -i $M/boat-full.mp4 -i $M/bunny1-full.mp4 -i $M/foodmarket-full.mp4 -i $M/text-full.mp4 -filter_complex \
"[0]split[a][e];[1]split[b][f];[2]split[c][g];[3]split[d][h];[a]trim=end_frame=30[a];[b]trim=end_frame=30[b];[c]trim=end_frame=30[c];[d]trim=end_frame=30[d];[e]trim=start_frame=60:end_frame=90[e];[f]trim=start_frame=60:end_frame=90[f];[g]trim=start_frame=60:end_frame=90[g];[h]trim=start_frame=60:end_frame=90[h];[a]setpts=N/60/TB[a];[b]setpts=N/60/TB[b];[c]setpts=N/60/TB[c];[d]setpts=N/60/TB[d];[e]setpts=N/60/TB[e];[f]setpts=N/60/TB[f];[g]setpts=N/60/TB[g];[h]setpts=N/60/TB[h];[a][b][c][d][e][f][g][h]concat=n=8,setpts=N/60/TB[v]" -map '[v]' -r 60 $X $M/tmp.mp4 ;;
*) sed -n '2,13p' "$0"; exit 2 ;;
esac
mv $M/tmp.mp4 $M/$1-full.mp4
rate=$($PROBE -v error -select_streams v -show_entries stream=r_frame_rate -of csv=p=0 $M/$1-full.mp4)
half=$(( rate > 55 ? 30 : 25 ))
$FF -v error -y -i $M/$1-full.mp4 -vf "select=not(mod(n\,2)),setpts=N/$half/TB" -r $half $X $M/$1-half.mp4
ls -l $M/$1-*.mp4
