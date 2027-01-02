#!/bin/zsh
# Makes the inputs for scripts/mac-tools.py with the ffmpeg of the Mac. Usage: mac-media.sh gif|sound|big|parts|film DIR
# In groups, so that not all of them (6 GB) have to be there at once. Needs the pinned ffmpeg with x264; "sound" also lame.
set -e
source "${0:A:h}/reference.zsh"
what=$1; cd $2
FF=("$FF" -hide_banner -loglevel error -nostdin -y)
here=${0:A:h}/..
case $what in
gif)    # the clips of the GIF report, with a font that is here
    sed 's|^FONT=.*|FONT=/System/Library/Fonts/Menlo.ttc|' $here/libs/gif/bench/media.sh > media-mac.sh
    bash media-mac.sh $PWD; rm media-mac.sh ;;
sound)  # talk: bursts of a buzz with pauses, mono in two channels, 16 bit. music: decaying chords, drum and hiss, 24 bit, with peaks near full scale.
    buzz="(sin(PH)+0.6*sin(2*PH)+0.5*sin(3*PH)+0.45*sin(4*PH)+0.3*sin(7*PH)+0.2*sin(11*PH)+0.12*sin(17*PH))"
    buzz=${buzz//PH/(2*PI*120*t+3*sin(2*PI*0.7*t))}
    talk="0.09*$buzz*max(0\,sin(2*PI*2.3*t)+0.3)*gt(sin(2*PI*0.11*t)\,-0.5)+0.0008*(random(0)-0.5)"
    $FF -f lavfi -i "aevalsrc=exprs=${talk}:s=48000:d=60" -af "pan=stereo|c0=c0|c1=c0" -c:a pcm_s16le talk1.wav
    note() { echo "sin(2*PI*$1*pow(2\\,mod(floor(t*2)*$3\\,12)/12)*t)*exp(-mod(t\\,0.5)*$2)" }
    left="0.16*($(note 110 5 5)+0.6*$(note 221 7 5)+0.4*$(note 331 9 7)+0.25*$(note 880 12 7)+0.15*$(note 2640 20 3))"
    right="0.16*(0.8*$(note 110 5 5)+0.7*$(note 220 7 5)+0.5*$(note 330 9 7)+0.2*$(note 1320 12 7)+0.15*$(note 3520 20 3))"
    drum="0.45*sin(2*PI*52*mod(t\\,1))*exp(-mod(t\\,1)*12)+0.25*(random(1)-0.5)*exp(-mod(t+0.5\\,1)*30)"
    $FF -f lavfi -i "aevalsrc=exprs=($left+$drum+0.01*(random(2)-0.5))*(0.6+0.4*sin(2*PI*t/23))|($right+$drum+0.01*(random(3)-0.5))*(0.6+0.4*sin(2*PI*t/23)):s=48000:d=60" -c:a pcm_s24le music1.wav
    for c in talk:s16 music:s24; do
        n=${c%:*}
        $FF -stream_loop 59 -i ${n}1.wav -c copy $n.wav                  # one hour
        $FF -stream_loop 2 -i ${n}1.wav -c:a aac_at -b:a 160k $n.m4a     # three minutes
    done
    $FF -i music.wav -i talk.wav -t 600 -filter_complex "[0][1]amix=inputs=2:normalize=0,alimiter=limit=0.95" -c:a pcm_s16le ten.wav
    $FF -stream_loop 5 -i ten.wav -c copy hour.wav
    lame --quiet -m j -b 128 hour.wav hour.mp3
    rm hour.wav ;;
big)    # 120 s of 1080p at 72 Mbit/s with sound, about 1 GB, as MP4, MKV and TS
    $FF -f lavfi -i "testsrc2=s=1920x1080:r=25,noise=alls=40:allf=t" -f lavfi -i sine=r=48000 -t 120 -c:v libx264 -preset ultrafast \
        -b:v 72M -minrate 72M -maxrate 72M -bufsize 72M -g 50 -c:a aac -b:a 128k big.mp4
    $FF -f lavfi -i testsrc2=s=64x64:r=25 -f lavfi -i sine=r=48000 -t 3600 -c:v libx264 -preset ultrafast -bf 2 -c:a aac -b:a 32k long.mp4 ;;
parts)  # the same in ten files
    $FF -i big.mp4 -c copy -f segment -segment_time 12 -reset_timestamps 1 part%d.mp4
    for i in {0..9}; do echo "file '$PWD/part$i.mp4'"; done > parts.txt ;;
film)   # one hour with 2.3 Mbit/s, about 1 GB
    $FF -f lavfi -i "testsrc2=s=320x180:r=24000/1001,noise=alls=60:allf=t" -f lavfi -i sine=r=48000 -t 3600 -c:v libx264 -preset ultrafast \
        -bf 2 -b:v 2300k -minrate 2300k -maxrate 2300k -bufsize 2300k -g 48 -c:a aac -b:a 128k film.mkv ;;
*) exit 2 ;;
esac
ls -l
