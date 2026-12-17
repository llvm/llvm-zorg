#!/usr/bin/env python3
"""A configurable stand-in command that prints a file and exits."""

# Co-Authored with GitHub Copilot


import configparser
import hashlib
import io
import os
from pathlib import Path
import random
import sys
import time


def main(argv=None):
	args = sys.argv[1:] if argv is None else argv
	section = hashlib.sha256("\0".join(args).encode("utf-8")).hexdigest()[:12]

	ini_path = Path(
		os.environ.get("DUMB_PROXY_INI", str(Path(__file__).with_suffix(".ini")))
	)
	config = configparser.ConfigParser()
	config.read(ini_path, encoding="utf-8")

	print(f"+++ [dumb-proxy] Using config file: {ini_path}", flush=True)
	print(f"+++ [dumb-proxy] Using section: {section}", flush=True)

	if not config.has_section(section):
		config.add_section(section)
		config.set(section, "cmd", " ".join(args))
		config.set(section, "dumpfile", "")
		config.set(section, "exitcodes", "0")
		config.set(section, "delay", "0")

		output = io.StringIO()
		config.write(output)
		contents = output.getvalue()

		ini_path.parent.mkdir(parents=True, exist_ok=True)
		ini_path.write_text(output.getvalue(), encoding="utf-8")
		return 0

	dumpfile = Path(config.get(section, "dumpfile", fallback="").strip())
	if not dumpfile.is_absolute():
		dumpfile = ini_path.parent / dumpfile
	exitcodes_value = config.get(section, "exitcodes", fallback="0")
	exitcodes = [int(value.strip()) for value in exitcodes_value.split(",") if value.strip()]
	if not exitcodes:
		exitcodes = [0]
	delay = config.getfloat(section, "delay", fallback=0)

	print(f"+++ [dumb-proxy] Using dumpfile: {dumpfile}", flush=True)

	if dumpfile.exists() and dumpfile.is_file():
		time.sleep(max(0, delay))
		with open(str(dumpfile), "r", encoding="utf-8") as dump:
			sys.stdout.write(dump.read())
	else:
		sys.stderr.write(f"+++ [dumb-proxy] Dumpfile not found: {dumpfile}\n")

	exitcode = random.choice(exitcodes)
	print(f"\n+++ [dumb-proxy] Requested exitcode: {exitcode}")
	return exitcode


if __name__ == "__main__":
	sys.exit(main())
