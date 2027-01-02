#!/bin/zsh
# Makes the two generated sources (4K, 30 fps, 60 s, AAC) and a logo in ./media.
# Usage: make-media.sh sdr N | hdr N | join   (N = 0..5)
# Every step is a separate run, so that no single one takes much longer than a
# minute. The six 10 s segments are joined without re-encoding.
set -e
source "${0:A:h}/reference.zsh"
M=${MEDIA:-$HOME/smear/media}
mkdir -p $M/seg
picture() { # start frame: test pattern with moving colour fields, scrolling, film-like noise
  echo "testsrc2=s=3840x2160:r=30,trim=start_frame=${1}:end_frame=$((${1} + 300)),setpts=PTS-STARTPTS[a];gradients=s=3840x2160:r=30:seed=${1}:speed=0.02:nb_colors=6:d=10[b];[a][b]blend=all_mode=average,scroll=h=0.0021:v=0.0013,noise=alls=10:allf=t"
}
i=${2:-0}
case $1 in
sdr)
  $FF -v error -y -filter_complex "$(picture $((i * 300))),format=yuv420p,setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv[v]" -map '[v]' -frames:v 300 \
    -c:v libx264 -preset veryfast -b:v 45M -maxrate 60M -bufsize 60M -g 60 -x264-params scenecut=0 $M/seg/tmp-sdr$i.mp4
  mv $M/seg/tmp-sdr$i.mp4 $M/seg/sdr$i.mp4 ;;
hdr)
  # white of the pattern becomes 1000 cd/m2 PQ in BT.2020
  $FF -v error -y -filter_complex "$(picture $((i * 300))),format=gbrp,zscale=tin=bt709:pin=bt709:min=gbr:rin=pc:t=smpte2084:p=bt2020:m=bt2020nc:r=tv:npl=1000,format=yuv420p10le[v]" -map '[v]' -frames:v 300 \
    -f yuv4mpegpipe -strict -1 - | $X265 -v error -y -i - -c:v libx265 -preset ultrafast -b:v 45M \
    -x265-params "log-level=error:keyint=60:hdr10=1:repeat-headers=1:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc:range=limited:max-cll=1000,400:master-display=G(13250,34500)B(7500,3000)R(34000,16000)WP(15635,16450)L(10000000,1)" \
    -color_primaries bt2020 -color_trc smpte2084 -colorspace bt2020nc -tag:v hvc1 $M/seg/tmp-hdr$i.mp4
  mv $M/seg/tmp-hdr$i.mp4 $M/seg/hdr$i.mp4 ;;
join)
for k in sdr hdr; do
  for i in 0 1 2 3 4 5; do echo "file '$M/seg/$k$i.mp4'"; done > $M/seg/$k.txt
  tag=(); [ $k = hdr ] && tag=(-tag:v hvc1)
  $X265 -v error -y -f concat -safe 0 -i $M/seg/$k.txt -f lavfi -i "sine=f=220:r=48000:d=60,tremolo=f=3" -f lavfi -i "anoisesrc=r=48000:d=60:a=0.05" \
    -filter_complex "[1][2]amix=inputs=2,aformat=channel_layouts=stereo[a]" -map 0:v -map '[a]' -c:v copy $tag -c:a aac -b:a 160k -t 60 -movflags +faststart $M/$k.mp4
done
$FF -v error -y -f lavfi -i "color=c=0xE4572E:s=320x160,format=rgba,geq=r='228':g='87+80*X/W':b='46+120*Y/H':a='if(lt(hypot(max(abs(X-160)-120,0),max(abs(Y-80)-40,0)),40),210,0)'" -frames:v 1 $M/logo.png
rm -r $M/seg
ls -l $M ;;
*) echo "usage: make-media.sh sdr N | hdr N | join" >&2; exit 2 ;;
esac
