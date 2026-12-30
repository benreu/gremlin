#!/bin/bash
# Starts Gremlin and writes its output to log.txt: run.sh [file]

file=$1
case $file in
	''|/*) ;;
	*) file=$PWD/$file ;;	# the next line changes the folder
esac
cd "$(dirname "$(readlink -f "$0")")" || exit
chmod +x ./src/main.py > log.txt 2>&1
python3 -u ./src/main.py ${file:+"$file"} >> log.txt 2>&1
