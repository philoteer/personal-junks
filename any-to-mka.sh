#!/bin/bash
# Parallel for ref: https://stackoverflow.com/questions/38774355/how-to-parallelize-for-loop-in-bash-limiting-number-of-processes

FFMPEG_BIN="/home/piloteer/ffmpeg/ffmpeg"
NUM_PROCESS=10
num_jobs="\j"

usage() {
	cat <<EOF
Usage: $(basename "$0") [OPTIONS] INPUT...

Encode one or more audio files with Opus. Directory inputs are processed recursively,
with encoded files written to an enc directory beside each source file.

Options:
  --replace      Replace inputs only when outputs are at least 20% smaller
  --help         Show this help message and exit
  --             Stop processing options
EOF
}

REPLACE=false
INPUTS=()

while (( $# > 0 )); do
	case "$1" in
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

FILES=()
for INPUT in "${INPUTS[@]}"
do
	if [[ -d "$INPUT" ]]; then
		while IFS= read -r -d '' F; do
			if [[ $(file -b --mime-type -- "$F") == audio/* ]]; then
				FILES+=("$F")
			else
				echo "Skipping non-audio file: $F"
			fi
		done < <(find -L "$INPUT" -type f -print0)
	elif [[ $(file -b --mime-type -- "$INPUT") == audio/* ]]; then
		FILES+=("$INPUT")
	else
		echo "Skipping non-audio file: $INPUT"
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
	output="${dir}/enc/${filename_noext}.mka"
	OUTPUTS+=("$output")
	ENC_DIRS+=("${dir}/enc")
	
	echo "###### ${filename} ######"	
	mkdir -p "${dir}/enc"
	"$FFMPEG_BIN" -y -i "$F" -map 0:a -map 0:v? -c:a libopus -b:a 96K -c:v copy -disposition:v attached_pic "$output" &
	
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
			replacement="${input_dir}/${replacement_stem}.mka"
			replacement_is_input=false
			if [[ "$input_filename" == "${replacement_stem}.mka" ]]; then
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
