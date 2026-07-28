#!/bin/bash
# Parallel for ref: https://stackoverflow.com/questions/38774355/how-to-parallelize-for-loop-in-bash-limiting-number-of-processes

FFMPEG_BIN="/home/piloteer/ffmpeg/ffmpeg"
NUM_PROCESS=10
num_jobs="\j"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS] INPUT...

Encode one or more files with AV1. Directory inputs are processed recursively,
with encoded files written to an enc directory beside each source file.

Options:
  --denoise      Apply the hqdn3d denoising filter
  --deinterlace  Apply the bwdif deinterlacing filter
  --replace      Replace inputs only when outputs are at least 20% smaller
  --help         Show this help message and exit
  --             Stop processing options
EOF
}

DENOISE=false
DEINTERLACE=false
REPLACE=false
INPUTS=()

while (( $# > 0 )); do
	case "$1" in
		--denoise)
			DENOISE=true
			;;
		--deinterlace)
			DEINTERLACE=true
			;;
		--replace)
			REPLACE=true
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
			if [[ $(file -b --mime-type -- "$F") == video/* ]]; then
				FILES+=("$F")
			else
				echo "Skipping non-video file: $F"
			fi
		done < <(find -L "$INPUT" -type f -print0)
	elif [[ $(file -b --mime-type -- "$INPUT") == video/* ]]; then
		FILES+=("$INPUT")
	else
		echo "Skipping non-video file: $INPUT"
	fi
done

OUTPUTS=()
ENC_DIRS=()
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
	ENC_DIRS+=("${dir}/enc")
	
	echo "###### ${filename} ######"	
	mkdir -p "${dir}/enc"
	#$FFMPEG_BIN -y -i "$F" -threads 0 -sn -vcodec libx264 -preset slower -crf 25 -tune animation -sws_flags lanczos -vf "scale=w=min(iw\,1280):h=-2" -acodec aac -strict experimental -ac 2 -ab 128k -r 23.98 "${dir}/enc/${filename_noext}.mp4"
	
	"$FFMPEG_BIN" -y -i "$F" -threads 0 -sn -c:v libaom-av1 -cpu-used 4 -row-mt true -crf 30 -tile-columns 1 -tile-rows 1 -sws_flags lanczos -vf "$VIDEO_FILTER" -c:a libopus -strict normal -ac 2 -ab 128k -r 23.98 "$output" &
	
done

while (( ${num_jobs@P} >= 1 )); do
	wait -n
done

FAILED=0
for i in "${!OUTPUTS[@]}"; do
	output="${OUTPUTS[$i]}"
	input="${FILES[$i]}"

	if [[ ! -s "$output" ]] || ! "$FFMPEG_BIN" -v error -xerror -i "$output" -map 0 -c copy -f null -; then
		rm -f -- "$output"
		echo "ERROR: Output validation failed; deleted: $output" >&2
		FAILED=1
		continue
	fi

	if [[ "$REPLACE" == true ]]; then
		if ! input_size=$(stat -c %s -- "$input") || ! output_size=$(stat -c %s -- "$output"); then
			rm -f -- "$output"
			echo "ERROR: Could not compare file sizes; deleted: $output" >&2
			FAILED=1
			continue
		fi

		if (( output_size * 5 < input_size * 4 )); then
			input_dir=$(dirname "$input")
			input_filename=$(basename -- "$input")
			replacement_stem="$input_filename"
			if [[ "${input_filename:1}" == *.* ]]; then
				replacement_stem="${input_filename%.*}"
			fi
			replacement="${input_dir}/${replacement_stem}.mp4"
			replacement_is_input=false
			if [[ "$input_filename" == "${replacement_stem}.mp4" ]]; then
				replacement_is_input=true
			fi

			if [[ "$replacement_is_input" == false && ( -e "$replacement" || -L "$replacement" ) ]]; then
				rm -f -- "$output"
				echo "ERROR: Replacement already exists; deleted output: $replacement" >&2
				FAILED=1
				continue
			fi

			if mv -f -- "$output" "$replacement"; then
				if [[ "$replacement_is_input" == false ]] && ! rm -f -- "$input"; then
					echo "ERROR: Encoded file was saved, but the input could not be deleted: $input" >&2
					FAILED=1
					continue
				fi
				echo "Replaced: $input -> $replacement"
			else
				rm -f -- "$output"
				echo "ERROR: Could not replace input; deleted: $output" >&2
				FAILED=1
			fi
		else
			rm -f -- "$output"
			echo "Output was not at least 20% smaller; deleted: $output"
		fi
	fi
done

if [[ "$REPLACE" == true ]]; then
	for enc_dir in "${ENC_DIRS[@]}"; do
		rmdir -- "$enc_dir" 2>/dev/null || true
	done
fi

exit "$FAILED"
