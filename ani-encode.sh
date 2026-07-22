#!/bin/bash
# Parallel for ref: https://stackoverflow.com/questions/38774355/how-to-parallelize-for-loop-in-bash-limiting-number-of-processes

FFMPEG_BIN="/home/piloteer/ffmpeg-5.0.1-amd64-static/ffmpeg"
NUM_PROCESS=4
num_jobs="\j"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS] INPUT...

Encode one or more files with AV1. Directory inputs are processed recursively,
with encoded files written to an enc directory beside each source file.

Options:
  --denoise      Apply the hqdn3d denoising filter
  --deinterlace  Apply the bwdif deinterlacing filter
  --help         Show this help message and exit
  --             Stop processing options
EOF
}

DENOISE=false
DEINTERLACE=false
INPUTS=()

while (( $# > 0 )); do
	case "$1" in
		--denoise)
			DENOISE=true
			;;
		--deinterlace)
			DEINTERLACE=true
			;;
		--help)
			usage
			exit 0
			;;
		--)
			shift
			INPUTS+=("$@")
			break
			;;
		-*)
			echo "Unknown option: $1" >&2
			usage >&2
			exit 1
			;;
		*)
			INPUTS+=("$1")
			;;
	esac
	shift
done

if (( ${#INPUTS[@]} == 0 )); then
	echo "No input files or directories provided." >&2
	usage >&2
	exit 1
fi

VIDEO_FILTER="scale=w=min(iw\,1280):h=-2"
if [[ "$DENOISE" == true ]]; then
	VIDEO_FILTER="hqdn3d,$VIDEO_FILTER"
fi
if [[ "$DEINTERLACE" == true ]]; then
	VIDEO_FILTER="bwdif,$VIDEO_FILTER"
fi

FILES=()
for INPUT in "${INPUTS[@]}"
do
	if [[ -d "$INPUT" ]]; then
		while IFS= read -r -d '' F; do
			FILES+=("$F")
		done < <(find -L "$INPUT" -type f -print0)
	else
		FILES+=("$INPUT")
	fi
done

OUTPUTS=()
for F in "${FILES[@]}"
do 
	while (( ${num_jobs@P} >= NUM_PROCESS )); do
		wait -n
	done

	dir=$(dirname "$F")
	filename=$(basename -- "$F")
	filename_noext="${filename%.*}"
	output="${dir}/enc/${filename_noext}.mp4"
	OUTPUTS+=("$output")
	
	echo "###### ${filename} ######"	
	mkdir -p "${dir}/enc"
	#$FFMPEG_BIN -y -i "$F" -threads 0 -sn -vcodec libx264 -preset slower -crf 25 -tune animation -sws_flags lanczos -vf "scale=w=min(iw\,1280):h=-2" -acodec aac -strict experimental -ac 2 -ab 128k -r 23.98 "${dir}/enc/${filename_noext}.mp4"
	
	"$FFMPEG_BIN" -y -i "$F" -threads 0 -sn -c:v libaom-av1 -cpu-used 4 -row-mt true -crf 30 -tile-columns 1 -tile-rows 1 -sws_flags lanczos -vf "$VIDEO_FILTER" -c:a libopus -strict normal -ac 2 -ab 128k -r 23.98 "$output" &
	
done

while (( ${num_jobs@P} >= 1 )); do
	wait -n
done

FAILED=0
for output in "${OUTPUTS[@]}"; do
	if [[ ! -s "$output" ]] || ! "$FFMPEG_BIN" -v error -xerror -i "$output" -map 0 -c copy -f null -; then
		rm -f -- "$output"
		echo "ERROR: Output validation failed; deleted: $output" >&2
		FAILED=1
	fi
done

exit "$FAILED"
